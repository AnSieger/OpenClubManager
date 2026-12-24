"""Allowlisted sorting of already permission-scoped lists, before pagination."""
from decimal import Decimal
from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _


def person(user):
    return (user.get_full_name() or user.email) if user else ''


def normalized(value):
    if isinstance(value, (list, tuple)):
        return tuple(normalized(item) for item in value)
    return value.casefold() if isinstance(value, str) else value


def sort_rows(request, rows, columns, prefix='', default=None):
    """columns maps public keys to (label, ORM fields or Python key).

    Callable keys keep encrypted values in request memory, never database indexes.
    Unknown parameters cannot reach order_by. Stable ties prevent page drift.
    """
    parameter = prefix + 'sort'
    selected = request.GET.get(parameter, '')
    direction = request.GET.get(prefix + 'direction', 'asc')
    direction = direction if direction in ('asc', 'desc') else 'asc'
    if selected not in columns:
        selected, direction = default or ('', 'asc')
    states = getattr(request, 'list_sorting', {})
    states[prefix] = {'columns': columns, 'selected': selected, 'direction': direction}
    request.list_sorting = states
    if not selected:
        if isinstance(rows, QuerySet):
            # Adding a primary key to values()/aggregate ordering changes GROUP BY.
            if rows._fields is not None: return rows
            ordering = rows.query.order_by or rows.model._meta.ordering or ['pk']
            return rows.order_by(*ordering, *([] if 'pk' in ordering or '-pk' in ordering else ['pk']))
        return rows
    key = columns[selected][1]
    if isinstance(rows, QuerySet) and not callable(key):
        fields = (key,) if isinstance(key, str) else key
        return rows.order_by(*[('-' if direction == 'desc' else '') + field for field in fields], 'pk')
    values = list(rows)
    # Preserve deterministic identity order for equal values in both directions.
    values.sort(key=lambda row: str(getattr(row, 'pk', row.get('index', '') if isinstance(row, dict) else '')))
    present, missing = [], []
    for row in values:
        value = key(row)
        (missing if value is None or value == '' else present).append((row, normalized(value)))
    present.sort(key=lambda item: item[1], reverse=direction == 'desc')
    return [item[0] for item in present + missing]


RESOURCE_COLUMNS = {
    'mitglieder': {'name': (_('Mitglied'), ('last_name', 'first_name')), 'number': (_('Mitgliedsnummer'), 'number'), 'email': (_('E-Mail'), 'email'), 'groups': (_('Gruppen'), lambda o: tuple(sorted(g.name.casefold() for g in o.groups.all()))), 'status': (_('Status'), lambda o: str(o.get_status_display()))},
    'familien': {'name': (_('Familie'), 'name'), 'members': (_('Mitglieder'), lambda o: o.members.count()), 'guardians': (_('Erziehungsberechtigte'), lambda o: tuple(sorted(person(u).casefold() for u in o.guardians.all())))},
    'gruppen': {'name': (_('Gruppe'), 'name'), 'description': (_('Beschreibung'), 'description'), 'members': (_('Mitglieder'), lambda o: o.members.count())},
    'news': {'title': (_('Titel'), 'title'), 'body': (_('Inhalt'), 'body'), 'author': (_('Verfasst von'), lambda o: person(o.author)), 'created': (_('Datum'), 'created_at')},
    'termine': {'title': (_('Termin'), 'title'), 'starts': (_('Datum & Uhrzeit'), 'starts'), 'location': (_('Ort'), 'location'), 'category': (_('Kategorie'), lambda o: str(o.get_category_display()))},
    'aufgaben': {'title': (_('Aufgabe'), 'title'), 'assignee': (_('Verantwortlich'), lambda o: person(o.assignee)), 'due': (_('Fällig am'), 'due'), 'status': (_('Status'), lambda o: str(o.get_status_display()))},
    'dienste': {'title': (_('Dienst'), 'title'), 'event': (_('Veranstaltung'), 'event__title'), 'starts': (_('Zeitraum'), 'starts'), 'assignee': (_('Zuständig'), lambda o: person(o.assignee))},
    'protokolle': {'title': (_('Protokoll'), 'title'), 'date': (_('Datum'), 'date'), 'author': (_('Verfasst von'), lambda o: person(o.author)), 'status': (_('Status'), lambda o: str(o.get_status_display()))},
    'beitraege': {'member': (_('Mitglied'), ('member__last_name', 'member__first_name')), 'fee': (_('Beitragsart'), 'fee_type__name'), 'year': (_('Jahr'), 'year'), 'amount': (_('Betrag'), 'amount'), 'status': (_('Status'), lambda o: str(_('Bezahlt') if o.paid_on else _('Offen')))},
    'beitragsarten': {'name': (_('Beitragsart'), 'name'), 'amount': (_('Jahresbeitrag'), 'amount')},
    'vermietung': {'renter': (_('Mietername'), 'nameRenter'), 'begin': (_('Leihbeginn'), 'rentalBegin'), 'end': (_('Leihende'), 'rentalEnd'), 'member': (_('Mitglied'), ('memberId__last_name', 'memberId__first_name')), 'deposit':  (_('Kaution'), 'depositValue'), 'ended':    (_('Vertrag beendet?'), 'contractEnded')},
    'kurse': {'course': (_('Kursname'), 'courseName'), 'begin': (_('Kursbeginn'), 'courseBeginn')},
    'mietbares': {'category':(_('Mietobjektkategorie'), 'rentalObjectCategory'), 'previous-id': (_('Veraltete ID'),'rentalObjectPreviousId')},
    'mietpreise': {'description': (_('Beschreibung'), 'description'), 'month': (_('Monatspreis'), 'monthlyCost'), 'week': (_('Wochenpreis'), 'weeklyCost'), 'year': (_('Jahrespreis'), 'yearlyCost'), 'return-fee': (_('Rückgabegebühr'), 'feeAtReturn')},
}

BANK_COLUMNS = {'date': (_('Buchungstag'), 'booked_on'), 'partner': (_('Zahlungspartner / Zweck'), lambda o: (o.details.get('name', ''), o.details.get('memo', ''))), 'amount': (_('Betrag'), 'amount'), 'category': (_('Zuordnung'), lambda o: tuple(sorted(p.category.name.casefold() for p in o.allocations.all())) or ('offen',))}


def render_sorted(request, template, context):
    """Shared sorting for secondary lists; limits are applied after sorting."""
    from django.shortcuts import render
    specs = {
        'club/account.html': [('profiles', 'profile_', {'name': (_('Mitglied'), ('last_name', 'first_name'))}, None)],
        'club/clubs.html': [('accesses', 'club_', {'name': (_('Verein'), 'club__name'), 'role': (_('Rolle'), lambda o: str(o.get_role_display()))}, None)],
        'club/detail.html': [
            ('family_members', 'family_', RESOURCE_COLUMNS['mitglieder'], None),
            ('minute_tasks', 'task_', RESOURCE_COLUMNS['aufgaben'], None),
            ('responses', 'response_', {'member': (_('Mitglied'), ('member__last_name', 'member__first_name')), 'status': (_('Status'), lambda o: str(o.get_status_display()))}, None),
            ('response_members', 'own_', {'member': (_('Mitglied'), lambda o: str(o['member'])), 'status': (_('Status'), lambda o: str(o['response'].get_status_display()) if o['response'] else '')}, None),
            ('history', 'history_', {'action': (_('Aktion'), 'action'), 'actor': (_('Person'), lambda o: person(o.actor)), 'date': (_('Datum'), 'occurred')}, 20)],
        'club/dashboard.html': [
            ('events', 'event_', RESOURCE_COLUMNS['termine'], 4),
            ('tasks', 'task_', RESOURCE_COLUMNS['aufgaben'], 5),
            ('news', 'news_', RESOURCE_COLUMNS['news'], 3),
            ('birthdays', 'birthday_', {'member': (_('Mitglied'), lambda o: str(o['member'])), 'date': (_('Geburtstag'), lambda o: o['date']), 'age': (_('Alter'), lambda o: o['age'])}, 4),
            ('own_members', 'family_', {'name': (_('Mitglied'), ('last_name', 'first_name'))}, None)],
        'finance/mandates.html': [('mandates', '', {'member': (_('Mitglied'), ('member__last_name', 'member__first_name')), 'account': (_('Konto'), lambda o: o.masked_iban), 'reference': (_('Mandat'), 'reference'), 'sequence': (_('Lastschriftart'), lambda o: str(o.get_sequence_display())), 'active': (_('Status'), 'active')}, 1000)],
        'finance/archive.html': [
            ('invoices', 'invoice_', {'number': (_('Nummer'), 'number'), 'member': (_('Mitglied'), ('payment__member__last_name', 'payment__member__first_name')), 'date': (_('Erstellt'), 'issued_on'), 'email': (_('E-Mail-Versand'), lambda o: str(o.email_delivery.get_state_display()) if hasattr(o, 'email_delivery') else '')}, 100),
            ('batches', 'batch_', {'date': (_('Datum'), 'created_at'), 'count': (_('Lastschriften'), 'count'), 'total': (_('Betrag'), 'total'), 'reference': (_('Referenz'), 'message_id'), 'status': (_('Intern verworfen'), 'cancelled_at')}, 100)],
        'bank/home.html': [
            ('accounts', 'account_', {'name': (_('Konto'), 'name'), 'iban': (_('IBAN'), lambda o: o.masked_iban), 'currency': (_('Währung'), 'currency')}, None),
            ('imports', 'import_', {'account': (_('Konto'), 'account__name'), 'format': (_('Format'), 'format'), 'date': (_('Datum'), 'created_at'), 'state': (_('Status'), lambda o: str(o.get_state_display())), 'count': (_('Buchungen'), 'imported_count')}, 20)],
        'bank/categories.html': [('categories', 'category_', {'name': (_('Kategorie'), 'name'), 'color': (_('Farbe'), lambda o: str(o.get_color_display())), 'transfer': (_('Eigener Kontoübertrag'), 'is_transfer')}, None)],
        'bank/account.html': [('rules', 'rule_', {'category': (_('Kategorie'), 'category__name'), 'description': (_('Muster'), lambda o: o.description), 'active': (_('Aktiv'), 'active'), 'date': (_('Erstellt'), 'created_at')}, None)],
        'club/settings.html': [
            ('invites', 'invite_', {'email': (_('E-Mail'), 'email'), 'role': (_('Rolle'), lambda o: str(o.get_role_display())), 'expires': (_('Gültig bis'), 'expires')}, None),
            ('audit_entries', 'audit_', {'action': (_('Aktion'), 'action'), 'actor': (_('Person'), lambda o: person(o.actor)), 'date': (_('Datum'), 'occurred')}, 50)],
    }
    for name, prefix, columns, limit in specs.get(template, []):
        if name not in context: continue
        context[name] = sort_rows(request, context[name], columns, prefix)
        if limit: context[name] = context[name][:limit]
    if template == 'bank/year.html':
        context['summary']['categories'] = sort_rows(request, context['summary']['categories'], {'category': (_('Kategorie'), lambda o: o['category__name']), 'total': (_('Saldo'), lambda o: o['total'])}, 'summary_')
    if template == 'bank/import.html':
        context['rows'] = sort_rows(request, context['rows'], {'date': (_('Buchungstag'), lambda o: o['booked_on']), 'partner': (_('Zahlungspartner'), lambda o: o['name']), 'memo': (_('Verwendungszweck'), lambda o: o['memo']), 'amount': (_('Betrag'), lambda o: Decimal(o['amount'])), 'hint': (_('Hinweis'), lambda o: (bool(o['duplicate']), bool(o.get('same_file_repeat')), str(o.get('suggestion') or '')))}, 'preview_')[:200]
    return render(request, template, context)
