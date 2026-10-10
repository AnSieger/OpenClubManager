# Produktionsbetrieb vorbereiten und abnehmen

Die technische Vorbereitung ist implementiert. Der vollständige lokale Prüfablauf verwendet ausschließlich synthetische Daten, eigenes TLS und getrennte Docker-Volumes. Eine reale Betreiber-Domain, die Zustellung an ein echtes Postfach, Offsite-Speicher und eine unabhängige Sicherheitsprüfung müssen auf dem Zielsystem abgenommen werden. Ein bestandener lokaler Test behauptet diese Schritte nicht.

## 1. Eine getrennte Produktionsinstallation einrichten

Für die geführte Einrichtung `sh install.sh` verwenden; siehe [INSTALLATION.md](INSTALLATION.md). Der Assistent verwendet dieselben Produktionsprüfungen. Die folgenden Schritte beschreiben weiterhin die manuelle Einrichtung. Die abschließende Abnahme einschließlich MFA, echtem SMTP-Empfang und Wiederherstellungsprüfung ist bei beiden Wegen erforderlich.

Benötigt werden Docker Compose ab 2.24.4, Python 3 auf dem Host und `age`/`age-keygen` für Backups. Die App selbst verwendet Python 3.12 im Container. Auf Linux beispielsweise `age` über die Paketverwaltung installieren. Der ausführende Betriebsbenutzer muss Zugriff auf Docker haben; dieser Zugriff entspricht weitreichenden Serverrechten. `.env.production` und Backups gehören diesem Benutzer und sind für andere Benutzer gesperrt. Der Host und die Datenträger benötigen eigene Absicherung und Verschlüsselung.

Im gewünschten Release-Verzeichnis:

```bash
python3 scripts/generate_env.py --domain DEINE.VEREINSDOMAIN --output .env.production
# SMTP-Werte in .env.production vervollständigen.
python3 scripts/production.py preflight
```

Die Domain ohne Protokoll, Port oder Pfad eintragen. Beispiele wie `verein.example.org` durch die eigene Domain ersetzen. Die bestehende Demo-`.env` bleibt unverändert. Produktionsschlüssel neu erzeugen; nie Demo-Zugangsdaten übernehmen. Der Generator überschreibt keine Datei und legt sie mit Rechten 600 an. Der Produktionsaufruf verwendet ausschließlich `.env.production`, `compose.yaml` und das eigene Projekt `openclubmanager-prod`. Shell-Variablen wie `COMPOSE_FILE` können das lokale Override nicht einschleusen.

Die Datei enthält ausschließlich die Einträge aus `.env.production.example`. Keine Shell-Befehle, Variablenexpansion oder mehrzeiligen Werte verwenden. Ein SMTP-Passwort mit `$` als wörtlichen Wert in einfache Anführungszeichen setzen. Für Port 587 normalerweise `EMAIL_USE_TLS=1`, `EMAIL_USE_SSL=0`; für unmittelbares SMTP-TLS auf Port 465 umgekehrt. Einen SMTP-Relay ohne Anmeldung nur verwenden, wenn dieser den Host gezielt autorisiert; Benutzer und Passwort bleiben dann beide leer. TLS bleibt erforderlich.

Die Python-/Containerabhängigkeiten sind geprüft und festgelegt; öffentliche Image-Tags können sich ändern. Für einen Release den Git-Stand und die tatsächlich eingesetzten Image-IDs festhalten. Backups erfassen die konkreten App-/DB-Image-IDs; diese Images für eine spätere Wiederherstellung verfügbar halten. Optional `OCM_APP_IMAGE` auf einen eigenen Release-Tag setzen. Kein automatisches Produktionsupdate installieren.

## 2. Auf dem Zielserver starten

DNS muss auf den Zielserver zeigen; Ports 80/443 ausschließlich für den Proxy öffnen. Die Caddy-Administrationsschnittstelle 2019, PostgreSQL und der App-Port bleiben intern. Einen eigenen TLS-Proxy nicht ungeprüft davor schalten: Die App vertraut dem HTTPS-Header des enthaltenen Caddy.

Eine neue Produktionsdatenbank legt automatisch die eingeschränkte Anwendungsrolle `openclubmanager` an: Sie besitzt ausschließlich ihre Anwendungsdatenbank, ohne Superuser-, Rollenverwaltungs-, Datenbankerstellungs-, Replikations- oder RLS-Umgehungsrechte. Die Bootstrap-Administration hat kein Passwort; Netzwerkverbindungen verlangen SCRAM. Nur vertrauenswürdige Docker-Betreiber können sie über den internen Unix-Socket verwenden. Bestehende Volumes werden dadurch nicht verändert: Eine frühere Demo-Rolle mit Superuser-Rechten besteht die Produktionsprüfung nicht. Kein Demo-Volume übernehmen.

Die folgenden Befehle sind der spätere, bewusste Start auf dem Zielserver; der lokale Vorbereitungs-/Prüfablauf führt sie nicht aus:

```bash
python3 scripts/production.py compose up --build -d --wait
python3 scripts/production.py compose exec -T app python manage.py check_production --configuration-only
python3 scripts/production.py compose exec app python manage.py bootstrap \
  --email ADMIN@DEINE.VEREINSDOMAIN --club "Mein Verein e.V." --name "Administration"
```

Passwort interaktiv eingeben, per HTTPS anmelden und unter **Mein Konto** MFA einrichten. Danach alle privilegierten Zugänge mit MFA ausstatten. Bootstrap benötigt eine leere Installation. Niemals die Demo-Datenbank durch Entfernen einzelner Beispiele zur Produktion erklären.

```bash
python3 scripts/production.py compose exec -T app python manage.py check_production
python3 scripts/production.py compose exec -T app python manage.py test_smtp --to EIGENE.TESTADRESSE
```

Der zweite Befehl versendet ausdrücklich eine Testnachricht an diese Adresse. Er wird von keiner Vorbereitungsprüfung automatisch aufgerufen. Empfang, Absender und Passwortreset-Link zusätzlich im echten Postfach prüfen. `check_production` sendet nichts: Es prüft sichere Einstellungen, Migrationen, MFA, Demodaten und die Entschlüsselbarkeit vorhandener MFA-/Finanzdaten. Die bewusst nicht aktivierte HSTS-Preload-Option ist ausgenommen; andere Deployment-Warnungen führen zum Fehlschlag.

Der Dienst `mailer` verarbeitet bestätigte Beitragsrechnungen mit individuellen PDF-Anhängen im Hintergrund. Vor Freischaltung den Versand mit fiktiven Beiträgen an ein eigenes Testpostfach prüfen und die Statusanzeige im Archiv kontrollieren. Details zu Fehlern, Doppelzustellung und Warteschlangen nach einer Wiederherstellung stehen unter [Beitragsrechnungen per E-Mail](INVOICE_EMAIL.md).

## 3. Backup und Wiederherstellung beweisen

Auf einem geschützten Wiederherstellungssystem einen eigenen age-Schlüssel erzeugen:

```bash
umask 077
age-keygen -o recovery.key
age-keygen -y recovery.key
```

Nur den **öffentlichen** `age1...`-Empfänger auf den Produktionsserver übertragen. Den privaten Schlüssel getrennt und geschützt aufbewahren; ihn nicht dauerhaft neben Backups auf dem Produktionsserver lagern.

```bash
python3 scripts/production.py backup --recipient age1DEIN_OEFFENTLICHER_EMPFAENGER
```

Ein abgeschlossenes Backup-Verzeichnis enthält `database.dump.age`, `config.env.age` und `manifest.json`. Das benannte Verzeichnis **vollständig** auf getrennten Offsite-Speicher kopieren. In `config.env.age` sind Installationsschlüssel und SMTP-/DB-Konfiguration verschlüsselt enthalten. Der Datenbankdump wird unmittelbar an age gestreamt; es gibt keine unverschlüsselte Dump-Datei. Fehler hinterlassen keinen als vollständig markierten Backupordner. Die Prüfung verweigert ein Backup, wenn die Konfigurationsdatei andere Schlüssel als der laufende Container enthält.

Auf einem geschützten System mit Docker, `age`, den im Manifest benannten App-/DB-Images und dem privaten Schlüssel:

```bash
python3 scripts/production.py restore-check \
  --backup /GESCHUETZTER/PFAD/ZUM/BACKUPORDNER \
  --identity /GESCHUETZTER/PFAD/recovery.key \
  --report ops/reports/restore.json
```

Der Test erzeugt immer ein zufälliges neues Projekt ohne Proxy oder veröffentlichte Ports. Er verweigert eine nicht leere Zieldatenbank, stellt den Dump atomar wieder her und prüft Migrationen, MFA sowie die Entschlüsselbarkeit der Finanzdaten. Anschließend entfernt er ausschließlich seine neu erzeugten Prüfcontainer/-Volumes. Originaldatenbank und Backup bleiben unverändert. Ein Bericht wird erst nach erfolgreicher Prüfung und Bereinigung geschrieben. Vor jedem Update und mindestens wöchentlich durchführen. Wenn das auf einem getrennten System geschieht, den Bericht geschützt zum Produktionsserver übertragen; keine Schlüssel übertragen.

Prüfsummen erkennen beschädigte oder unvollständige Dateien; age schützt die verschlüsselten Inhalte. Das Manifest und die Berichte sind keine unabhängigen, manipulationssicheren Prüfbescheinigungen. Private Schlüssel, Betriebssystem und lokaler Image-Speicher bleiben Vertrauensgrenzen. Testdaten in dieser Prüfung enthalten auch verschlüsselte MFA, Beitragsschreiben und Vereinslogos.

## 4. Regelmäßigen Betrieb einrichten

Linux-Beispiele stehen unter `ops/systemd/`; sie sind Vorlagen und werden nicht automatisch installiert oder aktiviert. Sie verwenden `/opt/OpenClubManager`, den Betriebsbenutzer `openclubmanager` und `/etc/openclubmanager/operations.env`. Pfade/Benutzer vor Installation anpassen und dem Betriebsbenutzer das Release-Verzeichnis, `.env.production` und Backup-/Berichtsverzeichnisse zuordnen.

`ops/operations.env.example` enthält den öffentlichen Backup-Empfänger und die ausdrücklich gewählte Alarmadresse. Die ausgefüllte Kopie mit Rechten 600 außerhalb des Repositories speichern. Mit Aktivierung des Monitor-Timers werden Fehlernachrichten an diese Adresse versandt; sie enthalten keine Mitgliederdaten oder Geheimnisse. Gleiche anhaltende Fehler werden höchstens einmal täglich gemeldet, neue Fehler sofort. SMTP-Alarme laufen auf dem Host und sind damit nicht von einem laufenden App-Container abhängig. Wenn auch Host, Internet oder SMTP ausfallen, kann dieser Mechanismus nicht alarmieren; zusätzlich von einem getrennten System die HTTPS-Erreichbarkeit überwachen.

Nach Installation der angepassten Units auf dem Zielserver:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now openclubmanager-backup.timer openclubmanager-maintenance.timer openclubmanager-monitor.timer
systemctl list-timers 'openclubmanager-*'
```

Backup täglich ab 03:15 Uhr, Bereinigung ab 04:00 Uhr, jeweils Europe/Berlin. Der Monitor prüft alle fünf Minuten Containerzustand, HTTPS einschließlich gültigem Zertifikat und vollständiges Backup höchstens 36 Stunden alt. Eine Probeausführung der Services und eine kontrollierte Alarmprobe mit fiktiven Daten durchführen, bevor echte Daten übernommen werden. Auf einem NAS die gleichen Python-Kommandos über dessen Aufgabenplanung ausführen. Keine unverschlüsselten Dumps oder Geheimnisse in Scheduler-Kommandozeilen eintragen.

Backup-Retention, Offsite-Kopien und deren Überwachung bewusst festlegen; die Werkzeuge löschen keine älteren Backups automatisch. Speicherfüllstand und SSH-/Hostupdates überwachen. Docker rotiert Containerlogs; Anwendungsereignisse enthalten Status, Methode, Route als Muster und zufällige Referenz, keine URLs mit Mitglieds-IDs, Query-Strings, Request-Bodies oder Fehlermeldungen mit Datensatzinhalten.

## 5. Letzte technische Abnahme vor Freischaltung

```bash
python3 scripts/production.py check
```

Das prüft die laufende Konfiguration, Konto-/Datenchecks, Container, öffentliches HTTPS, ein aktuelles Backup und einen Wiederherstellungsbericht der letzten sieben Tage mit demselben Installationsschlüssel. Ohne echte Konfiguration, erreichbare Domain, eingerichtete MFA oder Backupnachweis bleibt es erfolglos. Es startet keinen Dienst und schaltet nichts öffentlich.

Zusätzlich durch Verantwortliche prüfen:

- Reale E-Mail-Zustellung und Passwortreset, Anmeldung/MFA einschließlich Wiederherstellung des Zugangs.
- Rollen und Vereinstrennung mit mehreren Testkonten sowie Freigaben von Familien, Gruppen und Finanzbereichen.
- Unabhängige Sicherheitsprüfung, Betreiberpflichten und Aufbewahrungs-/Löschverfahren anhand der tatsächlichen Daten.
- Serverkapazität und Verhalten mit der erwarteten Mitgliederzahl und gleichzeitigen Nutzung. Die lokale Funktionsprüfung ist kein Lasttest.
- Bei SEPA-Nutzung das Format und die fachlichen Abläufe mit der eigenen Bank testen. Schema-Prüfung ersetzt keine Bankannahme.

Erst anschließend kontrolliert echte Daten übernehmen. `scripts/verify_production.py` führt die **lokale technische** Abnahme mit eigener Testdatenbank, nur Loopback-Ports und eigener ausschließlich für den Test verwendeter TLS-CA durch. Es installiert keine CA im Host-/Browser-Zertifikatsspeicher und versendet keine E-Mails.

## 6. Updates und echte Wiederherstellung

Vor Updates vollständiges Backup, Offsite-Kopie und Wiederherstellungstest erstellen. Migrationen lesen, Release-Images erhalten und erst dann mit dem Produktionswerkzeug neu bauen/starten. Nicht nur auf ein altes App-Image zurückwechseln, wenn Migrationen bereits die Datenbank geändert haben. Der Installationsschlüssel darf ohne geplante Reverschlüsselung nicht ausgetauscht werden.

Für eine echte Wiederherstellung eine **neue, leere Installation** nach Prüfung des Backups verwenden. Unter `umask 077` `config.env.age` mit `age -d -i ...` entschlüsseln und als `.env.production` ablegen, ohne eine bestehende Konfiguration zu überschreiben. Das passende Release-/DB-Image aus dem Manifest verwenden. Zunächst nur `db` starten und sicherstellen, dass es noch keine Anwendungstabellen gibt. Dann `age -d -i ... database.dump.age` unmittelbar an `pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U openclubmanager -d openclubmanager` im DB-Container streamen. Beide Rückgabestatus prüfen; in Bash dafür `set -o pipefail` verwenden. Erst nach erfolgreichem Restore App/Proxy starten, `check_production` und die Rollen-/Fachprüfungen wiederholen. Umschaltung von DNS und Abschaltung der alten Installation separat und bewusst durchführen. Der automatische Restore-Test ersetzt diesen kontrollierten Wiederanlauf nicht.

Alte `.sql.age`-Backups aus früheren Projektständen enthalten einen SQL-Dump statt eines PostgreSQL-Custom-Archivs und benötigen `psql`; der damalige Installationsschlüssel muss separat vorliegen. Sie werden vom neuen Restore-Test nicht als vollständiges Backup angenommen.

Grundlagen: [Django Deployment-Checkliste](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/), [Docker-Projektisolation](https://docs.docker.com/compose/how-tos/project-name/), [PostgreSQL pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html), [PostgreSQL Rollenrechte](https://www.postgresql.org/docs/17/sql-alterrole.html), [age](https://github.com/FiloSottile/age), [Caddy-Administrationsschnittstelle](https://caddyserver.com/docs/api).
