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
