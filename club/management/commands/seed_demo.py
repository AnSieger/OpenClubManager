import secrets
from datetime import timedelta, date
from decimal import Decimal
from django.utils.translation import gettext_noop
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from club.models import *

class Command(BaseCommand):
    help = 'Explizit fiktive Beispieldaten für eine lokale, leere Entwicklungsdatenbank anlegen.'
    def handle(self, *args, **options):
        if not settings.DEBUG: raise CommandError('Demodaten sind nur mit DJANGO_DEBUG=1 erlaubt.')
        if get_user_model().objects.exists(): raise CommandError('Die Datenbank enthält bereits Konten. Keine Daten geändert.')
        password = secrets.token_urlsafe(18)
        today = timezone.localdate()
        now = timezone.now()
        names = [('Anna', 'Weber'), ('Lukas', 'Fischer'), ('Marie', 'Schneider'), ('Jonas', 'Hoffmann'), ('Sophie', 'Müller'), ('Felix', 'Wagner'), ('Emma', 'Becker'), ('Paul', 'Schulz'), ('Lea', 'Koch'), ('Ben', 'Richter'), ('Laura', 'Wolf'), ('Max', 'Klein'), ('Clara', 'Neumann'), ('Leon', 'Schwarz'), ('Mia', 'Zimmermann'), ('Finn', 'Braun'), ('Lena', 'Hartmann'), ('Noah', 'Krüger'), ('Hannah', 'Lange'), ('Tim', 'Werner'), ('Elisa', 'Krause'), ('David', 'Meier'), ('Nele', 'Schmid'), ('Moritz', 'König')]
        with transaction.atomic():
            club = Club.objects.create(name='Sportverein Nordlicht e.V.', city='Hamburg')
            user = get_user_model().objects.create_user(username='anna@example.org', email='anna@example.org', password=password, first_name='Anna', last_name='Weber')
            Access.objects.create(club=club, user=user, role='admin')
            trainers = []
            members = []
            for i, (first, last) in enumerate(names):
                birthday = today + timedelta(days=3 + i * 7)
                member = Member.objects.create(club=club, first_name=first, last_name=last, number=f'NL-{1001+i}', email=f'mitglied{i+1}@example.org', birthday=date(1985 + i % 20, birthday.month, birthday.day), joined=today-timedelta(days=i*16), status='passive' if i in (9, 16) else 'active', user=user if i == 0 else None)
                members.append(member)
            family = Family.objects.create(club=club, name='Familie Weber'); family.guardians.add(user)
            members[0].family = family; members[0].save()
            members[1].family = family; members[1].save()
            groups = []
            for i, (name, desc) in enumerate([('Volleyball', 'Gemeinsam am Netz. Training für Einsteiger und Fortgeschrittene.'), ('Laufgruppe', 'Jeden Mittwoch gemeinsam durch den Stadtpark.'), ('Jugend', 'Sport, Freundschaft und neue Erlebnisse für unsere jungen Mitglieder.'), ('Breitensport', 'Bewegung für alle. Mit Freude und ohne Leistungsdruck.')]):
                group = Group.objects.create(club=club, name=name, description=desc, leader=user); group.members.add(*members[i::4]); groups.append(group)
            events = []
            for i, (title, category, location) in enumerate([('Herbstfest im Vereinsgarten', 'celebration', 'Vereinsheim'), ('Volleyball · gemeinsames Training', 'training', 'Sporthalle Nord'), ('Vorstandssitzung im Oktober', 'meeting', 'Besprechungsraum'), ('Gemeinsam in den Stadtpark', 'training', 'Treffpunkt Vereinsheim')]):
                starts = (now + timedelta(days=2 + i*3)).replace(hour=16 + i % 3, minute=0, second=0, microsecond=0)
                events.append(Event.objects.create(club=club, title=title, description='Wir freuen uns auf euch! Bitte gebt rechtzeitig eine Rückmeldung.', starts=starts, ends=starts+timedelta(hours=2), category=category, location=location))
            minutes = Minutes.objects.create(club=club, title='Vorstandssitzung · September', date=today-timedelta(days=14), body='1. Begrüßung und Feststellung der Beschlussfähigkeit\n\n2. Planung des Herbstfestes\nDas Herbstfest findet im Vereinsgarten statt. Die Dienstplanung wird gemeinsam vorbereitet.\n\n3. Jugendarbeit\nDie Jugendgruppe erhält zusätzliche Trainingszeiten.\n\n4. Nächste Schritte\nAufgaben und Verantwortlichkeiten werden in der Aufgabenübersicht festgehalten.', status='approved', author=user)
            for i, title in enumerate(['Helferteam für das Herbstfest abstimmen', 'Einladung zur Mitgliederversammlung vorbereiten', 'Trainingszeiten für November aktualisieren', 'Materialliste für die Jugendgruppe prüfen']):
                Task.objects.create(club=club, title=title, due=today+timedelta(days=i+1), assignee=user, priority='high' if i == 0 else 'normal', status='progress' if i == 1 else 'open', minutes=minutes if i == 0 else None)
            for i, title in enumerate(['Aufbau & Vorbereitung', 'Getränkeausgabe', 'Abbau & Aufräumen']):
                Shift.objects.create(club=club, title=title, event=events[0], starts=events[0].starts+timedelta(hours=i), ends=events[0].starts+timedelta(hours=i+1), assignee=user if i == 0 else None)
            for title, body in [('Unser Herbstfest steht vor der Tür', 'Am nächsten Wochenende wird unser Vereinsgarten zum Treffpunkt für Groß und Klein. Freut euch auf gemeinsames Essen, Spiele und gute Gespräche. Wer beim Aufbau helfen möchte, findet die Dienste im Dienstplan.'), ('Neue Trainingszeiten für die Jugend', 'Ab November trainiert unsere Jugendgruppe zusätzlich am Donnerstag. Alle Zeiten findet ihr in der Terminübersicht.'), ('Danke für euren Einsatz!', 'Ein großes Dankeschön an alle, die bei unserem letzten Arbeitseinsatz mit angepackt haben. Gemeinsam haben wir viel geschafft.')]:
                News.objects.create(club=club, title=title, body=body, author=user)
            fee = FeeType.objects.create(club=club, name='Erwachsene', amount=Decimal('120.00'))
            FeeType.objects.create(club=club, name='Jugend', amount=Decimal('60.00'))
            for i, member in enumerate(members):
                Payment.objects.create(club=club, member=member, fee_type=fee, amount=fee.amount, year=today.year, due=today-timedelta(days=30), paid_on=today-timedelta(days=20) if i < 18 else None)
            Audit.objects.create(club=club, actor=user, action=gettext_noop('Fiktive Demodaten angelegt'))
        self.stdout.write(self.style.SUCCESS('Fiktive Demodaten angelegt. Keine echten personenbezogenen Daten.'))
        self.stdout.write(f'E-Mail: anna@example.org\nEinmalig generiertes Demo-Passwort: {password}')
