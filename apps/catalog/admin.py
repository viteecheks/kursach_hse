from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path

from .models import Decision, Observation, Product, Source, Version
from .services import observe, review


class ImportForm(forms.Form):
    product = forms.ModelChoiceField(Product.objects.all(), label="Продукт")
    source = forms.ModelChoiceField(Source.objects.all(), label="Источник")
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
    list_display = ("observation", "editor", "accepted", "reason", "decided_at")


@admin.register(Version)
class VersionAdmin(AuditAdmin):
    list_display = ("pk", "effective", "until", "days", "rate_bp")


@admin.register(Observation)
class ObservationAdmin(AuditAdmin):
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
            path("import/", self.admin_site.admin_view(self.upload), name="catalog_import"),
        ] + super().get_urls()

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
            return redirect("admin:catalog_observation_change", item.pk)
        previous = item.product.observation_set.filter(pk__lt=item.pk).order_by("-pk").first()
        old = previous.terms if previous else {}
        changes = [(k, old.get(k, "—"), v) for k, v in item.terms.items() if old.get(k) != v]
        return super().change_view(request, object_id, form_url, {
            "changes": changes, "status": self.status(item),
            "pending": not hasattr(item, "decision"),
        })


admin.site.register(Source)
admin.site.register(Product)
