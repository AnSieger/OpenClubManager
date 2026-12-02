import io
from datetime import timedelta
from decimal import Decimal
from lxml import etree
from pypdf import PdfReader
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from .models import Club, Access, Member, FeeType, Payment, FinanceSettings, SepaMandate, ContributionInvoice, SepaBatch, Audit
from .finance_forms import FinanceSettingsForm
from .encryption import decrypt_finance
from .sepa import build_xml, validate_iban, validate_creditor_id, target_business_day, NAMESPACE


@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver','localhost'], SECURE_SSL_REDIRECT=False,
    STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class FinanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Sportverein Nordlicht e.V.',city='Hamburg')
        cls.other = Club.objects.create(name='Anderer Verein')
        cls.users = {}
        for role in ('admin','treasurer','member','secretary','trainer'):
            user = get_user_model().objects.create_user(username=role,email=role+'@example.org')
            Access.objects.create(club=cls.club,user=user,role=role)
            cls.users[role] = user
        cls.settings = FinanceSettings.objects.create(club=cls.club,creditor_name='Sportverein Nordlicht e.V.',street='Vereinsweg',house_number='12',postcode='20095',town='Hamburg',creditor_id='DE98ZZZ09999999999')
        cls.settings.iban = 'DE89370400440532013000'; cls.settings.save()
        cls.member = Member.objects.create(club=cls.club,first_name='Anna',last_name='Müller',number='M001',address='Beispielstraße 7\n20095 Hamburg')
        cls.second = Member.objects.create(club=cls.club,first_name='Lukas',last_name='Weber',number='M002',address='Musterweg 2\n20095 Hamburg')
        cls.foreign = Member.objects.create(club=cls.other,first_name='Fremd',last_name='Privat',number='F001',address='Geheim')
        cls.fee = FeeType.objects.create(club=cls.club,name='Jahresbeitrag',amount='120.00')
        cls.foreign_fee = FeeType.objects.create(club=cls.other,name='Fremd',amount='100.00')
        due = timezone.localdate()+timedelta(days=21)
        while not target_business_day(due): due += timedelta(days=1)
        cls.due = due
        cls.payments = []
        cls.mandates = []
        for index,member in enumerate((cls.member,cls.second)):
            mandate = SepaMandate.objects.create(club=cls.club,member=member,debtor_name=str(member),reference=f'MANDAT-{index}',signed_on=timezone.localdate()-timedelta(days=200),town='Hamburg')
            mandate.iban = 'DE89370400440532013000'; mandate.save(); cls.mandates.append(mandate)
            cls.payments.append(Payment.objects.create(club=cls.club,member=member,fee_type=cls.fee,amount=Decimal('10.10') if index == 0 else Decimal('20.20'),year=timezone.localdate().year,due=due,prenotified_on=timezone.localdate()))
        cls.foreign_payment = Payment.objects.create(club=cls.other,member=cls.foreign,fee_type=cls.foreign_fee,amount=100,due=due)

    def setUp(self): self.client.force_login(self.users['treasurer'])
    def selected(self,action='preview',**extra): return {'payments':[str(p.pk) for p in self.payments],'action':action,**extra}

    def test_all_finance_pages_and_treasurer_member_selection(self):
        for path in ('vorlage','mandate','mandate/neu','rechnung','sepa','archiv'):
            with self.subTest(path=path): self.assertEqual(self.client.get('/beitraege/'+path+'/').status_code,200)
        self.assertContains(self.client.get('/beitraege/'),'Rechnung erzeugen')
        self.assertContains(self.client.get('/beitraege/'),'SEPA-XML')
        self.assertNotContains(self.client.get('/beitraege/mandate/'),'DE89370400440532013000')

    def test_invoice_defaults_follow_language_and_custom_letters_are_preserved(self):
        from django.utils.translation import override
        from .invoices import create_invoice, snapshot

        with override('en'):
            form = FinanceSettingsForm(instance=self.settings)
            self.assertEqual(form.initial['letter_subject'], 'Membership fee for {jahr}')
            self.settings.letter_footer = 'Aus dem Vereinsvorstand'
            invoice = create_invoice(self.settings, self.payments[0], 'transfer')
        with override('de'):
            saved = snapshot(invoice)
            self.assertEqual(saved['language'], 'en')
            self.assertIn('Membership fee for ', saved['subject'])
            self.assertIn('Dear Anna Müller,', saved['body'])
            self.assertEqual(saved['footer'], 'Aus dem Vereinsvorstand')

    def test_non_finance_roles_and_anonymous_are_denied(self):
        for role in ('member','secretary','trainer'):
            self.client.force_login(self.users[role])
            for path in ('vorlage','mandate','mandate/neu','rechnung','sepa','archiv'):
                self.assertEqual(self.client.get('/beitraege/'+path+'/').status_code,404)
        self.client.logout(); self.assertEqual(self.client.get('/beitraege/sepa/').status_code,302)

    def test_csrf_required_for_letter_and_xml_generation(self):
        client = Client(enforce_csrf_checks=True); client.force_login(self.users['admin'])
        for url in ('/beitraege/rechnung/','/beitraege/sepa/','/beitraege/vorlage/'):
            self.assertEqual(client.post(url,self.selected('generate',method='transfer')).status_code,403)

    def test_foreign_payment_selection_fails_without_partial_creation(self):
        for url in ('/beitraege/rechnung/','/beitraege/sepa/'):
            response = self.client.post(url,{'payments':[str(self.payments[0].pk),str(self.foreign_payment.pk)],'action':'generate','method':'transfer'})
            self.assertEqual(response.status_code,200); self.assertContains(response,'gültige Auswahl')
        self.assertEqual(SepaBatch.objects.count(),0); self.assertEqual(ContributionInvoice.objects.count(),0)

    def test_xml_namespace_counts_exact_sums_ids_and_schema(self):
        xml,msg = build_xml(self.settings,self.payments)
        root = etree.fromstring(xml); ns={'s':NAMESPACE}
        self.assertEqual(root.tag,'{'+NAMESPACE+'}Document')
        self.assertEqual(root.findtext('.//s:GrpHdr/s:CtrlSum',namespaces=ns),'30.30')
        self.assertEqual(root.findtext('.//s:GrpHdr/s:NbOfTxs',namespaces=ns),'2')
        self.assertEqual(root.findtext('.//s:LclInstrm/s:Cd',namespaces=ns),'CORE')
        self.assertEqual(root.xpath('.//s:InstdAmt/@Ccy',namespaces=ns),['EUR','EUR'])
        self.assertEqual(len(set(root.xpath('.//s:EndToEndId/text()',namespaces=ns))),2)
        self.assertTrue(all(len(v)<=35 for v in root.xpath('.//s:EndToEndId/text()',namespaces=ns)))
        self.assertIn(b'Anna Mueller',xml)
        self.assertEqual(root.xpath('count(.//s:AdrLine)',namespaces=ns),0)
        self.assertEqual(root.xpath('count(.//s:TwnNm)',namespaces=ns),3)
        self.assertLessEqual(len(msg),35)

    def test_xml_groups_by_sequence_and_due_date(self):
        self.mandates[1].sequence='OOFF'; self.mandates[1].save()
        self.payments[1].due += timedelta(days=7); self.payments[1].save()
        payments = list(Payment.objects.filter(club=self.club).select_related('member__sepa_mandate','fee_type'))
        xml,_ = build_xml(self.settings,payments)
        root=etree.fromstring(xml); ns={'s':NAMESPACE}
        self.assertEqual(root.xpath('count(.//s:PmtInf)',namespaces=ns),2)
        self.assertEqual(set(root.xpath('.//s:SeqTp/text()',namespaces=ns)),{'RCUR','OOFF'})

    def test_export_is_encrypted_idempotent_and_does_not_mark_paid(self):
        preview=self.client.post('/beitraege/sepa/',self.selected())
        self.assertContains(preview,'Bereit für den Export'); self.assertEqual(SepaBatch.objects.count(),0)
        response=self.client.post('/beitraege/sepa/',self.selected('generate'))
        self.assertEqual(response['Content-Type'],'application/xml')
        batch=SepaBatch.objects.get(); self.assertNotIn(b'DE89370400440532013000',bytes(batch.encrypted_xml))
        self.assertEqual(decrypt_finance(batch.encrypted_xml).encode(),response.content)
        for p in self.payments:
            p.refresh_from_db(); self.assertIsNone(p.paid_on); self.assertEqual(p.sepa_batch_id,batch.pk)
        duplicate=self.client.post('/beitraege/sepa/',self.selected('generate'))
        self.assertContains(duplicate,'bereits exportiert'); self.assertEqual(SepaBatch.objects.count(),1)
        self.assertEqual(self.client.get(f'/beitraege/exportdatei/{batch.pk}/').content,response.content)
        self.assertNotIn('DE89370400440532013000',' '.join(Audit.objects.values_list('action',flat=True)))
        self.mandates[0].refresh_from_db(); self.assertIsNone(self.mandates[0].last_presented_on)

    def test_cancel_export_requires_confirmation_and_releases_only_own_entries(self):
        self.client.post('/beitraege/sepa/',self.selected('generate')); batch=SepaBatch.objects.get()
        self.client.post(f'/beitraege/exportdatei/{batch.pk}/verwerfen/',{})
        batch.refresh_from_db(); self.assertIsNone(batch.cancelled_at)
        self.client.post(f'/beitraege/exportdatei/{batch.pk}/verwerfen/',{'not_submitted':'yes'})
        batch.refresh_from_db(); self.assertIsNotNone(batch.cancelled_at)
        self.assertFalse(Payment.objects.filter(club=self.club,sepa_batch=batch).exists())
        self.assertEqual(self.client.get(f'/beitraege/exportdatei/{batch.pk}/').status_code,404)
        self.assertEqual(self.client.post('/beitraege/sepa/',self.selected('generate'))['Content-Type'],'application/xml')

    def test_paid_and_missing_mandate_entries_block_export(self):
        self.payments[0].paid_on=timezone.localdate()
        with self.assertRaisesMessage(ValidationError,'bereits bezahlt'): build_xml(self.settings,self.payments)
        self.payments[0].paid_on=None
        self.mandates[0].delete()
        payments=list(Payment.objects.filter(club=self.club).select_related('member','fee_type'))
        with self.assertRaisesMessage(ValidationError,'Kein SEPA-Mandat'): build_xml(self.settings,payments)

    def test_revoked_expired_and_future_mandates_block_export(self):
        for changes,fragment in [({'active':False},'inaktiv'),({'signed_on':timezone.localdate()+timedelta(days=1)},'Zukunft'),({'signed_on':timezone.localdate()-timedelta(days=1200)},'36 Monate')]:
            mandate=self.payments[0].member.sepa_mandate
            original={k:getattr(mandate,k) for k in changes}
            for k,v in changes.items(): setattr(mandate,k,v)
            with self.assertRaisesMessage(ValidationError,fragment): build_xml(self.settings,self.payments)
            for k,v in original.items(): setattr(mandate,k,v)

    def test_missing_and_late_prenotification_are_blocked(self):
        for value in (None,self.due-timedelta(days=3),timezone.localdate()+timedelta(days=1)):
            self.payments[0].prenotified_on=value
            with self.assertRaisesMessage(ValidationError,'Vorab'): build_xml(self.settings,self.payments)

    def test_invalid_amounts_collection_dates_and_iban_are_rejected(self):
        for value in (Decimal('0'),Decimal('-1')):
            self.payments[0].amount=value
            with self.assertRaises(ValidationError): build_xml(self.settings,self.payments)
        for value in ('DE89370400440532013001','DE00','XX89370400440532013000'):
            with self.assertRaises(ValidationError): validate_iban(value)
        self.assertEqual(validate_iban('de89 3704 0044 0532 0130 00'),'DE89370400440532013000')
        with self.assertRaises(ValidationError): validate_creditor_id('DE00ZZZ09999999999')
        self.assertFalse(target_business_day(timezone.localdate().replace(month=12,day=25)))

    def test_sepa_single_use_mandate_cannot_be_reexported_for_new_payment(self):
        self.mandates[0].sequence='OOFF'; self.mandates[0].save()
        response=self.client.post('/beitraege/sepa/',self.selected('generate'))
        self.assertEqual(response['Content-Type'],'application/xml')
        new=Payment.objects.create(club=self.club,member=self.member,fee_type=self.fee,amount=50,due=self.due,prenotified_on=timezone.localdate())
        response=self.client.post('/beitraege/sepa/',{'payments':[str(new.pk)],'action':'generate'})
        self.assertContains(response,'einmalige/letzte Mandat wurde bereits exportiert')

    def test_multiple_letters_pdf_text_pages_numbers_and_encrypted_snapshots(self):
        preview=self.client.post('/beitraege/rechnung/',self.selected(method='transfer'))
        self.assertContains(preview,'Anna Müller'); self.assertEqual(ContributionInvoice.objects.count(),0)
        response=self.client.post('/beitraege/rechnung/',self.selected('generate',method='transfer'))
        self.assertEqual(response['Content-Type'],'application/pdf')
        reader=PdfReader(io.BytesIO(response.content)); self.assertEqual(len(reader.pages),2)
        text='\n'.join(p.extract_text() for p in reader.pages)
        self.assertIn('Anna Müller',text); self.assertIn('Lukas Weber',text)
        self.assertIn('10,10 €',text); self.assertIn('20,20 €',text)
        self.assertIn('DE89370400440532013000',text)
        invoices=list(ContributionInvoice.objects.order_by('number'))
        self.assertEqual(len(invoices),2); self.assertNotEqual(invoices[0].number,invoices[1].number)
        self.assertNotIn(b'Anna',bytes(invoices[0].encrypted_snapshot))
        self.assertEqual(response['Cache-Control'],'no-store, private')
        self.client.post('/beitraege/rechnung/',self.selected('generate',method='transfer'))
        self.assertEqual(ContributionInvoice.objects.count(),2)

    def test_letter_validation_is_atomic_and_template_is_not_executable(self):
        self.second.address=''; self.second.save()
        self.client.post('/beitraege/rechnung/',self.selected('generate',method='transfer'))
        self.assertEqual(ContributionInvoice.objects.count(),0)
        self.settings.refresh_from_db(); self.assertEqual(self.settings.next_invoice_number,1)
        data={f.name:getattr(self.settings,f.name) for f in self.settings._meta.fields if f.name not in ('club','encrypted_iban','next_invoice_number')}
        data.update(iban='',letter_body='{mitglied.__class__}')
        form=FinanceSettingsForm(data,instance=self.settings); self.assertFalse(form.is_valid())
        self.assertIn('letter_body',form.errors)

    def test_direct_debit_letter_has_exact_date_amount_and_masked_debtor_iban(self):
        response=self.client.post('/beitraege/rechnung/',self.selected('generate',method='debit'))
        reader=PdfReader(io.BytesIO(response.content)); text=reader.pages[0].extract_text()
        self.assertIn('Vorabinformation',text); self.assertIn(self.due.strftime('%d.%m.%Y'),text)
        self.assertIn('DE98ZZZ09999999999',text); self.assertIn('MANDAT-',text)
        self.assertNotIn('DE89370400440532013000',text)
        self.payments[0].refresh_from_db(); self.assertEqual(self.payments[0].prenotified_on,timezone.localdate())

    def test_exported_financial_details_cannot_be_overwritten_or_deleted(self):
        self.client.post('/beitraege/sepa/',self.selected('generate'))
        p=self.payments[0]
        response=self.client.post(f'/beitraege/{p.pk}/bearbeiten/',{'member':str(self.member.pk),'fee_type':str(self.fee.pk),'amount':'999.00','year':p.year,'due':p.due.isoformat(),'paid_on':'','prenotified_on':timezone.localdate().isoformat()})
        self.assertEqual(response.status_code,302); p.refresh_from_db(); self.assertEqual(p.amount,Decimal('10.10'))
        self.client.post(f'/beitraege/{p.pk}/loeschen/')
        self.assertTrue(Payment.objects.filter(pk=p.pk).exists())

    def test_archived_downloads_are_scoped_to_finance_and_club(self):
        self.client.post('/beitraege/rechnung/',self.selected('generate',method='transfer'))
        invoice=ContributionInvoice.objects.first()
        foreign=ContributionInvoice.objects.create(club=self.other,payment=self.foreign_payment,number='OTHER',encrypted_snapshot=invoice.encrypted_snapshot)
        self.assertEqual(self.client.get(f'/beitraege/schreiben/{foreign.pk}/').status_code,404)
        self.client.force_login(self.users['member'])
        self.assertEqual(self.client.get(f'/beitraege/schreiben/{invoice.pk}/').status_code,404)

    def test_bank_iban_ciphertext_and_blank_form_preserve_iban(self):
        self.assertNotIn(b'DE89370400440532013000',bytes(self.settings.encrypted_iban))
        data={f.name:getattr(self.settings,f.name) for f in self.settings._meta.fields if f.name not in ('club','encrypted_iban','next_invoice_number')}
        data['iban']=''; form=FinanceSettingsForm(data,instance=self.settings)
        self.assertTrue(form.is_valid(),form.errors); form.save()
        self.settings.refresh_from_db(); self.assertEqual(self.settings.iban,'DE89370400440532013000')

    def test_mandate_edit_preserves_blank_iban_and_rejects_identity_change_after_export(self):
        mandate=self.mandates[0]
        data={f.name:getattr(mandate,f.name) for f in mandate._meta.fields if f.name not in ('id','club','encrypted_iban','created_at','updated_at','terminal_batch')}
        data.update(member=str(self.member.pk),iban='',signed_on=mandate.signed_on.isoformat(),active='on',last_presented_on='')
        response=self.client.post(f'/beitraege/mandate/{mandate.pk}/',data)
        self.assertEqual(response.status_code,302); mandate.refresh_from_db()
        self.assertEqual(mandate.iban,'DE89370400440532013000')
        self.client.post('/beitraege/sepa/',self.selected('generate'))
        response=self.client.post(f'/beitraege/mandate/{mandate.pk}/',{**data,'reference':'CHANGED'})
        self.assertContains(response,'Mandatswechsel'); mandate.refresh_from_db(); self.assertEqual(mandate.reference,'MANDAT-0')
        self.member.status='left'; self.member.save()
        response=self.client.post(f'/beitraege/mandate/{mandate.pk}/',{**data,'active':''})
        self.assertEqual(response.status_code,302); mandate.refresh_from_db(); self.assertFalse(mandate.active)

    def test_shorter_prenotice_needs_explicit_agreement(self):
        mandate=self.mandates[0]
        data={f.name:getattr(mandate,f.name) for f in mandate._meta.fields if f.name not in ('id','club','encrypted_iban','created_at','updated_at','terminal_batch')}
        data.update(member=str(self.member.pk),iban='',signed_on=mandate.signed_on.isoformat(),active='on',last_presented_on='',notice_days=2)
        response=self.client.post(f'/beitraege/mandate/{mandate.pk}/',data)
        self.assertContains(response,'kürzere Vorabfrist bestätigen')
        mandate.refresh_from_db(); self.assertEqual(mandate.notice_days,14)
        response=self.client.post(f'/beitraege/mandate/{mandate.pk}/',{**data,'shorter_notice_agreed':'on'})
        self.assertEqual(response.status_code,302); mandate.refresh_from_db(); self.assertEqual(mandate.notice_days,2)

    def test_preview_rejects_more_than_500_selected_payments_and_empty_selection(self):
        Payment.objects.bulk_create([Payment(club=self.club,member=self.member,fee_type=self.fee,amount=1,year=timezone.localdate().year,due=self.due,prenotified_on=timezone.localdate()) for _ in range(499)])
        response=self.client.post('/beitraege/sepa/',{'payments':[str(pk) for pk in Payment.objects.filter(club=self.club).values_list('pk',flat=True)],'action':'generate'})
        self.assertContains(response,'höchstens 500'); self.assertEqual(SepaBatch.objects.count(),0)
        response=self.client.post('/beitraege/rechnung/',{'action':'generate','method':'transfer'})
        self.assertContains(response,'erforderlich'); self.assertEqual(ContributionInvoice.objects.count(),0)

    def test_mandate_inactivity_uses_bank_presentation_not_successful_payment(self):
        mandate=self.payments[0].member.sepa_mandate
        mandate.signed_on=timezone.localdate()-timedelta(days=1500)
        mandate.last_presented_on=timezone.localdate()-timedelta(days=100)
        xml,_=build_xml(self.settings,self.payments)
        self.assertIn(b'<Document',xml)
        mandate.last_presented_on=None
        with self.assertRaisesMessage(ValidationError,'36 Monate'): build_xml(self.settings,self.payments)
        mandate.signed_on=timezone.localdate()-timedelta(days=1090)
        # An upcoming due date beyond the deadline does not mean the mandate is
        # already inactive today. Actual bank presentation must precede expiry.
        xml,_=build_xml(self.settings,self.payments)
        self.assertIn(b'<Document',xml)
