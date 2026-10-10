import base64
import io
from datetime import date
from PIL import Image, PngImagePlugin
from pypdf import PdfReader
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from .invoices import create_invoice, render_invoices, snapshot
from .logos import MAX_STORED_BYTES, normalize_logo
from .models import Access, Audit, Club, ClubLogo, FeeType, FinanceSettings, Member, Payment


def image_bytes(color='navy', size=(160, 80), format='PNG', **kwargs):
    output = io.BytesIO()
    Image.new('RGBA' if format != 'JPEG' else 'RGB', size, color).save(output, format=format, **kwargs)
    return output.getvalue()


@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver', 'localhost'], SECURE_SSL_REDIRECT=False,
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class ClubLogoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Sportverein Nordlicht e.V.', city='Hamburg')
        cls.other = Club.objects.create(name='Privater anderer Verein')
        cls.users = {}
        for role in ('admin', 'board', 'treasurer', 'member', 'secretary', 'trainer'):
            cls.users[role] = get_user_model().objects.create_user(username=role, email=role+'@example.org')
            Access.objects.create(club=cls.club, user=cls.users[role], role=role)

    def setUp(self):
        self.client.force_login(self.users['admin'])

    def upload(self, raw=None, **extra):
        return self.client.post(reverse('logo_update'), {'logo': SimpleUploadedFile('logo.png', raw or image_bytes(), content_type='image/png'), **extra})

    def test_admin_and_board_can_upload_replace_and_remove(self):
        for role in ('admin', 'board'):
            self.client.force_login(self.users[role])
            self.assertRedirects(self.upload(), reverse('settings'))
            original = bytes(ClubLogo.objects.get(club=self.club).image)
            self.assertRedirects(self.upload(image_bytes('red')), reverse('settings'))
            self.assertNotEqual(original, bytes(ClubLogo.objects.get(club=self.club).image))
            self.assertRedirects(self.client.post(reverse('logo_update'), {'action': 'remove'}), reverse('settings'))
            self.assertFalse(ClubLogo.objects.filter(club=self.club).exists())
        self.assertEqual(Audit.objects.filter(action='Vereinslogo geändert').count(), 4)
        self.assertEqual(Audit.objects.filter(action='Vereinslogo entfernt').count(), 2)

    def test_changes_require_correct_role_login_post_and_csrf(self):
        self.assertEqual(self.client.get(reverse('logo_update')).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.users['admin'])
        self.assertEqual(csrf_client.post(reverse('logo_update'), {'action': 'remove'}).status_code, 403)
        for role in ('treasurer', 'member', 'secretary', 'trainer'):
            self.client.force_login(self.users[role])
            self.assertEqual(self.upload().status_code, 404)
            self.assertEqual(self.client.post(reverse('logo_update'), {'action': 'remove'}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.upload().status_code, 302)
        self.assertFalse(ClubLogo.objects.exists())

    def test_logo_reads_are_private_and_access_scoped(self):
        self.upload()
        ClubLogo.objects.create(club=self.other, image=image_bytes('red'))
        url = reverse('club_logo', args=[self.club.pk])
        self.client.force_login(self.users['member'])
        response = self.client.get(url)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['Cache-Control'], 'no-store, private')
        self.assertEqual(response.content, bytes(ClubLogo.objects.get(club=self.club).image))
        self.assertEqual(self.client.get(reverse('club_logo', args=[self.other.pk])).status_code, 404)
        Access.objects.filter(user=self.users['member']).delete()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_multiple_clubs_and_forged_club_id(self):
        other_logo = image_bytes('red')
        ClubLogo.objects.create(club=self.other, image=other_logo)
        Access.objects.create(club=self.other, user=self.users['admin'], role='member')
        session = self.client.session; session['club_id'] = str(self.club.pk); session.save()
        self.upload(club=str(self.other.pk))
        self.assertEqual(bytes(ClubLogo.objects.get(club=self.other).image), other_logo)
        self.assertTrue(ClubLogo.objects.filter(club=self.club).exists())
        self.assertEqual(self.client.get(reverse('club_logo', args=[self.other.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse('clubs')), reverse('club_logo', args=[self.other.pk]))
        session = self.client.session; session['club_id'] = str(self.other.pk); session.save()
        self.assertEqual(self.upload().status_code, 404)

    def test_image_normalization_strips_metadata_and_appended_content(self):
        info = PngImagePlugin.PngInfo(); info.add_text('Comment', 'private-camera-metadata')
        raw = image_bytes((10, 20, 30, 40), size=(800, 400), pnginfo=info) + b'<script>untrusted-content</script>'
        self.assertEqual(self.upload(raw).status_code, 302)
        normalized = bytes(ClubLogo.objects.get(club=self.club).image)
        self.assertNotIn(b'private-camera-metadata', normalized)
        self.assertNotIn(b'untrusted-content', normalized)
        with Image.open(io.BytesIO(normalized)) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertEqual(image.size, (512, 256))
            self.assertEqual(image.getpixel((1, 1))[3], 40)
            self.assertFalse(image.info)

    def test_jpeg_webp_and_exif_orientation(self):
        for format in ('JPEG', 'WEBP'):
            with self.subTest(format=format):
                normalized = normalize_logo(SimpleUploadedFile('misleading.svg', image_bytes(format=format)))
                self.assertTrue(normalized.startswith(b'\x89PNG'))
        exif = Image.Exif(); exif[274] = 6; exif[315] = 'Private photographer'
        normalized = normalize_logo(SimpleUploadedFile('photo.jpg', image_bytes(size=(80, 40), format='JPEG', exif=exif)))
        with Image.open(io.BytesIO(normalized)) as image:
            self.assertEqual(image.size, (40, 80)); self.assertFalse(image.getexif())

    def test_invalid_and_animated_images_preserve_existing_logo(self):
        self.upload(); original = bytes(ClubLogo.objects.get(club=self.club).image)
        animation = io.BytesIO()
        Image.new('RGBA', (10, 10), 'red').save(animation, format='PNG', save_all=True, append_images=[Image.new('RGBA', (10, 10), 'blue')], duration=100, loop=0)
        gif = io.BytesIO(); Image.new('RGB', (10, 10)).save(gif, format='GIF')
        for raw in (b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', b'not an image', image_bytes()[:40], gif.getvalue(), animation.getvalue()):
            with self.subTest(raw=raw[:12]):
                self.assertContains(self.upload(raw), 'errorlist')
                self.assertEqual(bytes(ClubLogo.objects.get(club=self.club).image), original)

    def test_upload_and_decoded_dimensions_are_bounded(self):
        for raw in (b'x' * (2 * 1024 * 1024 + 1), image_bytes(size=(2001, 2000)), image_bytes(size=(8193, 1))):
            with self.subTest(length=len(raw)):
                with self.assertRaises(ValidationError): normalize_logo(SimpleUploadedFile('logo.png', raw))

    def test_stored_image_size_is_bounded_even_for_noise(self):
        import random
        noisy = Image.frombytes('RGBA', (512, 512), random.Random(17).randbytes(512 * 512 * 4))
        output = io.BytesIO(); noisy.save(output, format='PNG')
        normalized = normalize_logo(SimpleUploadedFile('noise.png', output.getvalue()))
        self.assertLessEqual(len(normalized), MAX_STORED_BYTES)
        with Image.open(io.BytesIO(normalized)) as image: self.assertLessEqual(max(image.size), 512)

    def test_settings_navigation_picker_and_english_labels(self):
        url = reverse('club_logo', args=[self.club.pk])
        self.assertNotContains(self.client.get(reverse('settings')), url)
        self.upload()
        self.assertContains(self.client.get(reverse('settings')), url, count=4)
        self.assertContains(self.client.get(reverse('clubs')), url)
        response = self.client.get(reverse('settings'), HTTP_ACCEPT_LANGUAGE='en')
        self.assertContains(response, 'Club logo')
        self.assertContains(response, 'Remove logo')
        self.client.post(reverse('logo_update'), {'action': 'remove'})
        self.assertNotContains(self.client.get(reverse('settings')), url)

    def test_invoice_logo_is_frozen_and_legacy_letters_still_work(self):
        self.upload()
        original = bytes(ClubLogo.objects.get(club=self.club).image)
        settings = FinanceSettings.objects.create(club=Club.objects.get(pk=self.club.pk), creditor_name='Sportverein Nordlicht e.V.', street='Vereinsweg', house_number='12', postcode='20095', town='Hamburg')
        settings.iban = 'DE89370400440532013000'; settings.save()
        member = Member.objects.create(club=self.club, first_name='Anna', last_name='Müller', number='M001', address='Beispielstraße 7\n20095 Hamburg')
        fee = FeeType.objects.create(club=self.club, name='Jahresbeitrag', amount=120)
        payment = Payment.objects.create(club=self.club, member=member, fee_type=fee, amount=120, year=2026, due=date(2026, 11, 1))
        invoice = create_invoice(settings, payment, 'transfer')
        self.assertEqual(base64.b64decode(snapshot(invoice)['logo_png']), original)
        before = render_invoices([invoice])
        self.upload(image_bytes('red')); self.client.post(reverse('logo_update'), {'action': 'remove'})
        self.assertEqual(base64.b64decode(snapshot(invoice)['logo_png']), original)
        reader = PdfReader(io.BytesIO(render_invoices([invoice])))
        self.assertEqual(len(reader.pages[0].images), 1)
        self.assertEqual(reader.pages[0].images[0].data, PdfReader(io.BytesIO(before)).pages[0].images[0].data)
        # Before this feature, archived snapshots have no logo key at all.
        import json
        from .encryption import encrypt_finance
        legacy = snapshot(invoice); del legacy['logo_png']
        invoice.encrypted_snapshot = encrypt_finance(json.dumps(legacy))
        self.assertEqual(len(PdfReader(io.BytesIO(render_invoices([invoice]))).pages[0].images), 0)

    def test_pdf_lists_include_logo_and_xlsx_headers_stay_intact(self):
        self.upload()
        response = self.client.get(reverse('export', args=['mitglieder', 'pdf']))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(PdfReader(io.BytesIO(response.content)).pages[0].images), 1)
        from openpyxl import load_workbook
        response = self.client.get(reverse('export', args=['mitglieder', 'xlsx']))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(load_workbook(io.BytesIO(response.content)).active['A1'].value, str)
