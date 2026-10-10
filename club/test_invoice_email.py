import io
from datetime import timedelta
from unittest.mock import Mock, patch
from pypdf import PdfReader
from django.core import mail
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from . import test_finance
from .models import Access, Audit, ContributionInvoice, InvoiceEmail, Member, Payment
from .invoice_email import deliver_one


@override_settings(REQUIRE_PRIVILEGED_MFA=False, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', DEFAULT_FROM_EMAIL='club@example.org',
    STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},
              'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class InvoiceEmailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        test_finance.FinanceTests.setUpTestData.__func__(cls)
        Member.objects.filter(pk=cls.member.pk).update(email='anna@example.org')
        Member.objects.filter(pk=cls.second.pk).update(email='lukas@example.org')

    def setUp(self): self.client.force_login(self.users['treasurer'])

    def selected(self,action='preview',**extra):
        return {'payments':[str(p.pk) for p in self.payments], 'method':'transfer',
                'subject':'Dein Mitgliedsbeitrag', 'body':'Hallo, dein Beitragsschreiben findest du im Anhang.',
                'action':action, 'confirm_send':'yes', **extra}

    def queue(self,**extra): return self.client.post('/beitraege/e-mail/',self.selected('send',**extra))

    def test_preview_has_recipients_and_no_side_effects(self):
        response = self.client.post('/beitraege/e-mail/',self.selected())
        self.assertContains(response,'anna@example.org')
        self.assertContains(response,'lukas@example.org')
        self.assertContains(response,'confirm_send')
        self.assertEqual(InvoiceEmail.objects.count(),0)
        self.assertEqual(ContributionInvoice.objects.count(),0)
        self.assertEqual(len(mail.outbox),0)
        self.assertContains(self.client.get('/beitraege/'),'Rechnungen per E-Mail')

    def test_queue_requires_confirmation_and_is_idempotent(self):
        self.assertContains(self.queue(confirm_send=''),'Empfänger bestätigen')
        self.assertEqual(InvoiceEmail.objects.count(),0)
        self.assertEqual(self.queue().status_code,302)
        self.assertEqual(InvoiceEmail.objects.count(),2)
        self.assertEqual(len(mail.outbox),0)
        self.assertContains(self.queue(),'bereits ein E-Mail-Versand')
        self.assertEqual(InvoiceEmail.objects.count(),2)
        delivery = InvoiceEmail.objects.first()
        self.assertNotIn(b'@example.org',bytes(delivery.encrypted_payload))
        self.assertNotIn(b'Dein Mitgliedsbeitrag',bytes(delivery.encrypted_payload))

    def test_single_recipient_and_only_their_pdf_per_email(self):
        self.queue()
        while deliver_one(): pass
        self.assertEqual(len(mail.outbox),2)
        for message in mail.outbox:
            self.assertEqual(len(message.to),1)
            self.assertEqual(message.cc,[]); self.assertEqual(message.bcc,[])
            self.assertEqual(message.from_email,'club@example.org')
            self.assertEqual(message.subject,'Dein Mitgliedsbeitrag')
            attachment = message.attachments[0]
            self.assertEqual(attachment.mimetype,'application/pdf')
            reader = PdfReader(io.BytesIO(attachment.content))
            self.assertEqual(len(reader.pages),1)
            text = reader.pages[0].extract_text()
            self.assertIn('Anna Müller' if message.to==['anna@example.org'] else 'Lukas Weber',text)
            self.assertNotIn('Lukas Weber' if message.to==['anna@example.org'] else 'Anna Müller',text)
        self.assertEqual(InvoiceEmail.objects.filter(state='sent',sent_at__isnull=False).count(),2)
        self.assertFalse(deliver_one())
        self.assertEqual(len(mail.outbox),2)
        self.assertContains(self.client.get('/beitraege/archiv/'),'Vom Mailserver angenommen')
        self.assertEqual(Audit.objects.filter(action='Beitrags-E-Mail vom Mailserver angenommen').count(),2)

    def test_missing_or_invalid_email_rejects_whole_batch(self):
        for address in ('', 'not-an-email', 'a@example.org\r\nBcc: victim@example.org', 'a@example.org,b@example.org'):
            Member.objects.filter(pk=self.second.pk).update(email=address)
            self.assertContains(self.queue(),'gültige E-Mail-Adresse fehlt')
            self.assertEqual(InvoiceEmail.objects.count(),0)
            self.assertEqual(ContributionInvoice.objects.count(),0)

    def test_header_injection_and_limit_rejected(self):
        self.assertContains(self.queue(subject='Hallo\r\nBcc: victim@example.org'),'Zeilenumbrüche')
        Payment.objects.bulk_create([Payment(club=self.club,member=self.member,fee_type=self.fee,amount=1,due=self.due) for _ in range(99)])
        data=self.selected('send',payments=list(Payment.objects.filter(club=self.club).values_list('pk',flat=True)))
        self.assertContains(self.client.post('/beitraege/e-mail/',data),'höchstens 100')
        self.assertEqual(InvoiceEmail.objects.count(),0)

    def test_permissions_scope_and_csrf(self):
        self.assertContains(self.queue(payments=[str(self.foreign_payment.pk)]),'gültige Auswahl')
        for role in ('member','trainer','secretary'):
            self.client.force_login(self.users[role])
            self.assertEqual(self.client.get('/beitraege/e-mail/').status_code,404)
            self.assertEqual(self.queue().status_code,404)
        client=Client(enforce_csrf_checks=True);client.force_login(self.users['treasurer'])
        self.assertEqual(client.post('/beitraege/e-mail/',self.selected('send')).status_code,403)
        self.assertEqual(InvoiceEmail.objects.count(),0)

    def test_paid_payment_and_method_mismatch_rejected(self):
        Payment.objects.filter(pk=self.payments[0].pk).update(paid_on=timezone.localdate())
        self.assertContains(self.queue(),'gültige Auswahl')
        Payment.objects.filter(pk=self.payments[0].pk).update(paid_on=None)
        self.client.post('/beitraege/rechnung/',{'payments':[str(self.payments[0].pk)],'action':'generate','method':'debit'})
        self.assertContains(self.queue(),'anderer Zahlungsart')
        self.assertEqual(InvoiceEmail.objects.count(),0)

    def test_existing_pdf_snapshot_and_number_are_preserved(self):
        self.client.post('/beitraege/rechnung/',{'payments':[str(self.payments[0].pk)],'action':'generate','method':'transfer'})
        invoice = ContributionInvoice.objects.get(payment=self.payments[0])
        original = bytes(invoice.encrypted_snapshot)
        self.settings.refresh_from_db();self.settings.letter_body='CHANGED';self.settings.save(update_fields=['letter_body'])
        self.queue()
        invoice.refresh_from_db()
        self.assertEqual(bytes(invoice.encrypted_snapshot),original)
        self.assertEqual(ContributionInvoice.objects.count(),2)

    def test_failure_before_smtp_can_be_retried(self):
        self.queue()
        connection=Mock();connection.open.side_effect=OSError('SMTP password secret recipient@example.org')
        with patch('club.invoice_email.get_connection',return_value=connection): deliver_one()
        delivery=InvoiceEmail.objects.get(state='failed')
        self.assertNotIn('secret',str(list(Audit.objects.values_list('action',flat=True))))
        url=f'/beitraege/e-mail/{delivery.pk}/erneut/'
        self.assertEqual(self.client.get(url).status_code,405)
        self.client.post(url,{});delivery.refresh_from_db();self.assertEqual(delivery.state,'failed')
        self.client.post(url,{'confirm_retry':'yes'});delivery.refresh_from_db();self.assertEqual(delivery.state,'queued')
        while deliver_one(): pass
        self.assertEqual(len(mail.outbox),2)

    def test_smtp_failure_has_uncertain_state_and_no_automatic_retry(self):
        self.queue()
        connection=Mock(); connection.send_messages.side_effect=TimeoutError('sensitive SMTP detail')
        with patch('club.invoice_email.get_connection',return_value=connection):
            while deliver_one(): pass
        self.assertEqual(InvoiceEmail.objects.filter(state='uncertain').count(),2)
        self.assertFalse(deliver_one())
        self.assertEqual(len(mail.outbox),0)
        self.assertContains(self.client.get('/beitraege/archiv/'),'doppelte E-Mails möglich')

    def test_interrupted_send_is_not_automatically_repeated(self):
        self.queue()
        InvoiceEmail.objects.update(state='sending',started_at=timezone.now()-timedelta(minutes=11))
        self.assertFalse(deliver_one())
        self.assertEqual(InvoiceEmail.objects.filter(state='uncertain').count(),2)

    def test_worker_rechecks_permissions_and_recipient(self):
        self.queue()
        Member.objects.filter(pk=self.member.pk).update(email='changed@example.org')
        while deliver_one(): pass
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(InvoiceEmail.objects.filter(state='failed').count(),1)
        InvoiceEmail.objects.update(state='queued')
        Access.objects.filter(user=self.users['treasurer']).update(role='member')
        while deliver_one(): pass
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(InvoiceEmail.objects.filter(state='failed').count(),2)

    def test_retry_is_scoped_and_sent_messages_cannot_be_retried(self):
        self.queue()
        while deliver_one(): pass
        delivery=InvoiceEmail.objects.first();url=f'/beitraege/e-mail/{delivery.pk}/erneut/'
        self.client.post(url,{'confirm_retry':'yes'});delivery.refresh_from_db();self.assertEqual(delivery.state,'sent')
        self.client.force_login(self.users['member'])
        self.assertEqual(self.client.post(url,{'confirm_retry':'yes'}).status_code,404)
        self.client.force_login(self.users['treasurer'])
        InvoiceEmail.objects.filter(pk=delivery.pk).update(club=self.other)
        self.assertEqual(self.client.post(url,{'confirm_retry':'yes'}).status_code,404)

    def test_english_form_defaults_and_states(self):
        self.client.post('/sprache/',{'language':'en'})
        response=self.client.get('/beitraege/e-mail/')
        self.assertContains(response,'Invoices by email')
        self.assertContains(response,'Email subject')
        self.assertContains(response,'Your membership fee')
        self.queue()
        self.assertContains(self.client.get('/beitraege/archiv/'),'Queued')

    def test_debit_mail_does_not_claim_receipt_or_change_prenotice(self):
        Payment.objects.filter(club=self.club).update(prenotified_on=None)
        self.queue(method='debit')
        while deliver_one(): pass
        self.assertEqual(len(mail.outbox),2)
        self.assertEqual(Payment.objects.filter(club=self.club,prenotified_on__isnull=True).count(),2)
        text=PdfReader(io.BytesIO(mail.outbox[0].attachments[0].content)).pages[0].extract_text()
        self.assertIn('Vorabinformation',text)
