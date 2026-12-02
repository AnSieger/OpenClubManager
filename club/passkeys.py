"""WebAuthn registration and discoverable passkey authentication."""
import json
import re
import struct
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from cryptography.exceptions import UnsupportedAlgorithm
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from fido2 import cbor
from fido2.server import Fido2Server
from fido2.utils import websafe_decode
from fido2.webauthn import (
    AttestedCredentialData, AuthenticationResponse, PublicKeyCredentialDescriptor,
    PublicKeyCredentialRpEntity, PublicKeyCredentialUserEntity, RegistrationResponse,
    ResidentKeyRequirement, UserVerificationRequirement,
)

from .models import Passkey, PasskeyChallenge, PasskeyUserHandle


class PasskeyError(ValueError):
    """The ceremony expired or the credential could not be verified."""


_LIFETIME = timedelta(minutes=5)
_ENCODED = re.compile(r'[A-Za-z0-9_-]+')
# The library's JSON, CBOR and cryptography decoders expose different exceptions.
_INVALID_RESPONSE = (ValueError, TypeError, LookupError, AttributeError, AssertionError,
                     OverflowError, RecursionError, struct.error, UnsupportedAlgorithm)


def _relying_party(request):
    # get_host() enforces ALLOWED_HOSTS. Never take the expected origin from client JSON.
    address = urlsplit(f'{request.scheme}://{request.get_host()}')
    host = address.hostname
    if not host or len(host) > 253 or (address.scheme != 'https' and host not in ('localhost', '127.0.0.1', '::1')):
        raise PasskeyError('A secure origin is required.')
    authority = f'[{host}]' if ':' in host else host
    try:
        port = address.port
    except ValueError as exc:
        raise PasskeyError('Invalid origin port.') from exc
    if port is not None and port != (443 if address.scheme == 'https' else 80):
        authority += f':{port}'
    origin = f'{address.scheme}://{authority}'
    server = Fido2Server(PublicKeyCredentialRpEntity(id=host, name='OpenClubManager'),
                         verify_origin=lambda value: value == origin)
    server.timeout = int(_LIFETIME.total_seconds() * 1000)
    return server, origin


def _save_challenge(request, origin, state, *, user=None, name=''):
    slot = 'passkey_registration' if user else 'passkey_authentication'
    previous = request.session.get(slot)
    now = timezone.now()
    PasskeyChallenge.objects.filter(expires_at__lte=now).delete()
    if previous:
        PasskeyChallenge.objects.filter(pk=previous).delete()
    challenge = PasskeyChallenge.objects.create(
        origin=origin, state=state, user=user, name=name, expires_at=now + _LIFETIME,
    )
    request.session[slot] = str(challenge.pk)


def _take_challenge(request, origin, *, user=None):
    slot = 'passkey_registration' if user else 'passkey_authentication'
    token = request.session.pop(slot, None)
    pending = PasskeyChallenge.objects.filter(
        pk=token, origin=origin, user=user, expires_at__gt=timezone.now(),
    )
    challenge = pending.first()
    # A conditional DELETE grants the ceremony to one request across all workers.
    if challenge is None or not pending.delete()[0]:
        raise PasskeyError('Challenge unavailable.')
    return challenge


def begin_registration(request, name):
    if not request.user.is_authenticated or not request.user.is_active:
        raise PasskeyError('Account unavailable.')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise PasskeyError('Invalid passkey name.')
    server, origin = _relying_party(request)
    identity, _ = PasskeyUserHandle.objects.get_or_create(user=request.user)
    user = PublicKeyCredentialUserEntity(
        id=identity.handle.bytes, name=request.user.get_username(),
        display_name=request.user.get_full_name() or request.user.get_username(),
    )
    descriptors = [
        PublicKeyCredentialDescriptor(type='public-key', id=bytes(key_id))
        for key_id in request.user.passkeys.values_list('credential_id', flat=True)
    ]
    options, state = server.register_begin(
        user, descriptors, resident_key_requirement=ResidentKeyRequirement.REQUIRED,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    _save_challenge(request, origin, state, user=request.user, name=name.strip())
    return dict(options)


def begin_authentication(request):
    server, origin = _relying_party(request)
    options, state = server.authenticate_begin(user_verification=UserVerificationRequirement.REQUIRED)
    _save_challenge(request, origin, state)
    return dict(options)


def _parse_credential(credential, response_type):
    # Only feed bounded base64url strings into the library's binary decoders.
    if credential['type'] != 'public-key' or credential['rawId'] != credential['id']:
        raise PasskeyError('Invalid credential.')
    raw_id = credential['rawId']
    if not isinstance(raw_id, str) or len(raw_id) > 1364 or not _ENCODED.fullmatch(raw_id):
        raise PasskeyError('Invalid credential ID.')
    fields = ['clientDataJSON']
    if response_type is RegistrationResponse:
        fields.append('attestationObject')
    else:
        fields.extend(('authenticatorData', 'signature', 'userHandle'))
    response = {}
    for field in fields:
        value = credential['response'][field]
        if not isinstance(value, str) or len(value) > 65536 or not _ENCODED.fullmatch(value):
            raise PasskeyError('Invalid credential response.')
        response[field] = value
    client_data = json.loads(websafe_decode(response['clientDataJSON']))
    if not isinstance(client_data['challenge'], str) or client_data.get('crossOrigin', False) is not False:
        raise PasskeyError('Invalid client data.')
    if response_type is RegistrationResponse:
        attestation = cbor.decode(websafe_decode(response['attestationObject']))
        if not isinstance(attestation['authData'], bytes):
            raise PasskeyError('Invalid attestation data.')
    return response_type.from_dict({'rawId': raw_id, 'response': response})


def _verify_registration(server, challenge, credential):
    try:
        response = _parse_credential(credential, RegistrationResponse)
        auth_data = server.register_complete(challenge.state, response)
        key = auth_data.credential_data
        if key is None or key.credential_id != response.raw_id:
            raise PasskeyError('Invalid credential ID.')
        if key.public_key.get(3) not in [param.alg for param in server.allowed_algorithms]:
            raise PasskeyError('Unsupported public key.')
        if auth_data.is_backed_up() and not auth_data.is_backup_eligible():
            raise PasskeyError('Inconsistent backup flags.')
        return auth_data
    except _INVALID_RESPONSE as exc:
        raise PasskeyError('Invalid registration.') from exc


def finish_registration(request, credential):
    server, origin = _relying_party(request)
    if not request.user.is_authenticated:
        raise PasskeyError('Account unavailable.')
    with transaction.atomic():
        # Serialize changes to an account's authentication factors, including recovery.
        user = get_user_model().objects.select_for_update().filter(pk=request.user.pk, is_active=True).first()
        if user is None:
            raise PasskeyError('Account unavailable.')
        challenge = _take_challenge(request, origin, user=user)
        try:
            data = _verify_registration(server, challenge, credential)
            with transaction.atomic():
                key = Passkey.objects.create(
                    user=user, name=challenge.name, credential_id=data.credential_data.credential_id,
                    credential_data=bytes(data.credential_data), sign_count=data.counter,
                    backup_eligible=data.is_backup_eligible(),
                )
        except (IntegrityError, PasskeyError):
            # Commit the challenge consumption even for a rejected response.
            pass
        else:
            PasskeyChallenge.objects.filter(user=user).delete()
            return key
    raise PasskeyError('Invalid registration.')


def finish_authentication(request, credential):
    server, origin = _relying_party(request)
    challenge = _take_challenge(request, origin)
    try:
        response = _parse_credential(credential, AuthenticationResponse)
        handle = uuid.UUID(bytes=response.response.user_handle)
    except _INVALID_RESPONSE as exc:
        raise PasskeyError('Invalid authentication.') from exc
    with transaction.atomic():
        key = Passkey.objects.select_for_update(of=('self',)).select_related('user').filter(
            credential_id=response.raw_id, user__passkeyuserhandle__handle=handle, user__is_active=True,
        ).first()
        if key is None:
            raise PasskeyError('Invalid authentication.')
        try:
            server.authenticate_complete(challenge.state, [AttestedCredentialData(bytes(key.credential_data))], response)
        except _INVALID_RESPONSE as exc:
            raise PasskeyError('Invalid authentication.') from exc
        data = response.response.authenticator_data
        if data.is_backup_eligible() != key.backup_eligible or (data.is_backed_up() and not key.backup_eligible):
            raise PasskeyError('Inconsistent backup flags.')
        if (key.sign_count or data.counter) and data.counter <= key.sign_count:
            raise PasskeyError('Invalid signature counter.')
        key.sign_count = data.counter
        key.last_used_at = timezone.now()
        key.save(update_fields=['sign_count', 'last_used_at'])
        return key
