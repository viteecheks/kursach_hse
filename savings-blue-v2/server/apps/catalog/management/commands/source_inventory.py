import json

from django.core.management.base import BaseCommand, CommandError

from apps.catalog.inventory import inventory


class Command(BaseCommand):
    help = "ADR-006. Предварительный отчёт по источнику и необязательной редакции. Только чтение."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, type=int, help="ID источника")
        parser.add_argument("--observation", type=int, help="ID редакции Observation")

    def handle(self, *args, **options):
        try:
            report = inventory(options["source"], options["observation"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
