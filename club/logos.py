"""Decode untrusted uploads and retain only bounded, normalized PNG pixels."""
import io
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_DIMENSION = 8192
MAX_STORED_BYTES = 64 * 1024


def normalize_logo(upload):
    if upload.size > MAX_UPLOAD_BYTES:
        raise ValidationError(gettext_lazy('Das Logo darf höchstens 2 MB groß sein.'))
    raw = upload.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError(gettext_lazy('Das Logo darf höchstens 2 MB groß sein.'))
    try:
        # The decoder, rather than filename or supplied MIME type, determines format.
        with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as source:
            if source.width * source.height > MAX_PIXELS or max(source.size) > MAX_DIMENSION:
                raise ValidationError(gettext_lazy('Das Logo darf höchstens 4 Millionen Pixel und 8192 Pixel je Seite haben.'))
            if getattr(source, 'n_frames', 1) != 1:
                raise ValidationError(gettext_lazy('Bitte ein unbewegtes Bild als Vereinslogo verwenden.'))
            source.verify()
        with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as source:
            source.load()
            oriented = ImageOps.exif_transpose(source)
            oriented.thumbnail((512, 512), Image.Resampling.LANCZOS)
            pixels = oriented.convert('RGBA')
            # A new image drops EXIF, comments, ICC profiles and appended content.
            image = Image.new('RGBA', pixels.size)
            image.paste(pixels)
        while True:
            output = io.BytesIO()
            image.save(output, format='PNG', compress_level=9)
            if output.tell() <= MAX_STORED_BYTES:
                return output.getvalue()
            image.thumbnail((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)), Image.Resampling.LANCZOS)
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError(gettext_lazy('Bitte eine gültige PNG-, JPEG- oder WebP-Datei hochladen. SVG und andere Dateiformate sind nicht erlaubt.'))


def club_logo_bytes(club):
    from .models import ClubLogo
    try:
        return bytes(club.logo.image)
    except ClubLogo.DoesNotExist:
        return b''


def pdf_logo(image, size):
    from reportlab.platypus import Image as PDFImage
    return PDFImage(io.BytesIO(image), width=size, height=size, kind='bound', hAlign='CENTER')
