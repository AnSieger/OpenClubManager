"""Synthetic data exclusively for the disposable production verification stack."""
import base64
import io
import json
import secrets
import os
from datetime import date
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.contrib.auth import get_user_model
from PIL import Image
from club.models import Club, Access, TwoFactor, FinanceSettings, Member, FeeType, Payment, ClubLogo, SepaBatch, InvoiceEmail
from club.security import cipher
from club.encryption import encrypt_finance
from club.invoices import create_invoice

assert os.environ['DJANGO_DEBUG'] == '0'
assert not get_user_model().objects.exists(), 'Verification requires an empty disposable database.'
password = secrets.token_urlsafe(32)
user = get_user_model().objects.create_user(username='verification@fixture.invalid', email='verification@fixture.invalid', password=password)
club = Club.objects.create(name='Synthetic Production Verification')
Access.objects.create(club=club, user=user, role='admin')
secret = 'JBSWY3DPEHPK3PXP'
TwoFactor.objects.create(user=user, enabled=True, secret=cipher().encrypt(secret.encode()))
settings = FinanceSettings.objects.create(club=club, creditor_name=club.name, street='Fixture Street', house_number='1', postcode='20095', town='Hamburg')
settings.iban = 'DE89370400440532013000'; settings.save()
member = Member.objects.create(club=club, first_name='Synthetic', last_name='Member', number='VERIFY-001', address='Fixture Street 1\n20095 Hamburg')
fee = FeeType.objects.create(club=club, name='Fixture contribution', amount=10)
payment = Payment.objects.create(club=club, member=member, fee_type=fee, amount=10, year=2026, due=date(2026, 11, 1))
image = io.BytesIO(); Image.new('RGBA', (32, 32), 'navy').save(image, format='PNG')
ClubLogo.objects.create(club=club, image=image.getvalue())
invoice = create_invoice(settings, payment, 'transfer')
# A completed synthetic delivery exercises encrypted outbox recovery without sending mail.
InvoiceEmail.objects.create(club=club, invoice=invoice, created_by=user, state='sent',
    encrypted_payload=encrypt_finance(json.dumps({'to':'recipient@fixture.invalid', 'from':'fixture@production-qa.test',
        'subject':'Synthetic contribution', 'body':'Synthetic message', 'language':'en'})))
# Output is captured privately by the verification process, never printed to the terminal.
print(json.dumps({'password': password, 'otp_secret': secret}))
