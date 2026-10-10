# SEPA-Prüfschema

Das unveränderte Technical Validation Subset `pain.008.001.08_GBIC_5.xsd`
wird von der Deutschen Kreditwirtschaft als Implementierungshilfe bereitgestellt:
[Ergänzende Dokumente](https://www.ebics.de/de/datenformate/ergaenzende-dokumente).
Das Schema stammt aus dem dort verlinkten Archiv
`DK-TVS_SEPA_GBIC_5zzglISO_Originale.zip`, Stand der Datei 01.04.2025, für
Anlage 3 des DFÜ-Abkommens Version 3.9. Es verwendet den ISO-Produktionsnamespace
`urn:iso:std:iso:20022:tech:xsd:pain.008.001.08` und unterstützt strukturierte
sowie hybride Adressen.

Das Schema ist Standardmaterial der jeweiligen Rechteinhaber und wird nicht
als eigener AGPL-Quellcode ausgegeben. Es wird beim Docker-Build direkt vom
Herausgeber geladen, mit festem SHA-256 überprüft und im Image gespeichert.
Es wird nicht im Git-Repository mitverteilt. Der laufende Dienst braucht weder
Internet noch einen Online-Validator. Die Kommentare und Herkunft des
Originals werden unverändert erhalten. OpenClubManager ist keine offizielle
Veröffentlichung von ISO, EPC oder DK. Aktuelle ISO-Materialien sind allein auf
[iso20022.org](https://www.iso20022.org/terms-use) maßgeblich.

Für lokale Entwicklung einmal ausführen:

```bash
.venv/bin/python scripts/fetch_sepa_schema.py
```

Bei einem Quellenupdate müssen `source.json`, Exporttests und die fachliche
Prüfung zusammen aktualisiert werden. Ein anderer Downloadinhalt wird niemals
ungeprüft akzeptiert. Das XSD prüft Syntax und einen Teil der DK-Regeln;
Mandatsgültigkeit, IBAN-Prüfziffer, Vorabinformation, Bankannahme und Kontodeckung
werden dadurch nicht bestätigt.
