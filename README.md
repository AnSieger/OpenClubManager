# OpenClubManager

Eine mehrsprachige, selbst hostbare Vereinsverwaltung mit klarer Oberfläche, echten Benutzerkonten und serverseitiger Zugriffskontrolle. Open Source unter **AGPL-3.0-only**. Keine externen Schriftarten, Trackingdienste oder Cloud-Abhängigkeiten im Betrieb.

## Einblick in die Oberfläche

Alle Screenshots zeigen ausschließlich fiktive Demo-Daten.

**Übersicht im Hellmodus:** Mitglieder, Termine, Aufgaben und offene Beiträge auf einen Blick.

![OpenClubManager: deutschsprachige Übersicht im Hellmodus mit Kennzahlen, Terminen und Aufgaben](docs/screenshots/dashboard-light.png)

**Mitgliederverwaltung auf Englisch:** Suche, Statusfilter sowie Excel- und PDF-Export.

![OpenClubManager: englischsprachige Mitgliederverwaltung mit Suche, Statusfilter und Mitgliederliste](docs/screenshots/members-english.png)

**Beiträge & Kasse im Dunkelmodus:** Mitgliedsbeiträge verwalten, Beitragsschreiben erzeugen und SEPA-XML exportieren.

![OpenClubManager: deutschsprachige Beitragsverwaltung im Dunkelmodus mit Rechnungserzeugung und SEPA-XML](docs/screenshots/contributions-dark.png)

## Funktionen

- **Mitglieder:** Stammdaten, Nummern, Eintritt, Status, Suche, Gruppen und Änderungsprotokoll. Ein Austritt archiviert die Mitgliedschaft, statt Beiträge und Verknüpfungen zu zerstören.
- **Familien:** Mitglieder zusammenfassen; zugeordnete Erziehungsberechtigte ändern ausschließlich die Kontaktdaten ihrer Familie und geben Terminrückmeldungen für sie ab.
- **Zugänge:** Persönliche Einladungslinks mit QR-Code gelten sieben Tage. Bei der Passwortanmeldung gibst du zuerst E-Mail-Adresse und Passwort ein. Stimmen beide und ist für dein Konto eine Authenticator-App eingerichtet, wirst du anschließend nach dem sechsstelligen Code gefragt. Du kannst dich auch passwortlos mit einem FIDO2-Passkey anmelden, etwa auf einem YubiKey. Für privilegierte Rollen ist in Produktion ein zweiter Faktor vorgeschrieben.
- **Vereinslogo:** Administration und Vorstand können unter **Verein & Zugänge** ein Logo hochladen, ersetzen oder entfernen. Es erscheint im Vereinsumschalter, in der Vereinsauswahl, im Seitenkopf und Browser-Tab sowie auf PDF-Listen und neuen Beitragsschreiben. PNG, JPEG und WebP bis 2 MB und 4 Millionen Pixel; Bilder werden sicher geprüft und als PNG normalisiert. Bestehende Beitragsschreiben behalten ihr ursprüngliches Logo.
- **Gruppen:** Mitgliedschaften, Beschreibung und Gruppenleitung; Gruppenfreigaben für Termine und News.
- **Termine:** Zeitraum, Ort, Kategorie, Zielrolle und Gruppe; Zusage, Vielleicht und Absage je Mitglied. Organisatoren sehen die Rückmeldungen.
- **News:** Vereinsinformationen für alle oder ausgewählte Rollen/Gruppen.
- **Geburtstage:** Die nächsten Geburtstage im Dashboard, Jahresübersicht, Filter für runde Geburtstage und Excel-/PDF-Export; nur für die Mitgliederverwaltung sichtbar.
- **Beiträge:** Beitragsarten, Beträge, Beitragsjahr, Fälligkeit und Zahlungseingänge. Mehrfachauswahl, bearbeitbare Briefvorlage, nummerierte PDF-Beitragsschreiben und Archiv.
- **Beitragsrechnungen per E-Mail:** Bis zu 100 Beiträge auswählen, Betreff und Begleittext bearbeiten, Empfänger und Schreiben prüfen und den Versand bestätigen. Jedes Mitglied erhält eine eigene E-Mail mit ausschließlich seinem PDF-Anhang. Verschlüsselte Warteschlange, Schutz gegen doppelte Versandaufträge und Versandstatus im Archiv. Der Docker-Dienst `mailer` verarbeitet die Aufträge automatisch über die vorhandene SMTP-Konfiguration. Siehe [Bedienung und Versandbetrieb](docs/INVOICE_EMAIL.md).
- **SEPA:** Verschlüsselte Vereins-/Mandats-IBANs, Mandatsverwaltung, Vorabinformationen und lokal geprüfter CORE-Export `pain.008.001.08`. Schutz vor doppelten Exporten. Bankeinreichung und tatsächliche Zahlungsbuchung erfolgen separat. Siehe [SEPA-Recherche und Bedienung](docs/SEPA.md).
- **Bankumsätze:** CSV mit automatischen Spaltenvorschlägen und speicherbarer Zuordnung sowie CAMT-XML V2/V8. Vorschau, ausdrückliche Dublettenentscheidung, Kategorien, aufteilbare Buchungen und lokale Zuordnungsregeln nach IBAN/Gläubiger-ID. Jahresabgleich mit Anfangs-/Endbestand und offenen Zuordnungen als Vorbereitung der Kassenprüfung. Prüfberichte und Jahresabschluss folgen später. Siehe [Bedienung und Importformate](docs/BANKING.md).
- **Protokolle:** Entwurf, Freigabe und Archivierung. Aufgaben mit Protokollen verknüpfen.
- **Dienstpläne:** Dienste mit Veranstaltung, Zeitfenster und Zuständigkeit.
- **Aufgaben:** Fristen, Zuständigkeit, Priorität, Status und Erledigen über das Dashboard.
- **Import:** XLSX-Vorlage, Vorschau, Validierung und atomare Übernahme von bis zu 1000 Mitgliedern. Zugänge werden nach dem Import gezielt eingeladen.
- **Export:** Rollen- und vereinsgeprüfte XLSX- und PDF-Exporte für die Verwaltungsbereiche, begrenzt auf 5000 Einträge je Export.
- **Mehrere Vereine:** Ein Konto kann unterschiedliche Rollen in mehreren Vereinen haben.
- **Mobil:** Responsive Oberfläche und App-Manifest. Vertrauliche Daten werden bewusst nicht offline gespeichert.
- **Darstellung:** Hell- und Dunkelmodus mit Umschalter oben rechts, auch auf der Anmeldeseite. Ohne eigene Auswahl gilt die Systemeinstellung; die Auswahl wird lokal im Browser gespeichert und zwischen Tabs synchronisiert.
- **Sprache** – Standardmäßig übernimmt die App die bevorzugte Sprache des Browsers bzw. des Systems. Das Menü oben rechts bietet auch vor der Anmeldung 50 Sprachen und Regionalvarianten unter ihrem jeweiligen eigenen Namen. Eine manuelle Auswahl gilt ein Jahr für diesen Browser. „Systemeinstellung“ aktiviert wieder die automatische Auswahl. Wenn der Browser keine unterstützte Sprache meldet, erscheint die App auf Deutsch. Für Arabisch, Hebräisch, Persisch, Urdu und Punjabi in Shahmukhi-Schrift wechselt die Schreibrichtung auf Rechts-nach-links. Eigene Vereinsinhalte und individuell bearbeitete Brieftexte behalten ihre Sprache.

Dies ist eine erste funktionsfähige Version, keine vollständige Funktionskopie von Vereinio. Automatische Bankeinreichung, B2B-Lastschriften, native Apps, E-Mail-Newsletter und allgemeine Dateianhänge sind nicht enthalten. Das Projekt beansprucht keine Sicherheitszertifizierung oder abgeschlossene externe Prüfung.

### Mit einem YubiKey anmelden

1. Wie gewohnt anmelden und unter **Mein Konto** einen Passkey hinzufügen. Gib dem Schlüssel einen erkennbaren Namen und bestätige die Einrichtung.
2. Im Browser **Sicherheitsschlüssel** wählen, den FIDO2-Schlüssel verbinden und der Aufforderung für PIN oder Fingerabdruck und Berührung folgen.
3. Bei der nächsten Anmeldung **Mit Passkey anmelden** wählen und den Schlüssel bestätigen. Du kannst im Konto weitere Schlüssel hinterlegen und verlorene Schlüssel entfernen.

## Selbsthosting mit Docker Compose

Benötigt werden Docker mit Compose **2.24.4 oder neuer**, Python 3 für die Betriebswerkzeuge, `age` für verschlüsselte Backups, eine Domain und ein Server mit erreichbar freigegebenen Ports 80/443. DNS muss auf den Server zeigen. Für ein internes Netz kann ein eigener TLS-Reverse-Proxy verwendet werden; die Anwendung muss auch dort per HTTPS erreichbar sein.

### Einfache Einrichtung

Im heruntergeladenen und entpackten Release oder im Projektverzeichnis:

```bash
sh install.sh
```

Der deutschsprachige Assistent prüft Voraussetzungen, fragt Domain, Verein, Administrationszugang und SMTP ab und erzeugt `.env.production` mit eigenen zufälligen Schlüsseln. Die lokale `.env` bleibt unverändert. Er startet die Dienste, prüft öffentliches HTTPS, erstellt ein verschlüsseltes Backup und bietet auf Linux die Aktivierung täglicher Backups an. Passwort und Zwei-Faktor-Anmeldung richtest du über einen einmaligen, eine Stunde gültigen Link im Browser ein. Bei einer Unterbrechung denselben Befehl erneut ausführen; bestehende Schlüssel werden weiterverwendet.

```bash
./ocm status
./ocm backup
./ocm setup-link  # Nur wenn der erste Einrichtungslink abgelaufen ist.
./ocm --help
```

Veröffentlichte Release-Pakete enthalten den festen Image-Digest und benötigen keinen Build auf dem Server. Ein Quellcode-Checkout baut die Anwendung einmalig selbst. Die Veröffentlichung dieser Pakete erfolgt über den neuen Release-Workflow; solange noch kein Release veröffentlicht wurde, das Projektverzeichnis verwenden.

**[Schritt-für-Schritt-Anleitung: Installation, Backups, Updates und Wiederherstellung](docs/INSTALLATION.md)**. Dort stehen auch die Schritte für SMTP-Test, Wiederherstellungsschlüssel und Abschlussprüfung nach der Browser-Einrichtung.

### Manuelle Einrichtung

```bash
python3 scripts/generate_env.py --domain DEINE.VEREINSDOMAIN --output .env.production
# In .env.production die SMTP-Einstellungen ergänzen.
python3 scripts/production.py preflight
python3 scripts/production.py compose up --build -d --wait
python3 scripts/production.py compose exec app python manage.py bootstrap \
  --email admin@verein.example.org --club "Mein Verein e.V." --name "Anna"
```

Das Passwort wird interaktiv eingegeben, nie als Kommandozeilenargument. Dann `https://verein.example.org` öffnen, anmelden und unter **Mein Konto** Zwei-Faktor-Anmeldung einrichten. Im Produktionsbetrieb ist MFA für alle privilegierten Vereinsrollen verpflichtend. Das Einrichtungspasswort und den MFA-Schlüssel sicher aufbewahren.

Caddy beschafft und erneuert TLS-Zertifikate. Nur der Proxy ist öffentlich erreichbar; PostgreSQL und der Anwendungsport werden nicht veröffentlicht. Der Produktionsaufruf verwendet das getrennte Projekt `openclubmanager-prod`, ausschließlich `compose.yaml` und `.env.production`. Daten bleiben im eigenen Docker-Volume `openclubmanager-prod_postgres_data`. Das lokale Override und die Demo-Volumes werden nicht verwendet. Der Anwendungscontainer läuft ohne Rootrechte und mit schreibgeschütztem Dateisystem. Migrationen laufen vor dem Start von Gunicorn. Nicht mehrere App-Replikate parallel mit diesem Startskript migrieren.

```bash
python3 scripts/production.py compose ps
python3 scripts/production.py compose logs --tail=100 app
python3 scripts/production.py compose exec -T app python manage.py check_production
```

Vor dem Einsatz mit echten Daten die [Produktionsabnahme einschließlich Backup, Restore und Monitoring](docs/PRODUCTION.md) durchführen. `python3 scripts/production.py check` prüft den späteren laufenden Stack und seine Nachweise; es startet oder veröffentlicht nichts.

SMTP ist für Passwortreset erforderlich. Einladungen werden als Link/QR angezeigt und von der Administration persönlich weitergegeben; die Anwendung sendet sie nicht automatisch. Ohne SMTP kann die Serveradministration ein Passwort interaktiv mit `python3 scripts/production.py compose exec app python manage.py changepassword EMAIL` zurücksetzen. Nach MFA-Verlust: `python3 scripts/production.py compose exec app python manage.py reset_mfa --email EMAIL` nach sorgfältiger Identitätsprüfung.

## Lokale Demo mit Docker

```bash
python3 scripts/generate_env.py --domain localhost
docker compose -f compose.yaml -f compose.local.yaml up --build -d
docker compose -f compose.yaml -f compose.local.yaml exec app python manage.py seed_demo
```

Falls `.env` bereits existiert, wird sie vom Generator nicht überschrieben. Die lokale Variante bindet ausschließlich `http://localhost:8080`. `seed_demo` funktioniert nur mit Debugmodus und einer leeren Kontodatenbank; das zufällig erzeugte Passwort wird einmal im Terminal angezeigt. Die Beispiele enthalten ausschließlich fiktive Daten. **Das lokale Override darf nicht für einen öffentlich zugänglichen Betrieb verwendet werden.**

Bei einem belegten Port kann `LOCAL_PORT=8091` vor den Compose-Aufruf gesetzt werden. In dieser Sitzung wird für Docker `http://localhost:8091` verwendet.

Direkte Standard-Compose-Aufrufe nutzen ohne eigene Projektnamen dasselbe Standardvolume. Deshalb Produktion über `scripts/production.py` starten: dessen eigenes Projekt bleibt von der bisherigen Demo getrennt. Eine bestehende produktive Datenbank niemals im Debugmodus öffnen.

## Lokale Entwicklung ohne Docker

Python **3.12** wird empfohlen. SQLite ist nur für Entwicklung/Tests vorgesehen.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python scripts/fetch_sepa_schema.py
DJANGO_DEBUG=1 .venv/bin/python manage.py migrate
DJANGO_DEBUG=1 .venv/bin/python manage.py seed_demo
DJANGO_DEBUG=1 .venv/bin/python manage.py runserver 127.0.0.1:8000
```

Die lokale Entwicklung ist anschließend auf `http://127.0.0.1:8000` erreichbar. Demopasswörter gehören nicht in das Repository.

## Tests und Abhängigkeiten

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python scripts/fetch_sepa_schema.py
DJANGO_DEBUG=1 .venv/bin/python manage.py test club
DJANGO_DEBUG=1 .venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
.venv/bin/pip-audit -r requirements.txt --no-deps --disable-pip
```

Mit Docker, `age` und `curl`: `.venv/bin/python scripts/verify_production.py` prüft zusätzlich den Produktionsmodus, TLS, MFA und den vollständigen verschlüsselten Backup-/Restore-Durchlauf in ausschließlich selbst erzeugten, lokalen Testressourcen. Es liest keine echte `.env` und sendet keine E-Mails.

Die Tests prüfen unter anderem Vereinsisolation, Familienzugriffe, Rollen, gezielte Freigaben, CSRF, Einladungen, MFA-Replay-Schutz, Sitzungsablauf, Excel-Formelinjektion, atomare Importe, PDF-Schreiben, SEPA-Kontrollsummen, Mandats-/Vorabfristen und doppelte Exporte. Sie ersetzen keine unabhängige Sicherheitsprüfung. Gepinnte Python-Abhängigkeiten stehen in `requirements.txt`; Prüfwerkzeuge bleiben in `requirements-dev.txt`. Container-Basistags erhalten Updates beim erneuten Pull/Build; für reproduzierbare Releases sollte der Betreiber geprüfte Image-Digests festhalten. Das DK-Prüfschema wird beim Docker-Build mit festem SHA-256 heruntergeladen; im Betrieb wird kein externer Validator verwendet.

## Betrieb und Sicherheit

Siehe [Sicherheitsmodell](docs/SECURITY.md), [Rollenmatrix](docs/ROLES.md) und [Betrieb, Backup und Wiederherstellung](docs/OPERATIONS.md). Ein Backup schützt erst dann zuverlässig, wenn eine Wiederherstellung regelmäßig auf einer getrennten Installation getestet wurde.

Technik: Django 5.2 LTS, serverseitig gerenderte Templates, PostgreSQL 17, Gunicorn und Caddy. Kein JavaScript-Build nötig. Oberfläche und Datenverarbeitung liegen im selben Projekt, ohne externe API-Dienste.

## Übersetzungen pflegen

Die Anwendung verwendet deutsche Quelltexte und gettext-Kataloge unter
`locale/<Sprache>/LC_MESSAGES/`. Zu jeder `django.po` gehört eine kompilierte
`django.mo`, die mit dem Docker-Image ausgeliefert wird. In `config/locales.py`
stehen die unterstützten Sprach- und Regionscodes. Ergänzungen zu Djangos eigenen
Formularmeldungen und Kalenderbezeichnungen stehen in `config/framework_locale/`.
Im Betrieb
werden keine Texte an Übersetzungsdienste übertragen. Zum Aktualisieren wird GNU
gettext benötigt (z. B. `brew install gettext` oder `apt install gettext`):

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py makemessages --all --exclude=de --ignore=.venv --ignore=staticfiles --ignore=.test-artifacts --no-wrap
# Neue Einträge in den betroffenen Katalogen übersetzen und anschließend kompilieren.
DJANGO_DEBUG=1 .venv/bin/python manage.py compilemessages --ignore=.venv
DJANGO_DEBUG=1 .venv/bin/python manage.py test club
```

Beide Katalogdateien zusammen einchecken. CI prüft, dass der kompilierte Katalog
zum Quellkatalog passt. Neue Python-Texte mit `gettext`/`gettext_lazy`, Template-Texte
mit `translate`/`blocktranslate` markieren; Pluralformen mit `ngettext` bzw. `count`.
Die [Django-Dokumentation zu Übersetzungen](https://docs.djangoproject.com/en/5.2/topics/i18n/translation/)
beschreibt das verwendete Katalog- und Sprachpräferenzverfahren.

In Listen sortiert ein Klick auf eine Spaltenüberschrift aufsteigend, ein weiterer Klick absteigend. Der Pfeil zeigt die aktive Richtung. Filter bleiben erhalten; die Sortierung gilt vor der Seiteneinteilung für alle passenden Einträge. Bei Kartenlisten steht eine Auswahl „Sortieren nach“ bereit. Auswahl- und Aktionsspalten werden nicht sortiert.
