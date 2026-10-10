from .sorting import render_sorted as render
from .sorting import sort_rows, RESOURCE_COLUMNS, person
from django.utils.translation import gettext_lazy, gettext_noop, ngettext
import hashlib
import base64
import io
import secrets
import time
import uuid
import zipfile
from datetime import timedelta
from decimal import Decimal
from functools import wraps
from xml.sax.saxutils import escape
import pyotp
import qrcode
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import PasswordResetView
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from django.db.models import Q, Sum, Exists, OuterRef
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import *
from .forms import ScopedForm, FORM_FIELDS, SignupForm, InviteForm, ProfileForm, RELATED_LABELS, ClubLogoForm
from .permissions import RESOURCES, MANAGERS, FINANCE, scoped, can_write, audience, own_members
from .security import cipher, audit, throttle, clear_throttle, verify_totp
from .birthdays import annual_birthdays

def club_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.club: return redirect('clubs')
        return view(request, *args, **kwargs)
    return wrapped

def checked_uuid(value):
    try: return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError): raise Http404

def finance_lock(view):
    @wraps(view)
    def wrapped(request,key,*args,**kwargs):
        if key == 'beitraege':
            with transaction.atomic():
                Club.objects.select_for_update().get(pk=request.club.pk)
                return view(request,key,*args,**kwargs)
        return view(request,key,*args,**kwargs)
    return wrapped

def health(request):
    from django.db import connection
    from django.db import DatabaseError
    try:
        with connection.cursor() as cursor: cursor.execute('SELECT 1')
    except DatabaseError:
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok'})

def signin(request):
    if request.user.is_authenticated: return redirect('dashboard')
    error = ''
    # Keep failed input only in this response, never in the session or audit log.
    entered = {field: request.POST.get(field, '')[:limit] if request.method == 'POST' else ''
        for field, limit in (('email', 254), ('password', 128), ('otp', 6))}
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()[:254]
        blocked_account = throttle('login-email', email)
        blocked_ip = throttle('login-ip', request.META.get('REMOTE_ADDR', ''), limit=60)
        if blocked_account or blocked_ip:
            error = gettext_lazy('Zu viele Anmeldeversuche. Bitte versuche es in 15 Minuten erneut.')
        else:
            user = authenticate(request, username=email, password=request.POST.get('password', '')[:128])
            if user and (not TwoFactor.objects.filter(user=user, enabled=True).exists() or verify_totp(user, request.POST.get('otp', '').strip())):
                login(request, user)
                request.session['login_time'] = int(time.time())
                request.session['mfa_verified'] = TwoFactor.objects.filter(user=user, enabled=True).exists()
                clear_throttle('login-email', email)
                audit(request, gettext_noop('Anmeldung'))
                return redirect('dashboard')
            audit(request, gettext_noop('Anmeldung fehlgeschlagen'))
            error = gettext_lazy('Anmeldung fehlgeschlagen. Prüfe E-Mail, Passwort und gegebenenfalls deinen Authenticator-Code.')
    return render(request, 'auth/login.html', {'error': error, 'entered': entered})

@login_required
@require_POST
def signout(request):
    audit(request, gettext_noop('Abmeldung'))
    logout(request)
    return redirect('login')

def signup(request):
    form = SignupForm(request.POST or None)
    if request.method == 'POST':
        if throttle('signup', request.META.get('REMOTE_ADDR', ''), limit=20):
            form.add_error(None, gettext_lazy('Zu viele Versuche. Bitte später erneut versuchen.'))
        elif form.is_valid():
            with transaction.atomic():
                invite = Invite.objects.select_for_update().filter(token_hash=hashlib.sha256(form.cleaned_data['token'].encode()).hexdigest(), used_at__isnull=True, revoked=False, expires__gt=timezone.now()).first()
                if not invite: form.add_error(None, gettext_lazy('Diese Einladung ist ungültig, abgelaufen oder wurde bereits verwendet.'))
                else:
                    User = get_user_model()
                    user = User.objects.filter(username=invite.email.lower()).first()
                    if user:
                        if not request.user.is_authenticated or request.user.pk != user.pk:
                            form.add_error(None, gettext_lazy('Für diese E-Mail besteht bereits ein Konto. Melde dich zuerst an und öffne die Einladung erneut.'))
                    else:
                        user = User(username=invite.email.lower(), email=invite.email.lower(), first_name=form.cleaned_data['first_name'], last_name=form.cleaned_data['last_name'])
                        try: validate_password(form.cleaned_data['password'], user)
                        except ValidationError as exc: form.add_error('password', exc)
                    if not form.errors:
                        if not user.pk:
                            user.set_password(form.cleaned_data['password'])
                            user, created = User.objects.get_or_create(username=user.username, defaults={'email': user.email, 'first_name': user.first_name, 'last_name': user.last_name, 'password': user.password})
                            if not created:
                                form.add_error(None, gettext_lazy('Für diese E-Mail besteht bereits ein Konto. Bitte zuerst anmelden.'))
                                return render(request, 'auth/signup.html', {'form': form})
                        Access.objects.get_or_create(club=invite.club, user=user, defaults={'role': invite.role})
                        if invite.member_id:
                            member = Member.objects.select_for_update().get(pk=invite.member_id, club=invite.club)
                            if member.user_id and member.user_id != user.pk:
                                raise Http404
                            member.user = user
                            member.save(update_fields=['user', 'updated_at'])
                        invite.used_at = timezone.now()
                        invite.save(update_fields=['used_at'])
                        login(request, user, backend='club.auth.EmailBackend')
                        request.session['login_time'] = int(time.time())
                        request.session['club_id'] = str(invite.club_id)
                        audit(request, gettext_noop('Einladung angenommen'), invite, club=invite.club)
                        messages.success(request, gettext_lazy('Willkommen! Dein Zugang wurde eingerichtet.'))
                        return redirect('dashboard')
    return render(request, 'auth/signup.html', {'form': form})

def password_reset(request):
    if request.method == 'POST':
        blocked = throttle('reset-email', request.POST.get('email', '')[:254], limit=3)
        blocked_ip = throttle('reset-ip', request.META.get('REMOTE_ADDR', ''), limit=30)
        if blocked or blocked_ip: return redirect('password_reset_done')
    return PasswordResetView.as_view(template_name='auth/reset.html', email_template_name='auth/reset_email.txt', subject_template_name='auth/reset_subject.txt')(request)

@club_required
def dashboard(request):
    today = timezone.localdate()
    members = Member.objects.filter(club=request.club)
    events = audience(request, Event.objects.filter(club=request.club, starts__gte=timezone.now()))
    tasks = scoped(request, 'aufgaben').exclude(status='done')
    payments = Payment.objects.filter(club=request.club)
    birthdays = []
    if request.role in MANAGERS:
        for member in members.exclude(birthday=None).exclude(status='left'):
            try: next_date = member.birthday.replace(year=today.year)
            except ValueError: next_date = today.replace(month=2, day=28)
            if next_date < today:
                try: next_date = next_date.replace(year=today.year + 1)
                except ValueError: next_date = today.replace(year=today.year + 1, month=2, day=28)
            birthdays.append({'member': member, 'date': next_date, 'age': next_date.year - member.birthday.year})
        birthdays.sort(key=lambda b: b['date'])
    return render(request, 'club/dashboard.html', {'active': 'dashboard', 'today': today, 'member_count': members.exclude(status='left').count() if request.role in MANAGERS else own_members(request).count(), 'new_members': members.filter(joined__gte=today - timedelta(days=30)).count() if request.role in MANAGERS else None, 'event_count': events.count(), 'task_count': tasks.count(), 'open_amount': payments.filter(paid_on=None).aggregate(total=Sum('amount'))['total'] or Decimal(0), 'paid_amount': payments.exclude(paid_on=None).aggregate(total=Sum('amount'))['total'] or Decimal(0), 'next_event': events.first(), 'events': events, 'tasks': tasks, 'news': audience(request, News.objects.filter(club=request.club)), 'birthdays': birthdays, 'own_members': own_members(request)})

ACTIVE = {'mitglieder': 'members', 'familien': 'family', 'gruppen': 'groups', 'termine': 'events', 'news': 'news', 'aufgaben': 'tasks', 'dienste': 'shifts', 'protokolle': 'minutes', 'beitraege': 'finance', 'beitragsarten': 'finance'}

@club_required
def listing(request, key):
    qs = scoped(request, key)
    query = request.GET.get('q', '').strip()[:100]
    if query:
        if key == 'mitglieder': qs = qs.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(number__icontains=query) | Q(email__icontains=query))
        elif key == 'beitraege': qs = qs.filter(Q(member__first_name__icontains=query) | Q(member__last_name__icontains=query))
        else:
            field = 'name' if key in ('familien', 'gruppen', 'beitragsarten') else 'title'
            qs = qs.filter(**{field + '__icontains': query})
    status = request.GET.get('status', '')
    if key in ('mitglieder', 'aufgaben', 'protokolle') and status: qs = qs.filter(status=status)
    if key == 'beitraege' and status in ('open', 'paid'): qs = qs.filter(paid_on__isnull=status == 'open')
    if key == 'mitglieder': qs = qs.prefetch_related('groups')
    elif key == 'familien': qs = qs.prefetch_related('members', 'guardians')
    elif key == 'gruppen': qs = qs.prefetch_related('members')
    if key == 'news': qs = qs.select_related('author')
    elif key == 'aufgaben': qs = qs.select_related('assignee')
    elif key == 'dienste': qs = qs.select_related('assignee', 'event')
    elif key == 'protokolle': qs = qs.select_related('author')
    elif key == 'beitraege': qs = qs.select_related('member', 'fee_type')
    if not qs.ordered: qs = qs.order_by('name')
    qs = sort_rows(request, qs, RESOURCE_COLUMNS[key])
    from django.core.paginator import Paginator
    page = Paginator(qs, 30).get_page(request.GET.get('page'))
    choices = dict(RESOURCES[key][0]._meta.get_field('status').choices) if key in ('mitglieder', 'aufgaben', 'protokolle') else ({'open': gettext_lazy('Offen'), 'paid': gettext_lazy('Bezahlt')} if key == 'beitraege' else {})
    return render(request, 'club/list.html', {'active': ACTIVE[key], 'key': key, 'title': RESOURCES[key][1], 'singular': RESOURCES[key][2], 'page': page, 'query': query, 'status': status, 'status_choices': choices, 'writable': can_write(request, key), 'total': page.paginator.count})

@club_required
def detail(request, key, pk):
    obj = get_object_or_404(scoped(request, key), pk=pk)
    fields = []
    for name in FORM_FIELDS[key]:
        field = obj._meta.get_field(name)
        value = getattr(obj, 'get_' + name + '_display')() if field.choices else getattr(obj, name)
        if field.many_to_many: value = ', '.join(str(x) for x in value.all()) or '—'
        fields.append({'label': str(RELATED_LABELS.get(name, field.verbose_name)), 'value': value, 'long': isinstance(field, models.TextField)})
    context = {'key': key, 'obj': obj, 'fields': fields, 'title': str(obj), 'active': ACTIVE[key], 'writable': can_write(request, key, obj)}
    if key == 'termine':
        context['response_members'] = [{'member': m, 'response': RSVP.objects.filter(event=obj, member=m).first()} for m in own_members(request)]
        context['response_counts'] = {s: obj.responses.filter(status=s).count() for s in ('yes', 'maybe', 'no')}
        if request.role in MANAGERS: context['responses'] = obj.responses.select_related('member')
    if key == 'mitglieder': context['history'] = Audit.objects.filter(club=request.club, object_type='Member', object_id=str(obj.pk)).select_related('actor')
    if key == 'familien': context['family_members'] = obj.members.all()
    if key == 'protokolle': context['minute_tasks'] = Task.objects.filter(club=request.club, minutes=obj) if request.role in MANAGERS else Task.objects.filter(club=request.club, minutes=obj, assignee=request.user)
    return render(request, 'club/detail.html', context)

@club_required
@finance_lock
def edit(request, key, pk=None):
    scoped(request, key)
    obj = get_object_or_404(scoped(request, key), pk=pk) if pk else RESOURCES[key][0](club=request.club)
    if not can_write(request, key, obj if pk else None): raise Http404
    Form = forms.modelform_factory(RESOURCES[key][0], form=ScopedForm, fields=FORM_FIELDS[key])
    initial = {'year': timezone.localdate().year} if key == 'beitraege' else {}
    if key == 'aufgaben' and request.GET.get('minutes'):
        initial['minutes'] = get_object_or_404(scoped(request, 'protokolle'), pk=checked_uuid(request.GET['minutes']))
    form = Form(request.POST or None, instance=obj, request=request, initial=initial)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            saved = form.save(commit=False)
            saved.club = request.club
            if hasattr(saved, 'author') and not saved.author_id: saved.author = request.user
            saved.save()
            form.save_m2m()
            audit(request, gettext_noop('Geändert') if pk else gettext_noop('Angelegt'), saved)
        messages.success(request, gettext_lazy('%(resource)s gespeichert.') % {'resource': RESOURCES[key][2]})
        return redirect('detail', key=key, pk=saved.pk)
    return render(request, 'club/form.html', {'form': form, 'title': (gettext_lazy('%(resource)s bearbeiten') if pk else gettext_lazy('%(resource)s anlegen')) % {'resource': RESOURCES[key][2]}, 'key': key, 'active': ACTIVE[key], 'obj': obj if pk else None})

@club_required
@finance_lock
def delete(request, key, pk):
    obj = get_object_or_404(scoped(request, key), pk=pk)
    if not can_write(request, key, obj): raise Http404
    if request.method == 'POST':
        try:
            with transaction.atomic():
                if key == 'beitraege' and obj.sepa_batch_id:
                    messages.error(request,gettext_lazy('Exportierte Beiträge können nicht gelöscht werden. Den Export gegebenenfalls zuerst intern verwerfen.'))
                    return redirect('detail',key=key,pk=pk)
                if key == 'mitglieder':
                    obj.status = 'left'; obj.save(update_fields=['status', 'updated_at']); audit(request, gettext_noop('Mitglied ausgetreten'), obj)
                elif key == 'protokolle' and obj.status != 'draft':
                    obj.status = 'archived'; obj.save(update_fields=['status', 'updated_at']); audit(request, gettext_noop('Archiviert'), obj)
                else: audit(request, gettext_noop('Gelöscht'), obj); obj.delete()
            messages.success(request, gettext_lazy('Änderung gespeichert.'))
            return redirect('listing', key=key)
        except models.ProtectedError:
            messages.error(request, gettext_lazy('Dieser Eintrag wird noch von Beiträgen verwendet und kann nicht gelöscht werden.'))
            return redirect('detail', key=key, pk=pk)
    return render(request, 'club/delete.html', {'obj': obj, 'key': key, 'title': gettext_lazy('Austritt erfassen') if key == 'mitglieder' else (gettext_lazy('Archivieren') if key == 'protokolle' and obj.status != 'draft' else gettext_lazy('Eintrag löschen')), 'active': ACTIVE[key]})

@club_required
@require_POST
def rsvp(request, pk):
    event = get_object_or_404(scoped(request, 'termine'), pk=pk)
    member = get_object_or_404(own_members(request), pk=checked_uuid(request.POST.get('member')))
    status = request.POST.get('status')
    if status not in ('yes', 'maybe', 'no'): raise Http404
    RSVP.objects.update_or_create(event=event, member=member, defaults={'status': status})
    audit(request, gettext_noop('Terminrückmeldung'), event)
    messages.success(request, gettext_lazy('Deine Rückmeldung wurde gespeichert.'))
    return redirect('detail', key='termine', pk=pk)

@club_required
@require_POST
def task_status(request, pk):
    obj = get_object_or_404(scoped(request, 'aufgaben'), pk=pk)
    if request.role not in MANAGERS and obj.assignee_id != request.user.pk: raise Http404
    status = request.POST.get('status')
    if status not in ('open', 'progress', 'done'): raise Http404
    obj.status = status; obj.save(update_fields=['status', 'updated_at'])
    audit(request, gettext_noop('Aufgabenstatus geändert'), obj)
    return redirect('listing', key='aufgaben')

@club_required
def member_profile(request, pk):
    obj = get_object_or_404(own_members(request), pk=pk)
    form = ProfileForm(request.POST or None, instance=obj, request=request)
    if request.method == 'POST' and form.is_valid():
        form.save(); audit(request, gettext_noop('Kontaktdaten geändert'), obj); messages.success(request, gettext_lazy('Kontaktdaten gespeichert.'))
        return redirect('dashboard')
    return render(request, 'club/form.html', {'form': form, 'title': str(obj) + gettext_lazy(' · Kontaktdaten'), 'key': '', 'active': 'dashboard'})

@login_required
def clubs(request):
    if request.method == 'POST':
        if request.POST.get('action') == 'switch':
            access = get_object_or_404(Access, club_id=checked_uuid(request.POST.get('club')), user=request.user)
            request.session['club_id'] = str(access.club_id)
            return redirect('dashboard')
        name = request.POST.get('name', '').strip()[:160]
        if name and not throttle('new-club', str(request.user.pk), limit=3, seconds=86400):
            with transaction.atomic():
                obj = Club.objects.create(name=name, city=request.POST.get('city', '').strip()[:100])
                Access.objects.create(club=obj, user=request.user, role='admin')
                request.session['club_id'] = str(obj.pk)
                audit(request, gettext_noop('Verein angelegt'), obj, club=obj)
            return redirect('dashboard')
        messages.error(request, gettext_lazy('Bitte einen Vereinsnamen eingeben. Maximal drei neue Vereine pro Tag.'))
    accesses = Access.objects.filter(user=request.user).select_related('club').annotate(has_logo=Exists(ClubLogo.objects.filter(club_id=OuterRef('club_id'))))
    return render(request, 'club/clubs.html', {'title': gettext_lazy('Deine Vereine'), 'accesses': accesses})


@login_required
def club_logo(request, pk):
    # Images in the club picker may belong to a different authorized club.
    if not Access.objects.filter(user=request.user, club_id=pk).exists(): raise Http404
    logo = get_object_or_404(ClubLogo, club_id=pk)
    response = HttpResponse(bytes(logo.image), content_type='image/png')
    response['Content-Disposition'] = 'inline; filename="club-logo.png"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def settings_context(request, form, **extra):
    accesses = sort_rows(request, Access.objects.filter(club=request.club).select_related('user'), {'person': (gettext_lazy('Person'), lambda o: person(o.user)), 'email': (gettext_lazy('E-Mail'), 'user__email'), 'role': (gettext_lazy('Rolle'), lambda o: str(o.get_role_display()))}, 'access_')
    return {'title': gettext_lazy('Verein & Zugänge'), 'active': 'settings', 'form': form,
        'logo_form': ClubLogoForm(), 'invites': Invite.objects.filter(club=request.club, used_at=None, revoked=False, expires__gt=timezone.now()),
        'accesses': accesses, 'roles': Access.ROLES,
        'audit_entries': Audit.objects.filter(club=request.club).select_related('actor'), **extra}


@club_required
@require_POST
def logo_update(request):
    if request.role not in ('admin', 'board'): raise Http404
    if request.POST.get('action') == 'remove':
        with transaction.atomic():
            Club.objects.select_for_update().get(pk=request.club.pk)
            ClubLogo.objects.filter(club=request.club).delete()
            audit(request, gettext_noop('Vereinslogo entfernt'), request.club)
        messages.success(request, gettext_lazy('Vereinslogo entfernt.'))
        return redirect('settings')
    form = ClubLogoForm(request.POST, request.FILES)
    if form.is_valid():
        with transaction.atomic():
            Club.objects.select_for_update().get(pk=request.club.pk)
            ClubLogo.objects.update_or_create(club=request.club, defaults={'image': form.cleaned_data['logo']})
            audit(request, gettext_noop('Vereinslogo geändert'), request.club)
        messages.success(request, gettext_lazy('Vereinslogo gespeichert.'))
        return redirect('settings')
    return render(request, 'club/settings.html', settings_context(request, InviteForm(request=request), logo_form=form))

@club_required
def settings_view(request):
    if request.role not in ('admin', 'board'): raise Http404
    form = InviteForm(request.POST or None, request=request)
    link = None
    qr = None
    if request.method == 'POST' and form.is_valid():
        token = secrets.token_urlsafe(32)
        obj = form.save(commit=False)
        obj.club = request.club
        obj.email = obj.email.lower()
        obj.token_hash = hashlib.sha256(token.encode()).hexdigest()
        obj.expires = timezone.now() + timedelta(days=7)
        obj.save()
        link = request.build_absolute_uri(reverse('signup')) + '#' + token
        qr_buffer = io.BytesIO(); qrcode.make(link).save(qr_buffer, format='PNG')
        qr = base64.b64encode(qr_buffer.getvalue()).decode()
        audit(request, gettext_noop('Einladung erstellt'), obj)
        form = InviteForm(request=request)
    return render(request, 'club/settings.html', settings_context(request, form, invite_link=link, invite_qr=qr))

@club_required
@require_POST
def revoke_invite(request, pk):
    if request.role not in ('admin', 'board'): raise Http404
    obj = get_object_or_404(Invite, club=request.club, pk=pk)
    if request.role != 'admin' and obj.role not in ('member', 'trainer'): raise Http404
    obj.revoked = True; obj.save(update_fields=['revoked']); audit(request, gettext_noop('Einladung widerrufen'), obj)
    return redirect('settings')

@club_required
@require_POST
def access_role(request, pk):
    if request.role != 'admin': raise Http404
    role = request.POST.get('role')
    if role not in dict(Access.ROLES): raise Http404
    with transaction.atomic():
        Club.objects.select_for_update().get(pk=request.club.pk)
        obj = get_object_or_404(Access.objects.select_for_update(), pk=pk, club=request.club)
        if obj.role == 'admin' and role != 'admin' and Access.objects.filter(club=request.club, role='admin').count() == 1:
            messages.error(request, gettext_lazy('Der letzte Administrationszugang muss erhalten bleiben.'))
        else:
            obj.role = role; obj.save(update_fields=['role']); audit(request, gettext_noop('Zugangsrolle geändert'), obj); messages.success(request, gettext_lazy('Rolle gespeichert.'))
    return redirect('settings')

@club_required
def revoke_access(request, pk):
    if request.role != 'admin': raise Http404
    access = get_object_or_404(Access.objects.select_related('user'), club=request.club, pk=pk)
    if request.method == 'POST':
        with transaction.atomic():
            Club.objects.select_for_update().get(pk=request.club.pk)
            access = get_object_or_404(Access.objects.select_for_update(), club=request.club, pk=pk)
            if access.role == 'admin' and Access.objects.filter(club=request.club, role='admin').count() == 1:
                messages.error(request, gettext_lazy('Der letzte Administrationszugang muss erhalten bleiben.'))
            else:
                audit(request, gettext_noop('Vereinszugang entzogen'), access)
                access.delete()
                messages.success(request, gettext_lazy('Der Vereinszugang ist beendet. Das persönliche Konto und die Vereinsdaten bleiben erhalten.'))
                return redirect('settings' if access.user_id != request.user.pk else 'clubs')
        return redirect('settings')
    return render(request, 'club/revoke_access.html', {'title': gettext_lazy('Vereinszugang beenden'), 'active': 'settings', 'access': access})

@login_required
def account(request):
    mfa = TwoFactor.objects.filter(user=request.user).first()
    password_form = PasswordChangeForm(request.user, request.POST if request.method == 'POST' and request.POST.get('action') == 'password' else None)
    if request.method == 'POST':
        if throttle('account', str(request.user.pk), limit=15):
            messages.error(request, gettext_lazy('Zu viele Versuche. Bitte in 15 Minuten erneut versuchen.'))
        elif request.POST.get('action') == 'password' and password_form.is_valid():
            user = password_form.save(); update_session_auth_hash(request, user); audit(request, gettext_noop('Passwort geändert')); messages.success(request, gettext_lazy('Passwort geändert. Andere Sitzungen sind damit ungültig.')); return redirect('account')
        elif request.POST.get('action') == 'start-mfa':
            if request.user.check_password(request.POST.get('password', '')) and not (mfa and mfa.enabled):
                secret = pyotp.random_base32()
                mfa, _ = TwoFactor.objects.update_or_create(user=request.user, defaults={'secret': cipher().encrypt(secret.encode()), 'enabled': False, 'last_step': -1})
            else: messages.error(request, gettext_lazy('Passwort ungültig oder Zwei-Faktor-Anmeldung bereits aktiv.'))
        elif request.POST.get('action') == 'confirm-mfa' and mfa and not mfa.enabled:
            secret = cipher().decrypt(bytes(mfa.secret)).decode()
            if pyotp.TOTP(secret).verify(request.POST.get('otp', ''), valid_window=1):
                mfa.enabled = True
                totp = pyotp.TOTP(secret)
                step = int(time.time()) // 30
                code = request.POST.get('otp', '')
                mfa.last_step = next(s for s in (step - 1, step, step + 1) if pyotp.utils.strings_equal(totp.at(s * 30), code))
                mfa.save()
                request.session.cycle_key()
                request.session['mfa_verified'] = True
                audit(request, gettext_noop('Zwei-Faktor-Anmeldung aktiviert')); messages.success(request, gettext_lazy('Zwei-Faktor-Anmeldung ist jetzt aktiv.')); return redirect('account')
            messages.error(request, gettext_lazy('Der Code ist ungültig. Bitte erneut versuchen.'))
        elif request.POST.get('action') == 'disable-mfa' and mfa and mfa.enabled:
            privileged = Access.objects.filter(user=request.user).exclude(role='member').exists()
            if settings.REQUIRE_PRIVILEGED_MFA and privileged: messages.error(request, gettext_lazy('Für deine Vereinsrolle ist Zwei-Faktor-Anmeldung erforderlich.'))
            elif request.user.check_password(request.POST.get('password', '')) and verify_totp(request.user, request.POST.get('otp', '')):
                mfa.delete(); audit(request, gettext_noop('Zwei-Faktor-Anmeldung deaktiviert')); return redirect('account')
            else: messages.error(request, gettext_lazy('Passwort oder Code ungültig.'))
    secret = cipher().decrypt(bytes(mfa.secret)).decode() if mfa and not mfa.enabled else None
    provision_uri = pyotp.TOTP(secret).provisioning_uri(request.user.email, issuer_name='OpenClubManager') if secret else None
    return render(request, 'club/account.html', {'title': gettext_lazy('Mein Konto'), 'active': 'account', 'mfa': mfa, 'mfa_secret': secret, 'provision_uri': provision_uri, 'password_form': password_form, 'mfa_required': settings.REQUIRE_PRIVILEGED_MFA and Access.objects.filter(user=request.user).exclude(role='member').exists(), 'profiles': own_members(request) if request.club else []})

@login_required
def mfa_qr(request):
    mfa = get_object_or_404(TwoFactor, user=request.user, enabled=False)
    secret = cipher().decrypt(bytes(mfa.secret)).decode()
    uri = pyotp.TOTP(secret).provisioning_uri(request.user.email, issuer_name='OpenClubManager')
    buf = io.BytesIO(); qrcode.make(uri).save(buf, format='PNG')
    return HttpResponse(buf.getvalue(), content_type='image/png')

@club_required
def export(request, key, format):
    if format not in ('xlsx', 'pdf'): raise Http404
    if key == 'geburtstage':
        year, entries = annual_birthdays(request)
        headers = [gettext_lazy('Mitglied'), gettext_lazy('Mitgliedsnummer'), gettext_lazy('Geburtstag'), gettext_lazy('Alter'), gettext_lazy('Runder Geburtstag')]
        rows = [[str(e['member']), e['member'].number, e['date'].strftime('%d.%m.%Y'), str(e['age']), gettext_lazy('Ja') if e['milestone'] else ''] for e in entries[:5000]]
        return export_response(request, key, gettext_lazy('Geburtstage %(year)s') % {'year': year}, headers, rows, format)
    qs = scoped(request, key)
    fields = FORM_FIELDS[key]
    rows = []
    for obj in qs[:5000]:
        row = []
        for name in fields:
            field = obj._meta.get_field(name)
            value = getattr(obj, 'get_' + name + '_display')() if field.choices else getattr(obj, name)
            if field.many_to_many: value = ', '.join(str(x) for x in value.all())
            row.append(str(value) if value is not None else '')
        rows.append(row)
    headers = [str(RELATED_LABELS.get(f, RESOURCES[key][0]._meta.get_field(f).verbose_name)) for f in fields]
    return export_response(request, key, RESOURCES[key][1], headers, rows, format)

def export_response(request, key, title, headers, rows, format):
    audit(request, gettext_noop('Export ') + format, club=request.club)
    title = str(title)
    headers = [str(header) for header in headers]
    rows = [[str(value) for value in row] for row in rows]
    buf = io.BytesIO()
    if format == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook(); ws = wb.active; ws.title = title[:31]
        ws.append(headers)
        for row in rows:
            ws.append(row)
            # Force literal strings, never Excel formulas from user-controlled values.
            for cell in ws[ws.max_row]: cell.data_type = 's'
        for cell in ws[1]: cell.font = Font(bold=True, color='FFFFFF'); cell.fill = PatternFill('solid', fgColor='245AE8')
        for column in ws.columns: ws.column_dimensions[column[0].column_letter].width = 25
        ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
        wb.save(buf)
        content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.pagesizes import A4
        styles = getSampleStyleSheet()
        doc = SimpleDocTemplate(buf, pagesize=A4, title=title, author='OpenClubManager', leftMargin=40, rightMargin=40)
        story = [Paragraph(escape(request.club.name), styles['Title']), Paragraph(escape(title), styles['Heading1']), Paragraph(timezone.localdate().strftime('%d.%m.%Y'), styles['Normal']), Spacer(1, 20)]
        from .logos import club_logo_bytes, pdf_logo
        logo = club_logo_bytes(request.club)
        if logo: story[0:0] = [pdf_logo(logo, 50), Spacer(1, 10)]
        for row in rows:
            for h, v in zip(headers, row):
                # Split very long text into paragraphs to keep PDF pagination bounded.
                text = escape(v).replace('\n', '<br/>')
                story.append(Paragraph('<b>' + escape(h) + ':</b> ' + text, styles['Normal']))
            story.append(Spacer(1, 14))
        if not rows: story.append(Paragraph(str(gettext_lazy('Keine Einträge vorhanden.')), styles['Normal']))
        doc.build(story)
        content_type = 'application/pdf'
    response = HttpResponse(buf.getvalue(), content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="openclubmanager-{key}.{format}"'
    return response

@club_required
def birthdays(request):
    year, entries = annual_birthdays(request)
    entries = sort_rows(request, entries, {'member': (gettext_lazy('Mitglied'), lambda o: (o['member'].last_name, o['member'].first_name)), 'number': (gettext_lazy('Mitgliedsnummer'), lambda o: o['member'].number), 'date': (gettext_lazy('Geburtstag'), lambda o: o['date']), 'age': (gettext_lazy('Alter'), lambda o: o['age']), 'milestone': (gettext_lazy('Jubiläum'), lambda o: o['age'] if o['milestone'] else None)})
    return render(request, 'club/birthdays.html', {'title': gettext_lazy('Geburtstage'), 'active': 'birthdays', 'year': year, 'entries': entries, 'milestone': request.GET.get('milestone') == '1'})

@club_required
def import_members(request):
    if request.role not in MANAGERS: raise Http404
    preview = None
    if request.method == 'POST':
        if request.POST.get('action') == 'confirm':
            staged = request.session.pop('import_preview', None)
            preview = staged.get('rows') if staged and staged.get('club_id') == str(request.club.pk) else None
            if not preview: messages.error(request, gettext_lazy('Bitte zuerst eine Datei für den aktuellen Verein prüfen.'))
            else:
                try:
                    with transaction.atomic():
                        for row in preview:
                            form = forms.modelform_factory(Member, form=ScopedForm, fields=FORM_FIELDS['mitglieder'])(row, instance=Member(club=request.club), request=request)
                            if not form.is_valid(): raise ValidationError(gettext_lazy('Die Daten haben sich geändert. Bitte die Datei erneut prüfen.'))
                            obj = form.save(); audit(request, gettext_noop('Importiert'), obj)
                    messages.success(request, ngettext('%(count)s Mitglied importiert.', '%(count)s Mitglieder importiert.', len(preview)) % {'count': len(preview)})
                    return redirect('listing', key='mitglieder')
                except (ValidationError, IntegrityError) as exc:
                    messages.error(request, gettext_lazy('Import abgebrochen. Keine Daten übernommen. Bitte Mitgliedsnummern und Daten erneut prüfen.'))
                    preview = None
        else:
            upload = request.FILES.get('file')
            try:
                if not upload or upload.size > 2 * 1024 * 1024 or not upload.name.lower().endswith('.xlsx'): raise ValueError(gettext_lazy('Bitte eine XLSX-Datei mit maximal 2 MB wählen.'))
                with zipfile.ZipFile(upload) as archive:
                    if len(archive.infolist()) > 1000 or sum(i.file_size for i in archive.infolist()) > 20 * 1024 * 1024: raise ValueError(gettext_lazy('Die entpackte Datei ist zu groß.'))
                upload.seek(0)
                from openpyxl import load_workbook
                wb = load_workbook(upload, read_only=True, data_only=False, keep_links=False)
                ws = wb.active
                if ws.max_row and ws.max_row > 1001: raise ValueError(gettext_lazy('Pro Import sind maximal 1000 Mitglieder möglich.'))
                iterator = ws.iter_rows(values_only=True)
                headers = [str(x or '').strip().lower() for x in next(iterator)]
                allowed = {'vorname': 'first_name', 'nachname': 'last_name', 'mitgliedsnummer': 'number', 'e-mail': 'email', 'telefon': 'phone', 'adresse': 'address', 'geburtsdatum': 'birthday', 'eintrittsdatum': 'joined'}
                allowed.update({'first name':'first_name', 'last name':'last_name', 'member number':'number', 'email':'email', 'phone':'phone', 'address':'address', 'date of birth':'birthday', 'join date':'joined'})
                if not {'first_name','last_name','number'} <= {allowed.get(header) for header in headers}: raise ValueError(gettext_lazy('Die Spalten Vorname, Nachname und Mitgliedsnummer sind erforderlich.'))
                preview = []; seen = set()
                for line, values in enumerate(iterator, start=2):
                    if line > 1001: raise ValueError(gettext_lazy('Maximal 1000 Mitglieder pro Import.'))
                    if not any(values): continue
                    row = {allowed[h]: str(v.date() if hasattr(v, 'date') else v).strip() if v is not None else '' for h, v in zip(headers, values) if h in allowed}
                    row.setdefault('joined', timezone.localdate().isoformat()); row['status'] = 'active'
                    if not row.get('joined'): row['joined'] = timezone.localdate().isoformat()
                    if row.get('number') in seen: raise ValueError(gettext_lazy('Zeile %(line)s: Mitgliedsnummer doppelt.') % {'line': line})
                    seen.add(row.get('number'))
                    form = forms.modelform_factory(Member, form=ScopedForm, fields=FORM_FIELDS['mitglieder'])(row, instance=Member(club=request.club), request=request)
                    if not form.is_valid(): raise ValueError(gettext_lazy('Zeile %(line)s: ') % {'line': line} + '; '.join(f'{field}: {", ".join(errors)}' for field, errors in form.errors.items()))
                    preview.append(row)
                wb.close()
                if not preview: raise ValueError(gettext_lazy('Die Datei enthält keine Mitglieder.'))
                request.session['import_preview'] = {'club_id': str(request.club.pk), 'rows': preview}
            except Exception as exc:
                request.session.pop('import_preview', None)
                messages.error(request, str(exc)[:500] if isinstance(exc, ValueError) else gettext_lazy('Die Datei konnte nicht gelesen werden. Bitte eine gültige XLSX-Datei verwenden.'))
                preview = None
    return render(request, 'club/import.html', {'title': gettext_lazy('Mitglieder importieren'), 'active': 'members', 'preview': preview})

@club_required
def import_template(request):
    if request.role not in MANAGERS: raise Http404
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append([str(gettext_lazy('Vorname')), str(gettext_lazy('Nachname')), str(gettext_lazy('Mitgliedsnummer')), 'E-Mail', str(gettext_lazy('Telefon')), str(gettext_lazy('Adresse')), str(gettext_lazy('Geburtsdatum')), str(gettext_lazy('Eintrittsdatum'))])
    ws.append(['Erika', 'Mustermann', 'M-001', 'erika@example.org', '', '', '1990-05-12', timezone.localdate().isoformat()])
    buf = io.BytesIO(); wb.save(buf)
    response = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="mitgliedervorlage.xlsx"'
    return response
