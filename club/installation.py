import hashlib
import re
import secrets
import time
from datetime import timedelta

from django import forms
from django.utils.translation import gettext_noop
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import Access, Audit, Club, InstallationSetup
from .security import throttle


class InstallationForm(forms.Form):
    password = forms.CharField(label=_('Passwort'), max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}), help_text=_('Mindestens 12 Zeichen. Verwende ein eigenes Passwort für diese Anwendung.'))
    password_confirm = forms.CharField(label=_('Passwort wiederholen'), max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        data = super().clean()
        if data.get('password'):
            try:
                validate_password(data['password'], self.user)
            except ValidationError as error:
                self.add_error('password', error)
        if data.get('password') != data.get('password_confirm'):
            self.add_error('password_confirm', _('Die Passwörter stimmen nicht überein.'))
        return data


def prepare_setup(email, club_name, name):
    with transaction.atomic():
        InstallationSetup.objects.get_or_create(pk=1, defaults={'email': email, 'club_name': club_name, 'name': name})
        setup = InstallationSetup.objects.select_for_update().get(pk=1)
        if setup.completed_at or get_user_model().objects.exists() or Club.objects.exists():
            raise ValueError('Die Installation ist bereits eingerichtet. Es wird kein neuer Einrichtungszugang erstellt.')
        token = secrets.token_urlsafe(32)
        setup.token_hash = hashlib.sha256(token.encode()).hexdigest()
        setup.email, setup.club_name, setup.name = email, club_name, name
        setup.expires = timezone.now() + timedelta(hours=1)
        setup.save()
    return token


def valid_setup(digest, lock=False):
    query = InstallationSetup.objects.select_for_update() if lock else InstallationSetup.objects
    setup = query.filter(pk=1, completed_at__isnull=True, expires__gt=timezone.now()).first()
    if not setup or not digest or not secrets.compare_digest(setup.token_hash, digest):
        raise Http404
    if get_user_model().objects.exists() or Club.objects.exists():
        raise Http404
    return setup


@sensitive_post_parameters('password', 'password_confirm')
@require_http_methods(['GET', 'POST'])
def installation(request):
    if request.user.is_authenticated:
        raise Http404
    if throttle('installation', request.META.get('REMOTE_ADDR', ''), limit=30):
        raise Http404
    if request.method == 'GET' and 'token' in request.GET:
        token = request.GET['token']
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            raise Http404
        digest = hashlib.sha256(token.encode()).hexdigest()
        valid_setup(digest)
        request.session.cycle_key()
        request.session['installation_digest'] = digest
        response = redirect('installation')
        response['Referrer-Policy'] = 'no-referrer'
        return response
    digest = request.session.get('installation_digest', '')
    with transaction.atomic():
        setup = valid_setup(digest, lock=request.method == 'POST')
        user = get_user_model()(username=setup.email, email=setup.email, first_name=setup.name)
        form = InstallationForm(request.POST if request.method == 'POST' else None, user=user)
        if request.method == 'POST' and form.is_valid():
            user.set_password(form.cleaned_data['password'])
            user.save()
            club = Club.objects.create(name=setup.club_name)
            Access.objects.create(club=club, user=user, role='admin')
            Audit.objects.create(club=club, actor=user, action=gettext_noop('Installation eingerichtet'))
            setup.completed_at = timezone.now()
            setup.token_hash = ''
            setup.save(update_fields=['completed_at', 'token_hash'])
            request.session.pop('installation_digest', None)
            login(request, user, backend='club.auth.EmailBackend')
            request.session['login_time'] = int(time.time())
            request.session['club_id'] = str(club.pk)
            messages.success(request, _('Dein Zugang wurde eingerichtet. Aktiviere jetzt die Zwei-Faktor-Anmeldung.'))
            return redirect('account')
    response = render(request, 'auth/installation.html', {'form': form, 'setup': setup, 'title': _('Verein einrichten')})
    # The token has already been removed from the URL. HTTPS form posts need a
    # same-origin Referer when the browser does not send an Origin header.
    response['Referrer-Policy'] = 'same-origin'
    return response
