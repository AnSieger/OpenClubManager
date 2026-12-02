import base64
import hashlib
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from .models import Club, Access, BankAccount, BankImport, BankCategory, BankTransaction, BankAllocation, BankRule, BankYear, Payment, Audit
from .bank_import import read_csv, suggest_mapping, parse_csv, parse_camt, money
from .banking import encrypt_data, preview_rows, confirm_import, allocate, rule_suggestion, year_summary, import_data
from .encryption import decrypt_finance, encrypt_finance

OWN_IBAN = 'DE89370400440532013000'
OTHER_IBAN = 'DE12500105170648489890'
CSV = ('Auftragskonto;Buchungstag;Valutadatum;Buchungstext;Verwendungszweck;Glaeubiger ID;Mandatsreferenz;Kundenreferenz (End-to-End);Sammlerreferenz;Lastschrift Ursprungsbetrag;Auslagenersatz Ruecklastschrift;Beguenstigter/Zahlungspflichtiger;Kontonummer/IBAN;BIC (SWIFT-Code);Betrag;Waehrung;Info;Kategorie\n'
    f'{OWN_IBAN};02.01.2026;03.01.2026;LASTSCHRIFT;Strom Januar;DE98ZZZ09999999999;M1;NOTPROVIDED;;;;Stadtwerke Beispiel;{OTHER_IBAN};;-120,00;EUR;;Energie\n').encode()


def camt(version='08', details='', amount='120.00', status=None, direction='DBIT', own=OWN_IBAN):
    status = status or ('<Cd>BOOK</Cd>' if version == '08' else 'BOOK')
    return f'''<?xml version="1.0" encoding="UTF-8"?>
    <Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.{version}"><BkToCstmrStmt><Stmt><Id>S1</Id>
    <Acct><Id><IBAN>{own}</IBAN></Id><Ccy>EUR</Ccy></Acct>
    <Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">1000.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-01-01</Dt></Dt></Bal>
    <Ntry><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>{direction}</CdtDbtInd><Sts>{status}</Sts><BookgDt><Dt>2026-01-02</Dt></BookgDt><ValDt><Dt>2026-01-03</Dt></ValDt><AcctSvcrRef>BANK-REF-1</AcctSvcrRef>
    {('<NtryDtls>' + details + '</NtryDtls>') if details else '<AddtlNtryInf>Strom Januar</AddtlNtryInf>'}
    </Ntry></Stmt></BkToCstmrStmt></Document>'''.encode()


def detail(amount='120.00', version='08', name='Stadtwerke Beispiel', memo='Strom Januar'):
    party = f'<Pty><Nm>{name}</Nm><Id><PrvtId><Othr><Id>DE98ZZZ09999999999</Id></Othr></PrvtId></Id></Pty>' if version == '08' else f'<Nm>{name}</Nm><Id><PrvtId><Othr><Id>DE98ZZZ09999999999</Id></Othr></PrvtId></Id>'
    return f'<TxDtls><Refs><EndToEndId>NOTPROVIDED</EndToEndId><MndtId>M1</MndtId></Refs><AmtDtls><TxAmt><Amt Ccy="EUR">{amount}</Amt></TxAmt></AmtDtls><RltdPties><Cdtr>{party}</Cdtr><CdtrAcct><Id><IBAN>{OTHER_IBAN}</IBAN></Id></CdtrAcct></RltdPties><RmtInf><Ustrd>{memo}</Ustrd></RmtInf></TxDtls>'


@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class BankingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Förderverein Test')
        cls.other = Club.objects.create(name='Anderer Verein')
        cls.users = {}
        for role in ('admin', 'board', 'treasurer', 'member', 'secretary', 'trainer'):
            user = get_user_model().objects.create_user(username='bank-' + role)
            Access.objects.create(club=cls.club, user=user, role=role)
            cls.users[role] = user
        cls.account = BankAccount(club=cls.club, name='Vereinskonto')
        cls.account.iban = OWN_IBAN
        cls.account.save()
        cls.foreign = BankAccount(club=cls.other, name='Fremdkonto')
        cls.foreign.iban = OTHER_IBAN
        cls.foreign.save()
        cls.category = BankCategory.objects.create(club=cls.club, name='Strom')
        cls.water = BankCategory.objects.create(club=cls.club, name='Wasser')
        cls.foreign_category = BankCategory.objects.create(club=cls.other, name='Privat')

    def setUp(self): self.client.force_login(self.users['treasurer'])

    def source(self, rows=None, account=None, digest=None):
        account = account or self.account
        if rows is None:
            data = read_csv(CSV)
            rows = parse_csv(data, suggest_mapping(data['headers']), account)
        return BankImport.objects.create(club=account.club, account=account, file_hash=digest or hashlib.sha256(str(BankImport.objects.count()).encode()).hexdigest(),
            format='CAMT V8', encrypted_source=encrypt_finance(base64.b64encode(CSV).decode()), encrypted_data=encrypt_data({'transactions': rows}))

    def imported_entry(self):
        source = self.source()
        confirm_import(source, {})
        return source.transactions.get()

    def upload(self, content=CSV, account=None):
        return self.client.post(reverse('bank_upload', args=[(account or self.account).pk]), {'file': SimpleUploadedFile('export.csv', content)})

    def test_bank_labels_feedback_and_validation_follow_browser_language(self):
        headers = {'HTTP_ACCEPT_LANGUAGE': 'en-US'}
        page = self.client.get(reverse('bank_account', args=[self.account.pk]), **headers)
        self.assertContains(page, 'Unassigned transactions only')
        self.assertContains(page, 'data-saving="Saving assignment …"')
        self.assertContains(page, 'data-label="__COUNT__ selected"')
        self.assertContains(page, self.category.name)
        error = self.client.post(reverse('bank_account_create'),
            {'name': 'Sample', 'iban': OWN_IBAN, 'currency': '12'}, **headers)
        self.assertContains(error, 'Enter a three-letter currency code, such as EUR.')

    def test_csv_sparkasse_headers_and_exact_amount(self):
        data = read_csv(CSV)
        mapped = suggest_mapping(data['headers'])
        rows = parse_csv(data, mapped, self.account)
        self.assertEqual(rows[0]['amount'], '-120.00')
        self.assertEqual(rows[0]['iban'], OTHER_IBAN)
        self.assertEqual(rows[0]['booked_on'], '2026-01-02')
        self.assertEqual(rows[0]['valued_on'], '2026-01-03')
        self.assertEqual(rows[0]['bank_category'], 'Energie')
        self.assertEqual(len(mapped), 13)

    def test_csv_short_year_booking_and_value_dates_in_mapping_preview(self):
        raw = CSV.replace(b'02.01.2026;03.01.2026', b'30.09.26;01.10.26')
        self.assertEqual(self.upload(raw).status_code, 302)
        source = BankImport.objects.get()
        mapping = suggest_mapping(read_csv(raw)['headers'])
        self.assertEqual(self.client.post(reverse('bank_import', args=[source.pk]),
            {**mapping, 'action': 'mapping', 'decimal': ','}).status_code, 302)
        source.refresh_from_db()
        row = import_data(source)['transactions'][0]
        self.assertEqual(row['booked_on'], '2026-09-30')
        self.assertEqual(row['valued_on'], '2026-10-01')
        self.assertContains(self.client.get(reverse('bank_import', args=[source.pk])), '2026-09-30')
        for short, expected in [('07.10.26', '2026-10-07'), ('29.02.24', '2024-02-29'),
                                ('31.12.68', '2068-12-31'), ('01.01.69', '1969-01-01')]:
            data = read_csv(CSV.replace(b'02.01.2026', short.encode()))
            self.assertEqual(parse_csv(data, suggest_mapping(data['headers']), self.account)[0]['booked_on'], expected)
        for invalid in ('31.02.26', '29.02.25'):
            data = read_csv(CSV.replace(b'02.01.2026', invalid.encode()))
            with self.assertRaises(ValidationError): parse_csv(data, suggest_mapping(data['headers']), self.account)

    def test_csv_encoding_decimal_and_separate_credit_debit(self):
        raw = 'sep=;\nBuchungsdatum;Soll;Haben;Beschreibung\n02.01.2026;1.234,56;;Überweisung\n03.01.2026;;25,00;Spende\n'.encode('cp1252')
        data = read_csv(raw)
        rows = parse_csv(data, suggest_mapping(data['headers']), self.account)
        self.assertEqual([r['amount'] for r in rows], ['-1234.56', '25.00'])
        self.assertEqual(money('1,234.56', '.'), Decimal('1234.56'))
        self.assertEqual(money('-0,10'), Decimal('-0.10'))
        for value in ('NaN', '1e5', '1,001', 'inf', '1,2,3'):
            with self.assertRaises(ValidationError): money(value)

    def test_csv_invalid_account_currency_dates_or_shape_rejected(self):
        for raw in (CSV.replace(OWN_IBAN.encode(), OTHER_IBAN.encode()), CSV.replace(b';EUR;', b';USD;'),
                    CSV.replace(b'02.01.2026', b'31.02.2026'), CSV + b'bad;row\n'):
            with self.subTest(raw=raw[-40:]):
                with self.assertRaises(ValidationError):
                    data = read_csv(raw)
                    parse_csv(data, suggest_mapping(data['headers']), self.account)

    def test_camt_v2_and_v8_counterparty_and_balances(self):
        for version in ('02', '08'):
            data, kind = parse_camt(camt(version, detail(version=version)), self.account)
            row = data['transactions'][0]
            self.assertEqual(kind, 'CAMT V' + version.lstrip('0'))
            self.assertEqual(row['amount'], '-120.00')
            self.assertEqual(row['name'], 'Stadtwerke Beispiel')
            self.assertEqual(row['iban'], OTHER_IBAN)
            self.assertEqual(row['creditor_id'], 'DE98ZZZ09999999999')
            self.assertEqual(row['reference'], 'BANK-REF-1')
            self.assertEqual(data['balances'][0]['amount'], '1000.00')

    def test_camt_batch_splits_only_with_matching_totals(self):
        data, _ = parse_camt(camt(details=detail('80.00') + detail('40.00', memo='Wasser')), self.account)
        self.assertEqual([row['amount'] for row in data['transactions']], ['-80.00', '-40.00'])
        self.assertEqual([row['source_row'] for row in data['transactions']], [1, 2])
        self.assertEqual(data['transactions'][0]['reference'], '')
        with self.assertRaises(ValidationError): parse_camt(camt(details=detail('80.00') + detail('30.00')), self.account)
        with self.assertRaises(ValidationError): parse_camt(camt(details='<TxDtls/><TxDtls/>'), self.account)

    def test_camt_unsafe_pending_foreign_currency_and_wrong_version_rejected(self):
        unsafe = b'<!DOCTYPE Document [<!ENTITY x SYSTEM "file:///etc/passwd">]>' + camt().split(b'?>', 1)[1]
        for raw in (unsafe, camt(status='<Cd>PDNG</Cd>'), camt(own=OTHER_IBAN), camt().replace(b'EUR', b'USD'), camt('09'), camt().replace(b'DBIT', b'WHAT')):
            with self.assertRaises(ValidationError): parse_camt(raw, self.account)

    def test_camt_credit_uses_debtor_and_does_not_double_invert_reversal(self):
        raw = camt(details=detail().replace('Cdtr', 'Dbtr'), direction='CRDT').replace(b'<Sts>', b'<RvslInd>true</RvslInd><Sts>')
        data, _ = parse_camt(raw, self.account)
        self.assertEqual(data['transactions'][0]['amount'], '120.00')
        self.assertEqual(data['transactions'][0]['name'], 'Stadtwerke Beispiel')

    def test_all_banking_pages_allowed_and_unauthorized_denied(self):
        entry = self.imported_entry()
        paths = [reverse('bank_home'), reverse('bank_account_create'), reverse('bank_categories'),
                 reverse('bank_account', args=[self.account.pk]), reverse('bank_upload', args=[self.account.pk]),
                 reverse('bank_year', args=[self.account.pk, 2026]), reverse('bank_import', args=[entry.source_id]), reverse('bank_transaction', args=[entry.pk]), reverse('bank_source_download', args=[entry.source_id])]
        for role in ('admin', 'board', 'treasurer'):
            self.client.force_login(self.users[role])
            for path in paths: self.assertEqual(self.client.get(path).status_code, 200, path)
        for role in ('member', 'secretary', 'trainer'):
            self.client.force_login(self.users[role])
            for path in paths: self.assertEqual(self.client.get(path).status_code, 404, path)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('bank_home')).status_code, 302)

    def test_foreign_account_import_rule_transaction_and_download_inaccessible(self):
        row = parse_csv(read_csv(CSV), suggest_mapping(read_csv(CSV)['headers']), self.account)[0]
        source = self.source(rows=[row], account=self.foreign)
        confirm_import(source, {})
        rule = BankRule.objects.create(club=self.other, account=self.foreign, category=self.foreign_category, encrypted_conditions=encrypt_data({}))
        for name, args in [('bank_account', [self.foreign.pk]), ('bank_upload', [self.foreign.pk]), ('bank_year', [self.foreign.pk, 2026]),
                           ('bank_import', [source.pk]), ('bank_source_download', [source.pk]), ('bank_transaction', [source.transactions.get().pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 404)
        self.assertEqual(self.client.post(reverse('bank_rule_toggle', args=[rule.pk])).status_code, 404)

    def test_csrf_all_mutation_endpoints(self):
        source = self.source()
        rule = BankRule.objects.create(club=self.club, account=self.account, category=self.category, encrypted_conditions=encrypt_data({}))
        entry = self.imported_entry()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.users['treasurer'])
        paths = [('bank_account_create', []), ('bank_upload', [self.account.pk]), ('bank_categories', []),
                 ('bank_import', [source.pk]), ('bank_transaction', [entry.pk]), ('bank_year', [self.account.pk, 2026]), ('bank_rule_toggle', [rule.pk])]
        for name, args in paths: self.assertEqual(client.post(reverse(name, args=args), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse('bank_rule_toggle', args=[rule.pk])).status_code, 405)

    def test_upload_mapping_confirmation_encryption_and_idempotency(self):
        self.assertEqual(self.upload().status_code, 302)
        source = BankImport.objects.get()
        self.assertNotIn(OTHER_IBAN.encode(), bytes(source.encrypted_source))
        self.assertNotIn(b'Strom Januar', bytes(source.encrypted_data))
        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertContains(self.client.get(reverse('bank_import', args=[source.pk])), 'CSV-Spalten zuordnen')
        mapping = suggest_mapping(read_csv(CSV)['headers'])
        self.assertEqual(self.client.post(reverse('bank_import', args=[source.pk]), {**mapping, 'action': 'mapping', 'decimal': ','}).status_code, 302)
        self.assertEqual(BankTransaction.objects.count(), 0)
        self.assertContains(self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'confirm'}), 'bestätigen')
        source.refresh_from_db()
        revision = hashlib.sha256(bytes(source.encrypted_data)).hexdigest()
        self.assertContains(self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'confirm', 'confirm': 'yes', 'revision': 'stale'}), 'inzwischen geändert')
        self.assertEqual(self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'confirm', 'confirm': 'yes', 'revision': revision}).status_code, 302)
        entry = BankTransaction.objects.get()
        self.assertNotIn(b'Strom Januar', bytes(entry.encrypted_details))
        self.assertEqual(entry.details['memo'], 'Strom Januar')
        self.upload()
        self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'confirm', 'confirm': 'yes'})
        self.assertEqual(BankImport.objects.count(), 1)
        self.assertEqual(BankTransaction.objects.count(), 1)
        self.assertEqual(self.client.get(reverse('bank_source_download', args=[source.pk])).content, CSV)
        self.account.refresh_from_db()
        self.assertEqual(self.account.csv_profile['mapping']['amount'], 'Betrag')
        self.assertFalse(Payment.objects.exists())
        self.assertNotIn(OTHER_IBAN, ' '.join(Audit.objects.values_list('action', flat=True)))

    def test_unmapped_csv_cannot_be_confirmed_and_bad_mapping_creates_no_ledger(self):
        self.upload()
        source = BankImport.objects.get()
        self.assertContains(self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'confirm', 'confirm': 'yes'}), 'zuerst')
        response = self.client.post(reverse('bank_import', args=[source.pk]), {'action': 'mapping', 'decimal': ',', 'amount': '1', 'booked_on': '1'})
        self.assertContains(response, 'nur einem Feld')
        self.assertFalse(BankTransaction.objects.exists())

    def test_identical_legitimate_rows_preserved_and_overlap_explicit(self):
        row = parse_csv(read_csv(CSV), suggest_mapping(read_csv(CSV)['headers']), self.account)[0]
        first = self.source(rows=[row, {**row, 'source_row': 3}])
        confirm_import(first, {})
        self.assertEqual(BankTransaction.objects.count(), 2)
        second = self.source(rows=[row, {**row, 'source_row': 3}, {**row, 'source_row': 4}])
        preview = preview_rows(second)
        self.assertEqual([r['duplicate'] for r in preview], [True, True, False])
        with self.assertRaises(ValidationError): confirm_import(second, {'0': 'skip'})
        self.assertEqual(BankTransaction.objects.count(), 2)
        created, skipped = confirm_import(second, {'0': 'skip', '1': 'skip'})
        self.assertEqual((created, skipped), (1, 2))
        third = self.source(rows=[row])
        confirm_import(third, {'0': 'keep'})
        self.assertEqual(BankTransaction.objects.count(), 4)

    def test_csv_camt_overlap_ignores_format_specific_text_and_references(self):
        entry = self.imported_entry()
        data, _ = parse_camt(camt(details=detail()), self.account)
        source = self.source(rows=data['transactions'])
        self.assertTrue(preview_rows(source)[0]['duplicate'])
        self.assertNotEqual(entry.details['reference'], data['transactions'][0]['reference'])

    def test_large_duplicate_decision_post_and_zero_amount_category(self):
        entry = self.imported_entry()
        # Multiple real file rows must remain independently decidable, beyond
        # Django's default 1,000-field request limit.
        data = import_data(entry.source)['transactions'][0]
        source = self.source(rows=[{**data, 'source_row': i + 1} for i in range(1100)])
        # All candidates already exist in the account, as legitimate repeats.
        existing = list(BankTransaction.objects.filter(pk=entry.pk))[0]
        BankTransaction.objects.bulk_create([BankTransaction(club=self.club, account=self.account, source=entry.source, source_row=i + 10,
            booked_on=existing.booked_on, amount=existing.amount, currency=existing.currency, fingerprint=existing.fingerprint,
            encrypted_details=existing.encrypted_details) for i in range(1099)])
        post = {'action': 'confirm', 'confirm': 'yes', 'revision': hashlib.sha256(bytes(source.encrypted_data)).hexdigest()}
        post.update({f'duplicate_{i}': 'skip' for i in range(1100)})
        self.assertEqual(self.client.post(reverse('bank_import', args=[source.pk]), post).status_code, 302)
        source.refresh_from_db()
        self.assertEqual(source.skipped_count, 1100)
        entry.amount = Decimal('0')
        entry.save(update_fields=['amount'])
        allocate(entry, [(self.category, Decimal('0'))])
        self.assertEqual(entry.allocations.get().amount, Decimal('0'))

    def test_split_allocations_exact_sums_and_cross_club_rejected(self):
        entry = self.imported_entry()
        allocate(entry, [(self.category, Decimal('-80')), (self.water, Decimal('-40'))])
        self.assertEqual(entry.allocations.count(), 2)
        for parts in ([(self.category, Decimal('-110'))], [(self.foreign_category, Decimal('-120'))], [(self.category, Decimal('-130')), (self.water, Decimal('10'))], []):
            with self.assertRaises(ValidationError): allocate(entry, parts)
            self.assertEqual(entry.allocations.count(), 2)

    def test_assign_view_and_rule_suggest_future_same_party_direction_and_text(self):
        entry = self.imported_entry()
        data = {'form-TOTAL_FORMS': '2', 'form-INITIAL_FORMS': '1', 'form-0-category': str(self.category.pk), 'form-0-amount': '-120.00',
                'form-1-category': '', 'form-1-amount': '', 'remember': 'on', 'contains': 'Strom'}
        self.assertEqual(self.client.post(reverse('bank_transaction', args=[entry.pk]), data).status_code, 302)
        self.assertEqual(entry.allocations.get().category, self.category)
        rule = BankRule.objects.get()
        self.assertNotIn(OTHER_IBAN.encode(), bytes(rule.encrypted_conditions))
        row = {**entry.details, 'amount': '-120.00'}
        self.assertEqual(rule_suggestion(self.account, row)['category'], self.category)
        for changed in ({'amount': '120.00'}, {'iban': OWN_IBAN}, {'memo': 'Wasser Januar'}):
            self.assertIsNone(rule_suggestion(self.account, {**row, **changed}))
        self.client.post(reverse('bank_rule_toggle', args=[rule.pk]))
        self.assertIsNone(rule_suggestion(self.account, row))
        self.assertEqual(entry.allocations.count(), 1)

    def test_conflicting_rules_remain_manual_and_foreign_category_form_fails(self):
        entry = self.imported_entry()
        conditions = {'iban': OTHER_IBAN, 'direction': 'debit'}
        for category in (self.category, self.water):
            BankRule.objects.create(club=self.club, account=self.account, category=category, encrypted_conditions=encrypt_data(conditions))
        self.assertIsNone(rule_suggestion(self.account, {**entry.details, 'amount': '-120'})['category'])
        data = {'form-TOTAL_FORMS': '1', 'form-INITIAL_FORMS': '1', 'form-0-category': str(self.foreign_category.pk), 'form-0-amount': '-120'}
        self.assertContains(self.client.post(reverse('bank_transaction', args=[entry.pk]), data), 'gültige Auswahl')
        self.assertFalse(BankAllocation.objects.exists())

    def test_year_reconciliation_exact_balances_categories_and_notes(self):
        entry = self.imported_entry()
        allocate(entry, [(self.category, Decimal('-120'))])
        url = reverse('bank_year', args=[self.account.pk, 2026])
        self.assertEqual(self.client.post(url, {'opening_balance': '1000.00', 'closing_balance': '880.00', 'note': 'Kontoauszug 12/2026'}).status_code, 302)
        balance = BankYear.objects.get()
        self.assertNotIn(b'Kontoauszug', bytes(balance.encrypted_note))
        summary = year_summary(self.account, 2026, balance)
        self.assertEqual(summary['difference'], Decimal('0'))
        self.assertEqual(summary['outgoing'], Decimal('120'))
        self.assertEqual(summary['unassigned'], 0)
        self.assertContains(self.client.get(url), 'Differenz: 0,00')
        balance.closing_balance = Decimal('879')
        self.assertEqual(year_summary(self.account, 2026, balance)['difference'], Decimal('1'))
        self.assertEqual(year_summary(self.account, 2025)['count'], 0)

    def test_new_account_duplicate_and_category_creation(self):
        url = reverse('bank_account_create')
        self.assertContains(self.client.post(url, {'name': 'Doppelt', 'iban': OWN_IBAN, 'currency': 'EUR'}), 'bereits angelegt')
        self.assertEqual(self.client.post(url, {'name': 'Zweitkonto', 'iban': OTHER_IBAN, 'currency': 'eur'}).status_code, 302)
        created = BankAccount.objects.get(name='Zweitkonto')
        self.assertEqual(created.iban, OTHER_IBAN)
        self.assertNotIn(OTHER_IBAN.encode(), bytes(created.encrypted_iban))
        self.assertEqual(self.client.post(reverse('bank_categories'), {'name': 'Kontoübertrag', 'is_transfer': 'on'}).status_code, 302)
        self.assertTrue(BankCategory.objects.get(name='Kontoübertrag').is_transfer)
        self.assertContains(self.client.post(reverse('bank_categories'), {'name': 'Strom'}), 'existiert bereits')

    def test_inline_dropdown_returns_color_and_keeps_exact_amount(self):
        entry = self.imported_entry()
        self.category.color = 'green'; self.category.save()
        url = reverse('bank_quick_allocate', args=[self.account.pk])
        result = self.client.post(url, {'transactions': [str(entry.pk)], 'category': str(self.category.pk), 'mode': 'quick'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['category']['color'], 'green')
        self.assertEqual(entry.allocations.get().amount, entry.amount)
        self.assertEqual(entry.allocations.get().category, self.category)
        self.client.post(url, {'transactions': [str(entry.pk)], 'category': str(self.water.pk), 'mode': 'quick'})
        self.assertEqual(entry.allocations.get().category, self.water)
        page = self.client.get(reverse('bank_account', args=[self.account.pk]))
        self.assertContains(page, 'bank-quick-select')
        self.assertContains(page, 'bank-row-selection')
        self.assertContains(page, 'bank-tag--blue')

    def test_bulk_default_skips_existing_and_explicit_replace_replaces_splits(self):
        first = self.imported_entry()
        source = self.source(); confirm_import(source, {'0': 'keep'})
        second = source.transactions.get()
        allocate(first, [(self.category, Decimal('-80')), (self.water, Decimal('-40'))])
        url = reverse('bank_quick_allocate', args=[self.account.pk])
        data = {'transactions': [str(first.pk), str(second.pk)], 'category': str(self.water.pk), 'year': '2026', 'page': '2', 'unassigned': '1'}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.assertIn('year=2026', response['Location'])
        self.assertIn('page=2', response['Location'])
        self.assertEqual(first.allocations.count(), 2)
        self.assertEqual(second.allocations.get().category, self.water)
        response = self.client.post(url, {**data, 'replace_existing': 'on', 'category': str(self.category.pk)})
        self.assertEqual(response.status_code, 302)
        for entry in (first, second):
            self.assertEqual(entry.allocations.count(), 1)
            self.assertEqual(entry.allocations.get().amount, entry.amount)
            self.assertEqual(entry.allocations.get().category, self.category)

    def test_quick_rejects_split_foreign_entries_categories_and_empty_selection_atomically(self):
        entry = self.imported_entry()
        allocate(entry, [(self.category, Decimal('-80')), (self.water, Decimal('-40'))])
        row = import_data(entry.source)['transactions'][0]
        source = self.source(rows=[row], account=self.foreign); confirm_import(source, {})
        foreign_entry = source.transactions.get()
        url = reverse('bank_quick_allocate', args=[self.account.pk])
        invalid = [
            {'transactions': [str(entry.pk)], 'category': str(self.water.pk), 'mode': 'quick'},
            {'transactions': [str(entry.pk), str(foreign_entry.pk)], 'category': str(self.water.pk), 'replace_existing': 'on'},
            {'transactions': [str(entry.pk)], 'category': str(self.foreign_category.pk), 'replace_existing': 'on'},
            {'transactions': [], 'category': str(self.water.pk)},
        ]
        for data in invalid:
            self.assertEqual(self.client.post(url, data, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 400)
            self.assertEqual(entry.allocations.count(), 2)
            self.assertFalse(foreign_entry.allocations.exists())
        self.assertEqual(self.client.post(reverse('bank_quick_allocate', args=[self.foreign.pk]), invalid[0]).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf = Client(enforce_csrf_checks=True); csrf.force_login(self.users['treasurer'])
        self.assertEqual(csrf.post(url, invalid[0]).status_code, 403)
        self.client.force_login(self.users['member'])
        self.assertEqual(self.client.post(url, invalid[0]).status_code, 404)

    def test_category_color_can_be_edited_only_in_own_club_and_must_be_palette(self):
        url = reverse('bank_category_edit', args=[self.category.pk])
        self.assertEqual(self.client.post(url, {'name': 'Strom', 'color': 'purple'}).status_code, 302)
        self.category.refresh_from_db(); self.assertEqual(self.category.color, 'purple')
        self.assertContains(self.client.get(reverse('bank_categories')), 'bank-tag--purple')
        self.assertEqual(self.client.post(url, {'name': 'Strom', 'color': 'bad-color'}).status_code, 200)
        self.category.refresh_from_db(); self.assertEqual(self.category.color, 'purple')
        self.assertEqual(self.client.post(reverse('bank_category_edit', args=[self.foreign_category.pk]), {'name': 'Fremd', 'color': 'red'}).status_code, 404)
        self.assertContains(self.client.post(url, {'name': 'Wasser', 'color': 'red'}), 'existiert bereits')
