import getpass
from django.utils.translation import gettext_noop
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.core.validators import validate_email
from club.models import Club, Access, Audit, InstallationSetup

class Command(BaseCommand):
    help = 'Einmalig den ersten Vereins- und Administrationszugang interaktiv anlegen.'
    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument('--club', required=True)
        parser.add_argument('--name', default='Administration')
    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.exists(): raise CommandError('Bootstrap ist nur auf einer leeren Installation möglich.')
        email = options['email'].strip().lower()
        if len(email) > 150: raise CommandError('Die E-Mail darf höchstens 150 Zeichen enthalten.')
        try: validate_email(email)
        except ValidationError as exc: raise CommandError('Bitte eine gültige E-Mail angeben.') from exc
        password = getpass.getpass('Passwort (mindestens 12 Zeichen): ')
        if len(password) > 128: raise CommandError('Das Passwort darf höchstens 128 Zeichen enthalten.')
        if password != getpass.getpass('Passwort wiederholen: '): raise CommandError('Passwörter stimmen nicht überein.')
        user = User(username=email, email=email, first_name=options['name'])
        try: validate_password(password, user)
        except ValidationError as exc: raise CommandError(' '.join(exc.messages)) from exc
        with transaction.atomic():
            InstallationSetup.objects.get_or_create(pk=1, defaults={'email': email, 'club_name': options['club'], 'name': options['name']})
            setup = InstallationSetup.objects.select_for_update().get(pk=1)
            if User.objects.exists() or Club.objects.exists() or setup.completed_at:
                raise CommandError('Bootstrap ist nur auf einer leeren Installation möglich.')
            user.set_password(password); user.save()
            club = Club.objects.create(name=options['club'])
            Access.objects.create(club=club, user=user, role='admin')
            Audit.objects.create(club=club, actor=user, action=gettext_noop('Installation eingerichtet'))
            from django.utils import timezone
            setup.completed_at = timezone.now()
            setup.token_hash = ''
            setup.save(update_fields=['completed_at', 'token_hash'])
        self.stdout.write(self.style.SUCCESS('Zugang angelegt. Jetzt anmelden und Zwei-Faktor-Anmeldung einrichten.'))
