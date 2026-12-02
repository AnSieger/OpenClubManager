from django.utils.translation import get_language, gettext_lazy
import base64
import json
from django.core.exceptions import ValidationError
from django.utils import formats, timezone
from .encryption import decrypt_finance, encrypt_finance
from .models import ContributionInvoice
from .logos import club_logo_bytes


def letter_snapshot(settings, payment, method, number):
    today = timezone.localdate()
    if payment.amount <= 0: raise ValidationError(gettext_lazy('Beitragsschreiben benötigen einen positiven Betrag.'))
    if payment.member.club_id != settings.club_id or payment.fee_type.club_id != settings.club_id:
        raise ValidationError(gettext_lazy('Beitrag und Mitglied müssen zum selben Verein gehören.'))
    if not payment.member.address.strip(): raise ValidationError(gettext_lazy('%(member)s: Postanschrift fehlt.') % {'member': payment.member})
    if not settings.creditor_name or not settings.town or not settings.street or not settings.postcode or not settings.iban:
        raise ValidationError(gettext_lazy('Bitte zuerst Kontoinhaber, Absenderadresse und Vereins-IBAN in der Briefvorlage ergänzen.'))
    context = {'mitglied':str(payment.member), 'mitgliedsnummer':payment.member.number,
        'jahr':str(payment.year), 'beitragsart':payment.fee_type.name,
        'betrag':formats.number_format(payment.amount, decimal_pos=2) + ' €', 'faelligkeit':formats.date_format(payment.due, 'SHORT_DATE_FORMAT'),
        'verein':settings.club.name, 'rechnungsnummer':number, 'datum':formats.date_format(today, 'SHORT_DATE_FORMAT')}
    result = {**context, 'language': get_language(), 'subject':settings.letter_template('letter_subject').format_map(context),
        'body':settings.letter_template('letter_body').format_map(context), 'footer':settings.letter_template('letter_footer').format_map(context),
        'address':payment.member.address, 'creditor':settings.creditor_name,
        'sender_address':f'{settings.street} {settings.house_number}\n{settings.postcode} {settings.town}\n{settings.country}',
        'iban':settings.iban,'bic':settings.bic,'method':method,
        'logo_png':base64.b64encode(club_logo_bytes(settings.club)).decode('ascii')}
    if len(result['body']) > 10000 or len(result['subject']) > 300 or len(result['footer']) > 1500:
        raise ValidationError(gettext_lazy('Die ausgefüllte Briefvorlage ist zu lang. Bitte Text oder wiederholte Platzhalter kürzen.'))
    if method == 'debit':
        from .models import SepaMandate
        try: mandate = payment.member.sepa_mandate
        except SepaMandate.DoesNotExist: raise ValidationError(gettext_lazy('%(member)s: SEPA-Mandat fehlt.') % {'member': payment.member})
        if not mandate.active or mandate.club_id != settings.club_id: raise ValidationError(gettext_lazy('%(member)s: Kein aktives Mandat.') % {'member': payment.member})
        if not settings.creditor_id: raise ValidationError(gettext_lazy('Gläubiger-ID fehlt.'))
        result.update(debtor=mandate.debtor_name, masked_iban=mandate.masked_iban, mandate=mandate.reference, creditor_id=settings.creditor_id)
    return result


def create_invoice(settings, payment, method):
    existing = ContributionInvoice.objects.filter(club=settings.club, payment=payment).first()
    if existing: return existing
    number = f'{settings.invoice_prefix}-{timezone.localdate().year}-{settings.next_invoice_number:06d}'
    snapshot = letter_snapshot(settings,payment,method,number)
    invoice = ContributionInvoice.objects.create(club=settings.club,payment=payment,number=number,
        encrypted_snapshot=encrypt_finance(json.dumps(snapshot,ensure_ascii=False)))
    settings.next_invoice_number += 1
    settings.save(update_fields=['next_invoice_number'])
    return invoice


def snapshot(invoice): return json.loads(decrypt_finance(invoice.encrypted_snapshot))


def render_invoices(invoices):
    from django.template.loader import render_to_string
    from django.utils.translation import gettext, override
    from config.locales import RTL_LOCALES, match_locale
    from .pdf import render_pdf

    def letters():
        for invoice in invoices:
            data = snapshot(invoice)
            # Snapshots created before language support used German boilerplate.
            locale = data.get('language') or 'de'
            with override(locale):
                html = render_to_string('pdf/invoice.html', {'d': data})
                direction = 'rtl' if match_locale(locale) in RTL_LOCALES else 'ltr'
                footer = gettext('OpenClubManager · Beitragsverwaltung'), gettext('Seite %(page)s'), direction
            yield html, base64.b64decode(data.get('logo_png', '')), footer

    return render_pdf(letters(), gettext('Mitgliedsbeitrag'))
