from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect
from django.db.models import OuterRef, Subquery
from django.template.response import TemplateResponse
from django.urls import path

from .access import editor_observations
from .ai01.adapter import AI01
from .ai01.forms import DocumentForm, SourceForm, comparison
from .models import Article, Decision, Observation, Product, Source, SourcePermission, Version
from .permissions import grants, register
from django.utils import timezone
from .services import observe, review


class ImportForm(SourceForm):
    raw = forms.CharField(widget=forms.Textarea, label="Текст учебного тарифа")


class AuditAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Decision)
class DecisionAdmin(AuditAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(observation__in=editor_observations())

    list_display = ("observation", "editor", "accepted", "reason", "decided_at")


@admin.register(Version)
class VersionAdmin(AuditAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(decision__observation__in=editor_observations())

    list_display = ("pk", "effective", "until", "days", "rate_bp")


@admin.register(Observation)
class ObservationAdmin(AuditAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(pk__in=editor_observations())

    list_display = ("pk", "product", "source", "observed_at", "status")
    change_list_template = "catalog/list.html"
    change_form_template = "catalog/review.html"

    @admin.display(description="Решение")
    def status(self, obj):
        if not hasattr(obj, "decision"):
            return "Ожидает проверки"
        return "Подтверждено" if obj.decision.accepted else "Отклонено"

    def get_urls(self):
        return [
            path("document/", self.admin_site.admin_view(self.document), name="catalog_document"),
            path("import/", self.admin_site.admin_view(self.upload), name="catalog_import"),
        ] + super().get_urls()

    def document(self, request):
        if not (request.user.has_perm("catalog.add_observation") and self.has_view_permission(request)):
            raise PermissionDenied
        form = DocumentForm(request.POST, request.FILES) if request.method == "POST" else DocumentForm()
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            try:
                item = observe(data["product"], data["source"], data["raw"], AI01.key)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect("admin:catalog_observation_change", item.pk)
        return TemplateResponse(request, "catalog/document.html", {
            **self.admin_site.each_context(request), "form": form, "title": "Загрузить учебный тариф",
        })

    def get_fields(self, request, obj=None):
        if obj and obj.terms.get("adapter") == AI01.key:
            return ("product", "source", "observed_at")
        return super().get_fields(request, obj)

    def upload(self, request):
        if not request.user.has_perm("catalog.add_observation"):
            raise PermissionDenied
        form = ImportForm(request.POST if request.method == "POST" else None)
        if form.is_valid():
            try:
                item = observe(**form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect("admin:catalog_observation_change", item.pk)
        return TemplateResponse(request, "catalog/import.html", {
            **self.admin_site.each_context(request), "form": form, "title": "Новая редакция",
        })

    def change_view(self, request, object_id, form_url="", extra_context=None):
        item = self.get_object(request, object_id)
        if not item or not self.has_view_permission(request, item):
            raise PermissionDenied
        if request.method == "POST":
            action = request.POST.get("action")
            try:
                if action not in ("approve", "reject") or request.POST.get("digest") != item.digest:
                    raise ValidationError("Обновите страницу перед подтверждением.")
                review(request.user, item, action == "approve", request.POST.get("reason", ""))
            except ValidationError as exc:
                self.message_user(request, " ".join(exc.messages), messages.ERROR)
            else:
                self.message_user(request, "Решение записано.")
                if not self.get_queryset(request).filter(pk=item.pk).exists():
                    return redirect("admin:catalog_observation_changelist")
            return redirect("admin:catalog_observation_change", item.pk)
        previous_id = item.product.observation_set.filter(pk__lt=item.pk).order_by("-pk").values("pk")[:1]
        previous = self.get_queryset(request).filter(pk__in=previous_id).first()
        old = previous.terms if previous else {}
        changes = [(k, old.get(k, "—"), v) for k, v in item.terms.items() if old.get(k) != v]
        ai = item.evidence if item.terms.get("adapter") == AI01.key else None
        return super().change_view(request, object_id, form_url, {
            "ai": ai, "rows": list(comparison(ai)) if ai else [],
            "decisions": Decision.objects.filter(observation__product=item.product,
                                                 observation__in=editor_observations())
                .select_related("editor").order_by("-pk"),
            "changes": changes, "status": self.status(item),
            "pending": not hasattr(item, "decision"),
        })


@admin.register(SourcePermission)
class PermissionAdmin(AuditAdmin):
    list_display = ("source", "operation", "outcome", "starts_at", "ends_at", "include_prior",
                    "actor_label", "recorded_at")
    list_filter = ("source", "operation", "granted")
    search_fields = ("source__name", "basis")
    fields = ("source", "operation", "granted", "starts_at", "ends_at", "include_prior",
              "basis", "actor_label", "recorded_at")
    readonly_fields = ("actor_label", "recorded_at")
    actions = None

    def has_add_permission(self, request):
        return request.user.has_perm("catalog.add_sourcepermission")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("source", "actor").annotate(
            active_pk=Subquery(grants(timezone.now()).filter(pk=OuterRef("pk")).values("pk")[:1])
        )

    @admin.display(description="Действие")
    def outcome(self, obj):
        if obj.active_pk:
            return "Разрешено сейчас"
        return "Допуск не действует" if obj.granted else "Запись об отзыве"

    @admin.display(description="Автор")
    def actor_label(self, obj):
        if not obj or not obj.pk:
            return "Текущий сотрудник при сохранении"
        return obj.actor if obj.actor_id else "Система · учебные данные"

    def save_model(self, request, obj, form, change):
        register(request.user, obj)


admin.site.register(Source)
admin.site.register(Product)


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ('title', 'published', 'published_at')
    list_filter = ('published',)
    search_fields = ('title', 'summary')
