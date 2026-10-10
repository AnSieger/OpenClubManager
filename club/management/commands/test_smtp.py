from django.core.mail import send_mail
from django.core.validators import validate_email
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.conf import settings


class Command(BaseCommand):
    help = 'Explizit eine Test-E-Mail an die angegebene Adresse senden. Keine Mitgliederdaten.'
    def add_arguments(self, parser): parser.add_argument('--to', required=True)
    def handle(self, *args, **options):
        try: validate_email(options['to'])
        except ValidationError: raise CommandError('Ungültige Empfängeradresse.')
        try:
            result = send_mail('OpenClubManager: SMTP-Test', 'Dies ist eine angeforderte Test-E-Mail deiner OpenClubManager-Installation.', settings.DEFAULT_FROM_EMAIL, [options['to']], fail_silently=False)
        except Exception: raise CommandError('SMTP-Test fehlgeschlagen. Host, Port, TLS und Zugangsdaten auf dem Server prüfen.') from None
        if result != 1: raise CommandError('Der SMTP-Server hat keine Nachricht angenommen.')
        self.stdout.write('Testnachricht vom SMTP-Backend angenommen. Empfang im Postfach zusätzlich prüfen.')
