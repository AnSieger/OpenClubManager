from django.utils.translation import gettext_lazy
import io
import base64
import json
from pathlib import Path
from xml.sax.saxutils import escape
import reportlab
from django.core.exceptions import ValidationError
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle
from .encryption import decrypt_finance, encrypt_finance
from .models import ContributionInvoice
from .logos import club_logo_bytes, pdf_logo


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
        'betrag':f'{payment.amount:.2f}'.replace('.',',') + ' €', 'faelligkeit':payment.due.strftime('%d.%m.%Y'),
        'verein':settings.club.name, 'rechnungsnummer':number, 'datum':today.strftime('%d.%m.%Y')}
    result = {**context, 'subject':settings.letter_subject.format_map(context),
        'body':settings.letter_body.format_map(context), 'footer':settings.letter_footer.format_map(context),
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
    # Bundled open-source Bitstream Vera fonts support German and Latin names.
    fonts = Path(reportlab.__file__).parent / 'fonts'
    if 'OCMVera' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('OCMVera',str(fonts/'Vera.ttf')))
        pdfmetrics.registerFont(TTFont('OCMVeraBold',str(fonts/'VeraBd.ttf')))
        pdfmetrics.registerFontFamily('OCMVera',normal='OCMVera',bold='OCMVeraBold',italic='OCMVera',boldItalic='OCMVeraBold')
    body = ParagraphStyle('Letter',fontName='OCMVera',fontSize=10,leading=15,textColor=colors.HexColor('#182236'),spaceAfter=9)
    small = ParagraphStyle('Small',parent=body,fontSize=8,leading=12,textColor=colors.HexColor('#627087'))
    heading = ParagraphStyle('Heading',parent=body,fontName='OCMVeraBold',fontSize=16,leading=22,spaceAfter=14)
    brand = ParagraphStyle('Brand',parent=body,fontName='OCMVeraBold',fontSize=13,leading=18)
    right = ParagraphStyle('Right',parent=small,alignment=TA_RIGHT)
    def paragraph(text,style=body): return Paragraph(escape(str(text)).replace('\n','<br/>'),style)
    output = io.BytesIO()
    doc = SimpleDocTemplate(output,pagesize=A4,leftMargin=25*mm,rightMargin=25*mm,topMargin=20*mm,bottomMargin=22*mm,title='Mitgliedsbeitrag',author='OpenClubManager')
    story = []
    for index, invoice in enumerate(invoices):
        data = snapshot(invoice)
        if index: story.append(PageBreak())
        club_heading = paragraph(data['verein'],brand)
        if data.get('logo_png'):
            club_heading = Table([[pdf_logo(base64.b64decode(data['logo_png']), 20*mm), club_heading]], colWidths=[25*mm, 65*mm])
            club_heading.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
        header = Table([[club_heading,paragraph(data['creditor']+'\n'+data['sender_address'],right)]],colWidths=[90*mm,70*mm])
        header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('LINEBELOW',(0,0),(-1,-1),.5,colors.HexColor('#dce3ee')),('BOTTOMPADDING',(0,0),(-1,-1),12)]))
        story.extend([header,Spacer(1,12*mm),paragraph(data['mitglied']+'\n'+data['address']),Spacer(1,7*mm),paragraph(f"Beitragsanforderung {data['rechnungsnummer']} · {data['datum']}",small),paragraph(data['subject'],heading)])
        for block in data['body'].split('\n\n'): story.append(paragraph(block))
        summary = Table([[paragraph('Mitgliedsbeitrag',small),paragraph(data['betrag'],brand)],[paragraph(data['beitragsart']+' · '+data['jahr'],small),paragraph('Fällig am '+data['faelligkeit'],small)]],colWidths=[100*mm,60*mm])
        summary.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#f5f7fb')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,0),12),('BOTTOMPADDING',(0,1),(-1,1),12),('LEFTPADDING',(0,0),(-1,-1),12)]))
        story.extend([Spacer(1,4*mm),summary,Spacer(1,6*mm)])
        if data['method'] == 'debit':
            payment_text = (f"Vorabinformation zur SEPA-Basislastschrift: Wir ziehen {data['betrag']} am {data['faelligkeit']} vom Konto {data['masked_iban']} des Kontoinhabers {data['debtor']} ein.\nGläubiger-ID: {data['creditor_id']}\nMandatsreferenz: {data['mandate']}")
        else:
            payment_text = f"Bitte überweise {data['betrag']} bis {data['faelligkeit']} an:\nKontoinhaber: {data['creditor']}\nIBAN: {data['iban']}"
            if data['bic']: payment_text += '\nBIC: '+data['bic']
            payment_text += '\nVerwendungszweck: '+data['rechnungsnummer']+' / '+data['mitgliedsnummer']
        story.extend([paragraph(payment_text),Spacer(1,4*mm)])
        for block in data['footer'].split('\n\n'): story.append(paragraph(block))
        story.append(paragraph('Beitragsanforderung für den Vereinsmitgliedsbeitrag. Kein Umsatzsteuerausweis.',small))
    def footer(canvas,doc):
        canvas.saveState(); canvas.setFont('OCMVera',7); canvas.setFillColor(colors.HexColor('#627087'))
        canvas.drawString(25*mm,12*mm,'OpenClubManager · Beitragsverwaltung')
        canvas.drawRightString(A4[0]-25*mm,12*mm,f'Seite {doc.page}')
        canvas.restoreState()
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return output.getvalue()
