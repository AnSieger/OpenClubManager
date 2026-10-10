# Bankumsätze und Vorbereitung der Kassenprüfung

Unter **Beiträge & Kasse → Bankumsätze & Jahresabgleich** können Administration, Vorstand und Kasse Vereinskonten anlegen, Exporte importieren und Buchungen kategorisieren. Alle Zugriffe, Originaldateien, Regeln und Kategorien sind auf den gewählten Verein begrenzt. Mitgliedsbeiträge und SEPA-Aufträge werden durch einen Bankimport nicht verändert.

## Unterstützte Bankexporte

Für die im Beispiel gezeigte Bank empfiehlt sich **XML (CAMT V8 – gebuchte Umsätze)**. Unterstützt werden `camt.053.001.08` und `camt.053.001.02`. Konto und Währung müssen zum angelegten Vereinskonto passen. Vorgemerkte Umsätze, fremde Konten und widersprüchliche Einzel-/Gesamtbeträge werden abgewiesen. Sammelbuchungen mit mehreren Einzeltransaktionen werden nur aufgelöst, wenn sämtliche Einzelbeträge vorhanden sind und ihre Summe exakt der Bankbuchung entspricht. Ohne Einzelinformationen bleibt die Bankbuchung als eine Position erhalten. Das ist eine fachliche Importprüfung, keine vollständige XSD-Validierung aller optionalen CAMT-Felder.

Alternativ funktioniert **CSV-CAMT V2/V8**, **CSV-MT940** oder eine andere CSV mit manuell zugeordneten Spalten. Die Bezeichnung „Excel“ im Bankmenü bedeutet hier CSV; echte XLSX-Dateien und Text-MT940 werden in dieser Ausbaustufe nicht importiert. Ungefilterte Exporte mit dem vollständigen gewünschten Zeitraum verwenden.

CSV unterstützt UTF-8 mit/ohne BOM, Windows-1252, Semikolon, Komma oder Tabulator, optional `sep=;`, zitierte mehrzeilige Felder, deutsche und ISO-Datumswerte, einschließlich `TT.MM.JJ` (z. B. `07.10.26` → `2026-10-07`). Zweistellige Jahre 00–68 stehen für 2000–2068, 69–99 für 1969–1999; für andere Zeiträume vierstellige Jahre verwenden. Spalten werden anhand deutscher und einiger englischer Bezeichnungen vorgeschlagen. Buchungsdatum und Betrag beziehungsweise getrennte positive Soll-/Haben-Spalten sind erforderlich. Fehlende Währung wird aus dem Vereinskonto übernommen. Die IBAN des Zahlungspartners ist nicht die eigene IBAN: **Auftragskonto** identifiziert das Vereinskonto, **Kontonummer/IBAN** den Zahlungspartner. Fehlende Zahlungspartnerdaten verhindern den Import nicht, können aber die Regelerkennung einschränken.

Der Nutzer bestätigt das Dezimaltrennzeichen und die Spaltenzuordnung. Tausendergruppen werden validiert; Geldbeträge werden als Dezimalzahlen mit zwei Nachkommastellen verarbeitet. Die Zuordnung wird je Konto anhand der Spaltennamen gespeichert und funktioniert auch bei geänderter Spaltenreihenfolge. Limits: 5 MB, 10.000 Buchungen, 80 CSV-Spalten, 12.000 Zeichen je CSV-Feld. Währungen werden je Konto getrennt verarbeitet; es gibt keine Währungsumrechnung.

## Import und Dubletten

1. Vereinskonto mit Bezeichnung, IBAN und Währung anlegen.
2. Datei hochladen. Es entstehen zunächst nur eine gespeicherte Originaldatei und eine Vorschau.
3. Bei CSV die Spaltenzuordnung prüfen und speichern. Die Vorschau zeigt höchstens 200 Buchungen, mögliche Dubletten werden vollständig zur Entscheidung aufgelistet.
4. Für jede mögliche Dublette ausdrücklich „überspringen“ oder „weitere echte Buchung“ wählen. Anschließend Übernahme bestätigen.

Der SHA-256-Dateiabdruck verhindert den erneuten Import derselben Datei auf dasselbe Konto. Bei überlappenden oder unterschiedlichen Exportformaten werden Buchungsdatum, Betrag, Währung, Zahlungspartner und normalisierter Verwendungszweck verglichen. Matches sind nur **Kandidaten**: Identische echte Buchungen bleiben zulässig, unterschiedliche Bankbeschreibungen können eine automatische Erkennung verhindern. Fehlende oder wiederholte End-to-End-Referenzen werden nicht als eindeutige Transaktions-IDs behandelt. Nach einer zwischenzeitlichen Änderung der Vorschau ist eine neue Bestätigung erforderlich. Übernahmen erfolgen atomar unter einer Vereinssperre.

## Kategorien, Teilbeträge und Regeln

Kategorien frei anlegen, etwa Wasser, Strom, Spenden oder Versicherungen. Jede Kategorie erhält eine von acht Farben und erscheint als farbiges Tag. Bezeichnung und Farbe lassen sich unter **Kategorien → Bearbeiten** ändern.

In der Buchungsliste wählt das Dropdown direkt die Kategorie für den gesamten Betrag; mit JavaScript wird ohne Seitenwechsel gespeichert, ohne JavaScript über „Speichern“. Aufgeteilte Buchungen werden weiter über die Detailansicht bearbeitet. Checkboxen erlauben die gemeinsame Zuordnung mehrerer Buchungen. „Alle auswählen“ gilt für die angezeigte Seite (50 Buchungen). Ohne aktiviertes „Vorhandene Zuordnungen ersetzen“ überspringt die Sammelaktion bereits zugeordnete Positionen. Die ausdrücklich aktivierte Ersetzung ersetzt auch vorhandene Teilbeträge durch die gewählte Kategorie für den gesamten Bankbetrag. Maximal 500 Buchungen pro Sammelaktion; Vereins- und Kontogrenzen werden serverseitig geprüft. Eigene Kontoüberträge erhalten eine gesondert gekennzeichnete Kategorie. Einzelne Buchungen lassen sich auf bis zu 20 Teilbeträge verteilen; Betragssumme und Zahlungsrichtung müssen zur Bankbuchung passen.

„Für zukünftige Buchungen als Regel merken“ speichert bei einer einzelnen Kategorie die IBAN und/oder Gläubiger-ID sowie die Zahlungsrichtung. Optional muss zusätzlich ein bestimmter Text vorkommen, etwa „Strom“. Namen allein reichen nicht zur Regelanlage. Passende Regeln schlagen bei späteren Buchungen eine Kategorie vor; der Nutzer bestätigt sie. Widersprüchliche Regeln bleiben ohne eindeutigen Vorschlag. Regeln können deaktiviert werden; bestehende Zuordnungen ändern sich dadurch nicht.

IBANs, Originaldateien, Importvorschauen, Buchungsbeschreibungen, Regelbedingungen und Nachweisnotizen werden mit dem vorhandenen Finanzschlüssel verschlüsselt in der Datenbank gespeichert. Buchungsdatum, Betrag, Währung und Kategorien sind für Abfragen gespeichert. Die Regelerkennung erfolgt lokal ohne externe KI oder Bankanbindung. Backups müssen weiterhin Datenbank und ursprünglichen Installationsschlüssel enthalten; die Produktions-/Wiederherstellungsprüfung prüft auch die Entschlüsselbarkeit der neuen Bankdaten.

## Jahresabgleich und weitere Ausbaustufen

Das Jahr richtet sich nach dem **Buchungsdatum**. Anfangsbestand und Endbestand laut Kontoauszug mit einer Nachweisnotiz erfassen. Die Anwendung zeigt Zugänge, Abgänge, offene Zuordnungen, Kategoriesalden und die Differenz zwischen errechnetem und dokumentiertem Endbestand. Kontoüberträge beeinflussen den Kontobestand und werden in der Kategorienübersicht gesondert markiert. Es gibt noch keine konsolidierte Auswertung mehrerer Konten oder Barkassen.

Ein ausgeglichener Bestand beweist weder vollständige Daten noch eine abgeschlossene Kassenprüfung. Ein eigener Prüferzugang, Beleganhänge, Prüfbericht/PDF, signierte Dokumente und ein gesperrter Jahresabschluss folgen als gesonderte Ausbaustufe. Diese erste Ausbaustufe erzeugt oder finalisiert noch keinen Kassenprüfungsbericht. Die neuen Bankseiten sind zunächst deutschsprachig.

## Formatgrundlagen

- [ISO 20022: CAMT-Nachrichten und ältere Versionen](https://www.iso20022.org/catalogue-messages/iso-20022-messages-archive?business-domain%5B0%5D=1&page=0)
- [Deutsche Kreditwirtschaft: ergänzende CAMT-Dokumente und Beispiele](https://www.ebics.de/de/datenformate/ergaenzende-dokumente)
- [Sparkassen-Anleitung: CSV-CAMT, CAMT und MT940 als getrennte Exportformate](https://www.sparkasse-hrv.de/content/dam/myif/spk-hilden-ratingen-velbert/work/dokumente/pdf/hrv/service/Anleitung%20zum%20Export%20von%20Umsatzdaten%20im%20Online-Banking.pdf?stref=textbox)
