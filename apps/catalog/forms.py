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
            "reminders": "Напомнить за 14 дней до окончания вклада",
        }
        help_texts = {
            "target": "Для накопительного счёта это дата сравнения.",
            "monitor": "Для всех моих сбережений. Порог относится только к приросту дохода.",
            "reminders": "Если осталось меньше 14 дней, напомним при ближайшей проверке.",
        }

    def clean_target(self):
        value = self.cleaned_data["target"]
        if value and value <= timezone.localdate():
            raise forms.ValidationError("Выберите будущую дату.")
        return value


def percent(label, required=True):
    return forms.DecimalField(label=label, decimal_places=2, min_value=0,
                              max_value=100, required=required)


class SavingForm(forms.Form):
    kind = forms.ChoiceField(label="Вид сбережения", choices=Contract._meta.get_field("kind").choices)
    amount = forms.DecimalField(label="Сумма, ₽", decimal_places=2, min_value=Decimal("0.01"),
                                max_value=1000000000)
    rate = percent("Годовая ставка, %")
    opened = forms.DateField(label="Дата открытия", widget=calendar())
    maturity = forms.DateField(label="Окончание вклада", required=False, widget=calendar())
    early = percent("Ставка при досрочном закрытии, %", False)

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

    def create(self, owner):
        d = self.cleaned_data
        fixed = d["kind"] == "fixed"
        return Contract.objects.create(
            owner=owner, kind=d["kind"], opened=d["opened"],
            principal_kop=int(d["amount"] * 100), rate_bp=int(d["rate"] * 100),
            maturity=d["maturity"] if fixed else None,
            early_rate_bp=int(d["early"] * 100) if fixed and d["early"] is not None else None,
        )
