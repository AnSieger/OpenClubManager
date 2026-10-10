# Vereinsrollen

Alle Rechte gelten ausschließlich innerhalb des aktuell ausgewählten Vereins. Ein globaler Django-Superuser umgeht diese Prüfungen nicht. Ein Benutzer erhält pro Verein genau eine Rolle.

| Bereich | Administration | Vorstand | Kasse | Schriftführung | Gruppenleitung | Mitglied |
| --- | --- | --- | --- | --- | --- | --- |
| Mitglieder, Familien, Geburtstage | verwalten | verwalten | kein Zugriff | verwalten | kein Zugriff | eigene/familiäre Kontaktdaten |
| Gruppen | verwalten | verwalten | zugeordnete lesen | alle lesen | geleitete/zugeordnete lesen | zugeordnete lesen |
| Termine | verwalten | verwalten | freigegebene lesen | verwalten | freigegebene lesen, eigene Gruppentermine verwalten | freigegebene lesen |
| Terminrückmeldungen | eigene/Familie; Übersicht lesen | eigene/Familie; Übersicht lesen | eigene/Familie | eigene/Familie; Übersicht lesen | eigene/Familie | eigene/Familie |
| News | verwalten | verwalten | freigegebene lesen | verwalten | freigegebene lesen | freigegebene lesen |
| Protokolle | verwalten | verwalten | freigegeben/archiviert lesen | verwalten | freigegeben/archiviert lesen | freigegeben/archiviert lesen |
| Aufgaben | verwalten | verwalten | eigene lesen, Status ändern | verwalten | eigene lesen, Status ändern | eigene lesen, Status ändern |
| Dienstpläne | verwalten | verwalten | sichtbare Termine lesen | verwalten | sichtbare Termine lesen | sichtbare Termine lesen |
| Beiträge/Kasse | verwalten | verwalten | verwalten | kein Zugriff | kein Zugriff | kein Zugriff |
| Briefvorlagen, Beitragsschreiben, SEPA-Mandate/Exporte | verwalten | verwalten | verwalten | kein Zugriff | kein Zugriff | kein Zugriff |
| Bankkonten, Originalexporte, Kategorien, Buchungen, Zuordnungsregeln und Jahresabgleich | verwalten | verwalten | verwalten | kein Zugriff | kein Zugriff | kein Zugriff |
| Mitgliederimport | ja | ja | nein | ja | nein | nein |
| Einladungen | alle Rollen | Mitglied/Gruppenleitung | nein | nein | nein | nein |
| Zugangsrollen ändern | ja | nein | nein | nein | nein | nein |
| Vereinszugang entziehen | ja | nein | nein | nein | nein | nein |
| Vereins-Aktivitätsprotokoll | ja | ja | nein | nein | nein | nein |

Exporte verwenden dieselben Leseprüfungen wie Listen und Detailansichten. Die Kasse sieht Mitgliedsnamen in Beiträgen, notwendige Postanschriften auf Beitragsschreiben sowie Kontoinhaberdaten in Mandaten. Sie erhält keinen Zugriff auf die allgemeine Mitgliederkartei, Geburtstage oder Familienzuordnungen. Finanz-IBANs sind nicht Bestandteil der allgemeinen Mitgliederexporte.

Eine Zielrolle und eine Gruppe in einem Termin/einer News wirken gemeinsam: Beide Bedingungen müssen erfüllt sein. Administration, Vorstand und Schriftführung sehen diese Inhalte zur Verwaltung unabhängig von der Zielgruppe. Gruppenleitungen können neue Termine nur für eine von ihnen geleitete Gruppe anlegen. Protokollentwürfe sind ausschließlich für Administration, Vorstand und Schriftführung sichtbar.

Erziehungsberechtigung wird ausdrücklich durch eine verwaltende Vereinsrolle vergeben, nicht aus einem Familiennamen oder einer E-Mail-Adresse abgeleitet. Ein Familienzugang benötigt zusätzlich eine Vereinsmitgliedschaft im System. Mitglieder können weder eigene Rollen noch Mitgliedsnummern, Status, Geburtsdatum oder Familienzuordnungen ändern.

Ein Konto kann einen neuen Verein anlegen und ist dort Administration. Dadurch entsteht kein Zugriff auf bestehende Vereine. Nur bestehende Vereinszugänge erlauben den Wechsel in einen Verein.

Ein Austritt aus der Mitgliederverwaltung beendet nicht automatisch den Loginzugang. Die Administration beendet ihn ausdrücklich unter „Verein & Zugänge“. Die Prüfung greift bei der nächsten Anfrage auch für bereits angemeldete Benutzer. Der letzte Administrationszugang kann weder entfernt noch herabgestuft werden.
