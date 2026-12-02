import hashlib
import io
import secrets
from datetime import timedelta
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import AttestationObject, AttestedCredentialData, AuthenticatorData, CollectedClientData

from .models import Access, Club, PasskeyChallenge


class TestSecurityKey:
    """A discoverable ES256 credential for exercising the browser/server contract."""

    def __init__(self):
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = secrets.token_bytes(32)
        self.handle = None

    def response(self, fields):
        credential_id = websafe_encode(self.credential_id)
        return {'id': credential_id, 'rawId': credential_id, 'type': 'public-key',
                'response': fields, 'clientExtensionResults': {}}

    def register(self, options):
        self.handle = options['user']['id']
        data = AttestedCredentialData.create(bytes(16), self.credential_id,
                                             ES256.from_cryptography_key(self.private_key.public_key()))
        flags = AuthenticatorData.FLAG
        auth = AuthenticatorData.create(hashlib.sha256(options['rp']['id'].encode()).digest(),
                                        flags.UP | flags.UV | flags.AT, 0, data)
        client = CollectedClientData.create('webauthn.create', options['challenge'], 'https://localhost:8443')
        return self.response({'clientDataJSON': websafe_encode(client), 'transports': ['usb'],
                              'attestationObject': websafe_encode(AttestationObject.create('none', auth, {}))})

    def sign(self, options, counter=1, verified=True, origin='https://localhost:8443'):
        flags = AuthenticatorData.FLAG.UP
        if verified:
            flags |= AuthenticatorData.FLAG.UV
        auth = AuthenticatorData.create(hashlib.sha256(options['rpId'].encode()).digest(), flags, counter)
        client = CollectedClientData.create('webauthn.get', options['challenge'], origin)
        signature = self.private_key.sign(auth + client.hash, ec.ECDSA(hashes.SHA256()))
        return self.response({'authenticatorData': websafe_encode(auth), 'signature': websafe_encode(signature),
                              'clientDataJSON': websafe_encode(client), 'userHandle': self.handle})


@override_settings(ALLOWED_HOSTS=['localhost'], REQUIRE_PRIVILEGED_MFA=True,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
                   STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                             'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class PasskeyTests(TestCase):
    password = 'Test-Only-Hardware-Registration'

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('key@example.test', email='key@example.test',
                                                        password=cls.password)
        Access.objects.create(club=Club.objects.create(name='Passkey-Testverein'), user=cls.user, role='admin')

    def setUp(self):
        self.client = Client(HTTP_HOST='localhost:8443')
        self.key = TestSecurityKey()

    def begin(self, flow, fields=None):
        return self.client.post(reverse(f'passkey_{flow}_begin'), fields or {}, secure=True)

    def finish(self, flow, credential):
        return self.client.post(reverse(f'passkey_{flow}_finish'), {'credential': credential},
                                content_type='application/json', secure=True)

    def enroll(self):
        self.client.force_login(self.user)
        begin = self.begin('register', {'name': 'USB-Schlüssel', 'password': self.password})
        self.assertEqual(begin.status_code, 200, begin.content)
        options = begin.json()['publicKey']
        self.assertEqual(options['authenticatorSelection']['residentKey'], 'required')
        self.assertEqual(options['authenticatorSelection']['userVerification'], 'required')
        response = self.finish('register', self.key.register(options))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.user.passkeys.get().name, 'USB-Schlüssel')
        self.client.logout()

    def login_options(self):
        response = self.begin('login')
        self.assertEqual(response.status_code, 200, response.content)
        options = response.json()['publicKey']
        self.assertFalse(options.get('allowCredentials'))
        self.assertEqual(options['userVerification'], 'required')
        return options

    def test_passwordless_login_supplies_mfa_and_revocation_ends_access(self):
        self.enroll()
        self.client.post(reverse('login'), {'email': self.user.email, 'password': self.password}, secure=True)
        self.assertNotIn('_auth_user_id', self.client.session)
        response = self.finish('login', self.key.sign(self.login_options()))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.assertTrue(self.client.session['mfa_verified'])
        self.assertEqual(self.client.get(reverse('dashboard'), secure=True).status_code, 200)
        self.user.passkeys.all().delete()
        self.assertEqual(self.client.get(reverse('dashboard'), secure=True).status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_registration_requires_password_and_csrf(self):
        self.client.force_login(self.user)
        self.assertGreaterEqual(self.begin('register', {'name': 'Test', 'password': 'incorrect'}).status_code, 400)
        browser = Client(enforce_csrf_checks=True, HTTP_HOST='localhost:8443')
        browser.force_login(self.user)
        response = browser.post(reverse('passkey_register_begin'),
                                {'name': 'Test', 'password': self.password}, secure=True)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.user.passkeys.exists())

    def test_requires_matching_origin_handle_active_user_and_user_verification(self):
        self.enroll()
        for change in ('origin', 'handle', 'uv', 'signature', 'inactive'):
            with self.subTest(change=change):
                options = self.login_options()
                credential = self.key.sign(options, verified=change != 'uv',
                                           origin='https://localhost' if change == 'origin' else 'https://localhost:8443')
                if change == 'handle':
                    credential['response']['userHandle'] = websafe_encode(secrets.token_bytes(16))
                if change == 'signature':
                    credential['response']['signature'] = websafe_encode(b'not-a-signature')
                if change == 'inactive':
                    get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
                self.assertGreaterEqual(self.finish('login', credential).status_code, 400)
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_challenge_expires_and_is_bound_to_requesting_session(self):
        self.enroll()
        credential = self.key.sign(self.login_options())
        other = Client(HTTP_HOST='localhost:8443')
        response = other.post(reverse('passkey_login_finish'), {'credential': credential},
                              content_type='application/json', secure=True)
        self.assertGreaterEqual(response.status_code, 400)
        PasskeyChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertGreaterEqual(self.finish('login', credential).status_code, 400)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_only_a_second_key_can_be_removed_from_privileged_account(self):
        self.enroll()
        self.assertEqual(self.finish('login', self.key.sign(self.login_options())).status_code, 200)
        first = self.user.passkeys.get()
        remove_first = reverse('passkey_remove', args=[first.pk])
        self.client.post(remove_first, {'password': self.password}, secure=True)
        self.assertTrue(self.user.passkeys.filter(pk=first.pk).exists())

        spare = TestSecurityKey()
        options = self.begin('register', {'name': 'Ersatz', 'password': self.password}).json()['publicKey']
        self.assertEqual(options['excludeCredentials'][0]['id'], websafe_encode(self.key.credential_id))
        self.assertEqual(self.finish('register', spare.register(options)).status_code, 200)
        self.assertEqual(spare.handle, self.key.handle)
        self.client.post(remove_first, {'password': self.password}, secure=True)
        self.assertEqual(list(self.user.passkeys.values_list('name', flat=True)), ['Ersatz'])
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.finish('login', spare.sign(self.login_options())).status_code, 200)

    def test_repeated_fido_counter_is_rejected(self):
        self.enroll()
        self.assertEqual(self.finish('login', self.key.sign(self.login_options(), counter=2)).status_code, 200)
        self.client.logout()
        self.assertGreaterEqual(self.finish('login', self.key.sign(self.login_options(), counter=2)).status_code, 400)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_operator_recovery_removes_passkeys_and_session(self):
        self.enroll()
        self.assertEqual(self.finish('login', self.key.sign(self.login_options())).status_code, 200)
        with patch('builtins.input', return_value='RESET'):
            call_command('reset_mfa', email=self.user.email, stdout=io.StringIO())
        self.assertFalse(self.user.passkeys.exists())
        self.assertNotIn('_auth_user_id', self.client.session)
