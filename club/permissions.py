from django.utils.translation import gettext_lazy
from django.db.models import Q
from django.http import Http404
from .models import Access, Member, Group, Event, News, Task, Shift, Minutes, Family, Payment, FeeType, Invite, Audit, RentalContract, Courses, RentalObjectCodes, RentalCosts

MANAGERS = {'admin', 'board', 'secretary'}
FINANCE = {'admin', 'board', 'treasurer'}
RESOURCES = {
    'mietpreise': (RentalCosts, gettext_lazy('Mietpreise'), gettext_lazy('Mietpreis'), MANAGERS, MANAGERS),
    'mietbareObjekte': (RentalObjectCodes, gettext_lazy('Mietbare Objekte'), gettext_lazy('Mietbares Objekt'), MANAGERS, MANAGERS),
    'kurse': (Courses, gettext_lazy('Kurse'), gettext_lazy('Kurs'), MANAGERS, MANAGERS),
    'vermietung': (RentalContract, gettext_lazy('Vermietung'), gettext_lazy('Mietvertrag'), MANAGERS, MANAGERS),
    'mitglieder': (Member, gettext_lazy('Mitglieder'), gettext_lazy('Mitglied'), MANAGERS, MANAGERS),
    'familien': (Family, gettext_lazy('Familien'), gettext_lazy('Familie'), MANAGERS, MANAGERS),
    'gruppen': (Group, gettext_lazy('Gruppen'), gettext_lazy('Gruppe'), set(dict(Access.ROLES)), {'admin', 'board'}),
    'termine': (Event, gettext_lazy('Termine'), gettext_lazy('Termin'), set(dict(Access.ROLES)), MANAGERS | {'trainer'}),
    'news': (News, gettext_lazy('Vereinsnews'), gettext_lazy('Nachricht'), set(dict(Access.ROLES)), MANAGERS),
    'aufgaben': (Task, gettext_lazy('Aufgaben'), gettext_lazy('Aufgabe'), set(dict(Access.ROLES)), MANAGERS),
    'dienste': (Shift, gettext_lazy('Dienstpläne'), gettext_lazy('Dienst'), set(dict(Access.ROLES)), MANAGERS),
    'protokolle': (Minutes, gettext_lazy('Protokolle'), gettext_lazy('Protokoll'), set(dict(Access.ROLES)), MANAGERS),
    'beitraege': (Payment, gettext_lazy('Beiträge & Kasse'), gettext_lazy('Beitrag'), FINANCE, FINANCE),
    'beitragsarten': (FeeType, gettext_lazy('Beitragsarten'), gettext_lazy('Beitragsart'), FINANCE, FINANCE),
}

def own_members(request):
    return Member.objects.filter(club=request.club).filter(Q(user=request.user) | Q(family__guardians=request.user)).distinct()

def audience(request, queryset):
    if request.role in MANAGERS: return queryset
    groups = Group.objects.filter(club=request.club).filter(Q(members__in=own_members(request)) | Q(leader=request.user))
    return queryset.filter(Q(audience_role='') | Q(audience_role=request.role)).filter(Q(group__isnull=True) | Q(group__in=groups)).distinct()

def scoped(request, key):
    if key not in RESOURCES: raise Http404
    model, _, _, readers, _ = RESOURCES[key]
    if request.role not in readers: raise Http404
    qs = model.objects.filter(club=request.club)
    if model in (Event, News): return audience(request, qs)
    if model == Minutes and request.role not in MANAGERS: return qs.exclude(status='draft')
    if model == Group and request.role not in MANAGERS:
        return qs.filter(Q(members__in=own_members(request)) | Q(leader=request.user)).distinct()
    if model == Task and request.role not in MANAGERS: return qs.filter(assignee=request.user)
    if model == Shift and request.role not in MANAGERS: return qs.filter(event__in=audience(request, Event.objects.filter(club=request.club)))
    return qs

def can_write(request, key, obj=None):
    if request.role not in RESOURCES[key][4]: return False
    if key == 'termine' and request.role == 'trainer':
        return obj is None or (obj.group and obj.group.leader_id == request.user.pk)
    return True
