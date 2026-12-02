from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext, gettext_lazy
from .models import BankAccount, BankCategory, BankYear, BankTransaction
from .bank_import import MAX_BYTES, FIELDS, suggest_mapping, iban
from .sepa import validate_iban


class BankAccountForm(forms.ModelForm):
    iban = forms.CharField(label=gettext_lazy('IBAN des Vereinskontos'), max_length=34)
    class Meta:
        model = BankAccount
        fields = ['name', 'iban', 'currency']
    def clean_iban(self):
        value = iban(self.cleaned_data['iban'])
        validate_iban(value)
        return value
    def clean_currency(self):
        value = self.cleaned_data['currency'].upper()
        if len(value) != 3 or not value.isascii() or not value.isalpha(): raise ValidationError(gettext('Bitte einen dreistelligen Währungscode eingeben, z. B. EUR.'))
        return value


class BankUploadForm(forms.Form):
    file = forms.FileField(label=gettext_lazy('Bankexport (CSV oder CAMT-XML)'), help_text=gettext_lazy('Maximal 5 MB und 10.000 Buchungen. Empfohlen: XML CAMT V8 – gebuchte Umsätze.'))
    def clean_file(self):
        file = self.cleaned_data['file']
        if file.size > MAX_BYTES: raise ValidationError(gettext('Die Datei darf höchstens 5 MB groß sein.'))
        return file


class BankMappingForm(forms.Form):
    decimal = forms.ChoiceField(label=gettext_lazy('Dezimaltrennzeichen'), choices=[(',', gettext_lazy('Komma: 1.234,56')), ('.', gettext_lazy('Punkt: 1,234.56'))])
    def __init__(self, *args, headers, profile=None, **kwargs):
        initial = {**suggest_mapping(headers, profile), 'decimal': (profile or {}).get('decimal', ',')}
        super().__init__(*args, initial=initial, **kwargs)
        choices = [('', gettext_lazy('Nicht vorhanden'))] + [(str(i), f'{i + 1}: {header}') for i, header in enumerate(headers)]
        for key, label in FIELDS.items(): self.fields[key] = forms.ChoiceField(label=label, choices=choices, required=key == 'booked_on')
    def clean(self):
        data = super().clean()
        if not data.get('amount') and not (data.get('credit') and data.get('debit')):
            raise ValidationError(gettext('Bitte Betrag oder die beiden separaten Soll-/Haben-Spalten zuordnen.'))
        selected = [data[key] for key in FIELDS if data.get(key)]
        if len(selected) != len(set(selected)): raise ValidationError(gettext('Jede CSV-Spalte darf nur einem Feld zugeordnet werden.'))
        return data


class BankCategoryForm(forms.ModelForm):
    class Meta:
        model = BankCategory
        fields = ['name', 'color', 'is_transfer']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['color'].required = False
    def clean_color(self): return self.cleaned_data.get('color') or self.instance.color or 'blue'


class BankQuickAllocationForm(forms.Form):
    category = forms.ModelChoiceField(label=gettext_lazy('Kategorie'), queryset=BankCategory.objects.none())
    transactions = forms.ModelMultipleChoiceField(queryset=BankTransaction.objects.none())
    replace_existing = forms.BooleanField(label=gettext_lazy('Vorhandene Zuordnungen ersetzen (auch Teilbeträge)'), required=False)
    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = BankCategory.objects.filter(club=account.club)
        self.fields['transactions'].queryset = BankTransaction.objects.filter(club=account.club, account=account)
    def clean_transactions(self):
        entries = self.cleaned_data['transactions']
        if entries.count() > 500: raise ValidationError(gettext('Bitte höchstens 500 Buchungen gleichzeitig auswählen.'))
        return entries


class BankAllocationForm(forms.Form):
    category = forms.ModelChoiceField(label=gettext_lazy('Kategorie'), queryset=BankCategory.objects.none())
    amount = forms.DecimalField(label=gettext_lazy('Teilbetrag mit Vorzeichen'), max_digits=14, decimal_places=2)
    def __init__(self, *args, club, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = BankCategory.objects.filter(club=club)


class BankRuleForm(forms.Form):
    remember = forms.BooleanField(label=gettext_lazy('Für zukünftige Buchungen als Regel merken'), required=False)
    contains = forms.CharField(label=gettext_lazy('Zusätzlicher Text muss enthalten sein (optional)'), max_length=200, required=False,
        help_text=gettext_lazy('Zum Beispiel „Strom“, wenn derselbe Anbieter auch Wasser abrechnet. Die Regel schlägt eine Kategorie vor; du bestätigst die Zuordnung.'))


class BankYearForm(forms.ModelForm):
    note = forms.CharField(label=gettext_lazy('Kontoauszug / Nachweis der Bestände'), widget=forms.Textarea(attrs={'rows': 3}), max_length=2000, required=True)
    class Meta:
        model = BankYear
        fields = ['opening_balance', 'closing_balance', 'note']
