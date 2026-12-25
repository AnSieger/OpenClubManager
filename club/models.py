from django.utils.translation import gettext, gettext_lazy, gettext_noop
import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import formats, timezone
from django_countries.fields import CountryField

class Club(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(gettext_lazy('Vereinsname'), max_length=160)
    city = models.CharField(gettext_lazy('Ort'), max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class InstallationSetup(models.Model):
    """One locked row serializes first-run setup and token rotation."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    token_hash = models.CharField(max_length=64, blank=True)
    email = models.EmailField(max_length=150)
    club_name = models.CharField(max_length=160)
    name = models.CharField(max_length=80)
    expires = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)

class ClubLogo(models.Model):
    club = models.OneToOneField(Club, primary_key=True, on_delete=models.CASCADE, related_name='logo')
    image = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

class Access(models.Model):
    ROLES = [('admin', gettext_lazy('Administration')), ('board', gettext_lazy('Vorstand')), ('treasurer', gettext_lazy('Kassenwart/in')), ('secretary', gettext_lazy('Schriftführer/in')), ('trainer', gettext_lazy('Gruppenleitung')), ('member', gettext_lazy('Mitglied'))]
    club = models.ForeignKey(Club, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(gettext_lazy('Rolle'), max_length=20, choices=ROLES, default='member')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['club', 'user'], name='unique_club_access')]

class Scoped(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    club = models.ForeignKey(Club, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta: abstract = True

class RentalCosts(Scoped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    description = models.CharField(gettext_lazy('Beschreibung'), max_length=160, default='Null')
    monthlyCost = models.DecimalField(gettext_lazy('Monatspreis'), max_digits=10, decimal_places=2, default=0)
    weeklyCost = models.DecimalField(gettext_lazy('Wochenpreis'), max_digits=10, decimal_places=2, default=0)
    yearlyCost = models.DecimalField(gettext_lazy('Jahrespreis'), max_digits=10, decimal_places=2, default=0)
    feeAtReturn = models.DecimalField(gettext_lazy('Rückgabegebühr'), max_digits=10, decimal_places=2, default=0)
    class Meta:
        ordering = ['id']
        verbose_name = gettext_lazy('Mietpreise')
    def __str__(self): return self.description

class RentalObjectCodes(Scoped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rentalObjectCategory = models.CharField(gettext_lazy('Mietobjektkategorie'), max_length=160, default='Null')
    rentalObjectLabel = models.CharField(gettext_lazy('Mietobjektbezeichnung'), max_length=160, default='Null')
    rentalObjectSize = models.CharField(gettext_lazy('Mietobjektgröße'), max_length=160, default='Null')
    rentalObjectMaker = models.CharField(gettext_lazy('Mietobjektfabrikat'), max_length=160, default='Null')
    rentalObjectPreviousId = models.PositiveIntegerField(gettext_lazy('Veraltete ID'), default=0)
    rentalObjectCostId = models.ForeignKey(RentalCosts, on_delete=models.PROTECT, blank=True, null=True, verbose_name=gettext_lazy('Mietpreise ID'))
    class Meta:
        ordering = ['rentalObjectPreviousId']
        verbose_name = gettext_lazy('Veraltete ID')
    def __str__(self): return str(self.rentalObjectPreviousId)

class Courses(Scoped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    courseName = models.CharField(gettext_lazy('Kursname'), max_length=160, null=False)
    courseBeginn = models.DateTimeField(gettext_lazy('Kursbeginn'), null=False)
    courseEnde = models.DateTimeField(gettext_lazy('Kursende'), null=True, blank=True)
    class Meta:
        ordering = ['courseBeginn']
    def __str__(self): return self.courseName

class Family(Scoped):
    name = models.CharField(gettext_lazy('Familienname'), max_length=120)
    guardians = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='guardian_families')
    def __str__(self): return self.name

class Member(Scoped):
    first_name = models.CharField(gettext_lazy('Vorname'), max_length=80)
    last_name = models.CharField(gettext_lazy('Nachname'), max_length=80)
    email = models.EmailField(gettext_lazy('E-Mail'), blank=True)
    phone = models.CharField(gettext_lazy('Telefon'), max_length=40, blank=True)
    housenumber = models.CharField(gettext_lazy('Hausnummer'), max_length=16, blank=True)
    street = models.CharField(gettext_lazy('Straße'), max_length=240, blank=True)
    postcode = models.CharField(gettext_lazy('Postleitzahl'), max_length=240, blank=True)
    city = models.CharField(gettext_lazy('Ort'), max_length=240, blank=True)
    country = CountryField(gettext_lazy('Land'), null=True)
    birthday = models.DateField(gettext_lazy('Geburtsdatum'), null=True, blank=True)
    joined = models.DateField(gettext_lazy('Eintrittsdatum'), default=timezone.localdate)
    number = models.CharField(gettext_lazy('Mitgliedsnummer'), max_length=30)
    status = models.CharField(gettext_lazy('Status'), max_length=20, choices=[('active', gettext_lazy('Aktiv')), ('passive', gettext_lazy('Passiv')), ('left', gettext_lazy('Ausgetreten'))], default='active')
    family = models.ForeignKey(Family, on_delete=models.SET_NULL, null=True, blank=True, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='member_profiles')
    nationality = CountryField(gettext_lazy('Staatsbürgerschaft'), null=True)
    gender = models.CharField(gettext_lazy('Geschlecht'), choices=[('M', gettext_lazy('Männlich')),('W', gettext_lazy('Weiblich')),('NB',gettext_lazy('Divers')), ('KA', gettext_lazy('Keine Angabe'))], default='KA')
    @property
    def address(self):
        line1 = f'{self.street} {self.housenumber}'.strip()
        line2 = f'{self.postcode} {self.city} {self.country}'.strip()
        return '\n'.join(part for part in (line1, line2) if part)
    class Meta:
        ordering = ['last_name', 'first_name']
        constraints = [models.UniqueConstraint(fields=['club', 'number'], name='unique_member_number'), models.UniqueConstraint(fields=['club', 'user'], condition=Q(user__isnull=False), name='unique_member_user')]
    def __str__(self): return f'{self.first_name} {self.last_name}'
    @property
    def initials(self): return (self.first_name[:1] + self.last_name[:1]).upper()


class RentalContract(Scoped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    editorRentalBegin = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='editor_as_begin')
    editorRentalEnd = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='editor_as_end')
    title = models.CharField(gettext_lazy('Anrede'), max_length=16, choices=[('Mr.',gettext_lazy('Herr')), ('Mrs/Ms.',gettext_lazy('Frau')), ('KA',gettext_lazy('Keine Angabe'))], default='KA')
    nameRenter = models.CharField(gettext_lazy('Name Mieter'), max_length=160, null=False)
    nameParticipant = models.CharField(gettext_lazy('Name Teilnehmer'), max_length=160, blank=True)
    birthday = models.DateField(gettext_lazy('Geburtsdatum'), null=True, blank=True)
    housenumber = models.CharField(gettext_lazy('Hausnummer'), max_length=16, blank=True)
    street = models.CharField(gettext_lazy('Straße'), max_length=240, blank=True)
    postcode = models.CharField(gettext_lazy('Postleitzahl'), max_length=240, blank=True)
    city = models.CharField(gettext_lazy('Ort'), max_length=240, blank=True)
    phone = models.CharField(gettext_lazy('Telefon'), max_length=40, blank=True)
    email = models.EmailField(gettext_lazy('E-Mail'), blank=True)
    rentalBegin = models.DateTimeField(gettext_lazy('Leihbeginn'), null=False)
    rentalEnd = models.DateTimeField(gettext_lazy('Leihende'), null=True, blank=True)
    rentalBeginObjectCodeId = models.ForeignKey(RentalObjectCodes, on_delete=models.PROTECT, blank=True, null=True, related_name='contracts_as_begin', verbose_name=gettext_lazy('Mietobjektcode bei Leihbeginn'))
    rentalEndObjectCodeId = models.ForeignKey(RentalObjectCodes, on_delete=models.PROTECT, blank=True, null=True, related_name='contracts_as_end', verbose_name=gettext_lazy('Mietobjektcode bei Leihende'))
    memberId = models.ForeignKey(Member, on_delete=models.SET_NULL, blank=True, null=True, verbose_name=gettext_lazy('Mitgliedsnummer'))
    courseNumber = models.ForeignKey(Courses, on_delete=models.SET_NULL, blank=True, null=True, verbose_name=gettext_lazy('Kursnummer'))
    depositValue = models.DecimalField(gettext_lazy('Kaution'), max_digits=10, decimal_places=2, default=0)
    rentalObjectStateAtReturn = models.BooleanField(gettext_lazy('Zustand bei Rückgabe'), default=False)
    paymentMethod = models.CharField(gettext_lazy('Bezahlmethode'), max_length=16, choices=[('Cash',gettext_lazy('Bar')), ('CC',gettext_lazy('Kreditkarte')), ('DC',gettext_lazy('Debitkarte')), ('KA', gettext_lazy('Keine Angabe'))], default='KA')
    contractEnded = models.BooleanField(gettext_lazy('Vertrag beendet?'), default=False)
    class Meta:
        ordering = ['rentalBegin']
    def __str__(self): return self.nameRenter

class Group(Scoped):
    name = models.CharField(gettext_lazy('Gruppenname'), max_length=120)
    description = models.TextField(gettext_lazy('Beschreibung'), blank=True, max_length=2000)
    members = models.ManyToManyField(Member, blank=True, related_name='groups')
    leader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    def __str__(self): return self.name

class Audience(Scoped):
    audience_role = models.CharField(gettext_lazy('Zielgruppe'), max_length=20, choices=[('', gettext_lazy('Alle Mitglieder'))] + Access.ROLES, blank=True)
    group = models.ForeignKey(Group, on_delete=models.SET_NULL, null=True, blank=True)
    class Meta: abstract = True

class Event(Audience):
    title = models.CharField(gettext_lazy('Titel'), max_length=160)
    description = models.TextField(gettext_lazy('Beschreibung'), blank=True, max_length=5000)
    starts = models.DateTimeField(gettext_lazy('Beginn'))
    ends = models.DateTimeField(gettext_lazy('Ende'))
    location = models.CharField(gettext_lazy('Ort'), max_length=180, blank=True)
    category = models.CharField(gettext_lazy('Kategorie'), max_length=20, choices=[('meeting', gettext_lazy('Versammlung')), ('training', gettext_lazy('Training')), ('celebration', gettext_lazy('Veranstaltung')), ('other', gettext_lazy('Sonstiges'))], default='other')
    class Meta: ordering = ['starts']
    def __str__(self): return self.title

class RSVP(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='responses')
    member = models.ForeignKey(Member, on_delete=models.CASCADE)
    status = models.CharField(max_length=10, choices=[('yes', gettext_lazy('Zusagen')), ('maybe', gettext_lazy('Vielleicht')), ('no', gettext_lazy('Absagen'))])
    class Meta:
        constraints = [models.UniqueConstraint(fields=['event', 'member'], name='unique_rsvp')]

class News(Audience):
    title = models.CharField(gettext_lazy('Titel'), max_length=160)
    body = models.TextField(gettext_lazy('Nachricht'), max_length=10000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    class Meta: ordering = ['-created_at']
    def __str__(self): return self.title

class Task(Scoped):
    title = models.CharField(gettext_lazy('Aufgabe'), max_length=160)
    description = models.TextField(gettext_lazy('Beschreibung'), blank=True, max_length=5000)
    due = models.DateField(gettext_lazy('Fällig am'))
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=gettext_lazy('Verantwortlich'), on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(gettext_lazy('Status'), max_length=20, choices=[('open', gettext_lazy('Offen')), ('progress', gettext_lazy('In Arbeit')), ('done', gettext_lazy('Erledigt'))], default='open')
    priority = models.CharField(gettext_lazy('Priorität'), max_length=10, choices=[('normal', gettext_lazy('Normal')), ('high', gettext_lazy('Hoch'))], default='normal')
    minutes = models.ForeignKey('Minutes', on_delete=models.SET_NULL, null=True, blank=True, verbose_name=gettext_lazy('Aus Protokoll'))
    class Meta: ordering = ['due']
    def __str__(self): return self.title

class Shift(Scoped):
    title = models.CharField(gettext_lazy('Dienst'), max_length=160)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, verbose_name=gettext_lazy('Veranstaltung'))
    starts = models.DateTimeField(gettext_lazy('Beginn'))
    ends = models.DateTimeField(gettext_lazy('Ende'))
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name=gettext_lazy('Zuständig'))
    class Meta: ordering = ['starts']
    def __str__(self): return self.title

class Minutes(Scoped):
    title = models.CharField(gettext_lazy('Titel'), max_length=160)
    date = models.DateField(gettext_lazy('Datum'), default=timezone.localdate)
    body = models.TextField(gettext_lazy('Protokoll'), max_length=30000)
    status = models.CharField(gettext_lazy('Status'), max_length=20, choices=[('draft', gettext_lazy('Entwurf')), ('approved', gettext_lazy('Freigegeben')), ('archived', gettext_lazy('Archiviert'))], default='draft')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    class Meta: ordering = ['-date']
    def __str__(self): return self.title

class FeeType(Scoped):
    name = models.CharField(gettext_lazy('Beitragsart'), max_length=100)
    amount = models.DecimalField(gettext_lazy('Jahresbeitrag (€)'), max_digits=10, decimal_places=2)
    def __str__(self): return f'{self.name} · {formats.number_format(self.amount, decimal_pos=2)} €'

class Payment(Scoped):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, verbose_name=gettext_lazy('Mitglied'))
    fee_type = models.ForeignKey(FeeType, on_delete=models.PROTECT, verbose_name=gettext_lazy('Beitragsart'))
    amount = models.DecimalField(gettext_lazy('Betrag (€)'), max_digits=10, decimal_places=2)
    year = models.PositiveIntegerField(gettext_lazy('Beitragsjahr'), default=2026)
    due = models.DateField(gettext_lazy('Fällig am'), default=timezone.localdate)
    paid_on = models.DateField(gettext_lazy('Bezahlt am'), null=True, blank=True)
    prenotified_on = models.DateField(gettext_lazy('Vorabinformation versandt am'), null=True, blank=True)
    sepa_batch = models.ForeignKey('SepaBatch', on_delete=models.PROTECT, null=True, blank=True, related_name='payments')
    class Meta: ordering = ['-year', 'due']
    def __str__(self): return f'{self.member} · {self.year}'

class FinanceSettings(models.Model):
    club = models.OneToOneField(Club, on_delete=models.CASCADE, primary_key=True)
    creditor_name = models.CharField(gettext_lazy('Kontoinhaber / Gläubiger'), max_length=70, blank=True)
    street = models.CharField(gettext_lazy('Straße'), max_length=70, blank=True)
    house_number = models.CharField(gettext_lazy('Hausnummer'), max_length=16, blank=True)
    postcode = models.CharField(gettext_lazy('Postleitzahl'), max_length=16, blank=True)
    town = models.CharField(gettext_lazy('Ort'), max_length=35, blank=True)
    country = models.CharField(gettext_lazy('Ländercode'), max_length=2, default='DE')
    encrypted_iban = models.BinaryField(default=bytes)
    bic = models.CharField(gettext_lazy('BIC (optional im EWR)'), max_length=11, blank=True)
    creditor_id = models.CharField(gettext_lazy('Gläubiger-ID'), max_length=35, blank=True)
    invoice_prefix = models.CharField(gettext_lazy('Nummernpräfix'), max_length=10, default='OCM')
    next_invoice_number = models.PositiveIntegerField(default=1)
    letter_subject = models.CharField(gettext_lazy('Betreff der Vorlage'), max_length=200, default=gettext_noop('Mitgliedsbeitrag {jahr}'))
    letter_body = models.TextField(gettext_lazy('Briefvorlage'), max_length=6000, default=gettext_noop('Guten Tag {mitglied},\n\nhiermit bitten wir um Zahlung des Mitgliedsbeitrags für {jahr} in Höhe von {betrag}.\n\nBeitragsart: {beitragsart}\nMitgliedsnummer: {mitgliedsnummer}\nFälligkeit: {faelligkeit}\n\nVielen Dank für deine Unterstützung unseres Vereins.'))
    letter_footer = models.TextField(gettext_lazy('Gruß und Absender'), max_length=1000, default=gettext_noop('Mit freundlichen Grüßen\nDer Vorstand'))
    def letter_template(self, name):
        value = getattr(self, name)
        default = self._meta.get_field(name).get_default()
        return gettext(default) if value == default else value

    @property
    def iban(self):
        from .encryption import decrypt_finance
        return decrypt_finance(self.encrypted_iban)
    @iban.setter
    def iban(self, value):
        from .encryption import encrypt_finance
        self.encrypted_iban = encrypt_finance(value)

class BankAccount(Scoped):
    name = models.CharField(gettext_lazy('Kontobezeichnung'), max_length=100)
    encrypted_iban = models.BinaryField(default=bytes)
    currency = models.CharField(gettext_lazy('Währung'), max_length=3, default='EUR')
    csv_profile = models.JSONField(default=dict, blank=True)
    def __str__(self): return self.name
    @property
    def iban(self):
        from .encryption import decrypt_finance
        return decrypt_finance(self.encrypted_iban)
    @iban.setter
    def iban(self, value):
        from .encryption import encrypt_finance
        self.encrypted_iban = encrypt_finance(value)
    @property
    def masked_iban(self): return self.iban[:2] + ' •••• ' + self.iban[-4:]

class BankImport(Scoped):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='imports')
    file_hash = models.CharField(max_length=64)
    encrypted_source = models.BinaryField()
    encrypted_data = models.BinaryField()
    format = models.CharField(max_length=30)
    state = models.CharField(max_length=12, default='draft', choices=[('draft', gettext_lazy('Vorschau')), ('imported', gettext_lazy('Importiert'))])
    imported_at = models.DateTimeField(null=True)
    imported_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['account', 'file_hash'], name='unique_bank_import_file')]
        ordering = ['-created_at']

class BankCategory(Scoped):
    COLORS = [('blue', gettext_lazy('Blau')), ('green', gettext_lazy('Grün')), ('teal', gettext_lazy('Türkis')), ('purple', gettext_lazy('Violett')),
              ('pink', gettext_lazy('Pink')), ('orange', gettext_lazy('Orange')), ('red', gettext_lazy('Rot')), ('gray', gettext_lazy('Grau'))]
    name = models.CharField(gettext_lazy('Kategorie'), max_length=100)
    color = models.CharField(gettext_lazy('Farbe'), max_length=10, choices=COLORS, default='blue')
    is_transfer = models.BooleanField(gettext_lazy('Eigener Kontoübertrag'), default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['club', 'name'], name='unique_bank_category')]
        ordering = ['name']
    def __str__(self): return self.name

class BankRule(Scoped):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='rules')
    category = models.ForeignKey(BankCategory, on_delete=models.PROTECT)
    encrypted_conditions = models.BinaryField()
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    class Meta: ordering = ['created_at']
    @property
    def conditions(self):
        import json
        from .encryption import decrypt_finance
        return json.loads(decrypt_finance(self.encrypted_conditions))
    @property
    def description(self):
        data = self.conditions
        parts = [gettext('Abbuchung') if data.get('direction') == 'debit' else gettext('Gutschrift')]
        if data.get('iban'): parts.append('IBAN …' + data['iban'][-4:])
        if data.get('creditor_id'): parts.append(gettext('Gläubiger-ID: %(value0)s') % {'value0': data['creditor_id']})
        if data.get('contains'): parts.append(gettext('Text: %(text)s') % {'text': data['contains']})
        return ' · '.join(parts)

class BankTransaction(Scoped):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='transactions')
    source = models.ForeignKey(BankImport, on_delete=models.PROTECT, related_name='transactions')
    source_row = models.PositiveIntegerField()
    booked_on = models.DateField()
    valued_on = models.DateField(null=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3)
    encrypted_details = models.BinaryField()
    fingerprint = models.CharField(max_length=64, db_index=True)
    class Meta:
        ordering = ['-booked_on', '-created_at', 'pk']
        constraints = [models.UniqueConstraint(fields=['source', 'source_row'], name='unique_bank_source_row')]
    @property
    def details(self):
        import json
        from .encryption import decrypt_finance
        return json.loads(decrypt_finance(self.encrypted_details))

class BankAllocation(Scoped):
    transaction = models.ForeignKey(BankTransaction, on_delete=models.CASCADE, related_name='allocations')
    category = models.ForeignKey(BankCategory, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)

class BankYear(Scoped):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='years')
    year = models.PositiveIntegerField()
    opening_balance = models.DecimalField(gettext_lazy('Anfangsbestand'), max_digits=14, decimal_places=2)
    closing_balance = models.DecimalField(gettext_lazy('Endbestand laut Kontoauszug'), max_digits=14, decimal_places=2)
    encrypted_note = models.BinaryField(default=bytes)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['account', 'year'], name='unique_bank_account_year')]

class SepaMandate(Scoped):
    SEQUENCES = [('RCUR', gettext_lazy('Wiederkehrend (RCUR)')), ('FRST', gettext_lazy('Erstlastschrift (FRST)')), ('OOFF', gettext_lazy('Einmalig (OOFF)')), ('FNAL', gettext_lazy('Letzte Lastschrift (FNAL)'))]
    member = models.OneToOneField(Member, on_delete=models.PROTECT, verbose_name=gettext_lazy('Mitglied'), related_name='sepa_mandate')
    debtor_name = models.CharField(gettext_lazy('Kontoinhaber'), max_length=70)
    encrypted_iban = models.BinaryField(default=bytes)
    bic = models.CharField(gettext_lazy('BIC (optional im EWR)'), max_length=11, blank=True)
    reference = models.CharField(gettext_lazy('Mandatsreferenz'), max_length=35)
    signed_on = models.DateField(gettext_lazy('Unterschrieben am'))
    sequence = models.CharField(gettext_lazy('Lastschriftart'), choices=SEQUENCES, default='RCUR', max_length=4)
    street = models.CharField(gettext_lazy('Straße des Kontoinhabers'), max_length=70, blank=True)
    house_number = models.CharField(gettext_lazy('Hausnummer'), max_length=16, blank=True)
    postcode = models.CharField(gettext_lazy('Postleitzahl'), max_length=16, blank=True)
    town = models.CharField(gettext_lazy('Ort des Kontoinhabers'), max_length=35)
    country = models.CharField(gettext_lazy('Ländercode'), max_length=2, default='DE')
    notice_days = models.PositiveSmallIntegerField(gettext_lazy('Vereinbarte Vorabfrist (Kalendertage)'), default=14)
    last_presented_on = models.DateField(gettext_lazy('Letzte Einreichung bei der Bank'), null=True, blank=True)
    active = models.BooleanField(gettext_lazy('Mandat liegt vor und ist aktiv'), default=True)
    terminal_batch = models.ForeignKey('SepaBatch', on_delete=models.PROTECT, null=True, blank=True, related_name='terminal_mandates')
    class Meta:
        ordering = ['member__last_name', 'member__first_name']
        constraints = [models.UniqueConstraint(fields=['club', 'reference'], name='unique_club_mandate_reference')]
    def __str__(self): return f'{self.member} · {self.reference}'
    @property
    def iban(self):
        from .encryption import decrypt_finance
        return decrypt_finance(self.encrypted_iban)
    @iban.setter
    def iban(self, value):
        from .encryption import encrypt_finance
        self.encrypted_iban = encrypt_finance(value)
    @property
    def masked_iban(self): return self.iban[:2] + ' •••• ' + self.iban[-4:]

class ContributionInvoice(Scoped):
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name='invoice')
    number = models.CharField(max_length=35)
    issued_on = models.DateField(default=timezone.localdate)
    encrypted_snapshot = models.BinaryField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['club', 'number'], name='unique_club_invoice_number')]

class InvoiceEmail(Scoped):
    STATES = [('queued', gettext_lazy('Vorgemerkt')), ('sending', gettext_lazy('Versand läuft')),
              ('sent', gettext_lazy('Vom Mailserver angenommen')), ('failed', gettext_lazy('Nicht versandt')),
              ('uncertain', gettext_lazy('Versandstatus unklar'))]
    invoice = models.OneToOneField(ContributionInvoice, on_delete=models.PROTECT, related_name='email_delivery')
    encrypted_payload = models.BinaryField()
    state = models.CharField(max_length=12, choices=STATES, default='queued', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    started_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    class Meta: ordering = ['-created_at']

class SepaBatch(Scoped):
    message_id = models.CharField(max_length=35, unique=True)
    count = models.PositiveIntegerField()
    total = models.DecimalField(max_digits=16, decimal_places=2)
    encrypted_xml = models.BinaryField()
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    class Meta: ordering = ['-created_at']

class Invite(Scoped):
    token_hash = models.CharField(max_length=64, unique=True)
    email = models.EmailField(gettext_lazy('E-Mail'), max_length=150)
    role = models.CharField(max_length=20, choices=Access.ROLES, default='member')
    member = models.ForeignKey(Member, on_delete=models.CASCADE, null=True, blank=True)
    expires = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

class Audit(models.Model):
    club = models.ForeignKey(Club, on_delete=models.CASCADE, null=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    occurred = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ['-occurred']

    @property
    def action_label(self):
        if self.action in ('Export xlsx', 'Export pdf'):
            return gettext('Export %(format)s') % {'format': self.action.split()[-1].upper()}
        return gettext(self.action)

    @property
    def object_label(self):
        from .permissions import RESOURCES
        for model, _plural, singular, _readers, _writers in RESOURCES.values():
            if model.__name__ == self.object_type:
                return singular
        labels = {
            'Club': gettext_noop('Verein'), 'ClubLogo': gettext_noop('Vereinslogo'),
            'User': gettext_noop('Konto'), 'Access': gettext_noop('Vereinszugänge'),
            'Invite': gettext_noop('Einladung'), 'Passkey': gettext_noop('Passkey'),
            'BankAccount': gettext_noop('Konto'), 'BankImport': gettext_noop('Bankimport'),
            'BankCategory': gettext_noop('Bankkategorie'), 'BankRule': gettext_noop('Zuordnungsregeln'),
            'BankTransaction': gettext_noop('Bankumsätze'), 'BankYear': gettext_noop('Jahresabgleich'),
            'ContributionInvoice': gettext_noop('Beitragsschreiben'), 'InvoiceEmail': gettext_noop('E-Mail-Versand'),
            'SepaMandate': gettext_noop('Mandat'), 'SepaBatch': gettext_noop('SEPA-XML'),
        }
        return gettext(labels.get(self.object_type, self.object_type)) if self.object_type else ''


class Throttle(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    window = models.DateTimeField(default=timezone.now)

class TwoFactor(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    secret = models.BinaryField()
    enabled = models.BooleanField(default=False)
    last_step = models.BigIntegerField(default=-1)


class PasskeyUserHandle(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    handle = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)


class Passkey(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='passkeys')
    name = models.CharField(max_length=80)
    credential_id = models.BinaryField(max_length=1023, unique=True)
    credential_data = models.BinaryField()
    sign_count = models.PositiveBigIntegerField(default=0)
    backup_eligible = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)


class PasskeyChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True)
    name = models.CharField(max_length=80, blank=True)
    origin = models.CharField(max_length=300)
    state = models.JSONField()
    expires_at = models.DateTimeField(db_index=True)
