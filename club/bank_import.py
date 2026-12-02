"""Bounded, offline statement parsing. No payment state changes or remote requests."""
import csv
import io
import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError
from django.utils.translation import gettext, gettext_lazy

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10000
FIELDS = {
    'account': gettext_lazy('Auftragskonto'), 'booked_on': gettext_lazy('Buchungstag'), 'valued_on': gettext_lazy('Valutadatum'),
    'amount': gettext_lazy('Betrag'), 'credit': gettext_lazy('Separate Haben-Spalte'), 'debit': gettext_lazy('Separate Soll-Spalte'),
    'currency': gettext_lazy('Währung'), 'name': gettext_lazy('Zahlungspartner'), 'iban': gettext_lazy('IBAN des Zahlungspartners'),
    'memo': gettext_lazy('Verwendungszweck'), 'text': gettext_lazy('Buchungstext'), 'creditor_id': gettext_lazy('Gläubiger-ID'),
    'mandate': gettext_lazy('Mandatsreferenz'), 'reference': gettext_lazy('Bankreferenz'), 'end_to_end': gettext_lazy('End-to-End-Referenz'),
    'bank_category': gettext_lazy('Bankkategorie'),
}
ALIASES = {
    'account': ['Auftragskonto', 'Eigene IBAN', 'Konto'],
    'booked_on': ['Buchungstag', 'Buchungsdatum', 'Buchung', 'Booking date', 'Date', 'Datum'],
    'valued_on': ['Valutadatum', 'Valuta', 'Wertstellung', 'Value date'],
    'amount': ['Betrag', 'Amount', 'Umsatz', 'Betrag in EUR', 'Betrag (EUR)'],
    'credit': ['Haben', 'Gutschrift', 'Credit'], 'debit': ['Soll', 'Belastung', 'Debit'],
    'currency': ['Waehrung', 'Währung', 'Currency'],
    'name': ['Beguenstigter/Zahlungspflichtiger', 'Begünstigter/Zahlungspflichtiger', 'Zahlungspartner', 'Empfänger', 'Auftraggeber', 'Name'],
    'iban': ['Kontonummer/IBAN', 'IBAN', 'IBAN Zahlungspartner'],
    'memo': ['Verwendungszweck', 'Zahlungsgrund', 'Beschreibung', 'Description'],
    'text': ['Buchungstext', 'Buchungsart'], 'creditor_id': ['Glaeubiger ID', 'Gläubiger-ID'],
    'mandate': ['Mandatsreferenz'], 'reference': ['Bankreferenz', 'Umsatzreferenz'],
    'end_to_end': ['Kundenreferenz (End-to-End)', 'End-to-End-Referenz'], 'bank_category': ['Kategorie'],
}


def normal_header(value):
    value = value.lower().replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue').replace('ß', 'ss')
    return ''.join(c for c in unicodedata.normalize('NFKD', value) if c.isalnum())


def iban(value): return re.sub(r'\s+', '', value).upper()


def money(value, decimal=','):
    value = value.strip().replace('\u00a0', '').replace(' ', '')
    pattern = r'[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d{1,2})?' if decimal == ',' else r'[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?'
    if not re.fullmatch(pattern, value):
        raise ValidationError(gettext('Ungültiger Betrag. Bitte Dezimaltrennzeichen und Spaltenzuordnung prüfen.'))
    if decimal == ',': value = value.replace('.', '').replace(',', '.')
    else: value = value.replace(',', '')
    if not re.fullmatch(r'[+-]?\d+(?:\.\d{1,2})?', value):
        raise ValidationError(gettext('Ungültiger Betrag. Bitte Dezimaltrennzeichen und Spaltenzuordnung prüfen.'))
    try: result = Decimal(value)
    except InvalidOperation: raise ValidationError(gettext('Ungültiger Betrag.'))
    if abs(result) >= Decimal('1000000000000'): raise ValidationError(gettext('Der Betrag ist zu groß.'))
    return result.quantize(Decimal('0.01'))


def date(value, optional=False):
    if not value.strip() and optional: return None
    # %y uses a fixed window: 00–68 -> 2000–2068, 69–99 -> 1969–1999.
    for pattern in ('%d.%m.%Y', '%Y-%m-%d', '%d/%m/%Y', '%d.%m.%y'):
        try: return datetime.strptime(value.strip(), pattern).date().isoformat()
        except ValueError: pass
    raise ValidationError(gettext('Ungültiges Datum. Unterstützt werden TT.MM.JJJJ, TT.MM.JJ, JJJJ-MM-TT und TT/MM/JJJJ.'))


def read_csv(raw):
    try: text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        try: text = raw.decode('cp1252')
        except UnicodeDecodeError: raise ValidationError(gettext('Die CSV-Zeichenkodierung wird nicht unterstützt.'))
    if '\x00' in text: raise ValidationError(gettext('Bitte eine CSV- oder CAMT-XML-Datei hochladen.'))
    # Ignore optional Excel delimiter hint. Sniff separators only, never numeric conventions.
    delimiter = None
    lines = text.splitlines()
    if lines and re.fullmatch(r'sep=[;,\t]', lines[0], re.I):
        delimiter, text = lines[0][4:], '\n'.join(lines[1:])
    if not delimiter:
        try: delimiter = csv.Sniffer().sniff(text[:32768], delimiters=';,\t').delimiter
        except csv.Error: delimiter = ';'
    try:
        reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
        headers = next(reader)
        if not headers or len(headers) > 80: raise ValidationError(gettext('Die CSV benötigt eine Kopfzeile mit höchstens 80 Spalten.'))
        rows, row_numbers = [], []
        for row in reader:
            if not any(cell.strip() for cell in row): continue
            if len(row) != len(headers): raise ValidationError(gettext('CSV-Zeilen haben unterschiedlich viele Spalten.'))
            if any(len(cell) > 12000 for cell in row): raise ValidationError(gettext('Ein CSV-Feld ist zu lang.'))
            rows.append(row)
            row_numbers.append(reader.line_num)
            if len(rows) > MAX_ROWS: raise ValidationError(gettext('Pro Import sind höchstens 10.000 Buchungen möglich.'))
    except (csv.Error, StopIteration): raise ValidationError(gettext('Die CSV-Datei ist leer oder fehlerhaft.'))
    if not rows: raise ValidationError(gettext('Die CSV enthält keine Buchungen.'))
    return {'headers': headers, 'rows': rows, 'row_numbers': row_numbers, 'delimiter': delimiter}


def suggest_mapping(headers, profile=None):
    mapped = {}
    for field, aliases in ALIASES.items():
        candidates = [i for i, header in enumerate(headers) if normal_header(header) in {normal_header(a) for a in [*aliases, str(FIELDS[field])]}]
        saved = (profile or {}).get('mapping', {}).get(field)
        if saved and headers.count(saved) == 1: mapped[field] = str(headers.index(saved))
        elif len(candidates) == 1: mapped[field] = str(candidates[0])
    return mapped


def parse_csv(data, mapping, account, decimal=','):
    result = []
    row_numbers = data.get('row_numbers') or list(range(2, len(data['rows']) + 2))
    for offset, row in enumerate(data['rows']):
        index = row_numbers[offset]
        def get(key): return row[int(mapping[key])].strip() if mapping.get(key, '') != '' else ''
        try:
            own = iban(get('account'))
            if own and own != account.iban: raise ValidationError(gettext('Das Auftragskonto stimmt nicht mit dem ausgewählten Vereinskonto überein.'))
            currency = (get('currency') or account.currency).upper()
            if currency != account.currency: raise ValidationError(gettext('Die Währung stimmt nicht mit dem Vereinskonto überein.'))
            if mapping.get('amount', '') != '': amount = money(get('amount'), decimal)
            else:
                credit, debit = get('credit'), get('debit')
                c, d = money(credit or '0', decimal), money(debit or '0', decimal)
                if c < 0 or d < 0 or (c and d): raise ValidationError(gettext('Soll und Haben müssen positive Beträge enthalten; nur eine Seite darf belegt sein.'))
                amount = c - d
            result.append({
                'booked_on': date(get('booked_on')), 'valued_on': date(get('valued_on'), optional=True),
                'amount': str(amount), 'currency': currency, 'name': get('name'), 'iban': iban(get('iban')),
                'memo': get('memo'), 'text': get('text'), 'creditor_id': get('creditor_id'),
                'mandate': get('mandate'), 'reference': get('reference'), 'end_to_end': get('end_to_end'),
                'bank_category': get('bank_category'), 'source_row': index,
            })
        except ValidationError as exc:
            raise ValidationError(gettext('CSV-Zeile %(row)s: %(error)s') % {'row': index, 'error': exc.messages[0]})
    return result


def parse_camt(raw, account):
    try: root = ElementTree.fromstring(raw, forbid_dtd=True)
    except (ElementTree.ParseError, DefusedXmlException): raise ValidationError(gettext('Ungültiges oder unsicheres XML. DTDs und externe Entitäten sind nicht erlaubt.'))
    namespaces = {f'urn:iso:std:iso:20022:tech:xsd:camt.053.001.{v}': v for v in ('02', '08')}
    namespace = root.tag.split('}')[0].lstrip('{')
    if namespace not in namespaces or root.tag != '{' + namespace + '}Document':
        raise ValidationError(gettext('Unterstützt werden CAMT.053 V2 und V8 für gebuchte Umsätze. Bitte dieses XML-Exportformat wählen.'))
    ns = {'s': namespace}
    def find(node, path): return node.find('/'.join('s:' + p for p in path.split('/')), ns)
    def findall(node, path): return node.findall('/'.join('s:' + p for p in path.split('/')), ns)
    def text(node, path):
        item = find(node, path)
        return (item.text or '').strip() if item is not None else ''
    def signed(node):
        amount_node = find(node, 'Amt')
        if amount_node is None: raise ValidationError(gettext('CAMT-Betrag fehlt.'))
        if amount_node.get('Ccy') != account.currency: raise ValidationError(gettext('CAMT enthält eine abweichende Währung.'))
        amount = money(amount_node.text or '', '.')
        if amount < 0: raise ValidationError(gettext('CAMT-Beträge müssen ohne Vorzeichen angegeben sein.'))
        direction = text(node, 'CdtDbtInd')
        if direction not in ('CRDT', 'DBIT'): raise ValidationError(gettext('CAMT enthält keine eindeutige Soll-/Haben-Kennzeichnung.'))
        return amount if direction == 'CRDT' else -amount
    statements = findall(root, 'BkToCstmrStmt/Stmt')
    if not statements: raise ValidationError(gettext('CAMT enthält keinen Kontoauszug.'))
    result, balances = [], []
    for statement in statements:
        if iban(text(statement, 'Acct/Id/IBAN')) != account.iban:
            raise ValidationError(gettext('CAMT enthält ein anderes Konto. Bitte jedes Vereinskonto getrennt importieren.'))
        for balance in findall(statement, 'Bal'):
            code = text(balance, 'Tp/CdOrPrtry/Cd')
            if code in ('OPBD', 'CLBD'):
                balances.append({'type': code, 'date': date(text(balance, 'Dt/Dt') or text(balance, 'Dt/DtTm')[:10]), 'amount': str(signed(balance))})
        for entry in findall(statement, 'Ntry'):
            status = text(entry, 'Sts/Cd') or text(entry, 'Sts')
            if status != 'BOOK': raise ValidationError(gettext('CAMT enthält nicht gebuchte Umsätze. Bitte den Export „gebuchte Umsätze“ verwenden.'))
            total = signed(entry)
            booking = date(text(entry, 'BookgDt/Dt') or text(entry, 'BookgDt/DtTm')[:10])
            value = date(text(entry, 'ValDt/Dt') or text(entry, 'ValDt/DtTm')[:10], optional=True)
            details = findall(entry, 'NtryDtls/TxDtls')
            parts = []
            for detail in details or [entry]:
                amount_node = find(detail, 'AmtDtls/TxAmt/Amt')
                if amount_node is None: amount_node = find(detail, 'Amt')
                if len(details) > 1 and amount_node is None:
                    raise ValidationError(gettext('Ein CAMT-Sammler enthält keine eindeutigen Einzelbeträge. Bitte einen aufgelösten Export verwenden.'))
                amount = total
                if amount_node is not None:
                    if amount_node.get('Ccy') != account.currency: raise ValidationError(gettext('CAMT-Einzelbetrag enthält eine abweichende Währung.'))
                    amount = money(amount_node.text or '', '.')
                    if amount < 0: raise ValidationError(gettext('CAMT-Einzelbetrag ist negativ.'))
                    direction = text(detail, 'CdtDbtInd') or text(entry, 'CdtDbtInd')
                    if direction not in ('CRDT', 'DBIT'): raise ValidationError(gettext('CAMT-Soll-/Haben-Kennzeichnung ist ungültig.'))
                    if direction == 'DBIT': amount = -amount
                party = 'Cdtr' if amount < 0 else 'Dbtr'
                name = text(detail, f'RltdPties/{party}/Pty/Nm') or text(detail, f'RltdPties/{party}/Nm')
                reference = text(detail, 'Refs/AcctSvcrRef')
                if len(details) <= 1: reference = reference or text(entry, 'AcctSvcrRef') or text(entry, 'NtryRef')
                memos = [item.text or '' for item in findall(detail, 'RmtInf/Ustrd')]
                for info in findall(detail, 'RmtInf/Strd/AddtlRmtInf'): memos.append(info.text or '')
                parts.append({'booked_on': booking, 'valued_on': value, 'amount': str(amount), 'currency': account.currency,
                    'name': name, 'iban': iban(text(detail, f'RltdPties/{party}Acct/Id/IBAN')),
                    'memo': '\n'.join(memos) or text(detail, 'AddtlTxInf') or text(entry, 'AddtlNtryInf'),
                    'text': text(entry, 'BkTxCd/Prtry/Cd'),
                    'creditor_id': text(detail, 'RltdPties/Cdtr/Id/PrvtId/Othr/Id') or text(detail, 'RltdPties/Cdtr/Pty/Id/PrvtId/Othr/Id'),
                    'mandate': text(detail, 'Refs/MndtId'), 'reference': reference,
                    'end_to_end': text(detail, 'Refs/EndToEndId'), 'bank_category': '', 'source_row': len(result) + len(parts) + 1})
            if sum((Decimal(part['amount']) for part in parts), Decimal('0')) != total:
                raise ValidationError(gettext('Die Summe der CAMT-Einzelbeträge stimmt nicht mit der Bankbuchung überein.'))
            result.extend(parts)
            if len(result) > MAX_ROWS: raise ValidationError(gettext('Pro Import sind höchstens 10.000 Buchungen möglich.'))
    if not result: raise ValidationError(gettext('CAMT enthält keine gebuchten Umsätze.'))
    return {'transactions': result, 'balances': balances}, 'CAMT V' + namespaces[namespace].lstrip('0')
