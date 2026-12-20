"""Изолированный локальный показ MVP 1.0. Запуск через python -m tests.mvp."""
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import timedelta
from wsgiref.simple_server import make_server

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]


def verify_target(name, actual, expected_oid, actual_oid):
    if not (re.fullmatch(r"test_mvp_[0-9a-f]{24}", name) and actual == name
            and str(actual_oid) == str(expected_oid)):
        raise RuntimeError("Неверная база демонстрации. Запуск остановлен.")


def verify_connection():
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT datname, oid FROM pg_database WHERE datname=current_database()")
        actual, oid = cursor.fetchone()
    verify_target(os.environ["MVP_DATABASE"], actual, os.environ["MVP_OID"], oid)


@contextmanager
def temporary_database():
    name = "test_mvp_" + secrets.token_hex(12)
    host = str(ROOT / "private" / "s")
    with psycopg.connect(dbname="postgres", host=host, user=os.getenv("PGUSER", "kursach"),
                         port=os.getenv("PGPORT", "5432"), autocommit=True) as admin:
        def identity():
            return admin.execute("SELECT datname, oid FROM pg_database WHERE datname=%s",
                                 (name,)).fetchone()

        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        actual, oid = identity()
        try:
            verify_target(name, actual, oid, oid)
            yield dict(os.environ, PGDATABASE=name, PGHOST=host, MVP_DATABASE=name,
                       MVP_OID=str(oid), MONITOR_INTERVAL_SECONDS="0", DJANGO_SETTINGS_MODULE="config.settings",
                       DJANGO_SECRET_KEY=secrets.token_urlsafe(48), DJANGO_DEBUG="0")
        finally:
            actual, current = identity()
            verify_target(name, actual, oid, current)
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def publish(editor, source, product, rate, day):
    from apps.catalog.services import observe, review
    text = f"""product={product}
effective={day}
until={day + timedelta(days=30)}
days=90
rate_bp={rate}
rules=RUB_FIXED_ACT365_END
note=Без бонусов и комиссий"""
    observation = observe(product, source, text)
    return review(editor, observation, True, "Сверены вымышленные условия demo-1")


def monitor(cycles, failure=False):
    verify_connection()
    subprocess.run([sys.executable, "-B", "-m", "tests.mvp", "failure" if failure else "worker", str(cycles)],
                   cwd=ROOT, check=True, timeout=30)


def show():
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.management import call_command
    from django.core.servers.basehttp import ThreadedWSGIServer
    from django.core.wsgi import get_wsgi_application
    from django.utils import timezone
    from apps.catalog.models import Notice, PairCheck, Product, Source
    from apps.catalog.permissions import grant_demo

    settings.SESSION_COOKIE_NAME = "demo_" + secrets.token_hex(8)
    settings.CSRF_COOKIE_NAME = "demo_csrf_" + secrets.token_hex(8)
    call_command("migrate", interactive=False, verbosity=0)
    verify_connection()
    day = timezone.localdate()
    editor = get_user_model().objects.create_user("fixture_editor")
    editor.user_permissions.add(Permission.objects.get(codename="review_tariff"))
    password = secrets.token_urlsafe(15)
    owner = get_user_model().objects.create_user("sample", password=password)
    source = Source.objects.create(name="Учебный каталог demo-1")
    grant_demo(source, timezone.now() + timedelta(days=30))
    main = Product.objects.create(bank="Г", name="Вклад на 90 дней")
    other = Product.objects.create(bank="Е", name="Вклад на 90 дней")
    publish(editor, source, main, 1700, day)
    publish(editor, source, other, 1200, day)
    app = StaticFilesHandler(get_wsgi_application())
    with make_server("127.0.0.1", 0, app, server_class=ThreadedWSGIServer) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        changed = False
        try:
            print(f"http://127.0.0.1:{server.server_port}/login/ sample {password}", flush=True)
            print(f"Открытие {day-timedelta(days=90)} · сегодня {day} · цель {day+timedelta(days=90)}")
            while True:
                print("1 — проверка, 2 — подтвердить 18% и проверить дважды, 3 — сбой Г, q — выход", flush=True)
                command = sys.stdin.readline().strip()
                if command in ("", "q"):
                    break
                if command not in ("1", "2", "3"):
                    continue
                verify_connection()
                if timezone.localdate() != day:
                    raise RuntimeError("Сменился день. Начните новый пример.")
                if command == "2" and not changed:
                    contracts = owner.contract_set.filter(active=True)
                    checked = PairCheck.objects.filter(contract__in=contracts, product=main,
                                                        succeeded_at__isnull=False)
                    if not contracts.exists() or checked.count() != contracts.count():
                        print("Сначала завершите базовую проверку всех договоров.", flush=True)
                        continue
                    publish(editor, source, main, 1800, day)
                    changed = True
                monitor(2 if command == "2" else 1, failure=command == "3")
                print("Событий владельца:", Notice.objects.filter(contract__owner=owner).count(),
                      flush=True)
        finally:
            server.shutdown()
            thread.join()


def main():
    if len(sys.argv) == 1:
        with temporary_database() as env:
            subprocess.run([sys.executable, "-B", "-m", "tests.mvp", "show"],
                           env=env, cwd=ROOT, check=True)
        return
    import django
    from django.core.management import call_command
    from django.db import connections
    django.setup()
    try:
        verify_connection()
        if sys.argv[1] == "worker":
            call_command("monitor", interval=1, cycles=int(sys.argv[2]))
        elif sys.argv[1] == "failure":
            from unittest.mock import patch
            from apps.catalog.services import current_version

            def timeout(product, now):
                if product.bank == "Г":
                    raise TimeoutError
                return current_version(product, now)

            with patch("apps.catalog.monitor.current_version", side_effect=timeout):
                call_command("monitor")
        elif sys.argv[1] == "show":
            show()
    finally:
        connections.close_all()


if __name__ == "__main__":
    main()
