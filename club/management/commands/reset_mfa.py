from django.utils.translation import gettext_noop
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import transaction
from club.models import TwoFactor, Passkey, PasskeyChallenge, Audit, Access

class Command(BaseCommand):
    help = 'MFA nach Identitätsprüfung mit Serverzugriff zurücksetzen und Sitzungen widerrufen.'
    def add_arguments(self, parser): parser.add_argument('--email', required=True)
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options['email'].strip().lower()).first()
        if not user: raise CommandError('Konto nicht gefunden.')
        if input(f'TOTP und alle Passkeys für {user.email} zurücksetzen? Zum Bestätigen RESET eingeben: ') != 'RESET': raise CommandError('Abgebrochen.')
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(pk=user.pk)
            TwoFactor.objects.filter(user=user).delete()
            Passkey.objects.filter(user=user).delete()
            PasskeyChallenge.objects.filter(user=user).delete()
            for session in Session.objects.iterator():
                if str(session.get_decoded().get('_auth_user_id')) == str(user.pk): session.delete()
            for access in Access.objects.filter(user=user):
                Audit.objects.create(club=access.club, actor=None, action=gettext_noop('MFA durch Serveradministration zurückgesetzt'), object_type='User', object_id=str(user.pk))
        self.stdout.write(self.style.SUCCESS('MFA zurückgesetzt, Sitzungen beendet. Die Person muss MFA neu einrichten.'))
