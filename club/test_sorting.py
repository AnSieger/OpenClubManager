from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from django.test import TestCase, override_settings, RequestFactory
from django.urls import reverse
from . import tests as existing_tests
from .sorting import RESOURCE_COLUMNS, BANK_COLUMNS, sort_rows
from .models import Member, FeeType, Payment, BankAccount, BankImport, BankTransaction, BankCategory, BankAllocation
from .banking import encrypt_data
from .encryption import encrypt_finance


@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class SortingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        existing_tests.SecurityTests.setUpTestData.__func__(cls)
        cls.bank = BankAccount(club=cls.club, name='Testkonto')
        cls.bank.iban = 'DE89370400440532013000'
        cls.bank.save()
        cls.source = BankImport.objects.create(club=cls.club, account=cls.bank, file_hash='a'*64,
            encrypted_data=encrypt_data({}), encrypted_source=encrypt_finance('test'), format='CSV')
        cls.category = BankCategory.objects.create(club=cls.club, name='Energie')

    def setUp(self):
        self.client.force_login(self.users['admin'])

    def entry(self, number, amount, name='Partner'):
        return BankTransaction.objects.create(club=self.club, account=self.bank, source=self.source, source_row=number,
            booked_on=date(2026, 1, 1) + timedelta(days=number), amount=amount, currency='EUR',
            encrypted_details=encrypt_data({'name': name, 'memo': 'Zweck'}), fingerprint=str(number))

    def test_every_resource_column_and_direction_renders(self):
        for resource, columns in RESOURCE_COLUMNS.items():
            for column in columns:
                for direction in ('asc', 'desc'):
                    with self.subTest(resource=resource, column=column, direction=direction):
                        response = self.client.get(reverse('listing', args=[resource]), {'sort': column, 'direction': direction})
                        self.assertEqual(response.status_code, 200)
                        self.assertContains(response, 'name="sort"')
                        if resource not in ('gruppen', 'news'):
                            self.assertContains(response, 'aria-sort="'+ ('ascending' if direction == 'asc' else 'descending')+'"')

    def test_sorting_full_dataset_before_pagination_and_filters_survive(self):
        Member.objects.bulk_create([Member(club=self.club, first_name='Sort', last_name=f'Name {i:03}', number=f'S{i}', status='active') for i in range(40)])
        response = self.client.get(reverse('listing', args=['mitglieder']), {'sort': 'name', 'direction': 'desc', 'q': 'Sort', 'status': 'active'})
        self.assertEqual(response.context['page'][0].last_name, 'Name 039')
        self.assertEqual(response.context['total'], 40)
        self.assertContains(response, 'q=Sort&amp;status=active&amp;page=2')
        second = self.client.get(reverse('listing', args=['mitglieder']), {'sort': 'name', 'direction': 'desc', 'q': 'Sort', 'status': 'active', 'page': 2})
        self.assertEqual(second.context['page'][0].last_name, 'Name 009')
        self.assertContains(second, 'sort=name&amp;direction=asc&amp;q=Sort&amp;status=active')
        self.assertNotContains(second, self.foreign_member.number + '</td>')

    def test_bank_amount_partner_category_and_date_sort_all_pages(self):
        for i in range(1, 53): self.entry(i, Decimal(i)-30, f'Partner {i:03}')
        for column in BANK_COLUMNS:
            for direction in ('asc', 'desc'):
                response = self.client.get(reverse('bank_account', args=[self.bank.pk]), {'sort': column, 'direction': direction, 'year': 2026})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['page'].paginator.count, 52)
                if column != 'category':
                    self.assertEqual(response.context['page'][0].source_row, 1 if direction == 'asc' else 52)
                self.assertContains(response, 'sort='+column+'&amp;direction='+direction+'&amp;year=2026&amp;page=2')
        entry = self.bank.transactions.first()
        BankAllocation.objects.create(club=self.club, transaction=entry, category=self.category, amount=entry.amount)
        response = self.client.post(reverse('bank_quick_allocate', args=[self.bank.pk]), {'transactions': entry.pk, 'category': self.category.pk,
            'sort': 'amount', 'direction': 'desc', 'year': 2026, 'page': 2})
        self.assertEqual(parse_qs(urlsplit(response.url).query)['sort'], ['amount'])
        self.assertEqual(parse_qs(urlsplit(response.url).query)['direction'], ['desc'])

    def test_numeric_and_calendar_values_not_display_text(self):
        for i, amount in enumerate(('9.00', '100.00', '20.00')):
            FeeType.objects.create(club=self.club, name='Sort'+str(i), amount=amount)
        response = self.client.get(reverse('listing', args=['beitragsarten']), {'q':'Sort', 'sort':'amount'})
        self.assertEqual([o.amount for o in response.context['page']], [Decimal('9'), Decimal('20'), Decimal('100')])
        self.member.birthday = date(2000, 12, 1); self.member.save()
        self.stranger.birthday = date(2010, 1, 30); self.stranger.save()
        response = self.client.get(reverse('birthdays'), {'year':2026, 'sort':'date'})
        self.assertEqual([o['member'].pk for o in response.context['entries']], [self.stranger.pk, self.member.pk])
        response = self.client.get(reverse('birthdays'), {'year':2026, 'sort':'age', 'direction':'desc'})
        self.assertEqual(response.context['entries'][0]['age'], 26)

    def test_unknown_fields_are_ignored_and_role_scope_is_preserved(self):
        response = self.client.get(reverse('listing', args=['mitglieder']), {'sort':'club__name; DROP TABLE', 'direction':'random'})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.foreign_member, response.context['page'])
        self.client.force_login(self.users['member'])
        for resource, columns in RESOURCE_COLUMNS.items():
            response = self.client.get(reverse('listing', args=[resource]), {'sort': next(iter(columns)), 'direction':'desc'})
            if resource in ('mitglieder','familien','beitraege','beitragsarten'):
                self.assertEqual(response.status_code, 404)
            else:
                self.assertEqual(response.status_code, 200)
                objects = list(response.context['page'])
                self.assertNotIn(self.private_event, objects)
                self.assertNotIn(self.foreign_event, objects)
                self.assertNotIn(self.other_task, objects)
                self.assertNotIn(self.draft, objects)
        self.assertEqual(self.client.get(reverse('bank_account',args=[self.bank.pk]), {'sort':'partner'}).status_code, 404)

    def test_python_sort_stable_ties_and_empty_values_last(self):
        request = RequestFactory().get('/', {'sort':'value', 'direction':'desc'})
        rows = [{'index':2,'value':'same'}, {'index':1,'value':'same'}, {'index':0,'value':None}]
        self.assertEqual([o['index'] for o in sort_rows(request, rows, {'value':('Value', lambda o:o['value'])})], [1,2,0])

    def test_secondary_lists_controls_and_scoped_headers(self):
        for route, query, expected in [
            ('mandates', {'sort':'reference'}, 'Mandat'), ('invoice_archive', {'invoice_sort':'date'}, 'Erstellt'),
            ('bank_home', {'import_sort':'count'}, 'Buchungen'), ('bank_categories', {'category_sort':'color'}, 'Farbe'),
            ('settings', {'access_sort':'role'}, 'Rolle'), ('dashboard', {'event_sort':'title'}, 'Sortieren nach'),
            ('clubs', {'club_sort':'name'}, 'Sortieren nach'), ('account', {'profile_sort':'name'}, 'Mein Konto')]:
            response = self.client.get(reverse(route), query)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, expected)
        response = self.client.get(reverse('bank_year', args=[self.bank.pk, 2026]), {'summary_sort':'total'})
        self.assertEqual(response.status_code, 200)
        for resource, obj, query in [('familien',self.family,{'family_sort':'name'}), ('termine',self.event,{'own_sort':'status'}), ('protokolle',self.minutes,{'task_sort':'title'}), ('mitglieder',self.member,{'history_sort':'date'})]:
            self.assertEqual(self.client.get(reverse('detail',args=[resource,obj.pk]),query).status_code,200)

    def test_category_totals_remain_grouped_when_sorting_is_not_selected(self):
        for i, amount in enumerate(('9.00', '100.00', '-20.00'), start=1):
            entry = self.entry(i, amount)
            BankAllocation.objects.create(club=self.club, transaction=entry, category=self.category, amount=entry.amount)
        for query in ({}, {'summary_sort':'total', 'summary_direction':'desc'}):
            response = self.client.get(reverse('bank_year', args=[self.bank.pk, 2026]), query)
            rows = list(response.context['summary']['categories'])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['total'], Decimal('89.00'))

    def test_preview_sorting_precedes_display_limit_without_changing_source_order(self):
        rows = [{'booked_on':'2026-01-02','valued_on':'2026-01-02','amount':str(i), 'currency':'EUR',
            'name':'Beispiel', 'memo':str(i), 'source_row':i+1, 'iban':'', 'text':''} for i in range(205)]
        self.source.format = 'CAMT V8'
        self.source.encrypted_data = encrypt_data({'transactions':rows})
        self.source.save()
        response = self.client.get(reverse('bank_import', args=[self.source.pk]), {'preview_sort':'amount', 'preview_direction':'desc'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['count'],205)
        self.assertEqual(len(response.context['rows']),200)
        self.assertEqual(response.context['rows'][0]['index'],204)
        self.assertEqual(response.context['rows'][0]['amount'],'204')
        self.assertEqual(response.context['rows'][-1]['index'],5)
        self.assertEqual(self.bank.transactions.count(),0)
