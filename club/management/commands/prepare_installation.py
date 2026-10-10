from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from club.installation import prepare_setup


class Command(BaseCommand):
    help = 'Einmaligen, eine Stunde gültigen Browserzugang für eine leere Installation vorbereiten.'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument('--club', required=True)
        parser.add_argument('--name', default='Administration')

    def handle(self, *args, **options):
        email, club_name, name = options['email'].strip().lower(), options['club'].strip(), options['name'].strip()
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError('Bitte eine gültige E-Mail angeben.') from None
        if len(email) > 150 or not 1 <= len(club_name) <= 160 or not 1 <= len(name) <= 80:
            raise CommandError('E-Mail, Vereinsname oder Name fehlt oder ist zu lang.')
        origins = settings.CSRF_TRUSTED_ORIGINS
        if len(origins) != 1 or not origins[0].startswith('https://'):
            raise CommandError('Eine eindeutige HTTPS-Produktionsdomain ist erforderlich.')
        try:
            token = prepare_setup(email, club_name, name)
        except ValueError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(origins[0].rstrip('/') + '/einrichten/?token=' + token)
