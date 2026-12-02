from datetime import date

import pymupdf
from django.template.loader import render_to_string
from django.test import SimpleTestCase
from django.utils import translation

from .pdf import render_pdf


class MultilingualPDFTests(SimpleTestCase):
    def test_list_embeds_fonts_for_mixed_scripts_and_escapes_member_text(self):
        names = ['ليلى أحمد', '會員名冊', 'தமிழ்', 'ਪੰਜਾਬੀ', 'አማርኛ', 'အသင်းဝင်']
        with translation.override('ar-001'):
            html = render_to_string('pdf/list.html', {
                'club': 'النادي', 'title': 'قائمة', 'today': date(2026, 12, 2),
                'rows': [[('Member', name)] for name in names] + [[('Note', '<img src="local.png">')]],
            })
        self.assertIn('dir="rtl"', html)
        self.assertIn('&lt;img', html)
        with pymupdf.open(stream=render_pdf([(html, None, None)], 'قائمة'), filetype='pdf') as pdf:
            page = pdf[0]
            self.assertFalse(page.get_images())
            self.assertIn('會員名冊', page.get_text())
            self.assertGreater(len(page.get_fonts()), 5)
            self.assertTrue(all(glyph[1] for run in page.get_texttrace() for glyph in run['chars']))
