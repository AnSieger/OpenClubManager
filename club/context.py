from django.utils.translation import gettext_lazy
from .models import Access, ClubLogo
from .permissions import MANAGERS, FINANCE

def navigation(request):
    if not getattr(request, 'club', None): return {}
    items = [('dashboard', '', gettext_lazy('Übersicht'), 'grid'), ('members', 'mitglieder', gettext_lazy('Mitglieder'), 'users'), ('family', 'familien', gettext_lazy('Familien'), 'heart'), ('groups', 'gruppen', gettext_lazy('Gruppen'), 'layers'), ('events', 'termine', gettext_lazy('Termine'), 'calendar'), ('news', 'news', gettext_lazy('Vereinsnews'), 'news'), ('tasks', 'aufgaben', gettext_lazy('Aufgaben'), 'check'), ('shifts', 'dienste', gettext_lazy('Dienstpläne'), 'clock'), ('minutes', 'protokolle', gettext_lazy('Protokolle'), 'file'), ('finance', 'beitraege', gettext_lazy('Beiträge & Kasse'), 'wallet'),
             ('rental', 'vermietung', gettext_lazy('Vermietung'), 'box'),
             ('courses', 'kurse', gettext_lazy('Kurse'), 'box'),
             ('rentables', 'mietbares', gettext_lazy('Mietbare Objekte'), 'box'),
             ('rentprices', 'mietpreise', gettext_lazy('Mietpreise'), 'box')]
    nav = [{'key': k, 'url': '/' + path + '/' if path else '/', 'label': label, 'icon': icon} for k, path, label, icon in items if not (path in ('mitglieder', 'familien', 'vermietung', 'kurse', 'mietbares', 'mietpreise') and request.role not in MANAGERS) and not (path == 'beitraege' and request.role not in FINANCE)]
    if request.role in MANAGERS: nav.insert(6, {'key': 'birthdays', 'url': '/geburtstage/', 'label': gettext_lazy('Geburtstage'), 'icon': 'gift'})
    return {'current_club': request.club, 'has_club_logo': ClubLogo.objects.filter(club=request.club).exists(), 'role_label': dict(Access.ROLES).get(request.role), 'nav': nav, 'club_accesses': Access.objects.filter(user=request.user).select_related('club'), 'is_manager': request.role in MANAGERS, 'is_finance': request.role in FINANCE, 'is_admin': request.role == 'admin', 'can_manage_access': request.role in ('admin', 'board')}
