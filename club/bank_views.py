from .sorting import render_sorted as render
from .sorting import sort_rows, BANK_COLUMNS
import base64
import hashlib
import json
from decimal import Decimal
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.utils.translation import gettext, gettext_noop
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, JsonResponse
from django.forms import formset_factory
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from urllib.parse import urlencode
from django.utils import timezone
from django.views.decorators.http import require_POST
from .finance_views import finance_required, download
from .models import Club, BankAccount, BankImport, BankCategory, BankTransaction, BankRule, BankYear
from .bank_forms import BankAccountForm, BankUploadForm, BankMappingForm, BankCategoryForm, BankAllocationForm, BankRuleForm, BankYearForm, BankQuickAllocationForm
from .bank_import import read_csv, parse_csv, parse_camt, FIELDS, MAX_BYTES
from .banking import encrypt_data, import_data, preview_rows, confirm_import, allocate, rule_suggestion, year_summary
from .encryption import encrypt_finance, decrypt_finance
from .security import audit


def lock_club(request): Club.objects.select_for_update().get(pk=request.club.pk)


@finance_required
def bank_home(request):
    return render(request, 'bank/home.html', {'title': gettext('Bankumsätze & Jahresabgleich'), 'active': 'finance',
        'accounts': BankAccount.objects.filter(club=request.club),
        'imports': BankImport.objects.filter(club=request.club).select_related('account')})


@finance_required
def bank_account_create(request):
    form = BankAccountForm(request.POST if request.method == 'POST' else None)
    if form.is_bound and form.is_valid():
        with transaction.atomic():
            lock_club(request)
            value = form.cleaned_data['iban']
            if any(account.iban == value for account in BankAccount.objects.filter(club=request.club)):
                form.add_error('iban', gettext('Dieses Vereinskonto ist bereits angelegt.'))
            else:
                account = form.save(commit=False)
                account.club, account.iban = request.club, value
                account.save()
                audit(request, gettext_noop('Vereinskonto angelegt'), account)
                return redirect('bank_account', pk=account.pk)
    return render(request, 'bank/form.html', {'title': gettext('Vereinskonto anlegen'), 'active': 'finance', 'form': form})


@finance_required
def bank_account(request, pk):
    account = get_object_or_404(BankAccount, club=request.club, pk=pk)
    entries = account.transactions.filter(club=request.club).prefetch_related('allocations__category')
    if request.GET.get('unassigned') == '1': entries = entries.filter(allocations__isnull=True)
    year = request.GET.get('year', '')
    if year:
        try:
            year = int(year)
            if not 1900 <= year <= 9999: raise ValueError
        except ValueError: raise Http404
        entries = entries.filter(booked_on__year=year)
    entries = sort_rows(request, entries, BANK_COLUMNS)
    page = Paginator(entries, 50).get_page(request.GET.get('page'))
    for entry in page:
        parts = list(entry.allocations.all())
        entry.current_category_id = parts[0].category_id if len(parts) == 1 else None
        entry.is_split = len(parts) > 1
    return render(request, 'bank/account.html', {'title': account.name, 'active': 'finance', 'account': account,
        'page': page, 'year': year, 'categories': BankCategory.objects.filter(club=request.club),
        'current_year': timezone.localdate().year, 'unassigned': request.GET.get('unassigned') == '1',
        'rules': account.rules.filter(club=request.club).select_related('category')})


@finance_required
@require_POST
def bank_quick_allocate(request, pk):
    account = get_object_or_404(BankAccount, club=request.club, pk=pk)
    asynchronous = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    form = BankQuickAllocationForm(request.POST, account=account)
    error, changed, skipped = None, 0, 0
    if form.is_valid():
        try:
            with transaction.atomic():
                lock_club(request)
                entries = list(form.cleaned_data['transactions'].select_for_update().prefetch_related('allocations'))
                quick = request.POST.get('mode') == 'quick'
                if quick and (len(entries) != 1 or entries[0].allocations.count() > 1):
                    raise ValidationError(gettext('Aufgeteilte Buchungen bitte in der Detailansicht bearbeiten.'))
                category = form.cleaned_data['category']
                for entry in entries:
                    if not quick and entry.allocations.exists() and not form.cleaned_data['replace_existing']:
                        skipped += 1
                        continue
                    allocate(entry, [(category, entry.amount)])
                    audit(request, gettext_noop('Bankbuchung schnell zugeordnet'), entry)
                    changed += 1
            text = gettext('%(count)s Buchungen zugeordnet.') % {'count': changed} + (' ' + gettext('%(count)s bereits zugeordnete Buchungen unverändert.') % {'count': skipped} if skipped else '')
            if asynchronous:
                return JsonResponse({'message': text, 'category': {'id': str(category.pk), 'name': category.name, 'color': category.color}})
            messages.success(request, text)
        except ValidationError as exc: error = exc.messages[0]
    else: error = ' '.join(str(message) for errors in form.errors.values() for message in errors)
    if error:
        if asynchronous: return JsonResponse({'error': error}, status=400)
        messages.error(request, error)
    # Preserve only known list parameters; never redirect to a user-provided URL.
    query = {key: request.POST[key] for key in ('year', 'page', 'unassigned', 'sort', 'direction') if request.POST.get(key)}
    return redirect(reverse('bank_account', args=[account.pk]) + ('?' + urlencode(query) if query else ''))


@finance_required
def bank_upload(request, pk):
    account = get_object_or_404(BankAccount, club=request.club, pk=pk)
    form = BankUploadForm(request.POST if request.method == 'POST' else None, request.FILES if request.method == 'POST' else None)
    if form.is_bound and form.is_valid():
        raw = form.cleaned_data['file'].read(MAX_BYTES + 1)
        try:
            if not raw or len(raw) > MAX_BYTES: raise ValidationError(gettext('Die Datei ist leer oder zu groß.'))
            if raw.lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'<'):
                data, kind = parse_camt(raw, account)
            else:
                data, kind = read_csv(raw), 'CSV'
            with transaction.atomic():
                lock_club(request)
                source, created = BankImport.objects.get_or_create(club=request.club, account=account, file_hash=hashlib.sha256(raw).hexdigest(), defaults={
                    'encrypted_source': encrypt_finance(base64.b64encode(raw).decode()), 'encrypted_data': encrypt_data(data), 'format': kind, 'created_by': request.user})
                if created: audit(request, gettext_noop('Bankimport als Vorschau angelegt'), source)
                else: messages.info(request, gettext('Diese Datei ist bereits hinterlegt. Es wird kein zweiter Import angelegt.'))
            return redirect('bank_import', pk=source.pk)
        except ValidationError as exc: form.add_error('file', exc)
    return render(request, 'bank/form.html', {'title': gettext('Bankexport hochladen'), 'active': 'finance', 'form': form, 'account': account,
        'intro': gettext('Wähle möglichst XML (CAMT V8 – gebuchte Umsätze). CSV-CAMT V2/V8 und CSV-MT940 lassen sich über die Spaltenzuordnung importieren. Text-MT940 wird noch nicht unterstützt.')})


@finance_required
def bank_import(request, pk):
    source = get_object_or_404(BankImport.objects.select_related('account'), club=request.club, pk=pk)
    data = import_data(source)
    form = None
    if source.state == 'draft' and source.format == 'CSV':
        mapping_post = request.method == 'POST' and request.POST.get('action') == 'mapping'
        form = BankMappingForm(request.POST if mapping_post else None, headers=data['headers'], profile=source.account.csv_profile)
        if mapping_post and form.is_valid():
            try:
                mapping = {key: form.cleaned_data[key] for key in FIELDS}
                rows = parse_csv(data, mapping, source.account, form.cleaned_data['decimal'])
                with transaction.atomic():
                    lock_club(request)
                    source = BankImport.objects.select_for_update().get(club=request.club, pk=pk)
                    if source.state != 'draft': raise ValidationError(gettext('Diese Datei wurde bereits importiert.'))
                    data = import_data(source)
                    data.update(transactions=rows, mapping=mapping, decimal=form.cleaned_data['decimal'])
                    source.encrypted_data = encrypt_data(data)
                    source.save(update_fields=['encrypted_data', 'updated_at'])
                    source.account.csv_profile = {'mapping': {key: data['headers'][int(value)] for key, value in mapping.items() if value != ''}, 'decimal': data['decimal']}
                    source.account.save(update_fields=['csv_profile', 'updated_at'])
                    audit(request, gettext_noop('Bankimport-Spaltenzuordnung bestätigt'), source)
                return redirect('bank_import', pk=source.pk)
            except ValidationError as exc: form.add_error(None, exc)
        if data.get('mapping') and not mapping_post:
            form = BankMappingForm(headers=data['headers'], profile={'mapping': {key: data['headers'][int(value)] for key, value in data['mapping'].items() if value != ''}, 'decimal': data['decimal']})
    rows = preview_rows(source) if 'transactions' in data and source.state == 'draft' else []
    error = None
    if request.method == 'POST' and request.POST.get('action') == 'confirm':
        try:
            if request.POST.get('confirm') != 'yes': raise ValidationError(gettext('Bitte die Übernahme der Vorschau bestätigen.'))
            with transaction.atomic():
                lock_club(request)
                source = get_object_or_404(BankImport.objects.select_for_update(), club=request.club, pk=pk)
                if 'transactions' not in import_data(source): raise ValidationError(gettext('Bitte zuerst die CSV-Spaltenzuordnung bestätigen.'))
                if request.POST.get('revision') != hashlib.sha256(bytes(source.encrypted_data)).hexdigest():
                    raise ValidationError(gettext('Die Vorschau wurde inzwischen geändert. Bitte erneut prüfen und bestätigen.'))
                count, skipped = confirm_import(source, {key[10:]: value for key, value in request.POST.items() if key.startswith('duplicate_')})
                audit(request, gettext_noop('Bankumsätze importiert'), source)
            messages.success(request, gettext('%(count)s Buchungen importiert; %(skipped)s mögliche Dubletten übersprungen.') % {'count': count, 'skipped': skipped})
            return redirect('bank_account', pk=source.account_id)
        except ValidationError as exc: error = exc.messages[0]
    return render(request, 'bank/import.html', {'title': gettext('Bankimport prüfen'), 'active': 'finance', 'source': source,
        'account': source.account, 'form': form, 'sample': data.get('rows', [])[:3], 'headers': data.get('headers', []),
        'rows': rows, 'count': len(rows), 'duplicates': [row for row in rows if row['duplicate']],
        'balances': data.get('balances', []), 'error': error,
        'revision': hashlib.sha256(bytes(source.encrypted_data)).hexdigest()})


@finance_required
def bank_source_download(request, pk):
    source = get_object_or_404(BankImport, club=request.club, pk=pk)
    audit(request, gettext_noop('Original-Bankexport heruntergeladen'), source)
    extension = 'csv' if source.format == 'CSV' else 'xml'
    return download(base64.b64decode(decrypt_finance(source.encrypted_source)), 'application/octet-stream', f'bankexport-{source.pk}.{extension}')


@finance_required
def bank_categories(request, pk=None):
    obj = get_object_or_404(BankCategory, club=request.club, pk=pk) if pk else None
    form = BankCategoryForm(request.POST if request.method == 'POST' else None, instance=obj)
    if form.is_bound and form.is_valid():
        with transaction.atomic():
            lock_club(request)
            if BankCategory.objects.filter(club=request.club, name=form.cleaned_data['name']).exclude(pk=obj.pk if obj else None).exists():
                form.add_error('name', gettext('Diese Kategorie existiert bereits.'))
            else:
                category = form.save(commit=False)
                category.club = request.club
                category.save()
                audit(request, gettext_noop('Bankkategorie geändert') if obj else gettext_noop('Bankkategorie angelegt'), category)
                return redirect('bank_categories')
    return render(request, 'bank/categories.html', {'title': gettext('Bankkategorien'), 'active': 'finance', 'form': form, 'editing': obj, 'categories': BankCategory.objects.filter(club=request.club)})


@finance_required
def bank_transaction(request, pk):
    entry = get_object_or_404(BankTransaction.objects.select_related('account'), club=request.club, pk=pk)
    details = entry.details
    suggestion = rule_suggestion(entry.account, {**details, 'amount': str(entry.amount)})
    initial = [{'category': part.category_id, 'amount': part.amount} for part in entry.allocations.filter(club=request.club)]
    if not initial: initial = [{'category': suggestion['category'].pk if suggestion and suggestion['category'] else None, 'amount': entry.amount}]
    AllocationSet = formset_factory(BankAllocationForm, extra=1, can_delete=True, max_num=20, validate_max=True, absolute_max=20)
    formset = AllocationSet(request.POST if request.method == 'POST' else None, initial=initial, form_kwargs={'club': request.club})
    rule_form = BankRuleForm(request.POST if request.method == 'POST' else None)
    error = None
    if request.method == 'POST' and formset.is_valid() and rule_form.is_valid():
        try:
            parts = [(form.cleaned_data['category'], form.cleaned_data['amount']) for form in formset if form.cleaned_data and not form.cleaned_data.get('DELETE')]
            remember = rule_form.cleaned_data['remember']
            if remember and (len(parts) != 1 or not (details.get('iban') or details.get('creditor_id'))):
                raise ValidationError(gettext('Eine Regel benötigt genau eine Kategorie und eine IBAN oder Gläubiger-ID des Zahlungspartners.'))
            contains = rule_form.cleaned_data['contains']
            if remember and contains and contains.casefold() not in (details.get('memo', '') + ' ' + details.get('text', '')).casefold():
                raise ValidationError(gettext('Der zusätzliche Regeltext muss in dieser Buchung vorkommen.'))
            with transaction.atomic():
                lock_club(request)
                entry = BankTransaction.objects.select_for_update().get(club=request.club, pk=pk)
                allocate(entry, parts)
                if remember:
                    BankRule.objects.create(club=request.club, account=entry.account, category=parts[0][0], created_by=request.user,
                        encrypted_conditions=encrypt_data({'iban': details.get('iban', ''), 'creditor_id': details.get('creditor_id', ''),
                            'direction': 'debit' if entry.amount < 0 else 'credit', 'contains': contains}))
                audit(request, gettext_noop('Bankbuchung zugeordnet und Regel angelegt') if remember else gettext_noop('Bankbuchung zugeordnet'), entry)
            messages.success(request, gettext('Zuordnung gespeichert.'))
            return redirect('bank_transaction', pk=entry.pk)
        except ValidationError as exc: error = exc.messages[0]
    return render(request, 'bank/transaction.html', {'title': gettext('Bankbuchung zuordnen'), 'active': 'finance', 'entry': entry, 'account': entry.account,
        'details': details, 'formset': formset, 'rule_form': rule_form, 'suggestion': suggestion, 'error': error})


@finance_required
@require_POST
def bank_rule_toggle(request, pk):
    with transaction.atomic():
        lock_club(request)
        rule = get_object_or_404(BankRule.objects.select_for_update(), club=request.club, pk=pk)
        rule.active = not rule.active
        rule.save(update_fields=['active', 'updated_at'])
        audit(request, gettext_noop('Bank-Zuordnungsregel aktiviert') if rule.active else gettext_noop('Bank-Zuordnungsregel deaktiviert'), rule)
    return redirect('bank_account', pk=rule.account_id)


@finance_required
def bank_year(request, pk, year):
    if not 1900 <= year <= 9999: raise Http404
    account = get_object_or_404(BankAccount, club=request.club, pk=pk)
    balance = BankYear.objects.filter(club=request.club, account=account, year=year).first()
    form = BankYearForm(request.POST if request.method == 'POST' else None, instance=balance,
        initial={'note': decrypt_finance(balance.encrypted_note) if balance else ''})
    if form.is_bound and form.is_valid():
        with transaction.atomic():
            lock_club(request)
            saved, _ = BankYear.objects.update_or_create(club=request.club, account=account, year=year,
                defaults={'opening_balance': form.cleaned_data['opening_balance'], 'closing_balance': form.cleaned_data['closing_balance'], 'encrypted_note': encrypt_finance(form.cleaned_data['note'])})
            audit(request, gettext_noop('Bestände für Bank-Jahresabgleich erfasst'), saved)
        return redirect('bank_year', pk=account.pk, year=year)
    return render(request, 'bank/year.html', {'title': gettext('Jahresabgleich %(year)s') % {'year': year}, 'active': 'finance', 'account': account,
        'year': year, 'form': form, 'balance': balance, 'summary': year_summary(account, year, balance)})
