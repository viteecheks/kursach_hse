"""Изолированная репетиция. Запуск через manage.py shell, см. README."""
import secrets
import threading
from datetime import timedelta
from wsgiref.simple_server import make_server

from django.core.servers.basehttp import ThreadedWSGIServer

from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.wsgi import get_wsgi_application
from django.db import connection
from django.test.utils import setup_databases, teardown_databases
from django.utils import timezone

from tests.integration.test_journey import sample
from apps.catalog.models import Contract, Notice
from apps.catalog.monitor import scan


def preview(run=None):
    connection.settings_dict["TEST"]["NAME"] = "test_preview_" + secrets.token_hex(6)
    config = setup_databases(verbosity=0, interactive=False)
    try:
        editor, owner, fixed, daily, doc = sample()
        password = secrets.token_urlsafe(15)
        owner.set_password(password)
        owner.save()
        today = timezone.localdate()
        for left in (1, 0):
            Contract.objects.create(owner=owner, opened=today - timedelta(days=90),
                                    maturity=today + timedelta(days=left), principal_kop=10000000,
                                    rate_bp=1600, early_rate_bp=0)
        scan()
        events = {key: Notice.objects.get(kind=kind, contract=c).pk for key, c, kind in (
            ("fixed", fixed, "rate"), ("daily", daily, "gain"))}
        events["due"] = Notice.objects.get(kind="due").pk
        app = StaticFilesHandler(get_wsgi_application())
        with make_server("127.0.0.1", 0, app, server_class=ThreadedWSGIServer) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            if run is None:
                print(f"{url}/inbox/  sample  {password}", flush=True)
                print(events, flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            else:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    run(url, password, events)
                finally:
                    server.shutdown()
                    worker.join()
    finally:
        teardown_databases(config, verbosity=0)


if __name__ == "__main__":
    preview()
