import hashlib
import io
import time
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from .models import *
from .security import cipher

@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver', 'localhost'], SECURE_SSL_REDIRECT=False, STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class SecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Verein Eins')
        cls.other = Club.objects.create(name='Verein Zwei')
        cls.users = {}
        for role in ('admin', 'member', 'treasurer', 'trainer', 'secretary'):
            user = get_user_model().objects.create_user(username=f'{role}@example.org', email=f'{role}@example.org', first_name=role, password='Safe-Example-Passphrase-2026')
            Access.objects.create(club=cls.club, user=user, role=role)
            cls.users[role] = user
        cls.family = Family.objects.create(club=cls.club, name='Familie Privat')
        cls.family.guardians.add(cls.users['member'])
        cls.member = Member.objects.create(club=cls.club, first_name='Kind', last_name='Privat', number='001', family=cls.family, birthday=timezone.localdate()-timedelta(days=5000))
        cls.stranger = Member.objects.create(club=cls.club, first_name='Fremd', last_name='Privat', number='002')
        cls.foreign_member = Member.objects.create(club=cls.other, first_name='Fremder', last_name='Verein', number='003')
        cls.group = Group.objects.create(club=cls.club, name='Meine Gruppe', leader=cls.users['trainer']); cls.group.members.add(cls.member)
        cls.foreign_group = Group.objects.create(club=cls.other, name='Andere Gruppe')
        cls.private_group = Group.objects.create(club=cls.club, name='Geheime Gruppe')
        now = timezone.now()
        cls.event = Event.objects.create(club=cls.club, title='Öffentlicher Termin', starts=now+timedelta(days=1), ends=now+timedelta(days=1,hours=2))
        cls.private_event = Event.objects.create(club=cls.club, title='Vertraulicher Termin', audience_role='board', starts=now, ends=now+timedelta(hours=1))
        cls.group_event = Event.objects.create(club=cls.club, group=cls.private_group, title='Andere Gruppentermine', starts=now, ends=now+timedelta(hours=1))
        cls.foreign_event = Event.objects.create(club=cls.other, title='Fremd', starts=now, ends=now+timedelta(hours=1))
        cls.news = News.objects.create(club=cls.club, title='Nachricht', body='Text', author=cls.users['admin'])
        cls.minutes = Minutes.objects.create(club=cls.club, title='Freigabe', body='Freigegeben', status='approved')
        cls.draft = Minutes.objects.create(club=cls.club, title='Geheim', body='Vertraulicher Entwurf', status='draft')
        cls.task = Task.objects.create(club=cls.club, title='Meine Aufgabe', due=timezone.localdate(), assignee=cls.users['member'])
        cls.other_task = Task.objects.create(club=cls.club, title='Andere Aufgabe', due=timezone.localdate(), assignee=cls.users['admin'])
        cls.shift = Shift.objects.create(club=cls.club, title='Aufbau', event=cls.event, starts=now, ends=now+timedelta(hours=1))
        cls.fee = FeeType.objects.create(club=cls.club, name='Jahresbeitrag', amount=120)
        cls.payment = Payment.objects.create(club=cls.club, member=cls.member, fee_type=cls.fee, amount=120)

    def as_role(self, role): self.client.force_login(self.users[role])

    def test_all_admin_pages_forms_details_and_exports_render(self):
        self.as_role('admin')
        for url in ('/', '/konto/', '/einstellungen/', '/verein-wechseln/', '/mitglieder/import/'):
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)
        examples = {'mitglieder': self.member, 'familien': self.family, 'gruppen': self.group, 'termine': self.event, 'news': self.news, 'aufgaben': self.task, 'dienste': self.shift, 'protokolle': self.minutes, 'beitraege': self.payment, 'beitragsarten': self.fee}
        for key, obj in examples.items():
            for url in (f'/{key}/', f'/{key}/neu/', f'/{key}/{obj.pk}/', f'/{key}/{obj.pk}/bearbeiten/', f'/{key}/{obj.pk}/loeschen/', f'/{key}/export/xlsx/', f'/{key}/export/pdf/'):
                with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)

    def test_anonymous_cannot_access_club_data(self):
        for url in ('/', '/mitglieder/', '/mitglieder/export/xlsx/', '/einstellungen/', '/konto/'):
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_cross_club_read_write_and_foreign_keys_denied(self):
        self.as_role('admin')
        for suffix in ('', 'bearbeiten/', 'loeschen/'):
            self.assertEqual(self.client.get(f'/mitglieder/{self.foreign_member.pk}/{suffix}').status_code, 404)
        response = self.client.post('/termine/neu/', {'title':'Unzulässig', 'starts':'2026-11-01T12:00', 'ends':'2026-11-01T13:00', 'category':'other', 'group':str(self.foreign_group.pk), 'audience_role':''})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Event.objects.filter(title='Unzulässig').exists())

    def test_member_cannot_view_directory_finance_or_settings(self):
        self.as_role('member')
        for url in ('/mitglieder/', '/familien/', '/beitraege/', '/beitragsarten/', '/einstellungen/', '/mitglieder/export/pdf/', '/mitglieder/import/'):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get('/'), 'Offene Beiträge')

    def test_family_contacts_allow_only_assigned_children_and_cannot_change_status(self):
        self.as_role('member')
        self.assertEqual(self.client.get(f'/mein-mitglied/{self.member.pk}/').status_code, 200)
        self.assertEqual(self.client.get(f'/mein-mitglied/{self.stranger.pk}/').status_code, 404)
        response = self.client.post(f'/mein-mitglied/{self.member.pk}/', {'email':'kind@example.org', 'phone':'123', 'address':'Zuhause', 'status':'left', 'user':self.users['admin'].pk})
        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db(); self.assertEqual(self.member.status, 'active'); self.assertIsNone(self.member.user)

    def test_targeted_events_and_draft_minutes_are_hidden_in_list_detail_export(self):
        self.as_role('member')
        self.assertNotContains(self.client.get('/termine/'), 'Vertraulicher Termin')
        for obj in (self.private_event, self.group_event, self.foreign_event):
            self.assertEqual(self.client.get(f'/termine/{obj.pk}/').status_code, 404)
        self.assertNotContains(self.client.get('/protokolle/'), 'Vertraulicher Entwurf')
        self.assertEqual(self.client.get(f'/protokolle/{self.draft.pk}/').status_code, 404)
        wb = load_workbook(io.BytesIO(self.client.get('/termine/export/xlsx/').content))
        self.assertEqual(wb.active.max_row, 2)

    def test_rsvp_only_for_own_family_and_visible_events(self):
        self.as_role('member')
        self.assertEqual(self.client.post(f'/termine/{self.event.pk}/rueckmeldung/', {'member':str(self.member.pk), 'status':'yes'}).status_code, 302)
        self.assertEqual(self.client.post(f'/termine/{self.event.pk}/rueckmeldung/', {'member':str(self.stranger.pk), 'status':'yes'}).status_code, 404)
        self.assertEqual(self.client.post(f'/termine/{self.private_event.pk}/rueckmeldung/', {'member':str(self.member.pk), 'status':'yes'}).status_code, 404)
        self.assertEqual(RSVP.objects.count(), 1)

    def test_assigned_task_can_be_completed_but_other_tasks_hidden(self):
        self.as_role('member')
        self.assertEqual(self.client.post(f'/aufgaben/{self.task.pk}/status/', {'status':'done'}).status_code, 302)
        self.assertEqual(self.client.post(f'/aufgaben/{self.other_task.pk}/status/', {'status':'done'}).status_code, 404)
        self.task.refresh_from_db(); self.assertEqual(self.task.status, 'done')
        self.other_task.refresh_from_db(); self.assertEqual(self.other_task.status, 'open')

    def test_treasurer_cannot_access_member_private_details(self):
        self.as_role('treasurer')
        self.assertEqual(self.client.get('/beitraege/').status_code, 200)
        self.assertEqual(self.client.get('/mitglieder/').status_code, 404)
        self.assertEqual(self.client.get('/familien/').status_code, 404)

    def test_trainer_must_target_owned_group(self):
        self.as_role('trainer')
        data = {'title':'Gruppentraining', 'starts':'2026-11-01T12:00', 'ends':'2026-11-01T13:00', 'category':'training', 'audience_role':''}
        self.client.post('/termine/neu/', data)
        self.assertFalse(Event.objects.filter(title='Gruppentraining').exists())
        self.client.post('/termine/neu/', {**data, 'group':str(self.group.pk)})
        self.assertTrue(Event.objects.filter(title='Gruppentraining', group=self.group).exists())
        self.assertEqual(self.client.get(f'/termine/{self.event.pk}/bearbeiten/').status_code, 404)

    def test_csrf_required_for_mutations_and_logout_post_only(self):
        client = Client(enforce_csrf_checks=True); client.force_login(self.users['admin'])
        self.assertEqual(client.post('/mitglieder/neu/', {'first_name':'Test'}).status_code, 403)
        self.assertEqual(client.get('/abmelden/').status_code, 405)
        self.assertEqual(client.post('/abmelden/').status_code, 403)

    def test_invite_is_hashed_single_use_and_assigns_no_higher_role_from_request(self):
        token = 'unique-high-entropy-test-invite'
        invite = Invite.objects.create(club=self.club, email='neu@example.org', token_hash=hashlib.sha256(token.encode()).hexdigest(), role='member', expires=timezone.now()+timedelta(days=1))
        self.assertNotEqual(invite.token_hash, token)
        data = {'token':token, 'first_name':'Neu', 'last_name':'Mitglied', 'password':'Unique-Invite-Passphrase-2026!', 'password_confirm':'Unique-Invite-Passphrase-2026!', 'role':'admin'}
        self.assertEqual(self.client.post('/beitreten/', data).status_code, 302)
        user = get_user_model().objects.get(email='neu@example.org')
        self.assertEqual(Access.objects.get(user=user, club=self.club).role, 'member')
        self.client.logout()
        self.assertEqual(self.client.post('/beitreten/', data).status_code, 200)
        self.assertEqual(get_user_model().objects.filter(email='neu@example.org').count(), 1)

    def test_revoked_and_expired_invites_cannot_be_used(self):
        for revoked, expires in ((True, timezone.now()+timedelta(days=1)), (False, timezone.now()-timedelta(days=1))):
            token = str(expires)
            Invite.objects.create(club=self.club, email='expired@example.org', token_hash=hashlib.sha256(token.encode()).hexdigest(), expires=expires, revoked=revoked)
            data = {'token':token, 'first_name':'Test', 'last_name':'Test', 'password':'Strong-Password-Phrase-2026', 'password_confirm':'Strong-Password-Phrase-2026'}
            self.assertEqual(self.client.post('/beitreten/', data).status_code, 200)
        self.assertFalse(get_user_model().objects.filter(email='expired@example.org').exists())

    def enable_login_totp(self):
        totp = pyotp.TOTP(pyotp.random_base32())
        TwoFactor.objects.create(user=self.users['admin'], secret=cipher().encrypt(totp.secret.encode()), enabled=True)
        return totp

    def test_password_then_authenticator_code_and_replay_protection(self):
        user = self.users['admin']
        totp = self.enable_login_totp()
        self.assertNotIn(totp.secret.encode(), bytes(TwoFactor.objects.get(user=user).secret))
        credentials = {'email': user.email, 'password': 'Safe-Example-Passphrase-2026'}
        otp_url = reverse('login_otp')
        # A browser with the previous form cached may still submit a code at step one.
        code = totp.now()
        self.assertRedirects(self.client.post(reverse('login'), {**credentials, 'otp': code}), otp_url)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get('/mitglieder/').status_code, 302)
        page = self.client.get(otp_url)
        self.assertContains(page, 'name="otp"')
        self.assertNotContains(page, 'name="password"')
        self.assertNotContains(page, 'name="email"')
        self.assertNotIn(credentials['password'], str(dict(self.client.session)))
        self.assertNotIn(repr(code), str(dict(self.client.session)))
        self.client.post(otp_url, {'otp': 'invalid'})
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertRedirects(self.client.post(otp_url, {'otp': code}), reverse('dashboard'))
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))
        self.assertTrue(self.client.session['mfa_verified'])

        self.client.logout()
        self.assertRedirects(self.client.post(reverse('login'), credentials), otp_url)
        self.client.post(otp_url, {'otp': code})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_code_page_requires_valid_password_in_same_browser(self):
        totp = self.enable_login_totp()
        login_url, otp_url = reverse('login'), reverse('login_otp')
        for email in (self.users['admin'].email, 'unknown@example.org'):
            with self.subTest(email=email):
                response = self.client.post(login_url, {'email': email, 'password': 'incorrect'})
                self.assertNotContains(response, 'name="otp"')
                self.assertNotContains(response, 'Authenticator-Code')
                self.assertRedirects(self.client.get(otp_url), login_url)
        self.assertRedirects(self.client.post(login_url, {'email': self.users['admin'].email,
                                                          'password': 'Safe-Example-Passphrase-2026'}), otp_url)
        other_browser = Client()
        self.assertRedirects(other_browser.post(otp_url, {'otp': totp.now()}), login_url)
        self.assertNotIn('_auth_user_id', other_browser.session)
        self.client.get(login_url)
        self.assertRedirects(self.client.post(otp_url, {'otp': totp.now()}), login_url)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_password_challenge_expires_and_is_invalid_after_password_change(self):
        user = self.users['admin']
        totp = self.enable_login_totp()
        credentials = {'email': user.email, 'password': 'Safe-Example-Passphrase-2026'}
        login_url, otp_url = reverse('login'), reverse('login_otp')
        self.assertRedirects(self.client.post(login_url, credentials), otp_url)
        future = time.time() + 301
        with patch('time.time', return_value=future):
            self.assertRedirects(self.client.post(otp_url, {'otp': totp.at(future)}), login_url)
        self.assertNotIn('_auth_user_id', self.client.session)

        self.assertRedirects(self.client.post(login_url, credentials), otp_url)
        user.set_password('Changed-Synthetic-Passphrase')
        user.save(update_fields=['password'])
        self.assertRedirects(self.client.post(otp_url, {'otp': totp.now()}), login_url)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_code_attempt_limit_requires_new_password_verification(self):
        totp = self.enable_login_totp()
        login_url, otp_url = reverse('login'), reverse('login_otp')
        self.assertRedirects(self.client.post(login_url, {'email': self.users['admin'].email,
                                                          'password': 'Safe-Example-Passphrase-2026'}), otp_url)
        for _ in range(5):
            self.assertContains(self.client.post(otp_url, {'otp': 'invalid'}), 'name="otp"')
        self.assertRedirects(self.client.post(otp_url, {'otp': totp.now()}), login_url)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_password_login_without_enabled_authenticator_skips_code(self):
        user = self.users['member']
        TwoFactor.objects.create(user=user, secret=cipher().encrypt(pyotp.random_base32().encode()), enabled=False)
        response = self.client.post(reverse('login'), {'email': user.email, 'password': 'Safe-Example-Passphrase-2026'})
        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))
        self.assertFalse(self.client.session.get('mfa_verified'))

    @override_settings(REQUIRE_PRIVILEGED_MFA=True)
    def test_privileged_users_must_enroll_mfa_before_access(self):
        self.as_role('admin')
        self.assertRedirects(self.client.get('/mitglieder/'), '/konto/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/konto/').status_code, 200)
        self.assertEqual(self.client.get('/einstellungen/').status_code, 302)

    def test_login_rate_limiting(self):
        for _ in range(5): self.client.post('/anmelden/', {'email':'admin@example.org', 'password':'wrong'})
        response = self.client.post('/anmelden/', {'email':'admin@example.org', 'password':'Safe-Example-Passphrase-2026'})
        self.assertContains(response, 'Zu viele Anmeldeversuche')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_failed_password_login_restores_focus_to_last_credential_field(self):
        from lxml.html import fromstring

        login_url = reverse('login')
        initial = self.client.get(login_url)
        self.assertEqual(fromstring(initial.content).xpath('//*[@autofocus]'), [])

        for field, expected in (('email', 'email'), ('password', 'password'),
                                (None, 'password'), ('unrecognized-field', 'password')):
            with self.subTest(field=field):
                data = {'email': self.users['admin'].email, 'password': 'incorrect'}
                if field is not None:
                    data['focus_field'] = field
                response = self.client.post(login_url, data)
                self.assertEqual(response.status_code, 200)
                focused = fromstring(response.content).xpath('//*[@autofocus]')
                self.assertEqual([(node.tag, node.get('name')) for node in focused], [('input', expected)])

    def test_failed_login_retains_escaped_inputs_without_persisting_them(self):
        from html.parser import HTMLParser
        class Inputs(HTMLParser):
            def __init__(self): super().__init__(); self.values = {}
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'input' and attrs.get('name') in ('email', 'password', 'otp'):
                    self.values[attrs['name']] = attrs.get('value', '')
        entered = {'email': 'Admin@EXAMPLE.org', 'password': 'wrong\" autofocus onfocus=\"alert(1)<>&'}
        for attempt in range(6):
            response = self.client.post('/anmelden/', entered)
            parser = Inputs(); parser.feed(response.content.decode())
            self.assertEqual(parser.values, entered)
            self.assertNotContains(response, 'onfocus="alert(1)')
            self.assertIn('no-store', response['Cache-Control'])
            self.assertNotIn('_auth_user_id', self.client.session)
            self.assertNotIn(entered['password'], str(dict(self.client.session)))
        self.assertContains(response, 'Zu viele Anmeldeversuche')
        parser = Inputs(); parser.feed(self.client.get('/anmelden/').content.decode())
        self.assertEqual(parser.values, {'email': '', 'password': ''})
        self.assertFalse(Audit.objects.filter(action__contains=entered['password']).exists())

    def test_security_headers_xss_escaping_and_no_private_caching(self):
        self.as_role('admin')
        self.news.title = '<script>alert(1)</script>'; self.news.save()
        response = self.client.get(f'/news/{self.news.pk}/')
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn("script-src 'self'", response['Content-Security-Policy'])
        self.assertEqual(response['X-Frame-Options'], 'DENY')

    def test_export_does_not_execute_excel_formulas(self):
        self.as_role('admin'); self.member.first_name = '=HYPERLINK("https://evil.invalid")'; self.member.save()
        response = self.client.get('/mitglieder/export/xlsx/')
        wb = load_workbook(io.BytesIO(response.content))
        self.assertEqual(wb.active['A2'].data_type, 's')

    def xlsx(self, rows):
        wb = Workbook(); ws = wb.active
        ws.append(['Vorname','Nachname','Mitgliedsnummer','E-Mail'])
        for row in rows: ws.append(row)
        buf = io.BytesIO(); wb.save(buf)
        return SimpleUploadedFile('mitglieder.xlsx', buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_import_preview_then_atomic_confirmation(self):
        self.as_role('admin')
        response = self.client.post('/mitglieder/import/', {'file':self.xlsx([['Neu','Import','004','neu@example.org']])})
        self.assertContains(response, '1 Mitglieder geprüft')
        self.assertFalse(Member.objects.filter(number='004', club=self.club).exists())
        self.assertEqual(self.client.post('/mitglieder/import/', {'action':'confirm'}).status_code, 302)
        self.assertTrue(Member.objects.filter(number='004', club=self.club).exists())
        self.assertEqual(self.client.post('/mitglieder/import/', {'action':'confirm'}).status_code, 200)
        self.assertEqual(Member.objects.filter(number='004', club=self.club).count(), 1)

    def test_import_duplicate_and_stale_data_create_no_partial_records(self):
        self.as_role('admin')
        self.client.post('/mitglieder/import/', {'file':self.xlsx([['Neu','Import','004',''],['Neu','Import','004','']])})
        self.assertNotIn('import_preview', self.client.session)
        self.client.post('/mitglieder/import/', {'file':self.xlsx([['Neu','Import','004',''],['Neu','Import','005','']])})
        Member.objects.create(club=self.club, first_name='Parallel', last_name='Import', number='005')
        self.client.post('/mitglieder/import/', {'action':'confirm'})
        self.assertFalse(Member.objects.filter(number='004', club=self.club).exists())

    def test_last_admin_cannot_be_demoted_and_member_cannot_assign_roles(self):
        self.as_role('admin'); access = Access.objects.get(club=self.club, user=self.users['admin'])
        self.client.post(f'/zugang/{access.pk}/rolle/', {'role':'member'})
        access.refresh_from_db(); self.assertEqual(access.role, 'admin')
        self.as_role('member')
        self.assertEqual(self.client.post(f'/zugang/{access.pk}/rolle/', {'role':'member'}).status_code, 404)

    def test_session_idle_and_absolute_timeouts(self):
        self.as_role('member'); session = self.client.session
        session['last_activity'] = int(time.time()) - 1900; session.save()
        self.assertRedirects(self.client.get('/'), '/anmelden/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.as_role('member'); session = self.client.session
        session['login_time'] = int(time.time()) - 29000; session.save()
        self.assertRedirects(self.client.get('/'), '/anmelden/', fetch_redirect_response=False)

    def test_club_switch_requires_existing_access(self):
        self.as_role('member')
        self.assertEqual(self.client.post('/verein-wechseln/', {'action':'switch', 'club':str(self.other.pk)}).status_code, 404)
        Access.objects.create(club=self.other, user=self.users['member'], role='member')
        self.assertEqual(self.client.post('/verein-wechseln/', {'action':'switch', 'club':str(self.other.pk)}).status_code, 302)
        self.assertEqual(self.client.session['club_id'], str(self.other.pk))
        self.assertEqual(self.client.get(f'/mein-mitglied/{self.member.pk}/').status_code, 404)

    def test_invalid_event_dates_and_negative_amount_are_rejected(self):
        self.as_role('admin')
        self.client.post('/termine/neu/', {'title':'Ungültig', 'starts':'2026-11-01T13:00', 'ends':'2026-11-01T12:00', 'category':'other'})
        self.assertFalse(Event.objects.filter(title='Ungültig').exists())
        self.client.post('/beitragsarten/neu/', {'name':'Negativ', 'amount':'-5'})
        self.assertFalse(FeeType.objects.filter(name='Negativ').exists())

    def test_revoked_club_access_is_enforced_on_existing_session(self):
        member_client = Client(); member_client.force_login(self.users['member'])
        self.as_role('admin'); access = Access.objects.get(club=self.club, user=self.users['member'])
        self.assertEqual(self.client.post(f'/zugang/{access.pk}/beenden/').status_code, 302)
        self.assertRedirects(member_client.get('/'), '/verein-wechseln/', fetch_redirect_response=False)
        self.assertTrue(get_user_model().objects.filter(pk=self.users['member'].pk).exists())
        last_admin = Access.objects.get(club=self.club, user=self.users['admin'])
        self.client.post(f'/zugang/{last_admin.pk}/beenden/')
        self.assertTrue(Access.objects.filter(pk=last_admin.pk).exists())

    def test_malformed_object_ids_fail_closed(self):
        self.as_role('member')
        self.assertEqual(self.client.post(f'/termine/{self.event.pk}/rueckmeldung/', {'member':'invalid-id', 'status':'yes'}).status_code, 404)
        self.assertEqual(self.client.post('/verein-wechseln/', {'action':'switch', 'club':'invalid-id'}).status_code, 404)
        self.as_role('admin')
        self.assertEqual(self.client.get('/aufgaben/neu/?minutes=invalid-id').status_code, 404)

    def test_existing_session_without_second_factor_proof_must_reauthenticate(self):
        self.as_role('member')
        secret = pyotp.random_base32()
        TwoFactor.objects.create(user=self.users['member'], secret=cipher().encrypt(secret.encode()), enabled=True)
        self.assertRedirects(self.client.get('/'), '/anmelden/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_staged_import_cannot_be_replayed_in_another_club(self):
        self.as_role('admin')
        self.client.post('/mitglieder/import/', {'file':self.xlsx([['Privat','Import','004','']])})
        Access.objects.create(club=self.other, user=self.users['admin'], role='admin')
        self.client.post('/verein-wechseln/', {'action':'switch', 'club':str(self.other.pk)})
        self.client.post('/mitglieder/import/', {'action':'confirm'})
        self.assertFalse(Member.objects.filter(number='004').exists())

    def test_birthday_overview_and_exports_are_restricted_and_handle_leap_days(self):
        from datetime import date
        self.member.birthday = date(2000, 2, 29); self.member.save()
        self.as_role('admin')
        self.assertContains(self.client.get('/geburtstage/?year=2030&milestone=1'), '30. Geburtstag')
        response = self.client.get('/geburtstage/export/xlsx/?year=2030')
        self.assertEqual(response.status_code, 200)
        wb = load_workbook(io.BytesIO(response.content))
        self.assertEqual(wb.active['C2'].value, '28.02.2030')
        self.assertEqual(self.client.get('/geburtstage/export/pdf/?year=2030').status_code, 200)
        for role in ('member', 'treasurer', 'trainer'):
            self.as_role(role)
            self.assertEqual(self.client.get('/geburtstage/').status_code, 404)
            self.assertEqual(self.client.get('/geburtstage/export/xlsx/').status_code, 404)

    def test_valid_member_and_finance_create_edit_workflows(self):
        self.as_role('admin')
        data = {'first_name':'Erika', 'last_name':'Neu', 'number':'009', 'email':'erika@example.org', 'joined':'2026-10-01', 'birthday':'1990-01-20', 'status':'active'}
        response = self.client.post('/mitglieder/neu/', data)
        self.assertEqual(response.status_code, 302)
        obj = Member.objects.get(club=self.club, number='009')
        self.assertEqual(self.client.post(f'/mitglieder/{obj.pk}/bearbeiten/', {**data, 'phone':'555'}).status_code, 302)
        obj.refresh_from_db(); self.assertEqual(obj.phone, '555')
        response = self.client.post('/beitraege/neu/', {'member':str(obj.pk), 'fee_type':str(self.fee.pk), 'amount':'120.00', 'year':'2026', 'due':'2026-10-31', 'paid_on':'2026-10-09'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payment.objects.get(member=obj).amount, Decimal('120.00'))
        self.assertGreaterEqual(Audit.objects.filter(club=self.club, actor=self.users['admin']).count(), 3)
