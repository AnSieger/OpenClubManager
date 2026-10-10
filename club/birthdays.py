import calendar
from datetime import date
from django.http import Http404
from django.utils import timezone
from .models import Member
from .permissions import MANAGERS

def annual_birthdays(request):
    if request.role not in MANAGERS: raise Http404
    try: year = int(request.GET.get('year', timezone.localdate().year))
    except (ValueError, TypeError): raise Http404
    if not 1900 <= year <= 2200: raise Http404
    entries = []
    for member in Member.objects.filter(club=request.club).exclude(birthday=None).exclude(status='left'):
        day = min(member.birthday.day, calendar.monthrange(year, member.birthday.month)[1])
        when = date(year, member.birthday.month, day)
        age = year - member.birthday.year
        if age < 0: continue
        entry = {'member': member, 'date': when, 'age': age, 'milestone': age > 0 and age % 10 == 0}
        if request.GET.get('milestone') != '1' or entry['milestone']: entries.append(entry)
    entries.sort(key=lambda x: (x['date'], x['member'].last_name))
    return year, entries
