from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone
from .models import Access, Passkey, TwoFactor

class SecurityMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        request.club = None
        request.role = None
        if request.user.is_authenticated:
            now = int(timezone.now().timestamp())
            if now - request.session.get('last_activity', now) > 1800 or now - request.session.get('login_time', now) > 28800:
                logout(request)
                return redirect('login')
            key_id = request.session.get('passkey_id')
            if key_id:
                # Removing this device also ends sessions authenticated with it.
                verified = Passkey.objects.filter(pk=key_id, user=request.user).exists()
                needs_reauthentication = not verified
            else:
                has_totp = TwoFactor.objects.filter(user=request.user, enabled=True).exists()
                verified = has_totp and request.session.get('mfa_verified')
                needs_reauthentication = not verified and (has_totp or request.user.passkeys.exists())
            if needs_reauthentication and request.path != '/abmelden/':
                logout(request)
                return redirect('login')
            if now - request.session.get('last_activity', 0) >= 60:
                request.session['last_activity'] = now
            access = Access.objects.select_related('club').filter(user=request.user)
            chosen = access.filter(club_id=request.session.get('club_id')).first() if request.session.get('club_id') else None
            chosen = chosen or access.first()
            if chosen:
                request.club, request.role = chosen.club, chosen.role
            safe_paths = ('/konto/', '/abmelden/', '/verein-wechseln/', '/static/', '/healthz/', '/sprache/')
            if settings.REQUIRE_PRIVILEGED_MFA and request.role and request.role != 'member' and not request.path.startswith(safe_paths) and not verified:
                return redirect('account')
        response = self.get_response(request)
        response['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if not request.path.startswith('/static/'):
            response['Cache-Control'] = 'no-store, private'
        return response
