"""Authenticated encryption for finance data, separate from the MFA key domain."""
import base64
import hashlib
from cryptography.fernet import Fernet
from django.conf import settings


def finance_cipher():
    key = hashlib.sha256(('openclubmanager:finance:v1:' + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_finance(value):
    return finance_cipher().encrypt(value.encode('utf-8')) if value else b''


def decrypt_finance(value):
    return finance_cipher().decrypt(bytes(value)).decode('utf-8') if value else ''
