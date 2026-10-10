from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.contrib.sessions.models import Session
from club.models import Throttle, Invite

class Command(BaseCommand):
    help = 'Abgelaufene Sitzungen, alte Sperrzähler und verbrauchte/abgelaufene Einladungen entfernen.'
    def handle(self, *args, **options):
        now = timezone.now()
        Session.objects.filter(expire_date__lt=now).delete()
        Throttle.objects.filter(window__lt=now - timedelta(days=2)).delete()
        Invite.objects.filter(expires__lt=now - timedelta(days=30)).delete()
        self.stdout.write('Abgelaufene Sicherheitsdaten entfernt.')
