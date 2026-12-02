"""Club-scoped ledger services; callers serialize writes using the club row lock."""
import hashlib
import hmac
import json
import re
from collections import Counter
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from django.db.models import Count, Sum
from django.utils import timezone
from .encryption import encrypt_finance, decrypt_finance
from .models import BankImport, BankTransaction, BankAllocation, BankRule


def encrypt_data(data): return encrypt_finance(json.dumps(data, ensure_ascii=False))
def import_data(source): return json.loads(decrypt_finance(source.encrypted_data))


def fingerprint(row):
    # Identical entries are candidates, never a unique constraint: legitimate repeats exist.
    def normal(value): return re.sub(r'\s+', ' ', value or '').strip().casefold()
    # Ignore format-specific bank text, value date and optional references. This
    # also detects CSV/CAMT overlap; all matches still require a human decision.
    values = {'booked_on': row['booked_on'], 'currency': row['currency'],
        'amount': str(Decimal(row['amount']).quantize(Decimal('0.01'))),
        'party': normal(row.get('iban') or row.get('creditor_id') or row.get('name')),
        'memo': normal(row.get('memo'))}
    content = json.dumps(values, sort_keys=True, ensure_ascii=False).encode()
    return hmac.new(settings.SECRET_KEY.encode(), b'bank-fingerprint:v1:' + content, hashlib.sha256).hexdigest()


def preview_rows(source):
    rows = import_data(source)['transactions']
    keys = [fingerprint(row) for row in rows]
    existing = Counter(dict(BankTransaction.objects.filter(club=source.club, account=source.account, fingerprint__in=set(keys))
        .values('fingerprint').annotate(count=Count('id'))
        .values_list('fingerprint', 'count')))
    seen = Counter()
    output = []
    rules = [(rule, json.loads(decrypt_finance(rule.encrypted_conditions))) for rule in
        BankRule.objects.filter(club=source.club, account=source.account, active=True).select_related('category')]
    for index, (row, key) in enumerate(zip(rows, keys)):
        duplicate = seen[key] < existing[key]
        seen[key] += 1
        output.append({**row, 'index': index, 'fingerprint': key, 'duplicate': duplicate,
            'same_file_repeat': seen[key] > 1, 'suggestion': rule_suggestion(source.account, row, rules)})
    return output


def rule_suggestion(account, row, rules=None):
    matches = []
    if rules is None:
        rules = [(rule, json.loads(decrypt_finance(rule.encrypted_conditions))) for rule in
            BankRule.objects.filter(club=account.club, account=account, active=True).select_related('category')]
    for rule, conditions in rules:
        if conditions.get('direction') != ('debit' if Decimal(row['amount']) < 0 else 'credit'): continue
        if not any(conditions.get(key) for key in ('iban', 'creditor_id')): continue
        if any(conditions.get(key) and conditions[key] != row.get(key, '') for key in ('iban', 'creditor_id')): continue
        if conditions.get('contains') and conditions['contains'].casefold() not in (row.get('memo', '') + ' ' + row.get('text', '')).casefold(): continue
        matches.append(rule)
    if len({rule.category_id for rule in matches}) == 1:
        return {'category': matches[0].category, 'reason': gettext('Passende Regel für IBAN/Gläubiger-ID, Zahlungsrichtung und optionalen Buchungstext.')}
    if matches: return {'category': None, 'reason': gettext('Mehrere Regeln schlagen unterschiedliche Kategorien vor. Bitte manuell zuordnen.')}
    return None


def confirm_import(source, decisions):
    if source.state != 'draft': raise ValidationError(gettext('Diese Datei wurde bereits importiert.'))
    rows = preview_rows(source)
    for row in rows:
        if row['duplicate'] and decisions.get(str(row['index'])) not in ('keep', 'skip'):
            raise ValidationError(gettext('Bitte für jede mögliche Dublette ausdrücklich übernehmen oder überspringen auswählen.'))
    created, skipped = 0, 0
    for row in rows:
        if row['duplicate'] and decisions[str(row['index'])] == 'skip':
            skipped += 1
            continue
        details = {key: row.get(key, '') for key in ('name', 'iban', 'memo', 'text', 'creditor_id', 'mandate', 'reference', 'end_to_end', 'bank_category')}
        BankTransaction.objects.create(club=source.club, account=source.account, source=source,
            source_row=row['source_row'], booked_on=row['booked_on'], valued_on=row['valued_on'],
            amount=Decimal(row['amount']), currency=row['currency'], fingerprint=row['fingerprint'], encrypted_details=encrypt_data(details))
        created += 1
    source.state, source.imported_at = 'imported', timezone.now()
    source.imported_count, source.skipped_count = created, skipped
    source.save(update_fields=['state', 'imported_at', 'imported_count', 'skipped_count', 'updated_at'])
    return created, skipped


def allocate(entry, allocations):
    if not allocations: raise ValidationError(gettext('Bitte mindestens eine Kategorie zuordnen.'))
    if any(category.club_id != entry.club_id for category, amount in allocations): raise ValidationError(gettext('Die Kategorie gehört zu einem anderen Verein.'))
    if sum((amount for category, amount in allocations), Decimal('0')) != entry.amount:
        raise ValidationError(gettext('Die Teilbeträge müssen zusammen genau dem Bankbetrag entsprechen.'))
    zero_entry = entry.amount == 0 and len(allocations) == 1 and allocations[0][1] == 0
    if not zero_entry and any(not amount or (amount > 0) != (entry.amount > 0) for category, amount in allocations):
        raise ValidationError(gettext('Teilbeträge müssen die gleiche Zahlungsrichtung wie die Bankbuchung haben und dürfen nicht null sein.'))
    entry.allocations.all().delete()
    BankAllocation.objects.bulk_create([BankAllocation(club=entry.club, transaction=entry, category=category, amount=amount) for category, amount in allocations])


def year_summary(account, year, balance=None):
    entries = BankTransaction.objects.filter(club=account.club, account=account, booked_on__year=year)
    incoming = entries.filter(amount__gt=0).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    outgoing = -(entries.filter(amount__lt=0).aggregate(total=Sum('amount'))['total'] or Decimal('0'))
    categories = BankAllocation.objects.filter(club=account.club, transaction__in=entries).values('category__name', 'category__is_transfer').annotate(total=Sum('amount')).order_by('category__name')
    expected = balance.opening_balance + incoming - outgoing if balance else None
    return {'incoming': incoming, 'outgoing': outgoing, 'count': entries.count(),
        'unassigned': entries.filter(allocations__isnull=True).count(), 'categories': categories,
        'expected': expected, 'difference': expected - balance.closing_balance if balance else None,
        'first': entries.order_by('booked_on').first(), 'last': entries.order_by('-booked_on').first()}
