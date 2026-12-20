from django import forms
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils import timezone

from ..permissions import DOCUMENT, MANUAL, Op, permitted_ids, require
from ..models import Product, Source
from .adapter import FIELDS, envelope
from .documents import known_document, read_upload


class DocumentLimit:
    """Ограничение до разбора multipart в CSRF middleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST" and request.path_info == "/admin/catalog/observation/document/":
            length = request.META.get("CONTENT_LENGTH", "")
            if not length or not length.isdecimal() or len(length) > 6 or int(length) > 80 * 1024:
                return HttpResponse("Общий размер запроса ограничен 80 КиБ.", status=413)
        return self.get_response(request)


class SourceForm(forms.Form):
    operations = MANUAL
    product = forms.ModelChoiceField(Product.objects.all(), label="Продукт")
    source = forms.ModelChoiceField(
        Source.objects.none(), label="Источник",
        error_messages={"invalid_choice": "Источник не разрешён для загрузки редактором."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["source"].queryset = Source.objects.filter(
            pk__in=permitted_ids(timezone.now(), self.operations),
        )


class DocumentForm(SourceForm):
    operations = DOCUMENT
    effective = forms.DateField(label="Начало действия", initial=timezone.localdate,
                                widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    until = forms.DateField(label="Окончание действия, не включая эту дату",
                            widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    synthetic = forms.BooleanField(label="Это вымышленный документ без персональных данных")
    document = forms.FileField(label="Тариф", widget=forms.FileInput(attrs={"accept": ".txt,.json"}))
    result = forms.FileField(label="Результат ИИ 01 (необязательно)", required=False,
                             widget=forms.FileInput(attrs={"accept": ".json"}))

    def clean_source(self):
        source = self.cleaned_data["source"]
        operations = self.operations
        if self.files.get("result"):
            operations = (*operations, Op.IMPORT_RESULT, Op.RESULT)
        require(source, timezone.now(), operations)
        return source

    def clean_document(self):
        if "source" not in self.cleaned_data or not self.cleaned_data.get("synthetic"):
            return None
        return read_upload(self.cleaned_data["document"])

    def clean_result(self):
        upload = self.cleaned_data["result"]
        if upload is not None and "document" in self.cleaned_data and self.cleaned_data["document"]:
            data = read_upload(upload, result=True)
            if type(data) is not dict:
                raise ValidationError("Нужен объект JSON с отпечатком документа и кандидатом.")
            return data

    def clean(self):
        data = super().clean()
        if not self.errors:
            if data["result"] is not None or known_document(data["document"]):
                require(data["source"], timezone.now(), (Op.IMPORT_RESULT, Op.RESULT))
            data["raw"] = envelope(data["product"], data["document"], data["effective"],
                                   data["until"], data["result"])
        return data


def comparison(evidence):
    reply = evidence["reply"]
    for field, title in FIELDS.items():
        rules = evidence["rules"][field]
        model = reply["candidate"][field] if reply else None
        yield {"title": title, "rules": rules, "model": model,
               "different": model is not None and rules != model}
