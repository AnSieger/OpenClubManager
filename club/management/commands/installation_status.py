import json
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from club.models import Club, InstallationSetup


class Command(BaseCommand):
    help = 'Einrichtungsstatus ohne Zugangsdaten ausgeben.'

    def handle(self, *args, **options):
        self.stdout.write(json.dumps({'completed': get_user_model().objects.exists() or Club.objects.exists() or InstallationSetup.objects.filter(completed_at__isnull=False).exists()}))
