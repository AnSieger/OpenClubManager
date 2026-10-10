import io
import json
import logging
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection
from django.http import HttpResponse
from django.test import TestCase, RequestFactory, override_settings
from club.models import Access, Audit, Club, FinanceSettings, TwoFactor
from club.observability import OperationalFormatter, RequestLogMiddleware
from club.errors import server_error
from club.security import cipher


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=['testserver'], REQUIRE_PRIVILEGED_MFA=False,
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class ProductionTests(TestCase):
    def test_operational_log_drops_identity_query_path_body_and_incoming_id(self):
        request = RequestFactory().post('/members/private-id/?iban=SECRET-IBAN', {'password': 'SECRET-PASSWORD'}, HTTP_X_REQUEST_ID='ATTACKER-ID')
        request.resolver_match = SimpleNamespace(route='members/<uuid:pk>/')
        with self.assertLogs('openclubmanager.requests', level='WARNING') as logs:
            response = RequestLogMiddleware(lambda request: HttpResponse(status=500))(request)
        event = json.loads(OperationalFormatter().format(logs.records[0]))
        self.assertEqual(event['route'], 'members/<uuid:pk>/')
        self.assertEqual(len(response['X-Request-ID']), 32)
        for value in ('SECRET', 'private-id', 'ATTACKER-ID', 'password'): self.assertNotIn(value, json.dumps(event))

    def test_error_page_works_without_database_and_is_private(self):
        request = RequestFactory().get('/'); request.request_id = 'a' * 32
        with patch.object(connection, 'cursor', side_effect=DatabaseError('SECRET')):
            response = server_error(request)
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'a' * 32, status_code=500)
        self.assertNotContains(response, 'SECRET', status_code=500)
        self.assertEqual(response['Cache-Control'], 'no-store, private')

    def test_failed_database_health_is_generic_503(self):
        with patch.object(connection, 'cursor', side_effect=DatabaseError('SECRET-DATABASE')):
            response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable'})
        self.assertNotContains(response, 'SECRET', status_code=503)

    @override_settings(DEBUG=False)
    def test_untrusted_host_is_rejected_without_debug_details(self):
        response = self.client.get('/', HTTP_HOST='untrusted.invalid')
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, 'DJANGO_SECRET_KEY', status_code=400)

    def test_smtp_test_never_leaks_credentials_in_errors(self):
        with patch('club.management.commands.test_smtp.send_mail', side_effect=RuntimeError('SECRET-SMTP-PASSWORD')):
            with self.assertRaises(CommandError) as failure: call_command('test_smtp', to='operator@example.org')
        self.assertNotIn('SECRET', str(failure.exception))
        with patch('club.management.commands.test_smtp.send_mail', return_value=1) as mail:
            call_command('test_smtp', to='operator@example.org', stdout=io.StringIO())
        self.assertEqual(mail.call_args.args[3], ['operator@example.org'])

    @override_settings(DEBUG=False, REQUIRE_PRIVILEGED_MFA=True, EMAIL_HOST='smtp.test.invalid', EMAIL_USE_TLS=True,
        EMAIL_USE_SSL=False, EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend', DEFAULT_FROM_EMAIL='sender@example.org')
    def test_production_command_requires_mfa_and_readable_encryption(self):
        club = Club.objects.create(name='Production fixture')
        user = get_user_model().objects.create_user(username='operator@example.org')
        Access.objects.create(club=club, user=user, role='admin')
        with patch.object(connection, 'vendor', 'postgresql'), patch('club.management.commands.check_production.checks.run_checks', return_value=[]), patch('club.management.commands.check_production.database_has_elevated_role', return_value=False):
            with self.assertRaisesMessage(CommandError, 'Administrationszugang'): call_command('check_production', stdout=io.StringIO())
            mfa = TwoFactor.objects.create(user=user, secret=cipher().encrypt(b'JBSWY3DPEHPK3PXP'), enabled=True)
            call_command('check_production', stdout=io.StringIO())
            mfa.secret = b'INVALID-SECRET'; mfa.save()
            with self.assertRaisesMessage(CommandError, 'nicht vollständig lesbar'): call_command('check_production', stdout=io.StringIO())
            call_command('check_production', configuration_only=True, stdout=io.StringIO())

    @override_settings(DEBUG=False, REQUIRE_PRIVILEGED_MFA=True, EMAIL_HOST='smtp.test.invalid', EMAIL_USE_TLS=True,
        EMAIL_USE_SSL=False, EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend', DEFAULT_FROM_EMAIL='sender@example.org')
    def test_production_command_rejects_demo_accounts(self):
        user = get_user_model().objects.create_user(username='anna@example.org')
        club = Club.objects.create(name='Synthetic demo')
        Access.objects.create(club=club, user=user, role='admin')
        TwoFactor.objects.create(user=user, secret=cipher().encrypt(b'JBSWY3DPEHPK3PXP'), enabled=True)
        Audit.objects.create(club=club, action='Fiktive Demodaten angelegt')
        with patch.object(connection, 'vendor', 'postgresql'), patch('club.management.commands.check_production.checks.run_checks', return_value=[]), patch('club.management.commands.check_production.database_has_elevated_role', return_value=False):
            with self.assertRaisesMessage(CommandError, 'Demodaten'): call_command('check_production', stdout=io.StringIO())

    @override_settings(DEBUG=False, REQUIRE_PRIVILEGED_MFA=True, EMAIL_HOST='smtp.test.invalid', EMAIL_USE_TLS=True,
        EMAIL_USE_SSL=False, DEFAULT_FROM_EMAIL='sender@example.org')
    def test_production_command_rejects_administrative_database_role(self):
        with patch.object(connection, 'vendor', 'postgresql'), patch('club.management.commands.check_production.checks.run_checks', return_value=[]), patch('club.management.commands.check_production.database_has_elevated_role', return_value=True):
            with self.assertRaisesMessage(CommandError, 'administrative Rechte'):
                call_command('check_production', configuration_only=True, stdout=io.StringIO())
