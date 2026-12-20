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


class Contract(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    opened = models.DateField()
    maturity = models.DateField()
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
