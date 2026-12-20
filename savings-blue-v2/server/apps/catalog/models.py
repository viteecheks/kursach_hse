from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone


class Source(models.Model):
    name = models.CharField(max_length=100, unique=True)
    legacy_policy = models.JSONField(null=True, editable=False)

    def __str__(self):
        return self.name


class Operation(models.TextChoices):
    MANUAL = "manual", "Ручной ввод"
    UPLOAD = "upload", "Загрузка файла"
    RAW = "raw", "Хранение исходника"
    EVIDENCE = "evidence", "Хранение цитат"
    LOCAL = "local", "Локальный разбор"
    IMPORT_RESULT = "import_result", "Импорт результата ИИ"
    RESULT = "result", "Хранение результата ИИ"
    EDITOR = "editor", "Просмотр редактором"
    PUBLISH = "publish", "Публикация версии"
    DISPLAY = "display", "Показ условий"
    COMPARE = "compare", "Расчёт"
    HISTORY = "history", "Показ истории"
    ARCHIVE = "archive", "Архив редакций"
    BACKUP = "backup", "Резервное копирование"
    RESTORE = "restore", "Восстановление из резерва"
    EXTERNAL = "external", "Передача внешнему ИИ"
    TRAIN = "train", "Обучение модели"


class SourcePermission(models.Model):
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="permissions",
                               verbose_name="Источник")
    operation = models.CharField("Операция", max_length=30, choices=Operation.choices)
    granted = models.BooleanField("Разрешить", default=False)
    basis = models.CharField("Основание решения", max_length=500)
    starts_at = models.DateTimeField("Начало", default=timezone.now)
    ends_at = models.DateTimeField("Окончание разрешения", blank=True, null=True)
    include_prior = models.BooleanField("Включить наблюдения до начала действия", default=False)
    recorded_at = models.DateTimeField("Записано", default=timezone.now, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, editable=False,
                              on_delete=models.PROTECT, verbose_name="Автор решения")

    class Meta:
        verbose_name = "решение по разрешению"
        verbose_name_plural = "Разрешения источников"
        ordering = ["-pk"]
        indexes = [models.Index(fields=["source", "operation", "-id"], name="permission_latest")]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(granted=True, ends_at__isnull=False,
                                    ends_at__gt=models.F("starts_at"))
                           | models.Q(granted=False, ends_at__isnull=True, include_prior=False)),
                name="permission_time_range"),
            models.CheckConstraint(condition=models.Q(basis__regex=r"\S"), name="permission_basis"),
        ]

    def __str__(self):
        action = "разрешено" if self.granted else "отозвано"
        return f"{self.source} · {self.get_operation_display()} · {action}"

    def clean(self):
        super().clean()
        if not self.basis.strip():
            raise ValidationError({"basis": "Укажите основание решения."})
        if self.granted:
            if not self.ends_at or (self.starts_at and self.ends_at <= self.starts_at):
                raise ValidationError({"ends_at": "Укажите окончание позже начала."})
        elif self.ends_at or self.include_prior:
            raise ValidationError("Для отзыва не задавайте окончание и доступ к прошлым данным.")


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
    settings_changed_at = models.DateTimeField(null=True, editable=False)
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
    submission = models.UUIDField(null=True, unique=True, editable=False)
    term_checked_at = models.DateTimeField(null=True, editable=False)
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
    previous_version = models.ForeignKey(
        Version, null=True, on_delete=models.PROTECT, related_name="subsequent_notices",
    )
    previous_bp = models.PositiveIntegerField(null=True)
    delta_kop = models.BigIntegerField(null=True)
    horizon = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)


class PairCheck(models.Model):
    """Только результат последней попытки, без сумм и текста ошибки."""
    class Outcome(models.TextChoices):
        QUIET = "quiet", "Новых уведомлений нет"
        BELOW = "below", "Прирост ниже порога"
        EVENT = "event", "Создано уведомление"
        SOURCE = "source", "Предложение недоступно"
        STALE = "stale", "Нет свежей подтверждённой версии"
        EARLY = "early", "Неизвестна ставка при досрочном закрытии"
        TARGET = "target", "Нужна будущая дата цели"
        LIQUID = "liquid", "Выбран свободный доступ к деньгам"
        HORIZON = "horizon", "Срок предложения не подходит"
        TERMS = "terms", "Условия не позволяют сравнить"
        ERROR = "error", "Проверка не завершена"

    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    attempted_at = models.DateTimeField()
    succeeded_at = models.DateTimeField(null=True)
    outcome = models.CharField(max_length=12, choices=Outcome.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["contract", "product"], name="one_check_per_pair")
        ]


class SavingLabel(models.Model):
    """User-facing details that do not alter the signed financial terms."""
    contract = models.OneToOneField(Contract, on_delete=models.CASCADE, related_name="label")
    name = models.CharField(max_length=60)
    bank = models.CharField(max_length=60)


class Goal(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="savings_goals")
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=240)
    target_kop = models.PositiveBigIntegerField()
    saved_kop = models.PositiveBigIntegerField(default=0)
    deadline = models.DateField(null=True, blank=True)
    before_completion = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class EventPreference(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_preference")
    delivery = models.CharField(max_length=6, choices=[("each", "Каждое событие"), ("digest", "Сводка")], default="each")
    gain = models.BooleanField(default=True)
    rate = models.BooleanField(default=True)
    due = models.BooleanField(default=True)
    news = models.BooleanField(default=True)


class Article(models.Model):
    title = models.CharField(max_length=180)
    summary = models.CharField(max_length=300)
    body = models.TextField()
    published_at = models.DateTimeField(default=timezone.now)
    published = models.BooleanField(default=False)

    class Meta:
        ordering = ["-published_at", "-pk"]


class ArticleRead(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    article = models.ForeignKey(Article, on_delete=models.CASCADE)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "article"], name="one_article_read_per_owner")]
