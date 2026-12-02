from django.utils.translation import gettext_lazy
import re
from string import Formatter
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone, formats
from .forms import ScopedForm
from .models import FinanceSettings, SepaMandate, Payment, Member
from .sepa import validate_iban, validate_bic, validate_creditor_id, validate_reference

PLACEHOLDERS = ('mitglied','mitgliedsnummer','jahr','beitragsart','betrag','faelligkeit','verein','rechnungsnummer','datum')


def validate_template(value):
    try:
        for _, field, spec, conversion in Formatter().parse(value):
            if field is not None and (field not in PLACEHOLDERS or spec or conversion):
                raise ValueError
    except ValueError:
        raise ValidationError(gettext_lazy('Nur die beschriebenen Platzhalter in {geschweiften Klammern} sind erlaubt. Keine Formatierungen, Attribute oder Code.'))
    return value


class FinanceSettingsForm(forms.ModelForm):
    iban = forms.CharField(label=gettext_lazy('Vereins-IBAN'), max_length=42, required=False, widget=forms.PasswordInput(render_value=True, attrs={'autocomplete':'off'}), help_text=gettext_lazy('Leer lassen, um die gespeicherte IBAN beizubehalten.'))
    class Meta:
        model = FinanceSettings
        fields = ['creditor_name','street','house_number','postcode','town','country','iban','bic','creditor_id','invoice_prefix','letter_subject','letter_body','letter_footer']
        widgets = {'letter_body':forms.Textarea(attrs={'rows':10}), 'letter_footer':forms.Textarea(attrs={'rows':3})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('letter_subject', 'letter_body', 'letter_footer'):
            self.initial[name] = self.instance.letter_template(name)

    def clean_iban(self):
        value = self.cleaned_data['iban']
        return validate_iban(value) if value else self.instance.iban
    def clean_bic(self): return validate_bic(self.cleaned_data['bic'])
    def clean_creditor_id(self):
        value = self.cleaned_data['creditor_id']
        return validate_creditor_id(value) if value else ''
    def clean_country(self):
        value = self.cleaned_data['country'].upper()
        if not re.fullmatch('[A-Z]{2}',value): raise ValidationError(gettext_lazy('Bitte einen zweistelligen ISO-Ländercode eingeben, z. B. DE.'))
        return value
    def clean_invoice_prefix(self):
        value = self.cleaned_data['invoice_prefix'].upper()
        if not re.fullmatch('[A-Z0-9-]{1,10}',value): raise ValidationError(gettext_lazy('Bitte 1–10 Buchstaben, Ziffern oder Bindestriche verwenden.'))
        return value
    def clean_letter_subject(self): return validate_template(self.cleaned_data['letter_subject'])
    def clean_letter_body(self): return validate_template(self.cleaned_data['letter_body'])
    def clean_letter_footer(self): return validate_template(self.cleaned_data['letter_footer'])
    def save(self, commit=True):
        obj = super().save(commit=False)
        for name in ('letter_subject', 'letter_body', 'letter_footer'):
            default = obj._meta.get_field(name).get_default()
            if self.cleaned_data[name] == str(gettext_lazy(default)):
                setattr(obj, name, default)
        obj.iban = self.cleaned_data['iban']
        if commit: obj.save()
        return obj


class MandateForm(ScopedForm):
    iban = forms.CharField(label=gettext_lazy('IBAN des Kontoinhabers'), max_length=42, required=False, widget=forms.PasswordInput(render_value=True, attrs={'autocomplete':'off'}), help_text=gettext_lazy('Beim Anlegen erforderlich. Leer lassen, um die gespeicherte IBAN beizubehalten.'))
    shorter_notice_agreed = forms.BooleanField(label=gettext_lazy('Eine kürzere Vorabfrist wurde mit dem Kontoinhaber vereinbart'), required=False)
    class Meta:
        model = SepaMandate
        fields = ['member','debtor_name','iban','bic','reference','signed_on','sequence','street','house_number','postcode','town','country','notice_days','shorter_notice_agreed','last_presented_on','active']
    def __init__(self, *args, **kwargs):
        super().__init__(*args,**kwargs)
        self.fields['member'].queryset = Member.objects.filter(club=self.request.club).exclude(status='left')
        if self.instance.member_id:
            self.fields['member'].disabled = True
            self.fields['member'].queryset = Member.objects.filter(club=self.request.club,pk=self.instance.member_id)
        else:
            self.fields['member'].queryset = self.fields['member'].queryset.filter(sepa_mandate__isnull=True)
        self.fields['active'].help_text = gettext_lazy('Nur aktivieren, wenn ein gültiges Mandat vorliegt. Das unterschriebene Mandat muss separat aufbewahrt werden.')
        self.fields['last_presented_on'].help_text = gettext_lazy('Nur ein tatsächliches Bank-Einreichungsdatum eintragen, auch bei Zurückweisung/Rückgabe. Ein XML-Download zählt nicht als Einreichung.')
        self.fields['notice_days'].min_value = 1
        self.fields['notice_days'].max_value = 14
        self.fields['notice_days'].widget.attrs.update(min=1,max=14)
        self.fields['shorter_notice_agreed'].initial = self.instance.notice_days < 14
    def clean_iban(self):
        value = self.cleaned_data['iban'] or self.instance.iban
        return validate_iban(value)
    def clean_bic(self): return validate_bic(self.cleaned_data['bic'])
    def clean_reference(self): return validate_reference(self.cleaned_data['reference'])
    def clean_country(self):
        value = self.cleaned_data['country'].upper()
        if not re.fullmatch('[A-Z]{2}',value): raise ValidationError(gettext_lazy('Bitte einen zweistelligen ISO-Ländercode eingeben.'))
        return value
    def clean(self):
        data = super().clean()
        today = timezone.localdate()
        if data.get('signed_on') and data['signed_on'] > today: self.add_error('signed_on',gettext_lazy('Das Mandatsdatum darf nicht in der Zukunft liegen.'))
        if data.get('last_presented_on') and (data['last_presented_on'] > today or data.get('signed_on') and data['last_presented_on'] < data['signed_on']):
            self.add_error('last_presented_on',gettext_lazy('Bitte ein Bank-Einreichungsdatum zwischen Mandatsdatum und heute angeben.'))
        if data.get('notice_days',14) < 14 and not data.get('shorter_notice_agreed'):
            self.add_error('shorter_notice_agreed',gettext_lazy('Bitte die Vereinbarung über eine kürzere Vorabfrist bestätigen.'))
        if self.instance.pk and self.instance.member_id:
            frozen = Payment.objects.filter(club=self.request.club, member=self.instance.member).filter(Q(sepa_batch__isnull=False) | Q(invoice__isnull=False)).exists()
            critical = ('debtor_name','iban','bic','reference','signed_on','street','house_number','postcode','town','country')
            if frozen and any(data.get(field) != getattr(self.instance,field) for field in critical if field in data):
                self.add_error(None,gettext_lazy('Dieses Mandat wird bereits in Schreiben oder Exporten verwendet. Änderungen der Mandatsidentität benötigen einen gesonderten Mandatswechsel und werden hier nicht überschrieben.'))
        return data
    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.iban = self.cleaned_data['iban']
        if commit: obj.save()
        return obj


class PaymentChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self,obj):
        return f"{obj.member} · {obj.member.number} · {obj.fee_type.name} {obj.year} · {formats.number_format(obj.amount, decimal_pos=2)} € · {formats.date_format(obj.due, 'SHORT_DATE_FORMAT')}"


class FinanceSelectionForm(forms.Form):
    payments = PaymentChoiceField(label=gettext_lazy('Beiträge auswählen'), queryset=Payment.objects.none(), widget=forms.CheckboxSelectMultiple)
    def __init__(self,*args,request,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['payments'].queryset = Payment.objects.filter(club=request.club, member__club=request.club, fee_type__club=request.club, paid_on=None).select_related('member','member__sepa_mandate','fee_type').order_by('member__last_name','member__first_name','year','pk')
    def clean_payments(self):
        value = self.cleaned_data['payments']
        if value.count() > 500: raise ValidationError(gettext_lazy('Bitte höchstens 500 Beiträge auswählen.'))
        return value


class InvoiceSelectionForm(FinanceSelectionForm):
    method = forms.ChoiceField(label=gettext_lazy('Zahlungsart im Schreiben'), choices=[('transfer',gettext_lazy('Überweisung')), ('debit',gettext_lazy('SEPA-Lastschrift / Vorabinformation'))])


class InvoiceEmailForm(InvoiceSelectionForm):
    subject = forms.CharField(label=gettext_lazy('E-Mail-Betreff'), max_length=200)
    body = forms.CharField(label=gettext_lazy('Kurzer E-Mail-Text'), max_length=3000, widget=forms.Textarea(attrs={'rows':5}))
    def clean_subject(self):
        value = self.cleaned_data['subject']
        if '\r' in value or '\n' in value:
            raise ValidationError(gettext_lazy('Der Betreff darf keine Zeilenumbrüche enthalten.'))
        return value
    def clean_payments(self):
        value = super().clean_payments()
        if value.count() > 100:
            raise ValidationError(gettext_lazy('Bitte höchstens 100 Beiträge pro E-Mail-Versand auswählen.'))
        return value
