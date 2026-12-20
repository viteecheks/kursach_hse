import re
from decimal import Decimal

from django import forms
from django.utils import timezone

from .models import Contract, Profile


def calendar():
    return forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})


class ProfileForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)

    class Meta:
        model = Profile
        fields = ["goal", "target", "liquid", "threshold_rub", "monitor", "reminders"]
        widgets = {"target": calendar()}
        labels = {
            "goal": "Цель", "target": "Когда понадобятся деньги",
            "liquid": "Нужен свободный доступ к деньгам",
            "threshold_rub": "Минимальный прирост дохода для уведомления, ₽",
            "monitor": "Следить за ставками и приростом дохода в кабинете",
            "reminders": "Напоминать об окончании всех моих вкладов",
        }
        help_texts = {
            "target": "Для накопительного счёта это дата сравнения.",
            "monitor": "Для всех моих сбережений. Порог относится только к приросту дохода.",
            "reminders": "При ближайшей проверке за 1–14 дней до окончания. Для завершённых вкладов напоминаний нет.",
        }

    def clean_target(self):
        value = self.cleaned_data["target"]
        if value and value <= timezone.localdate():
            raise forms.ValidationError("Выберите будущую дату.")
        return value


def percent(label, required=True):
    return forms.DecimalField(label=label, decimal_places=2, min_value=0,
                              max_value=100, required=required,
                              widget=forms.TextInput(attrs={"inputmode": "decimal"}))


class SavingForm(forms.Form):
    kind = forms.ChoiceField(label="Вид сбережения", choices=Contract._meta.get_field("kind").choices)
    amount = forms.DecimalField(label="Сумма, ₽", decimal_places=2, min_value=Decimal("0.01"),
                                max_value=1000000000, widget=forms.TextInput(attrs={"inputmode": "decimal"}))
    rate = percent("Годовая ставка, %")
    opened = forms.DateField(label="Дата открытия", widget=calendar())
    maturity = forms.DateField(label="Окончание вклада · только для вклада", required=False, widget=calendar())
    early = percent("Ставка при досрочном закрытии, % · только для вклада", False)

    def __init__(self, data=None, **kwargs):
        if data is not None:
            data = data.copy()
            if data.get("kind") == "daily":
                for name in ("maturity", "early"):
                    data.pop(name, None)
            for name in ("amount", "rate", "early"):
                if name in data:
                    value = str(data[name]).strip().replace(",", ".")
                    if name == "amount":
                        if re.fullmatch(r"[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?:[.][0-9]{1,2})?", value):
                            value = "".join(value.split())
                    data[name] = value
        super().__init__(data, **kwargs)

    def clean(self):
        data = super().clean()
        today = timezone.localdate()
        if data.get("opened") and data["opened"] > today:
            self.add_error("opened", "Укажите дату не позднее сегодняшней.")
        if data.get("kind") == "fixed":
            if not data.get("maturity") or data["maturity"] <= today:
                self.add_error("maturity", "Укажите будущую дату погашения.")
            if data.get("early") is not None and data.get("rate") is not None and data["early"] > data["rate"]:
                self.add_error("early", "В учебном примере досрочная ставка не выше основной.")
        return data

    def create(self, owner, submission):
        d = self.cleaned_data
        fixed = d["kind"] == "fixed"
        return Contract.objects.get_or_create(
            owner=owner, submission=submission,
            defaults=dict(
                kind=d["kind"], opened=d["opened"], principal_kop=int(d["amount"] * 100),
                rate_bp=int(d["rate"] * 100), maturity=d["maturity"] if fixed else None,
                early_rate_bp=int(d["early"] * 100) if fixed and d["early"] is not None else None,
            ),
        )[0]
