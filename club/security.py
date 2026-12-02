import base64
import hashlib
import time
from datetime import timedelta
from cryptography.fernet import Fernet
import pyotp
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Audit, Passkey, Throttle, TwoFactor


def mfa_user_ids():
    return TwoFactor.objects.filter(enabled=True).order_by().values_list('user_id', flat=True).union(
        Passkey.objects.order_by().values_list('user_id', flat=True)
    )


def recent_passkey(request):
    verified_at = request.session.get('passkey_verified_at', 0)
    key_id = request.session.get('passkey_id')
    return bool(key_id and 0 <= time.time() - verified_at <= 300
                and Passkey.objects.filter(pk=key_id, user=request.user).exists())

def cipher():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('mfa:' + settings.SECRET_KEY).encode()).digest()))

def audit(request, action, obj=None, club=None):
    Audit.objects.create(club=club or getattr(request, 'club', None), actor=request.user if request.user.is_authenticated else None, action=action, object_type=type(obj).__name__ if obj else '', object_id=str(obj.pk) if obj else '')

def throttle(namespace, value, limit=5, seconds=900):
    key = hashlib.sha256((namespace + ':' + value.lower()).encode()).hexdigest()
    with transaction.atomic():
        obj, _ = Throttle.objects.select_for_update().get_or_create(key=key)
        if obj.window < timezone.now() - timedelta(seconds=seconds):
            obj.count = 0
            obj.window = timezone.now()
        obj.count += 1
        obj.save()
        return obj.count > limit

def clear_throttle(namespace, value):
    key = hashlib.sha256((namespace + ':' + value.lower()).encode()).hexdigest()
    Throttle.objects.filter(key=key).delete()

def verify_totp(user, code):
    with transaction.atomic():
        mfa = TwoFactor.objects.select_for_update().filter(user=user, enabled=True).first()
        if not mfa or not code or len(code) != 6 or not code.isdigit(): return False
        totp = pyotp.TOTP(cipher().decrypt(bytes(mfa.secret)).decode())
        current = int(time.time()) // 30
        for step in (current - 1, current, current + 1):
            if step > mfa.last_step and pyotp.utils.strings_equal(totp.at(step * 30), code):
                mfa.last_step = step
                mfa.save(update_fields=['last_step'])
                return True
        return False
