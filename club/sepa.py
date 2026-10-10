from django.utils.translation import gettext_lazy
"""SEPA CORE pain.008.001.08 generation and validation; never submits to a bank."""
import calendar
import re
import unicodedata
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from lxml import etree
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import SepaMandate

NAMESPACE = 'urn:iso:std:iso:20022:tech:xsd:pain.008.001.08'
# SEPA country IBAN lengths, ISO 13616 / SWIFT IBAN registry. Bank participation
# in CORE must still be established with the creditor's bank.
IBAN_LENGTHS = dict(AD=24, AL=28, AT=20, BE=16, BG=22, CH=21, CY=28,
    CZ=24, DE=22, DK=18, EE=20, ES=24, FI=18, FR=27, GB=22, GI=23,
    GR=27, HR=21, HU=28, IE=22, IS=26, IT=27, LI=21, LT=20, LU=20,
    LV=21, MC=27, MD=24, ME=22, MK=19, MT=31, NL=18, NO=15, PL=28,
    PT=25, RO=24, RS=22, SE=24, SI=19, SK=24, SM=27, VA=22)
EEA = set('AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK'.split())
SEPA_CHARACTERS = re.compile(r"^[A-Za-z0-9 /?:().,'+\-]+$")


def mod97(value):
    digits = ''.join(str(ord(c) - 55) if c.isalpha() else c for c in value)
    return int(digits) % 97


def validate_iban(value):
    value = re.sub(r'\s+', '', value).upper()
    if not re.fullmatch(r'[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}', value):
        raise ValidationError(gettext_lazy('Bitte eine gültige IBAN eingeben.'))
    if value[:2] not in IBAN_LENGTHS or len(value) != IBAN_LENGTHS[value[:2]]:
        raise ValidationError(gettext_lazy('IBAN-Länge oder SEPA-Ländercode ungültig.'))
    if value[:2] in {'AT','BE','CY','CZ','DE','DK','EE','ES','FI','GR','HR','HU','IS','LT','ME','NO','PL','PT','RS','SE','SI','SK','VA'} and not value[4:].isdigit():
        raise ValidationError(gettext_lazy('Der nationale Kontoteil dieser IBAN muss aus Ziffern bestehen.'))
    if mod97(value[4:] + value[:4]) != 1:
        raise ValidationError(gettext_lazy('Die IBAN-Prüfziffer ist ungültig.'))
    return value


def validate_bic(value):
    value = value.strip().upper()
    if value and not re.fullmatch(r'[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?', value):
        raise ValidationError(gettext_lazy('Eine BIC hat 8 oder 11 Zeichen im ISO-9362-Format.'))
    return value


def validate_creditor_id(value):
    value = value.strip().upper()
    if not re.fullmatch(r'[A-Z]{2}[0-9]{2}[A-Z0-9]{3}[A-Z0-9]{1,28}', value):
        raise ValidationError(gettext_lazy('Bitte eine gültige Gläubiger-ID eingeben.'))
    if value.startswith('DE') and not re.fullmatch(r'DE[0-9]{2}[A-Z0-9]{3}[0-9]{11}', value):
        raise ValidationError(gettext_lazy('Eine deutsche Gläubiger-ID hat 18 Stellen.'))
    # Business code (positions 5-7) is excluded from the checksum.
    if mod97(value[7:] + value[:4]) != 1:
        raise ValidationError(gettext_lazy('Die Prüfziffer der Gläubiger-ID ist ungültig.'))
    return value


def validate_reference(value):
    if not value or len(value) > 35 or not SEPA_CHARACTERS.fullmatch(value):
        raise ValidationError(gettext_lazy('Referenzen benötigen 1–35 zulässige SEPA-Zeichen (ohne Umlaute).'))
    if value.startswith('/') or value.endswith('/') or '//' in value or value.strip() != value:
        raise ValidationError(gettext_lazy('Referenzen dürfen keine Rand-Leerzeichen, Rand-Schrägstriche oder // enthalten.'))
    return value


def sepa_text(value, maximum):
    # Conservative bank-compatible character set. XML escaping is done by lxml.
    value = value.translate(str.maketrans({'ä':'ae', 'ö':'oe', 'ü':'ue', 'Ä':'Ae', 'Ö':'Oe', 'Ü':'Ue', 'ß':'ss', '&': '+'}))
    value = ''.join(c for c in unicodedata.normalize('NFKD', value) if not unicodedata.combining(c))
    if not value or len(value) > maximum or not SEPA_CHARACTERS.fullmatch(value):
        raise ValidationError(gettext_lazy('Ein SEPA-Text enthält unzulässige Zeichen oder überschreitet %(maximum)s Zeichen. Bitte Namen, Adresse und Verwendungszweck prüfen.') % {'maximum': maximum})
    return value


def after_36_months(value):
    year = value.year + 3
    return value.replace(year=year, day=min(value.day, calendar.monthrange(year, value.month)[1]))


def target_business_day(value):
    # TARGET closing days; a creditor PSP may require an earlier cut-off.
    y = value.year
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19*a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2*e + 2*i - h - k) % 7
    m = (a + 11*h + 22*l) // 451
    easter = date(y, (h+l-7*m+114)//31, (h+l-7*m+114)%31+1)
    closed = {date(y,1,1), date(y,5,1), date(y,12,25), date(y,12,26), easter-timedelta(days=2), easter+timedelta(days=1)}
    return value.weekday() < 5 and value not in closed


def validate_collection(settings, payments, today=None):
    today = today or timezone.localdate()
    errors = []
    try:
        validate_iban(settings.iban)
        validate_creditor_id(settings.creditor_id)
        validate_bic(settings.bic)
        sepa_text(settings.creditor_name, 70)
        if not settings.town or not re.fullmatch(r'[A-Z]{2}', settings.country):
            raise ValidationError(gettext_lazy('Gläubigeradresse benötigt Ort und ISO-Ländercode.'))
        if settings.iban[:2] not in EEA and not settings.bic:
            raise ValidationError(gettext_lazy('Für dieses Gläubigerkonto ist in diesem Exportprofil eine BIC erforderlich.'))
    except ValidationError as exc:
        errors.extend(exc.messages)
    seen = set()
    terminal_mandates = set()
    for payment in payments:
        label = f'{payment.member} ({payment.member.number}, {payment.year})'
        if payment.pk in seen:
            errors.append(label + gettext_lazy(': Beitrag doppelt ausgewählt.')); continue
        seen.add(payment.pk)
        if payment.club_id != settings.club_id or payment.member.club_id != settings.club_id or payment.fee_type.club_id != settings.club_id:
            errors.append(gettext_lazy('Ein Beitrag oder seine Verknüpfungen gehört zu einem anderen Verein.')); continue
        if payment.paid_on: errors.append(label + gettext_lazy(': Beitrag ist bereits bezahlt.'))
        if payment.sepa_batch_id: errors.append(label + gettext_lazy(': Beitrag wurde bereits exportiert. Die vorhandene Datei erneut herunterladen.'))
        if not Decimal('0.01') <= payment.amount <= Decimal('999999999.99'):
            errors.append(label + gettext_lazy(': Lastschriftbetrag muss zwischen 0,01 und 999.999.999,99 € liegen.'))
        if payment.due <= today or not target_business_day(payment.due):
            errors.append(label + gettext_lazy(': Fälligkeit muss ein zukünftiger TARGET-Geschäftstag sein.'))
        try:
            mandate = payment.member.sepa_mandate
        except SepaMandate.DoesNotExist:
            errors.append(label + gettext_lazy(': Kein SEPA-Mandat vorhanden.')); continue
        try:
            if mandate.club_id != settings.club_id: raise ValidationError(gettext_lazy('Mandat gehört zu einem anderen Verein.'))
            if not mandate.active: raise ValidationError(gettext_lazy('Mandat ist inaktiv oder widerrufen.'))
            if mandate.terminal_batch_id: raise ValidationError(gettext_lazy('Dieses einmalige/letzte Mandat wurde bereits exportiert.'))
            iban = validate_iban(mandate.iban)
            validate_bic(mandate.bic); validate_reference(mandate.reference)
            sepa_text(mandate.debtor_name, 70)
            if not mandate.town or not re.fullmatch(r'[A-Z]{2}', mandate.country):
                raise ValidationError(gettext_lazy('Kontoinhaberadresse benötigt Ort und ISO-Ländercode.'))
            if (iban[:2] not in EEA or settings.iban[:2] not in EEA) and not mandate.bic:
                raise ValidationError(gettext_lazy('Für dieses Konto ist in diesem Exportprofil eine BIC erforderlich.'))
            if mandate.signed_on > today: raise ValidationError(gettext_lazy('Mandatsdatum liegt in der Zukunft.'))
            last_use = mandate.last_presented_on or mandate.signed_on
            if last_use > today or last_use < mandate.signed_on:
                raise ValidationError(gettext_lazy('Datum der letzten Bankeinreichung ist ungültig.'))
            if today >= after_36_months(last_use): raise ValidationError(gettext_lazy('Mandat wurde mindestens 36 Monate nicht genutzt.'))
            if mandate.sequence not in ('FRST','RCUR','OOFF','FNAL'): raise ValidationError(gettext_lazy('Lastschriftart ist ungültig.'))
            if not 1 <= mandate.notice_days <= 14: raise ValidationError(gettext_lazy('Vorabfrist muss 1–14 Kalendertage betragen.'))
            if not payment.prenotified_on or payment.prenotified_on > today or payment.prenotified_on + timedelta(days=mandate.notice_days) > payment.due:
                raise ValidationError(gettext_lazy('Versanddatum der Vorabinformation fehlt oder Vorabfrist wurde nicht eingehalten.'))
            if mandate.sequence in ('OOFF','FNAL'):
                if mandate.pk in terminal_mandates: raise ValidationError(gettext_lazy('Ein einmaliges/letztes Mandat darf nur einen Beitrag je Export enthalten.'))
                terminal_mandates.add(mandate.pk)
        except ValidationError as exc:
            errors.extend(label + ': ' + message for message in exc.messages)
    if not payments: errors.append(gettext_lazy('Bitte mindestens einen offenen Beitrag auswählen.'))
    if len(payments) > 500: errors.append(gettext_lazy('Maximal 500 Beiträge je Export.'))
    if errors: raise ValidationError(errors)


@lru_cache(maxsize=1)
def schema():
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        return etree.XMLSchema(etree.parse(str(Path(__file__).parent / 'schemas/pain.008.001.08_GBIC_5.xsd'), parser))
    except (OSError, etree.XMLSyntaxError, etree.XMLSchemaParseError):
        raise ValidationError(gettext_lazy('Das SEPA-Prüfschema fehlt oder ist ungültig. Bitte die Serveradministration informieren.'))


def build_xml(settings, payments, message_id=None):
    validate_collection(settings, payments)
    message_id = message_id or 'OCM' + uuid.uuid4().hex
    validate_reference(message_id)
    root = etree.Element('{' + NAMESPACE + '}Document', nsmap={None:NAMESPACE})
    def node(parent, tag, text=None, **attrs):
        child = etree.SubElement(parent, '{' + NAMESPACE + '}' + tag, **attrs)
        if text is not None: child.text = str(text)
        return child
    def party(parent, tag, obj, name):
        p = node(parent, tag); node(p, 'Nm', sepa_text(name, 70))
        address = node(p, 'PstlAdr')
        for field, xml_tag, limit in [('street','StrtNm',70), ('house_number','BldgNb',16), ('postcode','PstCd',16), ('town','TwnNm',35), ('country','Ctry',2)]:
            value = getattr(obj, field)
            if value: node(address, xml_tag, sepa_text(value, limit))
    def agent(parent, tag, bic):
        institution = node(node(parent, tag), 'FinInstnId')
        if bic: node(institution, 'BICFI', bic)
        else: node(node(institution, 'Othr'), 'Id', 'NOTPROVIDED')
    def account(parent, tag, iban): node(node(node(parent, tag), 'Id'), 'IBAN', iban)
    initiation = node(root, 'CstmrDrctDbtInitn')
    header = node(initiation, 'GrpHdr')
    node(header, 'MsgId', message_id)
    node(header, 'CreDtTm', timezone.now().isoformat(timespec='seconds'))
    node(header, 'NbOfTxs', len(payments))
    node(header, 'CtrlSum', format(sum((p.amount for p in payments), Decimal('0.00')), '.2f'))
    node(node(header, 'InitgPty'), 'Nm', sepa_text(settings.creditor_name,70))
    groups = defaultdict(list)
    for p in payments: groups[(p.due, p.member.sepa_mandate.sequence)].append(p)
    for index, ((due, sequence), entries) in enumerate(sorted(groups.items()), 1):
        info = node(initiation, 'PmtInf')
        node(info, 'PmtInfId', 'P' + uuid.uuid5(uuid.NAMESPACE_URL, message_id + ':' + str(index)).hex)
        node(info, 'PmtMtd', 'DD'); node(info, 'BtchBookg', 'true')
        node(info, 'NbOfTxs', len(entries))
        node(info, 'CtrlSum', format(sum((p.amount for p in entries),Decimal('0.00')),'.2f'))
        kind = node(info, 'PmtTpInf')
        node(node(kind, 'SvcLvl'), 'Cd', 'SEPA')
        node(node(kind, 'LclInstrm'), 'Cd', 'CORE'); node(kind, 'SeqTp', sequence)
        node(info, 'ReqdColltnDt', due.isoformat())
        party(info,'Cdtr',settings,settings.creditor_name)
        account(info,'CdtrAcct',settings.iban); agent(info,'CdtrAgt',settings.bic)
        node(info,'ChrgBr','SLEV')
        other = node(node(node(node(node(info,'CdtrSchmeId'),'Id'),'PrvtId'),'Othr'), 'Id', settings.creditor_id)
        node(node(other.getparent(),'SchmeNm'),'Prtry','SEPA')
        for p in entries:
            mandate = p.member.sepa_mandate
            entry = node(info,'DrctDbtTxInf')
            node(node(entry,'PmtId'),'EndToEndId','E' + p.pk.hex)
            node(entry,'InstdAmt',format(p.amount,'.2f'),Ccy='EUR')
            related = node(node(entry,'DrctDbtTx'),'MndtRltdInf')
            node(related,'MndtId',mandate.reference); node(related,'DtOfSgntr',mandate.signed_on.isoformat())
            node(related,'AmdmntInd','false')
            agent(entry,'DbtrAgt',mandate.bic)
            party(entry,'Dbtr',mandate,mandate.debtor_name)
            account(entry,'DbtrAcct',mandate.iban)
            node(node(entry,'RmtInf'),'Ustrd',sepa_text(f'Mitgliedsbeitrag {p.year} {p.member.number} {p.fee_type.name}',140))
    if not schema().validate(root):
        # Schema error messages can contain confidential values. Never expose them.
        raise ValidationError(gettext_lazy('Die Datei erfüllt das DK-Prüfschema nicht. Gläubiger- und Mandatsdaten prüfen.'))
    return etree.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True), message_id
