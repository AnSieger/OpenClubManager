import io
from datetime import date
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import formats, translation
from openpyxl import load_workbook
from .models import Access, Audit, Club, Member
from config.locales import LOCALES, RTL_LOCALES, catalog_language, match_locale


@override_settings(
    REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver', 'localhost'],
    SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
              'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
)
class LanguageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Unser Verein', city='Hamburg')
        cls.user = get_user_model().objects.create_user(
            username='language@example.org', email='language@example.org',
            first_name='Anna', password='Safe-Language-Test-Passphrase-2026')
        Access.objects.create(club=cls.club, user=cls.user, role='board')
        cls.member = Member.objects.create(club=cls.club, first_name='Unverändert',
                                          last_name='Müller', number='M-001')

    def test_switch_before_login_persists_and_preserves_current_url(self):
        self.assertContains(self.client.get('/anmelden/'), 'Schön, dich zu sehen.')
        response = self.client.post('/sprache/', {'language': 'en', 'next': '/anmelden/?next=%2F'})
        self.assertRedirects(response, '/anmelden/?next=%2F', fetch_redirect_response=False)
        cookie = response.cookies[settings.LANGUAGE_COOKIE_NAME]
        self.assertEqual(cookie.value, 'en-US')
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Lax')
        page = self.client.get('/anmelden/')
        self.assertContains(page, '<html lang="en-US" dir="ltr">')
        self.assertContains(page, 'Good to see you.')
        self.assertContains(page, '<select name="language"')
        self.assertContains(page, 'value="de-DE" lang="de-DE" dir="ltr">Deutsch (Deutschland)</option>')
        self.assertContains(page, 'value="en-US" lang="en-US" dir="ltr" selected>English (US)</option>')
        self.client.post('/sprache/', {'language': 'de', 'next': '/anmelden/'})
        page = self.client.get('/anmelden/')
        self.assertContains(page, 'Schön, dich zu sehen.')
        self.assertContains(page, 'value="de-DE" lang="de-DE" dir="ltr" selected>Deutsch (Deutschland)</option>')

    def test_csrf_required_and_external_redirect_rejected(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post('/sprache/', {'language': 'en'}).status_code, 403)
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, client.get('/sprache/').cookies)
        for next_url in ('https://evil.example/', '//evil.example/', 'javascript:alert(1)'):
            response = self.client.post('/sprache/', {'language': 'en', 'next': next_url})
            self.assertEqual(response['Location'], '/')
        self.client.post('/sprache/', {'language': 'en'})
        response = self.client.post('/sprache/', {'language': 'xx'})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, response.cookies)
        self.assertContains(self.client.get('/anmelden/'), 'Good to see you.')

    def test_browser_language_and_secure_production_cookie(self):
        self.assertContains(self.client.get('/anmelden/', HTTP_ACCEPT_LANGUAGE='en-US,en;q=0.9'), '<html lang="en-US" dir="ltr">')
        with override_settings(LANGUAGE_COOKIE_SECURE=True):
            response = self.client.post('/sprache/', {'language': 'en'})
            self.assertTrue(response.cookies[settings.LANGUAGE_COOKIE_NAME]['secure'])

    def test_all_requested_locales_are_exposed_and_selectable(self):
        self.assertEqual(len(LOCALES), 50)
        first = self.client.get('/anmelden/', HTTP_ACCEPT_LANGUAGE='fr-CA')
        self.assertContains(first, 'value="auto" selected')
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, first.cookies)
        for tag, _ in LOCALES:
            with self.subTest(locale=tag):
                direction = 'rtl' if tag in RTL_LOCALES else 'ltr'
                self.assertContains(first, f'value="{tag}" lang="{tag}" dir="{direction}"')
                self.client.post('/sprache/', {'language': tag})
                page = self.client.get('/anmelden/', HTTP_ACCEPT_LANGUAGE='de-DE')
                self.assertEqual(page['Content-Language'], tag)
                self.assertContains(page, f'<html lang="{tag}" dir="{direction}">')
                self.assertContains(page, f'value="{tag}" lang="{tag}" dir="{direction}" selected')

    def test_script_locales_accept_iso_and_the_local_displayed_date(self):
        day = date(2026, 12, 23)
        for tag in ('zh-Hant-TW', 'zh-Hans-CN', 'pa-Guru-IN', 'pa-Arab-PK', 'es-419'):
            with self.subTest(locale=tag), translation.override(catalog_language(tag)):
                self.assertEqual(forms.DateField().clean(day.isoformat()), day)
                self.assertEqual(forms.DateField().clean(formats.date_format(day, 'SHORT_DATE_FORMAT')), day)

    def test_extra_framework_catalogs_localize_months_and_required_fields(self):
        december = date(2026, 12, 23)
        months = {
            'am-ET': 'ዲሴምበር', 'fil-PH': 'Disyembre', 'gu-IN': 'ડિસેમ્બર',
            'ha-NG': 'Disamba', 'my-MM': 'ဒီဇင်ဘာ', 'pa-Arab-PK': 'دسمبر',
        }
        with translation.override('de'):
            german = translation.gettext('This field is required.')
        for tag, month in months.items():
            with self.subTest(locale=tag), translation.override(catalog_language(tag)):
                self.assertIn(month, formats.date_format(december, 'DATE_FORMAT'))
                self.assertNotIn(str(forms.CharField().error_messages['required']),
                                 ('This field is required.', german))

    def test_return_to_system_tracks_browser_changes_and_clears_preference(self):
        self.client.post('/sprache/', {'language': 'pt-PT'})
        self.assertEqual(self.client.get('/anmelden/', HTTP_ACCEPT_LANGUAGE='pt-BR')['Content-Language'], 'pt-PT')
        response = self.client.post('/sprache/', {'language': 'auto', 'next': '/anmelden/?next=/'})
        self.assertRedirects(response, '/anmelden/?next=/', fetch_redirect_response=False)
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME]['max-age'], 0)
        for header, expected in [
            ('xx, es-MX;q=0.9, es-ES;q=0.5', 'es-419'), ('es-CL', 'es-419'),
            ('fr-CH, fr-CA;q=0.3', 'fr-FR'), ('zh-HK', 'zh-Hant-TW'),
            ('zh-Hans-TW', 'zh-Hans-CN'), ('zh-CN', 'zh-Hans-CN'),
            ('pa-PK', 'pa-Arab-PK'), ('pa-Guru-PK', 'pa-Guru-IN'),
            ('pa-IN', 'pa-Guru-IN'), ('iw-IL', 'he-IL'), ('no-NO', 'nb-NO'),
            ('tl-PH', 'fil-PH'), ('pt-BR-u-nu-latn', 'pt-BR'), ('xx', 'de-DE'),
            ('de;q=0, fr-CA;q=0.9', 'fr-CA'),
        ]:
            with self.subTest(header=header):
                page = self.client.get('/anmelden/', HTTP_ACCEPT_LANGUAGE=header)
                self.assertEqual(page['Content-Language'], expected)
                self.assertContains(page, 'value="auto" selected')
                self.assertIn('Accept-Language', page['Vary'])
                self.assertIn('Cookie', page['Vary'])

    def test_all_sections_and_forms_render_in_both_languages(self):
        self.client.force_login(self.user)
        paths = ['/', '/konto/', '/einstellungen/', '/verein-wechseln/', '/mitglieder/import/',
                 '/geburtstage/', '/beitraege/vorlage/', '/beitraege/mandate/',
                 '/beitraege/mandate/neu/', '/beitraege/rechnung/', '/beitraege/sepa/', '/beitraege/archiv/']
        for key in ('mitglieder','familien','gruppen','termine','news','aufgaben','dienste','protokolle','beitraege','beitragsarten'):
            paths.extend([f'/{key}/', f'/{key}/neu/'])
        for code in ('de', 'en'):
            self.client.post('/sprache/', {'language': code})
            for path in paths:
                with self.subTest(language=code,path=path):
                    page = self.client.get(path)
                    self.assertEqual(page.status_code, 200)
                    self.assertContains(page, f'<html lang="{match_locale(code)}" dir="ltr">')
            members = self.client.get('/mitglieder/')
            self.assertContains(members, 'Unverändert Müller')
            self.assertContains(members, '1 record' if code == 'en' else '1 Eintrag')
            self.assertContains(members, 'Club & access' if code == 'en' else 'Verein & Zugänge')
            form = self.client.get('/mitglieder/neu/')
            self.assertContains(form, 'First name' if code == 'en' else 'Vorname')
        self.member.refresh_from_db()
        self.assertEqual(self.member.first_name, 'Unverändert')

    def test_role_and_finance_errors_translated_without_changing_permissions(self):
        self.client.force_login(self.user)
        self.client.post('/sprache/', {'language': 'en'})
        self.assertContains(self.client.get('/'), 'Board')
        response = self.client.post('/beitraege/mandate/neu/', {'member':str(self.member.pk),
            'debtor_name':'Anna', 'iban':'INVALID', 'reference':'M1', 'signed_on':'2026-01-01',
            'sequence':'RCUR','town':'Hamburg','country':'DE','notice_days':'14','active':'on'})
        self.assertContains(response,'Enter a valid IBAN.')
        Access.objects.filter(user=self.user).update(role='member')
        self.assertEqual(self.client.get('/beitraege/sepa/').status_code,404)

    @override_settings(REQUIRE_PRIVILEGED_MFA=True)
    def test_language_switch_available_when_mfa_setup_required(self):
        self.client.force_login(self.user)
        response = self.client.post('/sprache/', {'language':'en', 'next':'/konto/'})
        self.assertRedirects(response,'/konto/',fetch_redirect_response=False)
        self.assertContains(self.client.get('/konto/'),'Your club role requires two-factor authentication.')
        self.assertRedirects(self.client.get('/'),'/konto/',fetch_redirect_response=False)

    def test_english_import_template_round_trip_and_export_headers(self):
        self.client.force_login(self.user)
        self.client.post('/sprache/', {'language':'en'})
        response = self.client.get('/mitglieder/vorlage/')
        workbook = load_workbook(io.BytesIO(response.content))
        self.assertEqual(list(next(workbook.active.values))[:3],['First name','Last name','Member number'])
        workbook.active['C2'] = 'M-002'
        buffer = io.BytesIO(); workbook.save(buffer)
        upload = SimpleUploadedFile('members.xlsx',buffer.getvalue())
        self.assertContains(self.client.post('/mitglieder/import/',{'file':upload}),'members validated')
        self.assertRedirects(self.client.post('/mitglieder/import/',{'action':'confirm'}),'/mitglieder/')
        self.assertTrue(Member.objects.filter(club=self.club,number='M-002').exists())
        export = self.client.get('/mitglieder/export/xlsx/')
        self.assertEqual(next(load_workbook(io.BytesIO(export.content)).active.values)[0],'First name')
        self.assertEqual(self.client.get('/geburtstage/export/pdf/').status_code,200)

    def test_password_reset_email_and_dynamic_controls_are_english(self):
        self.client.post('/sprache/', {'language':'en'})
        self.client.post('/passwort/', {'email': self.user.email})
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(mail.outbox[0].subject,'Reset your OpenClubManager password')
        self.assertIn('Open this link within one hour:',mail.outbox[0].body)
        self.assertIn('/passwort/neu/',mail.outbox[0].body)
        self.client.force_login(self.user)
        page = self.client.get('/konto/')
        self.assertContains(page,'data-label-dark="Enable dark mode"')
        self.assertContains(page,'data-label-light="Enable light mode"')
        Audit.objects.create(club=self.club,actor=self.user,action='Anmeldung')
        self.assertContains(self.client.get('/einstellungen/'),'Sign-in')

    def test_english_record_count_uses_singular_and_plural(self):
        with translation.override('en'):
            self.assertEqual(translation.ngettext('%(counter)s Eintrag','%(counter)s Einträge',1),'%(counter)s record')
            self.assertEqual(translation.ngettext('%(counter)s Eintrag','%(counter)s Einträge',2),'%(counter)s records')
