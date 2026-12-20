"""Одноразовая подготовка локальной демонстрации с ограниченными правами."""

import os
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Создать локального редактора и учебный тариф"

    @transaction.atomic
    def handle(self, **options):
        folder = settings.BASE_DIR / "private"
        if settings.DATABASES["default"]["HOST"] != str(folder / "s"):
            raise CommandError("Разрешён только локальный учебный сокет.")
        path = folder / "editor.txt"
        if path.exists() or get_user_model().objects.filter(username="demo_editor").exists():
            raise CommandError("Редактор или файл уже существует. Доступ не менялся.")
        password = secrets.token_urlsafe(24)
        user = get_user_model().objects.create_user("demo_editor", password=password, is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalog",
            codename__in=["view_observation", "add_observation", "review_tariff",
                          "view_version", "view_decision"],
        ))
        call_command("demo", user.username)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write(f"{user.username}\n{password}\n")
        self.stdout.write("Данные входа сохранены в private/editor.txt")
