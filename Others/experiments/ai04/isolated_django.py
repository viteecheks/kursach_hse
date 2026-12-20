"""Run as a separate process: never load the project's database settings."""
import sys
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))

import django
from django.conf import settings

settings.configure(INSTALLED_APPS=["django.contrib.auth","django.contrib.contenttypes","apps.catalog"],
                   DATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":":memory:"}},
                   USE_TZ=True,DEFAULT_AUTO_FIELD="django.db.models.BigAutoField")
django.setup()

from django.contrib.auth.models import User
from django.db import connection
from apps.catalog.models import Source,SourcePermission
from tariff_review.jobs import OPS,Queue
from tariff_review.django_bridge import CatalogGate


def check(condition):
    if not condition:
        raise AssertionError("registry check failed")


def run():
    check(connection.vendor=="sqlite" and connection.settings_dict["NAME"]==":memory:")
    with connection.schema_editor() as schema:
        for model in (User,Source,SourcePermission):
            schema.create_model(model)
    s=Source.objects.create(name="Synthetic fixture")
    now=1000
    def event(op,at,allow=True,prior=False,end=1300):
        stamp=datetime.fromtimestamp(at,timezone.utc)
        SourcePermission.objects.create(source=s,operation=op,basis="fixture",granted=allow,
            starts_at=stamp,recorded_at=stamp,include_prior=prior,
            ends_at=datetime.fromtimestamp(end,timezone.utc) if allow else None)
    gate=CatalogGate()
    q=Queue(gate,lambda:now)
    check(not gate.allowed(s.pk,OPS,now,now))
    for op in sorted(OPS):
        event(op,900)
    key=q.submit(s.pk,"Q11-1",Path("pdf/Q11-1.pdf").read_bytes())
    check(q.inspect(key)["state"]=="queued")
    event("editor",1010,False)
    now=1010
    check(not gate.allowed(s.pk,OPS,1000,now))
    check(q.run_one(lambda *_:None)=="revoked")
    event("editor",1020)
    now=1020
    check(not gate.allowed(s.pk,OPS,1000,now))
    check(gate.allowed(s.pk,OPS,now,now))
    event("editor",1030,prior=True,end=1040)
    check(gate.allowed(s.pk,OPS,1000,1030))
    check(not gate.allowed(s.pk,OPS,1000,1040))
    check(q._job(key)["state"]=="revoked")
    print("OK: isolated SQLite, real registry, deny, grant, revoke, prior scope, expiry")


if __name__=="__main__":
    run()
