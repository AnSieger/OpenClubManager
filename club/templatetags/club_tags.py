from django.utils.translation import gettext_lazy
from django import template
from django.utils import timezone

register = template.Library()

@register.filter
def label(user):
    if not user: return gettext_lazy('Nicht zugewiesen')
    return user.get_full_name() or user.email

@register.filter
def initials(user):
    if not user: return '?'
    return ((user.first_name[:1] + user.last_name[:1]) or user.email[:2]).upper()

@register.filter
def overdue(task): return task.status != 'done' and task.due < timezone.localdate()

@register.filter
def percentage(value, total):
    return int(float(value) / float(total) * 100) if total else 0

@register.simple_tag
def query_page(request, page):
    query = request.GET.copy(); query['page'] = page
    return '?' + query.urlencode()


@register.inclusion_tag('includes/sort_header.html', takes_context=True)
def sort_header(context, key, prefix=''):
    request = context['request']
    state = getattr(request, 'list_sorting', {}).get(prefix, {})
    active = state.get('selected') == key
    direction = state.get('direction', 'asc')
    query = request.GET.copy()
    query.pop('page', None)
    query[prefix + 'sort'] = key
    query[prefix + 'direction'] = 'desc' if active and direction == 'asc' else 'asc'
    label = state.get('columns', {}).get(key, (key,))[0]
    return {'url': '?' + query.urlencode(), 'label': label, 'active': active,
            'aria_sort': ('ascending' if direction == 'asc' else 'descending') if active else 'none',
            'arrow': ('↑' if direction == 'asc' else '↓') if active else '↕'}


@register.inclusion_tag('includes/sort_controls.html', takes_context=True)
def sort_controls(context, prefix=''):
    request = context['request']
    state = getattr(request, 'list_sorting', {}).get(prefix, {})
    return {'prefix': prefix, 'columns': [(key, value[0]) for key, value in state.get('columns', {}).items()],
            'selected': state.get('selected', ''), 'direction': state.get('direction', 'asc'),
            'parameters': [(k, v) for k, values in request.GET.lists() for v in values if k not in ('page', prefix + 'sort', prefix + 'direction')]}


@register.inclusion_tag('includes/sort_hidden.html', takes_context=True)
def sort_hidden(context, prefix=''):
    request = context['request']
    return {'prefix': prefix, 'sort': request.GET.get(prefix + 'sort', ''), 'direction': request.GET.get(prefix + 'direction', 'asc')}
