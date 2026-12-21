from django.utils.translation import gettext_lazy
from datetime import date
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from .models import *

RELATED_LABELS = {
    'family': gettext_lazy('Familie'), 'guardians': gettext_lazy('Erziehungsberechtigte'),
    'leader': gettext_lazy('Gruppenleitung'), 'members': gettext_lazy('Mitglieder'),
    'group': gettext_lazy('Gruppe'), 'role': gettext_lazy('Rolle'),
}

class ScopedForm(forms.ModelForm):
    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        for name, field in self.fields.items():
            if name in RELATED_LABELS: field.label = RELATED_LABELS[name]
            if isinstance(field, (forms.ModelChoiceField, forms.ModelMultipleChoiceField)):
                if field.queryset.model == get_user_model():
                    field.queryset = get_user_model().objects.filter(access__club=request.club).distinct()
                elif hasattr(field.queryset.model, 'club'):
                    field.queryset = field.queryset.filter(club=request.club)
            if isinstance(field, forms.DateTimeField):
                field.widget = forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'})
                field.input_formats = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S']
            elif isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})
            if isinstance(field.widget, forms.Textarea): field.widget.attrs['rows'] = 5
            if isinstance(field, forms.DecimalField): field.min_value = 0; field.widget.attrs['min'] = '0'
        if self._meta.model == Event and request.role == 'trainer':
            self.fields['group'].queryset = Group.objects.filter(club=request.club, leader=request.user)
            self.fields['group'].required = True
            self.fields['audience_role'].choices = [('', gettext_lazy('Gruppenmitglieder'))]
        if self._meta.model == Payment:
            self.fields['prenotified_on'].help_text = gettext_lazy('Tatsächliches Versanddatum der SEPA-Vorabinformation. Die PDF-Erzeugung versendet nichts.')
            if self.instance.pk and (self.instance.sepa_batch_id or ContributionInvoice.objects.filter(payment=self.instance).exists()):
                for name in ('member','fee_type','amount','year','due'):
                    self.fields[name].disabled = True
                    self.fields[name].help_text = gettext_lazy('Durch ein vorhandenes Beitragsschreiben oder einen SEPA-Export festgeschrieben.')
    def clean(self):
        data = super().clean()
        if data.get('starts') and data.get('ends') and data['ends'] <= data['starts']:
            self.add_error('ends', gettext_lazy('Das Ende muss nach dem Beginn liegen.'))
        if data.get('birthday') and data['birthday'] > date.today():
            self.add_error('birthday', gettext_lazy('Das Geburtsdatum darf nicht in der Zukunft liegen.'))
        if data.get('amount') is not None and data['amount'] < 0:
            self.add_error('amount', gettext_lazy('Der Betrag darf nicht negativ sein.'))
        if self._meta.model == Payment and data.get('year') and not 1900 <= data['year'] <= 2200:
            self.add_error('year', gettext_lazy('Bitte ein gültiges Beitragsjahr angeben.'))
        if self._meta.model == Payment and data.get('prenotified_on') and data['prenotified_on'] > timezone.localdate():
            self.add_error('prenotified_on',gettext_lazy('Ein Versanddatum darf nicht in der Zukunft liegen.'))
        if data.get('member') and self._meta.model == Payment and data['member'].club_id != self.request.club.pk:
            self.add_error('member', gettext_lazy('Ungültiges Mitglied.'))
        return data

FORM_FIELDS = {
    'mitglieder': ['first_name', 'last_name', 'number', 'email', 'phone', 'housenumber', 'street', 'postcode', 'city', 'country', 'nationality', 'gender', 'birthday', 'joined', 'status', 'family'],
    'familien': ['name', 'guardians'], 'gruppen': ['name', 'description', 'leader', 'members'],
    'termine': ['title', 'description', 'starts', 'ends', 'location', 'category', 'group', 'audience_role'],
    'news': ['title', 'body', 'group', 'audience_role'],
    'aufgaben': ['title', 'description', 'due', 'assignee', 'status', 'priority', 'minutes'],
    'dienste': ['title', 'event', 'starts', 'ends', 'assignee'],
    'protokolle': ['title', 'date', 'body', 'status'],
    'beitraege': ['member', 'fee_type', 'amount', 'year', 'due', 'paid_on', 'prenotified_on'], 'beitragsarten': ['name', 'amount'],
    'vermietung': ['title', 'nameRenter', 'nameParticipant', 'birthday', 'housenumber', 'street', 'postcode', 'city', 'phone', 'email', 'rentalBegin', 'rentalBeginObjectCodeId', 'memberId', 'courseNumber', 'depositValue', 'paymentMethod'],
    'kurse':['courseName', 'courseBeginn', 'courseEnde'],
    'mietbareObjekte':['rentalObjectCategory', 'rentalObjectSize', 'rentalObjectMaker', 'rentalObjectPreviousId'],
    'mietpreise': ['klSchuhe1Monat', 'klSchuhe1Woche', 'klSchleifGebuehr', 'slSchuhe1Monat', 'slSchuhe1Woche', 'slSchleifGebuehr', 'SpindGebuehrJahr', 'SpindGebuehrJahr', 'SpindGebuehrWoche']
}

class SignupForm(forms.Form):
    token = forms.CharField(widget=forms.HiddenInput, max_length=200)
    first_name = forms.CharField(label=gettext_lazy('Vorname'), max_length=80)
    last_name = forms.CharField(label=gettext_lazy('Nachname'), max_length=80)
    password = forms.CharField(label=gettext_lazy('Passwort'), widget=forms.PasswordInput, max_length=128, help_text=gettext_lazy('Mindestens 12 Zeichen. Verwende ein eigenes Passwort für diese Anwendung.'))
    password_confirm = forms.CharField(label=gettext_lazy('Passwort wiederholen'), widget=forms.PasswordInput, max_length=128)
    def clean(self):
        data = super().clean()
        if data.get('password') != data.get('password_confirm'): self.add_error('password_confirm', gettext_lazy('Die Passwörter stimmen nicht überein.'))
        return data

class InviteForm(ScopedForm):
    class Meta:
        model = Invite
        fields = ['email', 'role', 'member']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['member'].queryset = self.fields['member'].queryset.filter(user__isnull=True)
        if self.request.role != 'admin': self.fields['role'].choices = [('member', gettext_lazy('Mitglied')), ('trainer', gettext_lazy('Gruppenleitung'))]

class ProfileForm(ScopedForm):
    class Meta:
        model = Member
        fields = ['email', 'phone', 'street', 'housenumber', 'postcode', 'city', 'country']


class ClubLogoForm(forms.Form):
    logo = forms.FileField(
        label=gettext_lazy('Vereinslogo'),
        widget=forms.FileInput(attrs={'accept': '.png,.jpg,.jpeg,.webp'}),
        help_text=gettext_lazy('PNG, JPEG oder WebP, höchstens 2 MB und 4 Millionen Pixel. Transparenz bleibt erhalten.'),
    )

    def clean_logo(self):
        from .logos import normalize_logo
        return normalize_logo(self.cleaned_data['logo'])
