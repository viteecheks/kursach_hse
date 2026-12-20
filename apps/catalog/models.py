from django.conf import settings
from django.db import models
from django.utils import timezone


class Source(models.Model):
    name = models.CharField(max_length=100, unique=True)
    basis = models.CharField(max_length=250)
    allow_import = models.BooleanField(default=False)
    allow_display = models.BooleanField(default=False)
    expires_at = models.DateTimeField()

    def __str__(self):
        return self.name


class Product(models.Model):
    bank = models.CharField(max_length=100)
    name = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["bank", "name"], name="bank_product")
        ]

    def __str__(self):
        return f"{self.bank} · {self.name}"


class Observation(models.Model):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    source = models.ForeignKey(Source, on_delete=models.PROTECT)
    observed_at = models.DateTimeField(default=timezone.now)
    raw = models.TextField()
    digest = models.CharField(max_length=64)
    terms = models.JSONField()
    evidence = models.JSONField()

    class Meta:
        permissions = [("review_tariff", "Подтверждать и отклонять тарифы")]
        verbose_name = "редакция"
        verbose_name_plural = "Редакции тарифов"

    def __str__(self):
        return f"{self.product} №{self.pk}"


class Decision(models.Model):
    observation = models.OneToOneField(Observation, on_delete=models.PROTECT)
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accepted = models.BooleanField()
    reason = models.TextField()
    decided_at = models.DateTimeField(default=timezone.now)


class Version(models.Model):
    decision = models.OneToOneField(Decision, on_delete=models.PROTECT)
    effective = models.DateField()
    until = models.DateField()
    rate_bp = models.PositiveIntegerField()
    days = models.PositiveIntegerField()


class Profile(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    goal = models.CharField(max_length=20, choices=[
        ("reserve", "Резерв"), ("purchase", "Покупка"), ("growth", "Накопление"),
    ], default="growth")
    target = models.DateField(null=True, blank=True)
    liquid = models.BooleanField(default=False)
    threshold_rub = models.PositiveIntegerField(default=0)
    monitor = models.BooleanField(default=False)
    reminders = models.BooleanField(default=False)


class Contract(models.Model):
    kind = models.CharField(max_length=10, choices=[
        ("fixed", "Вклад"), ("daily", "Накопительный счёт"),
    ], default="fixed")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, null=True)
    opened = models.DateField()
    maturity = models.DateField(null=True)
    principal_kop = models.PositiveBigIntegerField()
    rate_bp = models.PositiveIntegerField()
    early_rate_bp = models.PositiveIntegerField(null=True)
    active = models.BooleanField(default=True)


class MaturityEvent(models.Model):
    contract = models.ForeignKey(Contract, on_delete=models.PROTECT)
    maturity = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["contract", "maturity"], name="once_per_term_d14")
        ]


class Watch(models.Model):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    version = models.ForeignKey(Version, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["contract", "product"], name="watch_per_pair"),
        ]


class Notice(models.Model):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    key = models.CharField(max_length=150, unique=True)
    kind = models.CharField(max_length=12, choices=[
        ("due", "До окончания вклада"), ("rate", "Изменение ставки"),
        ("gain", "Новые условия с большим доходом"),
    ])
    version = models.ForeignKey(Version, null=True, on_delete=models.PROTECT)
    previous_bp = models.PositiveIntegerField(null=True)
    delta_kop = models.BigIntegerField(null=True)
    horizon = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)
