"""Paginated PDFs with embedded Unicode fonts and complex-script shaping."""
import io
from threading import Lock

import pymupdf
from django.utils.html import format_html

# MuPDF shares native state between callers within a Gunicorn worker.
_render_lock = Lock()
_STYLE = """
body {font: 10pt sans-serif; color: #182236; line-height: 1.4; margin: 0}
h1 {font-size: 19pt} h2 {font-size: 15pt}
p, .record {margin: 0 0 12pt}
hr {margin: 9pt 0 18pt; border: 0; border-top: 1pt solid #dce3ee}
.muted, .sender {font-size: 8pt; color: #526074}
.summary {padding: 8pt; background-color: #f5f7fb; margin-bottom: 12pt}
td {vertical-align: top}
"""


def render_pdf(sections, title):
    """Start each section on a fresh page. Only the supplied logo is accessible."""
    with _render_lock:
        buffer = io.BytesIO()
        page_size = pymupdf.paper_rect('a4')
        content = page_size + (56, 48, -56, -60)
        footer_area = pymupdf.Rect(content.x0, content.y1 + 18, content.x1, page_size.y1 - 14)
        writer = pymupdf.DocumentWriter(buffer)
        page_number = 0
        for html, logo, footer in sections:
            assets = pymupdf.Archive()
            if logo:
                assets.add(logo, 'logo.png')
            story = pymupdf.Story(html, user_css=_STYLE, archive=assets)
            more = True
            while more:
                page_number += 1
                page = writer.begin_page(page_size)
                more, _ = story.place(content)
                story.draw(page)
                if footer:
                    label, page_pattern, direction = footer
                    text = format_html('<p dir="{}">{} · {}</p>', direction, label, page_pattern % {'page': page_number})
                    note = pymupdf.Story(str(text), user_css='p {font: 7pt sans-serif; color: #526074}')
                    note.place(footer_area)
                    note.draw(page)
                writer.end_page()
        writer.close()
        with pymupdf.open(stream=buffer.getvalue(), filetype='pdf') as document:
            document.set_metadata({'title': title, 'author': 'OpenClubManager'})
            document.subset_fonts()
            return document.tobytes(garbage=4, deflate=True)
