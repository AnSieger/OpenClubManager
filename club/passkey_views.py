import json
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _, gettext_noop
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from . import passkeys
from .models import Access, Passkey, PasskeyChallenge, TwoFactor
from .security import audit, recent_passkey, throttle, verify_totp


def _failure(text, status=400):
    return JsonResponse({'error': text}, status=status)


def _credential(request):
    if request.content_type != 'application/json' or len(request.body) > 65536:
        raise passkeys.PasskeyError()
    try:
        payload = json.loads(request.body)
    except (ValueError, RecursionError):
        raise passkeys.PasskeyError() from None
    if not isinstance(payload, dict) or not isinstance(payload.get('credential'), dict):
        raise passkeys.PasskeyError()
    return payload['credential']


def _confirm_management(request, user):
    if throttle('account', str(user.pk), limit=15):
        return _('Zu viele Versuche. Bitte in 15 Minuten erneut versuchen.')
    password = request.POST.get('password', '')
    if not password or len(password) > 128 or not user.check_password(password):
        return _('Das aktuelle Passwort ist ungültig.')
    if recent_passkey(request):
        return None
    if TwoFactor.objects.filter(user=user, enabled=True).exists():
        if not verify_totp(user, request.POST.get('otp', '').strip()):
            return _('Der Authenticator-Code ist ungültig. Bitte verwende einen neuen Code.')
    elif user.passkeys.exists():
        return _('Melde dich erneut mit einem Passkey an, um deine Sicherheitsschlüssel zu verwalten.')
    return None


@require_POST
def passkey_login_begin(request):
    if request.user.is_authenticated:
        return _failure(_('Du bist bereits angemeldet.'))
    if throttle('passkey-login-ip', request.META.get('REMOTE_ADDR', ''), limit=60):
        return _failure(_('Zu viele Anmeldeversuche. Bitte versuche es in 15 Minuten erneut.'), 429)
    try:
        return JsonResponse(passkeys.begin_authentication(request))
    except passkeys.PasskeyError:
        return _failure(_('Die Passkey-Anmeldung ist unter dieser Adresse nicht verfügbar.'))


@require_POST
def passkey_login_finish(request):
    if request.user.is_authenticated:
        return _failure(_('Du bist bereits angemeldet.'))
    try:
        key = passkeys.finish_authentication(request, _credential(request))
    except passkeys.PasskeyError:
        return _failure(_('Passkey-Anmeldung fehlgeschlagen. Bitte starte die Anmeldung erneut.'))
    request.session.pop('pending_totp', None)
    login(request, key.user, backend='club.auth.EmailBackend')
    now = int(time.time())
    request.session['login_time'] = now
    request.session['mfa_verified'] = True
    request.session['passkey_id'] = key.pk
    request.session['passkey_verified_at'] = now
    audit(request, gettext_noop('Anmeldung mit Passkey'))
    return JsonResponse({'redirect': reverse('dashboard')})


@login_required
@require_POST
@sensitive_post_parameters('password', 'otp')
def passkey_register_begin(request):
    name = request.POST.get('name', '').strip()
    if not name or len(name) > 80:
        return _failure(_('Bitte gib einen Namen mit höchstens 80 Zeichen ein.'))
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        error = _confirm_management(request, user)
        if error:
            return _failure(error)
        try:
            return JsonResponse(passkeys.begin_registration(request, name))
        except passkeys.PasskeyError:
            return _failure(_('Der Passkey konnte nicht eingerichtet werden. Bitte versuche es erneut.'))


@login_required
@require_POST
def passkey_register_finish(request):
    try:
        key = passkeys.finish_registration(request, _credential(request))
    except passkeys.PasskeyError:
        return _failure(_('Der Passkey konnte nicht eingerichtet werden. Bitte versuche es erneut.'))
    audit(request, gettext_noop('Passkey hinzugefügt'), key)
    if not request.session.get('mfa_verified'):
        # Authentication checks possession of the newly registered private key.
        logout(request)
        messages.success(request, _('Passkey gespeichert. Melde dich jetzt mit deinem Passkey an.'))
        return JsonResponse({'redirect': reverse('login')})
    messages.success(request, _('Passkey gespeichert.'))
    return JsonResponse({'redirect': reverse('account')})


@login_required
@require_POST
@sensitive_post_parameters('password', 'otp')
def passkey_remove(request, pk):
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        key = get_object_or_404(Passkey, user=user, pk=pk)
        error = _confirm_management(request, user)
        if error:
            messages.error(request, error)
            return redirect('account')
        if (settings.REQUIRE_PRIVILEGED_MFA and Access.objects.filter(user=user).exclude(role='member').exists()
                and not TwoFactor.objects.filter(user=user, enabled=True).exists()
                and not user.passkeys.exclude(pk=key.pk).exists()):
            messages.error(request, _('Richte zuerst einen weiteren Passkey oder eine Authenticator-App ein.'))
            return redirect('account')
        PasskeyChallenge.objects.filter(user=user).delete()
        audit(request, gettext_noop('Passkey entfernt'), key)
        key.delete()
    if request.session.get('passkey_id') == pk:
        logout(request)
        messages.success(request, _('Passkey entfernt. Bitte melde dich erneut an.'))
        return redirect('login')
    messages.success(request, _('Passkey entfernt.'))
    return redirect('account')
