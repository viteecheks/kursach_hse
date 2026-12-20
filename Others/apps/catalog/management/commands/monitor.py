import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from apps.catalog.monitor import scan


class Command(BaseCommand):
    help = "Проверить учебные профили один раз или с интервалом в секундах"

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=int, default=0)
        parser.add_argument("--cycles", type=int)

    def handle(self, interval, cycles, **options):
        if interval < 0 or (cycles is not None and cycles < 1) or (not interval and cycles):
            raise CommandError("Для повторов задайте положительные интервал и число циклов.")
        while True:
            close_old_connections()
            self.stdout.write(f"{timezone.now().isoformat()} · создано: {scan()}")
            self.stdout.flush()
            if not interval or cycles == 1:
                return
            if cycles:
                cycles -= 1
            time.sleep(interval)
