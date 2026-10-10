# Beitragsschreiben und SEPA-XML

Recherche- und Implementierungsstand: **9. Oktober 2026**. Maßgeblich sind die
Bankvereinbarung und die jeweils aktuellen Veröffentlichungen des EPC und der
Deutschen Kreditwirtschaft. Der Export übermittelt nichts an eine Bank.

## Formate und Verfahren

SEPA ist ein Regelwerk für Eurozahlungen; ISO 20022 beschreibt die Nachrichten.
Eine Versionsnummer allein bestätigt noch keine Bankannahme.

| Nachricht | Zweck | Einordnung |
| --- | --- | --- |
| `pain.001.001.09` | Überweisungsauftrag des Kunden an seine Bank | SCT/SCT Inst; kein Lastschrifteinzug |
| `pain.008.001.08` | Lastschriftauftrag des Gläubigers an seine Bank | SDD CORE oder B2B; für Mitgliedsbeiträge wird CORE verwendet |
| `pain.002.001.10` | Statusmeldung der Bank zum eingereichten Auftrag | Beispielsweise Annahme/Ablehnung; nicht automatisch eine Zahlung |
| `pain.007.001.09` | Rückabwicklung auf Kundenebene | Eigenes Verfahren, nicht das interne Verwerfen eines Downloads |
| `camt.052/053/054` | Kontoinformation, Kontoauszug und Buchungsanzeige | Geeignet für eine spätere Zahlungsabstimmung |
| `pacs.*` | Nachrichten zwischen Zahlungsdienstleistern | Kein Kundenformat für den Vereins-Upload |

Die hier relevanten 2019er Nachrichtenversionen und die eingeschränkte
SEPA-Belegung stehen in den [EPC Customer-to-PSP Implementation Guidelines](https://www.europeanpaymentscouncil.eu/document-library/implementation-guidelines/sepa-direct-debit-core-customer-psp-implementation-1)
und im [ISO-Nachrichtenarchiv](https://www.iso20022.org/catalogue-messages/iso-20022-messages-archive?page=7).
Nicht jede neuere ISO-Nachrichtenversion ist bereits ein von SEPA/der Bank
unterstütztes Kundenprofil.

Ältere deutsche Kundenformate sind beispielsweise `pain.008.001.02` und
`pain.001.001.03` auf Basis ISO 2009. Nationale Varianten und TVS wie GBIC_2,
GBIC_4 und GBIC_5 schränken die ISO-Struktur weiter ein. OpenClubManager erzeugt
bewusst nur das aktuelle CORE-Profil `pain.008.001.08`; es bietet keinen
ungeprüften Umschalter auf Altformate. Die DK hat die für November 2026 geplante
Abkündigung betroffener Altformate im September 2026 vorläufig ausgesetzt;
ein neues Enddatum steht noch nicht fest. Siehe [DK Format LifeCycle](https://www.ebics.de/de/datenformate/format-lifecycle).

**CORE und B2B sind unterschiedliche Lastschriftverfahren.** CORE kann für
Privatpersonen verwendet werden; autorisierte Lastschriften können innerhalb
von acht Wochen ohne Begründung erstattet werden. B2B ist ausschließlich für
Unternehmen und hat dieses Erstattungsrecht bei autorisierten Lastschriften
nicht. B2B-Mandate benötigen einen anderen Ablauf mit der Zahlstelle. Für die
gewöhnlichen privaten Vereinsmitglieder passt deshalb CORE. Siehe
[EPC-Verfahrensvergleich](https://www.europeanpaymentscouncil.eu/what-we-do/sepa-direct-debit).

## Aufbau einer Lastschriftdatei

Der Produktionsnamespace lautet
`urn:iso:std:iso:20022:tech:xsd:pain.008.001.08`.

```text
Document
└─ CstmrDrctDbtInitn
   ├─ GrpHdr
   │  ├─ MsgId, CreDtTm
   │  ├─ NbOfTxs, CtrlSum
   │  └─ InitgPty
   └─ PmtInf (ein Block je Fälligkeit und Sequenz)
      ├─ PmtInfId, PmtMtd=DD, BtchBookg
      ├─ NbOfTxs, CtrlSum
      ├─ PmtTpInf: SvcLvl=SEPA, LclInstrm=CORE, SeqTp
      ├─ ReqdColltnDt
      ├─ Cdtr, CdtrAcct, CdtrAgt, ChrgBr=SLEV, CdtrSchmeId
      └─ DrctDbtTxInf (je Beitrag)
         ├─ PmtId/EndToEndId
         ├─ InstdAmt Ccy=EUR
         ├─ DrctDbtTx/MndtRltdInf: MndtId, DtOfSgntr, AmdmntInd
         ├─ DbtrAgt, Dbtr, DbtrAcct
         └─ RmtInf/Ustrd
```

Reihenfolge, Kardinalität, Datentypen und Längen werden durch XSD und das
gewählte SEPA-Profil festgelegt. Kennungen sind bis zu 35 Zeichen lang;
Verwendungszwecke bis zu 140, Namen in diesem Profil bis zu 70. Beträge werden
dezimalgenau mit zwei Nachkommastellen ausgegeben. Die Datei enthält Kontroll-
summen auf Datei- und Zahlungsblockebene. `FRST`, `RCUR`, `OOFF`, `FNAL` stehen
für erste, wiederkehrende, einmalige und letzte Lastschrift. Diese Codes ändern
nichts daran, dass ein wirksames Mandat vorliegen muss. Quelle:
[EPC CORE C2PSP IG 2025](https://www.europeanpaymentscouncil.eu/sites/default/files/kb/file/2026-09/EPC130-08%20SDD%20Core%20C2PSP%20IG%202025%20V1.0.pdf).

## Fachliche Voraussetzungen

- Inkassovereinbarung mit der Bank, Gläubiger-ID und ein wirksames, nachweisbares
  Mandat des Kontoinhabers. Die Anwendung erfasst die Daten; sie erteilt kein
  Mandat und verwahrt keinen unterschriebenen Mandatsnachweis.
- Eine eindeutige Mandatsreferenz je Gläubiger und Unterschriftsdatum; keine
  eigenmächtig erzeugten Mandate aus einer Mitgliederliste.
- Rechtzeitige Vorabinformation mit **genauem Betrag und Fälligkeit**. Die
  reguläre Frist beträgt 14 Kalendertage, sofern keine andere Frist vereinbart
  wurde. Ein erstelltes PDF gilt nicht als versandt.
- Bankabhängiger Einreichungsschluss. Der bankseitige Vorlagezeitraum von einem
  TARGET-Geschäftstag ist keine Zusage, dass ein Kundenupload bis unmittelbar
  vorher angenommen wird.

Diese Anforderungen erläutert die [Deutsche Bundesbank in ihren SEPA-FAQ](https://www.bundesbank.de/action/de/613964/bbksearch?pageNumString=1).
Mandate dürfen nach 36 Monaten ohne Nutzung nicht weiter verwendet werden;
hier zählt die letzte Einreichung einer Lastschrift bei der Bank, auch wenn sie
zurückgewiesen, zurückgegeben oder erstattet wurde. Ein XML-Download zählt
nicht als Einreichung. Grundlage ist das
[CORE-Regelwerk 2025, Version 1.2](https://www.europeanpaymentscouncil.eu/document-library/rulebooks/2025-sepa-direct-debit-core-rulebook-version-1-2).
Die Anwendung prüft diese Frist zum Erstellungsdatum. Auch die spätere
Bankeinreichung muss vor einem möglichen Mandatsablauf erfolgen.

Für Bankkennungen werden IBAN-Länderlänge und MOD-97-Prüfziffer sowie die
BIC-Struktur geprüft. Eine korrekte Prüfziffer beweist weder Kontoinhaberschaft
noch Existenz, Deckung oder CORE-Erreichbarkeit des Kontos. Quellen:
[SWIFT IBAN-Registry](https://www.swift.com/standards/data-standards/iban) und
[EPC Teilnehmerregister](https://www.europeanpaymentscouncil.eu/what-we-do/be-involved/register-participants-rop).
Eine BIC ist innerhalb des EWR häufig entbehrlich. Dieses konservative Profil
verlangt sie bei einem Konto außerhalb des EWR; für fehlende BICs im EWR wird
`NOTPROVIDED` ausgegeben. Es gibt keine externe BIC-Abfrage.

## Adressen und Validierung

OpenClubManager verwendet strukturierte Adressen mit Ort und ISO-Ländercode;
Straße, Hausnummer und Postleitzahl werden ergänzt, sofern erfasst. Umlaute
werden für XML bankverträglich transliteriert; unzulässige Zeichen oder zu
lange Werte werden abgewiesen, nicht still abgeschnitten. PDF-Schreiben
behalten die ursprüngliche Schreibweise.

Die früher genannten Stichtage 22. beziehungsweise 15. November 2026 für das
Ende unstrukturierter Adressen wurden vom EPC im September 2026 verschoben.
Das seit 30. September gültige Regelwerk 1.2 enthält dazu die aktuelle
Änderung. Alte PDF-Vorsatzseiten können noch den überholten Termin nennen.
Siehe [EPC-Änderung vom September 2026](https://www.europeanpaymentscouncil.eu/document-library/rulebooks/2025-sepa-direct-debit-core-rulebook-version-1-2).

Die XML-Datei wird vor dem Download lokal gegen das unveränderte
`pain.008.001.08_GBIC_5.xsd` der DK geprüft. Herkunft und SHA-256 stehen in
[schemas/README](../club/schemas/README.md). Das XSD wird beim Build vom
Herausgeber bezogen; es gibt keine Weitergabe vertraulicher Daten an einen
Online-Validator. XSD-Prüfung, fachliche Regeln und bankabhängige Prüfungen
sind drei unterschiedliche Ebenen. Der konkrete Bankimport muss vor dem
ersten echten Einzug geprüft werden.

## Bedienung in OpenClubManager

1. Unter **Beiträge & Kasse → Kontodaten & Briefvorlage** Absender, Vereins-IBAN,
   gegebenenfalls BIC und Gläubiger-ID sowie Betreff, Brieftext und Gruß pflegen.
   Die erlaubten Platzhalter werden angezeigt; Code und Template-Ausdrücke
   sind ausgeschlossen.
2. Für Lastschrift-Mitglieder unter **SEPA-Mandate** die tatsächlich erteilten
   Mandatsdaten eintragen. Kontoinhaber und Mitglied dürfen unterschiedliche
   Personen sein. Eine verkürzte Vorabfrist benötigt eine ausdrückliche
   Vereinbarung. Inaktive Mandate können nicht exportiert werden.
3. Offene Beiträge in der Tabelle auswählen und **Rechnung erzeugen** öffnen.
   Alternativ dort mehrere Beiträge auswählen. Zahlungsart wählen, Vorschau
   prüfen und ein PDF erzeugen. Je Beitrag entsteht ein nummeriertes Schreiben.
   Bei Lastschrift enthält es eine Vorabinformation mit Betrag, Datum,
   Gläubiger-ID, Mandatsreferenz und maskierter Schuldner-IBAN.
4. Die Schreiben selbst versenden und das tatsächliche Versanddatum beim
   Beitrag erfassen. Fälligkeit und Vorabfrist müssen zusammenpassen.
5. **SEPA-XML** öffnen, Auswahl prüfen und Datei herunterladen. Die Bankdatei
   enthält volle Bankdaten und muss entsprechend geschützt übertragen und
   aufbewahrt werden. Banking-Upload und Bankfreigabe erfolgen außerhalb der App.
6. Unter **Schreiben & Exporte** dieselbe Datei erneut herunterladen. Das
   wiederverwendet ihre Kennungen und erzeugt keinen weiteren Export. Bereits
   exportierte Beiträge werden gegen einen zweiten Export gesperrt. OOFF/FNAL
   werden zusätzlich gegen erneute Verwendung gesperrt.
7. Nur eine nicht eingereichte oder vollständig zurückgewiesene Datei intern
   verwerfen. Das storniert **keinen** Bankauftrag. Bei Teilrückweisung oder
   Rücklastschrift ist eine neue, fachlich geprüfte Forderung erforderlich.
   Tatsächliche Zahlungen weiterhin manuell erfassen.

Schreiben werden als verschlüsselte, unveränderliche Datensnapshots gespeichert.
Erneute Downloads verwenden Inhalt und Nummer des Originals, selbst wenn
Mitgliedsdaten oder Vorlage später geändert wurden. Festgeschriebene Beträge,
Mitglied, Beitragsart, Jahr und Fälligkeit können nicht überschrieben werden.
Die Schreiben sind Beitragsanforderungen ohne Umsatzsteuerausweis; das ist
keine vollständige steuerliche Rechnungsverwaltung. Stornobelege,
Mandatswechsel/-änderungsnachrichten, B2B, EBICS/FinTS und Bankrückmeldungsimport
sind derzeit nicht implementiert.

Die bereitgestellte ZIP-Datei dient als Funktionsreferenz. Ihr JavaScript wurde
nicht übernommen: Der neue Export arbeitet mit Dezimalbeträgen, sicherer
XML-Erzeugung, lokaler XSD-Prüfung und serverseitiger Rollen-/Vereinskontrolle.
