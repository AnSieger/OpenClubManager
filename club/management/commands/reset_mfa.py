from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from club.models import TwoFactor, Audit, Access

class Command(BaseCommand):
    help = 'MFA nach Identitätsprüfung mit Serverzugriff zurücksetzen und Sitzungen widerrufen.'
    def add_arguments(self, parser): parser.add_argument('--email', required=True)
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options['email'].strip().lower()).first()
        if not user: raise CommandError('Konto nicht gefunden.')
        if input(f'MFA für {user.email} zurücksetzen? Zum Bestätigen RESET eingeben: ') != 'RESET': raise CommandError('Abgebrochen.')
        TwoFactor.objects.filter(user=user).delete()
        for session in Session.objects.iterator():
            if str(session.get_decoded().get('_auth_user_id')) == str(user.pk): session.delete()
        for access in Access.objects.filter(user=user):
            Audit.objects.create(club=access.club, actor=None, action='MFA durch Serveradministration zurückgesetzt', object_type='User', object_id=str(user.pk))
        self.stdout.write(self.style.SUCCESS('MFA zurückgesetzt, Sitzungen beendet. Die Person muss MFA neu einrichten.'))
