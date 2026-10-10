"""Durable, per-invoice outbox. SMTP uncertainty never triggers an automatic retry."""
import json
from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext_lazy, gettext_noop, override
from .encryption import encrypt_finance, decrypt_finance
from .invoices import render_invoices
from .models import Access, Audit, InvoiceEmail
from .permissions import FINANCE


def recipient(payment):
    value = payment.member.email.strip()
    try:
        validate_email(value)
        if any(c in value for c in '\r\n'): raise ValidationError('header')
    except ValidationError:
        raise ValidationError(gettext_lazy('%(member)s: Eine gültige E-Mail-Adresse fehlt.') % {'member': payment.member}) from None
    return value


def queue_email(request, invoice, address, subject, body, language):
    payload = {'to':address, 'from':settings.DEFAULT_FROM_EMAIL, 'subject':subject,
               'body':body, 'language':language}
    delivery = InvoiceEmail.objects.create(club=request.club, invoice=invoice,
        created_by=request.user, encrypted_payload=encrypt_finance(json.dumps(payload, ensure_ascii=False)))
    Audit.objects.create(club=request.club, actor=request.user, action=gettext_noop('Beitrags-E-Mail vorgemerkt'),
                         object_type='InvoiceEmail', object_id=str(delivery.pk))
    return delivery


def deliver_one():
    # An interrupted SMTP exchange may have delivered the message. Do not resend it.
    InvoiceEmail.objects.filter(state='sending', started_at__lt=timezone.now()-timedelta(minutes=10)).update(state='uncertain')
    candidate = InvoiceEmail.objects.filter(state='queued').order_by('created_at').values_list('pk', flat=True).first()
    if not candidate: return False
    claimed = InvoiceEmail.objects.filter(pk=candidate, state='queued').update(
        state='sending', started_at=timezone.now(), attempts=F('attempts')+1)
    if not claimed: return True
    delivery = InvoiceEmail.objects.select_related('invoice__payment__member','invoice__payment__fee_type').get(pk=candidate)
    connection = None
    smtp_started = False
    try:
        invoice = delivery.invoice
        payment = invoice.payment
        if (invoice.club_id != delivery.club_id or payment.club_id != delivery.club_id
                or payment.member.club_id != delivery.club_id or payment.fee_type.club_id != delivery.club_id):
            raise ValueError('scope')
        if not Access.objects.filter(club_id=delivery.club_id, user_id=delivery.created_by_id, user__is_active=True, role__in=FINANCE).exists():
            raise ValueError('permission')
        if settings.REQUIRE_PRIVILEGED_MFA:
            from .models import TwoFactor
            if not TwoFactor.objects.filter(user_id=delivery.created_by_id, enabled=True).exists():
                raise ValueError('mfa')
        payload = json.loads(decrypt_finance(delivery.encrypted_payload))
        if recipient(payment) != payload['to']: raise ValueError('recipient changed')
        with override(payload['language']):
            attachment = render_invoices([invoice])
        connection = get_connection(fail_silently=False)
        message = EmailMessage(payload['subject'], payload['body'], payload['from'], [payload['to']],
                               connection=connection, headers={'Message-ID':f'<{delivery.pk}@openclubmanager.local>'})
        message.attach(f'beitrag-{invoice.number}.pdf', attachment, 'application/pdf')
        # Validate all MIME headers before contacting the mail server.
        message.message()
        connection.open()
        smtp_started = True
        if message.send(fail_silently=False) != 1: raise RuntimeError('not accepted')
        with transaction.atomic():
            InvoiceEmail.objects.filter(pk=candidate).update(state='sent', sent_at=timezone.now())
            Audit.objects.create(club_id=delivery.club_id, actor_id=delivery.created_by_id,
                action=gettext_noop('Beitrags-E-Mail vom Mailserver angenommen'), object_type='InvoiceEmail', object_id=str(candidate))
    except Exception:
        # No SMTP exception text, addresses, message bodies or attachments in logs/database errors.
        state = 'uncertain' if smtp_started else 'failed'
        InvoiceEmail.objects.filter(pk=candidate).update(state=state)
        Audit.objects.create(club_id=delivery.club_id, actor_id=delivery.created_by_id,
            action=gettext_noop('Beitrags-E-Mail Status unklar') if smtp_started else gettext_noop('Beitrags-E-Mail nicht versandt'),
            object_type='InvoiceEmail', object_id=str(candidate))
    finally:
        if connection is not None:
            try: connection.close()
            except Exception: pass
    return True
