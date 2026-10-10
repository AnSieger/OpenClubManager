import hashlib
import io
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from club.installation import prepare_setup
from club.models import Access, Club, InstallationSetup


@override_settings(
    ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False, REQUIRE_PRIVILEGED_MFA=True,
    CSRF_TRUSTED_ORIGINS=['https://club.operators.test'],
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
              'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
)
class InstallationTests(TestCase):
    password = 'Installation-Passphrase-For-Tests-2026!'

    def prepare(self):
        return prepare_setup('admin@operators.test', 'Testverein', 'Alex')

    def open_link(self, token, client=None):
        client = client or self.client
        response = client.get('/einrichten/', {'token': token})
        self.assertRedirects(response, '/einrichten/', fetch_redirect_response=False)
        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
        self.assertNotIn(token, response['Location'])
        return client.get('/einrichten/')

    def test_one_time_setup_creates_admin_and_requires_mfa(self):
        token = self.prepare()
        setup = InstallationSetup.objects.get(pk=1)
        self.assertEqual(setup.token_hash, hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, setup.token_hash)
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(Club.objects.exists())
        page = self.open_link(token)
        self.assertContains(page, 'Testverein')
        self.assertEqual(page['Cache-Control'], 'no-store, private')
        response = self.client.post('/einrichten/', {'password': self.password, 'password_confirm': self.password})
        self.assertRedirects(response, '/konto/', fetch_redirect_response=False)
        user = get_user_model().objects.get()
        self.assertTrue(user.check_password(self.password))
        self.assertFalse(user.is_superuser)
        self.assertEqual(Access.objects.get(user=user).role, 'admin')
        setup.refresh_from_db()
        self.assertIsNotNone(setup.completed_at)
        self.assertEqual(setup.token_hash, '')
        self.assertRedirects(self.client.get('/'), '/konto/', fetch_redirect_response=False)
        self.assertEqual(Client().get('/einrichten/', {'token': token}).status_code, 404)
        with self.assertRaises(ValueError): self.prepare()

    def test_public_first_run_never_allows_setup_without_token(self):
        self.assertEqual(self.client.get('/einrichten/').status_code, 404)
        token = self.prepare()
        self.assertEqual(self.client.post('/einrichten/', {'password': self.password, 'password_confirm': self.password}).status_code, 404)
        self.assertEqual(self.client.get('/einrichten/', {'token': 'a' * 43}).status_code, 404)
        self.assertEqual(self.client.get('/einrichten/', {'token': token + 'a'}).status_code, 404)
        self.assertFalse(get_user_model().objects.exists())

    def test_rotation_expiry_and_other_browser_invalidate_setup(self):
        old = self.prepare()
        self.open_link(old)
        new = self.prepare()
        self.assertEqual(self.client.post('/einrichten/', {'password': self.password, 'password_confirm': self.password}).status_code, 404)
        self.assertEqual(Client().post('/einrichten/', {'password': self.password, 'password_confirm': self.password}).status_code, 404)
        self.open_link(new)
        InstallationSetup.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.post('/einrichten/', {'password': self.password, 'password_confirm': self.password}).status_code, 404)
        self.assertFalse(get_user_model().objects.exists())

    def test_csrf_and_password_validation_leave_setup_available(self):
        token = self.prepare()
        client = Client(enforce_csrf_checks=True)
        self.open_link(token, client)
        self.assertEqual(client.post('/einrichten/', {'password': self.password, 'password_confirm': self.password}).status_code, 403)
        page = self.open_link(token)
        self.assertContains(page, 'csrfmiddlewaretoken')
        self.assertEqual(self.client.post('/einrichten/', {'password': '123456', 'password_confirm': 'different'}).status_code, 200)
        self.assertFalse(get_user_model().objects.exists())
        self.assertIsNone(InstallationSetup.objects.get().completed_at)

    def test_https_form_preserves_same_origin_referer_and_enforces_csrf(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get('/einrichten/', {'token': self.prepare()}, secure=True)
        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
        page = client.get('/einrichten/', secure=True)
        self.assertEqual(page['Referrer-Policy'], 'same-origin')
        self.assertNotContains(page, '?token=')
        csrf = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', page.content).group(1).decode()
        data = {'password': self.password, 'password_confirm': self.password, 'csrfmiddlewaretoken': csrf}
        self.assertEqual(client.post('/einrichten/', data, secure=True).status_code, 403)
        self.assertEqual(client.post('/einrichten/', data, secure=True, HTTP_REFERER='https://untrusted.invalid/').status_code, 403)
        self.assertFalse(get_user_model().objects.exists())
        response = client.post('/einrichten/', data, secure=True, HTTP_REFERER='https://testserver/einrichten/')
        self.assertRedirects(response, '/konto/', fetch_redirect_response=False)

    def test_existing_installation_and_legacy_bootstrap_close_setup(self):
        token = self.prepare()
        with patch('club.management.commands.bootstrap.getpass.getpass', return_value=self.password):
            call_command('bootstrap', email='legacy@operators.test', club='Legacy', stdout=io.StringIO())
        self.assertEqual(self.client.get('/einrichten/', {'token': token}).status_code, 404)
        with self.assertRaises(ValueError): self.prepare()

    def test_command_validates_before_creating_setup_and_prints_https_link(self):
        with self.assertRaises(CommandError):
            call_command('prepare_installation', email='invalid', club='Testverein', stdout=io.StringIO())
        self.assertFalse(InstallationSetup.objects.exists())
        stream = io.StringIO()
        call_command('prepare_installation', email='ADMIN@operators.test', club='Testverein', stdout=stream)
        self.assertTrue(stream.getvalue().startswith('https://club.operators.test/einrichten/?token='))
        self.assertEqual(InstallationSetup.objects.get().email, 'admin@operators.test')

    def test_setup_is_translated_to_english(self):
        self.client.cookies['django_language'] = 'en'
        self.assertContains(self.open_link(self.prepare()), 'Set up your club')
