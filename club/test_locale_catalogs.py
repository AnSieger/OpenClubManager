import gettext
import re
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.utils import translation

from config.locales import LOCALES, catalog_language


TOKENS = re.compile(r'%\([a-zA-Z_0-9]+\)[sdifr]|%[dfsr]|\{[a-zA-Z_0-9]+\}')


class CatalogueTests(SimpleTestCase):
    def test_sepa_choices_display_their_bank_sequence_code_in_every_language(self):
        from .models import SepaMandate

        for tag, _ in LOCALES:
            with translation.override(catalog_language(tag)):
                for code, label in SepaMandate.SEQUENCES:
                    with self.subTest(locale=tag, sequence=code):
                        self.assertRegex(str(label), rf'\b{code}\b')

    def test_every_app_message_resolves_with_all_substitutions_in_every_locale(self):
        root = Path(settings.BASE_DIR, 'locale')
        with (root / 'en/LC_MESSAGES/django.mo').open('rb') as stream:
            english = gettext.GNUTranslations(stream)._catalog
        seen = set()
        for tag, _ in LOCALES:
            if tag == 'de-DE':
                continue  # Application message IDs are German.
            language = catalog_language(tag)
            file = gettext.find('django', root, [translation.to_locale(language)])
            self.assertIsNotNone(file, tag)
            self.assertNotIn(file, seen, 'Regional variants must have their own catalog')
            seen.add(file)
            with open(file, 'rb') as stream:
                ids = gettext.GNUTranslations(stream)._catalog
            with translation.override(language):
                for key in english:
                    if not key:
                        continue
                    self.assertIn(key if isinstance(key, str) else (key[0], 0), ids, tag)
                    if isinstance(key, str):
                        texts = [translation.gettext(key)]
                        original = key
                    elif key[1] == 0:
                        original = key[0]
                        texts = [v for k, v in ids.items() if isinstance(k, tuple) and k[0] == original]
                    else:
                        continue
                    for text in texts:
                        self.assertTrue(text.strip(), (tag, original))
                        self.assertEqual(Counter(TOKENS.findall(original)), Counter(TOKENS.findall(text)),
                                         (tag, original, text))
                        fields = re.findall(r'%\(([a-zA-Z_0-9]+)\)[sdifr]', original)
                        if fields:
                            try:
                                text % dict.fromkeys(fields, 2)
                            except (KeyError, TypeError, ValueError) as error:
                                self.fail(f'{tag}: {original}: {error}')

    def test_import_headers_round_trip_across_all_supported_languages(self):
        from .models import Member
        from .views import MEMBER_IMPORT_FIELDS, member_import_headers

        aliases = member_import_headers()
        for tag, _ in LOCALES:
            with translation.override(catalog_language(tag)):
                for name in MEMBER_IMPORT_FIELDS:
                    header = str(Member._meta.get_field(name).verbose_name).strip().casefold()
                    self.assertEqual(aliases.get(header), name, (tag, header))

    def test_installer_catalogs_cover_the_same_messages_and_preserve_arguments(self):
        from config.cli_i18n import catalogue
        english = catalogue('en-US')._catalog
        for tag, _ in LOCALES:
            localized = catalogue(tag)
            self.assertIsInstance(localized, gettext.GNUTranslations, tag)
            for key, source in english.items():
                if not key:
                    continue
                if tag == 'de-DE':
                    text = localized.gettext(key)  # German is the source language of the installer.
                else:
                    self.assertIn(key, localized._catalog, tag)
                    text = localized._catalog[key]
                self.assertTrue(text.strip(), (tag, key))
                self.assertEqual(Counter(TOKENS.findall(source)), Counter(TOKENS.findall(text)), (tag, key))
