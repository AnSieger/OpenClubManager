import json
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import checks
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from club.models import Access, Audit, TwoFactor, FinanceSettings, SepaMandate, ContributionInvoice, SepaBatch, InvoiceEmail, BankAccount, BankImport, BankTransaction, BankRule, BankYear
from club.encryption import decrypt_finance
from club.security import cipher


def database_has_elevated_role():
    with connection.cursor() as cursor:
        cursor.execute("""SELECT EXISTS (SELECT 1 FROM pg_roles
            WHERE (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
            AND pg_has_role(current_user, oid, 'MEMBER'))""")
        return cursor.fetchone()[0]


class Command(BaseCommand):
    help = 'Produktionskonfiguration, Migrationen, Zugänge und Entschlüsselbarkeit prüfen; versendet keine E-Mail.'

    def add_arguments(self, parser):
        parser.add_argument('--configuration-only', action='store_true', help='Vor dem Bootstrap: Konten und verschlüsselte Datensätze noch nicht prüfen.')

    def handle(self, *args, **options):
        problems = []
        if settings.DEBUG: problems.append('Debugmodus ist aktiv.')
        if connection.vendor != 'postgresql': problems.append('PostgreSQL ist erforderlich.')
        elif database_has_elevated_role(): problems.append('Der Anwendungs-Datenbankbenutzer besitzt administrative Rechte.')
        if not settings.REQUIRE_PRIVILEGED_MFA: problems.append('MFA-Pflicht ist deaktiviert.')
        problems += [str(issue.id) for issue in checks.run_checks(include_deployment_checks=True)
            if issue.level >= checks.WARNING and issue.id != 'security.W021']
        if settings.EMAIL_BACKEND != 'django.core.mail.backends.smtp.EmailBackend': problems.append('SMTP-Backend ist nicht eingerichtet.')
        if settings.EMAIL_HOST in ('', 'localhost', '127.0.0.1'): problems.append('SMTP-Host fehlt.')
        if not (settings.EMAIL_USE_TLS ^ settings.EMAIL_USE_SSL): problems.append('Genau eine SMTP-TLS-Variante ist erforderlich.')
        from email.utils import parseaddr
        try: validate_email(parseaddr(settings.DEFAULT_FROM_EMAIL)[1])
        except ValidationError: problems.append('Absenderadresse ist ungültig.')
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            problems.append('Datenbankmigrationen stehen aus.')
        if not options['configuration_only']:
            User = get_user_model()
            enabled = TwoFactor.objects.filter(enabled=True).values('user_id')
            active_accesses = Access.objects.filter(user__is_active=True)
            if not active_accesses.filter(role='admin', user_id__in=enabled).exists():
                problems.append('Ein aktiver Administrationszugang mit MFA fehlt.')
            if active_accesses.exclude(role='member').exclude(user_id__in=enabled).exists():
                problems.append('Mindestens ein privilegierter Zugang hat noch keine MFA eingerichtet.')
            if User.objects.filter(is_active=True, username='anna@example.org').exists() and Audit.objects.filter(action='Fiktive Demodaten angelegt').exists():
                problems.append('Demodaten sind vorhanden; eine getrennte Produktionsinstallation verwenden.')
            try:
                for secret in TwoFactor.objects.values_list('secret', flat=True).iterator(chunk_size=100):
                    if secret: cipher().decrypt(bytes(secret))
                for model, field in ((FinanceSettings, 'encrypted_iban'), (SepaMandate, 'encrypted_iban'),
                    (ContributionInvoice, 'encrypted_snapshot'), (SepaBatch, 'encrypted_xml'), (InvoiceEmail, 'encrypted_payload'),
                    (BankAccount, 'encrypted_iban'), (BankImport, 'encrypted_source'), (BankImport, 'encrypted_data'),
                    (BankTransaction, 'encrypted_details'), (BankRule, 'encrypted_conditions'), (BankYear, 'encrypted_note')):
                    for value in model.objects.values_list(field, flat=True).iterator(chunk_size=100):
                        if value:
                            decoded = decrypt_finance(value)
                            if model in (ContributionInvoice, InvoiceEmail, BankTransaction, BankRule) or (model == BankImport and field == 'encrypted_data'): json.loads(decoded)
            except Exception:
                problems.append('Verschlüsselte Daten sind mit diesem Installationsschlüssel nicht vollständig lesbar.')
        if problems: raise CommandError('\n'.join(problems))
        self.stdout.write(self.style.SUCCESS('Produktionsprüfung bestanden.' + (' Konten und Daten wurden noch nicht geprüft.' if options['configuration_only'] else ' MFA und verschlüsselte Daten geprüft.')))
