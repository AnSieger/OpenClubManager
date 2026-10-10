import time
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from club.invoice_email import deliver_one


class Command(BaseCommand):
    help = 'Vorgemerkte Beitrags-E-Mails versenden; --watch verarbeitet die Warteschlange fortlaufend.'
    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true')
    def handle(self, *args, **options):
        processed = 0
        while True:
            close_old_connections()
            if options['watch']: Path('/tmp/ocm-mail-heartbeat').touch()
            if deliver_one():
                processed += 1
                if not options['watch'] and processed >= 100: break
                time.sleep(0.2)
            elif options['watch']:
                time.sleep(5)
            else:
                break
        self.stdout.write(f'{processed} Versandaufträge verarbeitet. Status im Schreibenarchiv prüfen.')
