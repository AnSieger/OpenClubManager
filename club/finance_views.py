from .sorting import render_sorted as render
from django.utils.translation import gettext_lazy, gettext_noop, get_language
from decimal import Decimal
from functools import wraps
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from .views import club_required
from .permissions import FINANCE
from .models import Club, Payment, FinanceSettings, SepaMandate, ContributionInvoice, SepaBatch, InvoiceEmail
from .finance_forms import FinanceSettingsForm, MandateForm, FinanceSelectionForm, InvoiceSelectionForm, InvoiceEmailForm, PLACEHOLDERS
from .encryption import encrypt_finance, decrypt_finance
from .invoices import letter_snapshot, create_invoice, render_invoices, snapshot
from .sepa import build_xml
from .security import audit
from .invoice_email import recipient, queue_email


def finance_required(view):
    @club_required
    @wraps(view)
    def wrapped(request,*args,**kwargs):
        if request.role not in FINANCE: raise Http404
        return view(request,*args,**kwargs)
    return wrapped


def download(content,kind,name):
    response = HttpResponse(content,content_type=kind)
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    return response


def selection_data(request):
    # A POST from the contribution table only preselects entries; it never exports.
    return request.POST if request.method == 'POST' and request.POST.get('action') in ('preview','generate') else None


def load_payments(request,form,lock=False):
    qs = Payment.objects.filter(club=request.club,pk__in=form.cleaned_data['payments'].values_list('pk',flat=True))
    if lock: qs = qs.select_for_update(of=('self',))
    return list(qs.select_related('member','member__sepa_mandate','fee_type').order_by('member__last_name','member__first_name','pk'))


@finance_required
def finance_settings(request):
    with transaction.atomic():
        if request.method == 'POST': Club.objects.select_for_update().get(pk=request.club.pk)
        settings,_ = FinanceSettings.objects.get_or_create(club=request.club,defaults={'creditor_name':request.club.name if len(request.club.name)<=70 else '', 'town':request.club.city if len(request.club.city)<=35 else ''})
        form = FinanceSettingsForm(request.POST if request.method == 'POST' else None,instance=settings)
        original_id = settings.creditor_id
        if request.method == 'POST' and form.is_valid():
            if original_id and form.cleaned_data['creditor_id'] != original_id and (SepaBatch.objects.filter(club=request.club).exists() or ContributionInvoice.objects.filter(club=request.club).exists()):
                form.add_error('creditor_id',gettext_lazy('Eine bereits verwendete Gläubiger-ID kann nicht überschrieben werden. Ein Gläubigerwechsel benötigt neue Mandate.'))
            else:
                form.save(); audit(request,gettext_noop('Finanzvorlage geändert'))
                messages.success(request,gettext_lazy('Kontodaten und Briefvorlage gespeichert.'))
                return redirect('finance_settings')
    return render(request,'finance/settings.html',{'title':gettext_lazy('Kontodaten & Briefvorlage'),'active':'finance','form':form,'placeholders':PLACEHOLDERS,'has_iban':bool(settings.encrypted_iban)})


@finance_required
def mandates(request):
    return render(request,'finance/mandates.html',{'title':gettext_lazy('SEPA-Mandate'),'active':'finance','mandates':SepaMandate.objects.filter(club=request.club).select_related('member')})


@finance_required
def mandate_edit(request,pk=None):
    with transaction.atomic():
        if request.method == 'POST': Club.objects.select_for_update().get(pk=request.club.pk)
        obj = get_object_or_404(SepaMandate,club=request.club,pk=pk) if pk else SepaMandate(club=request.club)
        form = MandateForm(request.POST if request.method == 'POST' else None,request=request,instance=obj)
        if request.method == 'POST' and form.is_valid():
            saved = form.save(); audit(request,gettext_noop('SEPA-Mandat geändert') if pk else gettext_noop('SEPA-Mandat erfasst'),saved)
            messages.success(request,gettext_lazy('SEPA-Mandat gespeichert.'))
            return redirect('mandates')
    return render(request,'finance/mandate_form.html',{'title':gettext_lazy('SEPA-Mandat bearbeiten') if pk else gettext_lazy('SEPA-Mandat anlegen'),'active':'finance','form':form})


@finance_required
def invoice_generate(request):
    settings,_ = FinanceSettings.objects.get_or_create(club=request.club)
    form = InvoiceSelectionForm(selection_data(request),request=request,initial={'payments':request.POST.getlist('payments') if request.method == 'POST' else []})
    previews = []
    if form.is_bound and form.is_valid():
        try:
            with transaction.atomic():
                Club.objects.select_for_update().get(pk=request.club.pk)
                settings = FinanceSettings.objects.select_for_update().get(club=request.club)
                payments = load_payments(request,form,lock=True)
                method = form.cleaned_data['method']
                # Validate every letter before allocating any number or creating a snapshot.
                for payment in payments:
                    existing = ContributionInvoice.objects.filter(club=request.club,payment=payment).first()
                    if existing:
                        data = snapshot(existing)
                        if data['method'] != method: raise ValidationError(gettext_lazy('Für einen ausgewählten Beitrag existiert bereits ein Schreiben mit anderer Zahlungsart. Bitte die ursprüngliche Zahlungsart auswählen.'))
                    else:
                        data = letter_snapshot(settings,payment,method,gettext_lazy('Vorschau'))
                    previews.append(data)
                if request.POST['action'] == 'generate':
                    invoices = [create_invoice(settings,payment,method) for payment in payments]
                    content = render_invoices(invoices)
                    audit(request,gettext_noop('Beitragsschreiben erzeugt'))
                    return download(content,'application/pdf','openclubmanager-beitragsschreiben.pdf')
        except ValidationError as exc:
            for message in exc.messages: form.add_error(None,message)
            previews = []
    return render(request,'finance/generate.html',{'title':gettext_lazy('Rechnung erzeugen'),'active':'finance','form':form,'mode':'invoice','previews':previews})


@finance_required
def invoice_email(request):
    settings,_ = FinanceSettings.objects.get_or_create(club=request.club)
    data = request.POST if request.method == 'POST' and request.POST.get('action') in ('preview','send') else None
    form = InvoiceEmailForm(data, request=request, initial={
        'payments':request.POST.getlist('payments') if request.method == 'POST' else [],
        'subject':gettext_lazy('Dein Mitgliedsbeitrag'),
        'body':gettext_lazy('Guten Tag,\n\nim Anhang findest du dein Beitragsschreiben. Vielen Dank für deine Unterstützung unseres Vereins.\n\nMit freundlichen Grüßen\nDer Vorstand')})
    previews = []
    if form.is_bound and form.is_valid():
        try:
            with transaction.atomic():
                Club.objects.select_for_update().get(pk=request.club.pk)
                settings = FinanceSettings.objects.select_for_update().get(club=request.club)
                payments = load_payments(request,form,lock=True)
                method = form.cleaned_data['method']
                for payment in payments:
                    if payment.paid_on: raise ValidationError(gettext_lazy('Bezahlte Beiträge können nicht versandt werden.'))
                    address = recipient(payment)
                    existing = ContributionInvoice.objects.filter(club=request.club,payment=payment).first()
                    if existing:
                        if InvoiceEmail.objects.filter(invoice=existing).exists():
                            raise ValidationError(gettext_lazy('Für einen ausgewählten Beitrag wurde bereits ein E-Mail-Versand angelegt. Bitte den Status im Schreibenarchiv prüfen.'))
                        letter = snapshot(existing)
                        if letter['method'] != method:
                            raise ValidationError(gettext_lazy('Für einen ausgewählten Beitrag existiert bereits ein Schreiben mit anderer Zahlungsart. Bitte die ursprüngliche Zahlungsart auswählen.'))
                    else:
                        letter = letter_snapshot(settings,payment,method,gettext_lazy('Vorschau'))
                    previews.append({**letter, 'email':address})
                if request.POST['action'] == 'send':
                    if request.POST.get('confirm_send') != 'yes':
                        raise ValidationError(gettext_lazy('Bitte den Versand an die angezeigten Empfänger bestätigen.'))
                    for payment,preview in zip(payments,previews):
                        invoice = create_invoice(settings,payment,method)
                        queue_email(request,invoice,preview['email'],form.cleaned_data['subject'],form.cleaned_data['body'],get_language())
                    messages.success(request,gettext_lazy('Die Beitrags-E-Mails wurden zum Versand vorgemerkt. Den Status findest du im Schreibenarchiv.'))
                    return redirect('invoice_archive')
        except ValidationError as exc:
            for message in exc.messages: form.add_error(None,message)
            previews = []
    return render(request,'finance/generate.html',{'title':gettext_lazy('Rechnungen per E-Mail'),'active':'finance','form':form,'mode':'email','previews':previews})


@finance_required
@require_POST
def invoice_email_retry(request,pk):
    with transaction.atomic():
        Club.objects.select_for_update().get(pk=request.club.pk)
        delivery = get_object_or_404(InvoiceEmail.objects.select_for_update(),club=request.club,pk=pk)
        if delivery.state not in ('failed','uncertain'):
            messages.error(request,gettext_lazy('Dieser Versandauftrag kann nicht erneut vorgemerkt werden.'))
        elif request.POST.get('confirm_retry') != 'yes':
            messages.error(request,gettext_lazy('Bitte die erneute Zustellung bestätigen. Bei unklarem Status sind doppelte E-Mails möglich.'))
        else:
            delivery.state = 'queued'
            delivery.started_at = None
            delivery.created_by = request.user
            delivery.save(update_fields=['state','started_at','created_by','updated_at'])
            audit(request,gettext_noop('Beitrags-E-Mail erneut vorgemerkt'),delivery)
            messages.success(request,gettext_lazy('Der Versandauftrag wurde erneut vorgemerkt.'))
    return redirect('invoice_archive')


@finance_required
def invoice_archive(request):
    return render(request,'finance/archive.html',{'title':gettext_lazy('Schreiben & SEPA-Exporte'),'active':'finance',
        'invoices':ContributionInvoice.objects.filter(club=request.club).select_related('payment__member','email_delivery').order_by('-created_at'),
        'batches':SepaBatch.objects.filter(club=request.club)})


@finance_required
def invoice_download(request,pk):
    invoice = get_object_or_404(ContributionInvoice,club=request.club,pk=pk)
    audit(request,gettext_noop('Beitragsschreiben heruntergeladen'),invoice)
    return download(render_invoices([invoice]),'application/pdf',f'beitrag-{invoice.number}.pdf')


@finance_required
def sepa_generate(request):
    settings,_ = FinanceSettings.objects.get_or_create(club=request.club)
    form = FinanceSelectionForm(selection_data(request),request=request,initial={'payments':request.POST.getlist('payments') if request.method == 'POST' else []})
    summary = None
    if form.is_bound and form.is_valid():
        try:
            with transaction.atomic():
                Club.objects.select_for_update().get(pk=request.club.pk)
                settings = FinanceSettings.objects.select_for_update().get(club=request.club)
                payments = load_payments(request,form,lock=True)
                xml,message_id = build_xml(settings,payments)
                summary = {'count':len(payments),'total':sum((p.amount for p in payments),Decimal('0.00')),'payments':payments,'creditor':settings.creditor_name}
                if request.POST['action'] == 'generate':
                    batch = SepaBatch.objects.create(club=request.club,message_id=message_id,count=len(payments),total=summary['total'],encrypted_xml=encrypt_finance(xml.decode('utf-8')),created_by=request.user)
                    Payment.objects.filter(pk__in=[p.pk for p in payments],club=request.club).update(sepa_batch=batch)
                    SepaMandate.objects.filter(club=request.club,member_id__in=[p.member_id for p in payments],sequence__in=['OOFF','FNAL']).update(terminal_batch=batch)
                    audit(request,gettext_noop('SEPA-XML exportiert'),batch)
                    return download(xml,'application/xml',f'sepa-{message_id}.xml')
        except ValidationError as exc:
            for message in exc.messages: form.add_error(None,message)
    return render(request,'finance/generate.html',{'title':gettext_lazy('SEPA-XML erzeugen'),'active':'finance','form':form,'mode':'sepa','summary':summary})


@finance_required
def batch_download(request,pk):
    batch = get_object_or_404(SepaBatch,club=request.club,pk=pk,cancelled_at=None)
    audit(request,gettext_noop('SEPA-XML erneut heruntergeladen'),batch)
    return download(decrypt_finance(batch.encrypted_xml).encode('utf-8'),'application/xml',f'sepa-{batch.message_id}.xml')


@finance_required
@require_POST
def batch_cancel(request,pk):
    with transaction.atomic():
        Club.objects.select_for_update().get(pk=request.club.pk)
        batch = get_object_or_404(SepaBatch.objects.select_for_update(),club=request.club,pk=pk,cancelled_at=None)
        if request.POST.get('not_submitted') != 'yes':
            messages.error(request,gettext_lazy('Bitte bestätigen, dass die Datei nicht eingereicht oder vollständig von der Bank zurückgewiesen wurde.'))
        else:
            batch.cancelled_at = timezone.now(); batch.save(update_fields=['cancelled_at'])
            Payment.objects.filter(club=request.club,sepa_batch=batch).update(sepa_batch=None)
            SepaMandate.objects.filter(club=request.club,terminal_batch=batch).update(terminal_batch=None)
            audit(request,gettext_noop('SEPA-Export intern verworfen'),batch)
            messages.success(request,gettext_lazy('Export intern verworfen. Das löst keine Stornierung bei der Bank aus. Beiträge können erneut exportiert werden.'))
    return redirect('invoice_archive')
