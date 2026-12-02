# OpenClubManager einfach einrichten

## Was du vorher brauchst

- Einen Linux-Server mit Docker und Docker Compose ab **2.24.4**. Docker muss laufen und dein Betriebsbenutzer muss es verwenden dürfen.
- **Python 3.9 oder neuer** und **age mit age-keygen** auf dem Server. Unter Debian/Ubuntu lässt sich age mit `sudo apt install age` installieren. Für Docker die [offizielle Installationsanleitung](https://docs.docker.com/engine/install/) verwenden.
- Eine eigene Domain, deren DNS auf den Server zeigt. Ports **80 und 443** müssen von außen erreichbar sein; dort darf kein anderer Webserver lauschen.
- SMTP-Zugangsdaten für den E-Mail-Versand: Server, Port, Benutzer, Passwort und erlaubte Absenderadresse. Üblich sind STARTTLS auf Port 587 oder direktes TLS auf Port 465.
- Einen getrennten Aufbewahrungsort für Wiederherstellungsschlüssel und vollständige Backupordner. Ein eingebundenes Sicherungslaufwerk lässt sich als Backupziel wählen.

Der Assistent und `./ocm` verwenden die Sprache des Terminals. Sie werten `LANGUAGE` sowie die wirksame Einstellung aus `LC_ALL`, `LC_MESSAGES` und `LANG` aus. Zum Beispiel zeigt `LANGUAGE=fr_CA ./ocm --help` die französisch-kanadische Hilfe an. Befehlsnamen, Optionen und Dateipfade bleiben für Skripte und Anleitungen identisch.

Der Assistent erklärt fehlende Voraussetzungen und verändert keine Systempakete, DNS-Einstellungen oder Firewallregeln. Einrichtung und Betrieb laufen mit demselben Benutzer. Das Skript ist für Linux und macOS vorgesehen; Windows benötigt eine Linux-Umgebung. Die produktive Anwendung läuft im Container mit Python 3.12.

## 1. Herunterladen und einrichten

Ein veröffentlichtes Paket `OpenClubManager-vX.Y.Z.tar.gz` und seine `.sha256`-Datei von den [GitHub-Releases](https://github.com/AnSieger/OpenClubManager/releases) herunterladen. Im Downloadverzeichnis prüfen und entpacken, dabei `vX.Y.Z` durch die konkrete Version ersetzen:

```bash
sha256sum -c OpenClubManager-vX.Y.Z.tar.gz.sha256
tar -xzf OpenClubManager-vX.Y.Z.tar.gz
cd OpenClubManager-vX.Y.Z
sh install.sh
```

Auf macOS funktioniert die Prüfsumme mit `shasum -a 256 -c …`. Solange noch kein Paket veröffentlicht wurde, den Quellcode herunterladen oder klonen und im Projektverzeichnis ebenfalls `sh install.sh` ausführen. Dieser Weg baut die Anwendung auf dem Server. Release-Pakete laden das bereits gebaute Image für Linux amd64 bzw. arm64 mit festem Digest; ein Registry-Login ist bei einem öffentlichen Paket nicht erforderlich.

Der Assistent fragt Domain, SMTP, Vereinsname, deinen Namen und die E-Mail für den ersten Administrationszugang ab. SMTP-Passwörter werden verdeckt eingegeben. `.env.production` und die Betriebskonfiguration `.ocm/installation.json` erhalten geschützte Dateirechte. Bestehende Dateien werden weiterverwendet, die lokale Demo-`.env` und Demo-Volumes werden nicht verändert.

Wähle ein Backupverzeichnis. Du kannst einen vorhandenen öffentlichen age-Schlüssel angeben oder einen neuen Schlüssel erzeugen lassen. Im zweiten Fall entsteht ein Wiederherstellungspaket mit `recovery.key` und einer Anleitung. **Dieses Paket auf ein getrenntes Gerät kopieren, geschützt aufbewahren und den privaten Schlüssel anschließend vom Produktionsserver entfernen.** In der Betriebskonfiguration wird nur der öffentliche Empfänger gespeichert. Ohne den privaten Schlüssel lassen sich Backups nicht wiederherstellen.

Auf Linux mit systemd bietet der Assistent tägliche Sicherungen ab **03:15 Uhr Europe/Berlin** an. Die Installation der Units benötigt sudo und verwendet den ausführenden Betriebsbenutzer und den konkreten Projektpfad. Das Projektverzeichnis anschließend nicht verschieben. Auf macOS/NAS denselben Befehl `./ocm backup` über die dortige Aufgabenplanung täglich ausführen. Die Sicherungen löschen keine älteren Backups; Speicherplatz und Aufbewahrung selbst festlegen. Eine Sicherung auf derselben Serverplatte schützt nicht vor Serververlust.

Nach dem Start prüft der Assistent Container und öffentliches HTTPS und erstellt das erste verschlüsselte Backup. Bei einem Abbruch `sh install.sh` erneut ausführen. Ohne vorhandene Produktionskonfiguration werden bereits vorhandene Produktionsdaten niemals mit neuen Schlüsseln gestartet. Die vorhandene Installation kann auch manuell mit `scripts/production.py` betrieben werden.

## 2. Im Browser abschließen

Der Assistent zeigt einen Einrichtungslink. Er ist **eine Stunde gültig**, wird ausschließlich im Terminal angezeigt und nicht per E-Mail versandt. Teile ihn nicht öffentlich.

1. Link öffnen und ein eigenes Passwort mit mindestens zwölf Zeichen wählen.
2. Unter **Mein Konto** einen Passkey registrieren (zum Beispiel auf einem FIDO2-YubiKey) oder die Zwei-Faktor-Anmeldung mit einer Authenticator-App aktivieren.
3. Danach kannst du die Vereinsverwaltung nutzen. Privilegierte Rollen bleiben bis zur MFA-Einrichtung auf die Kontoeinstellungen beschränkt.

Der Einrichtungslink kann einmal verwendet werden. Nach Abschluss ist die Einrichtung gesperrt. Vor dem Abschluss lässt sich ein abgelaufener Link ersetzen; dabei werden auch zuvor geöffnete Einrichtungssitzungen ungültig:

```bash
./ocm setup-link
```

Die Einrichtung versendet keine Testnachricht automatisch. Den Empfang in deinem eigenen Postfach ausdrücklich prüfen:

```bash
./ocm smtp-test --to DEINE_EIGENE_EMAIL
```

Nach Passwort und MFA eine neue Sicherung erstellen, damit der fertige Administrationszugang enthalten ist. Den angezeigten vollständigen Backupordner auf getrennten Speicher kopieren und die Wiederherstellung mit dem getrennt aufbewahrten Schlüssel testen:

```bash
./ocm backup
./ocm restore-check --backup /PFAD/ZUM/BACKUPORDNER --identity /GETRENNTER/PFAD/recovery.key
./ocm check
```

`check` verlangt eine erfolgreiche Wiederherstellungsprüfung der letzten sieben Tage, funktionierendes HTTPS, gesunde Dienste, ein höchstens 36 Stunden altes Backup sowie gültige MFA und lesbare verschlüsselte Daten. Die erste Sicherung während der Installation liegt noch vor Passwort/MFA und besteht deshalb nicht die abschließende Restore-Prüfung. Weitere Produktionsabnahme siehe [PRODUCTION.md](PRODUCTION.md).

## Regelmäßige Befehle

| Befehl | Zweck |
| --- | --- |
| `./ocm status` | Container, HTTPS und Aktualität des Backups prüfen |
| `./ocm check` | Vollständige technische Produktionsabnahme prüfen |
| `./ocm backup` | Verschlüsselte Datenbank, Konfiguration und Manifest sichern |
| `./ocm schedule` | Täglichen Backup-Timer auf Linux aktivieren |
| `./ocm setup-link` | Link vor Abschluss der Ersteinrichtung ersetzen |
| `./ocm smtp-test --to ADRESSE` | Eine ausdrücklich angeforderte Testnachricht senden |
| `./ocm --help` | Alle Befehle anzeigen |

Der Backup-Timer lässt sich mit `systemctl list-timers openclubmanager-backup.timer` prüfen. Fehler stehen in `journalctl -u openclubmanager-backup.service`. Die Anzeige „eingerichtet“ in `ocm status` beschreibt die gespeicherte Einrichtung; sie ersetzt keine Prüfung des Timers. Die Timer aus `ops/systemd/` für Bereinigung und Monitoring stehen zusätzlich zur Verfügung; der Assistent aktiviert ausschließlich tägliche Backups und keinen E-Mail-Alarm.

Das Backup enthält auch SMTP- und Installationsschlüssel in verschlüsselter Form. Immer den **ganzen** Backupordner sichern. Der Manifest-Eintrag `image_references` ermöglicht das Nachladen unveränderlicher Registry-Images auf einem Ersatzserver. Lokal gebaute Images zusätzlich mit `docker save` auf getrenntem Speicher aufbewahren und im Notfall mit `docker load` importieren. Alte Backups ohne Registry-Verweise benötigen die im Manifest benannten lokalen Images ebenfalls. Wiederherstellungen benötigen dieselbe CPU-Architektur wie der ursprüngliche Server.

## Ein Release aktualisieren

Die neue feste Image-Adresse steht in `release.json` des neuen veröffentlichten Pakets. Lies zuvor dessen Release-Hinweise und Migrationsänderungen. Im **bestehenden Installationsverzeichnis** ausführen:

```bash
./ocm update --image ghcr.io/ansieger/openclubmanager@sha256:DER_RELEASE_DIGEST \
  --identity /GETRENNTER/PFAD/recovery.key
```

Der Befehl erstellt ein Backup, führt eine getrennte Wiederherstellungsprobe aus und lädt das neue App-Image. Erst nach diesen erfolgreichen Schritten wird die laufende Version ersetzt. Die Datenbank behält ihr bisheriges konkretes Image; PostgreSQL-Hauptversionswechsel erfolgen separat. Zum Schluss werden HTTPS, MFA und verschlüsselte Daten geprüft. Der Befehl aktualisiert App und E-Mail-Worker; neue Hostwerkzeuge oder Änderungen an Compose-Dateien müssen entsprechend den Release-Hinweisen übernommen werden.

Ein Download- oder Restore-Testfehler verändert die laufende Konfiguration nicht. Scheitert ein Update nach Beginn der Migrationen, bleibt das neue Ziel zur Diagnose eingestellt; `.ocm/previous.env` und das benannte Backup sind erhalten. Wegen möglicher Datenbankänderungen erfolgt **kein automatischer Rückwechsel** auf das alte App-Image. Zur Wiederherstellung ein neues Ziel verwenden. Daten, die nach dem Backup geschrieben wurden, sind dort nicht enthalten.

## Bei Serververlust wiederherstellen

Auf einem Ersatzserver derselben CPU-Architektur dieselben Voraussetzungen installieren und das passende Release/Quellcodepaket in ein **neues Verzeichnis** entpacken. Dort darf noch keine `.env.production` oder Betriebskonfiguration existieren; auch das Docker-Produktionsvolume muss neu sein. Das ursprüngliche Ziel bleibt unangetastet.

```bash
./ocm restore --backup /GETRENNTER/PFAD/ZUM/BACKUPORDNER \
  --identity /GETRENNTER/PFAD/recovery.key
```

Der Befehl prüft die Dateien, beschafft die originalen Images, beweist die Wiederherstellung in einem getrennten Prüfprojekt und legt erst danach die echte neue Datenbank an. Er überschreibt keine bestehende Installation und hält bei Fehlern das unvollständige Ziel gestoppt. Bei einem erneuten Versuch ein neues Ziel verwenden; keine bestehenden Volumes ungeprüft löschen.

Nach erfolgreicher Wiederherstellung DNS auf den Ersatzserver umstellen und HTTPS prüfen. **Der E-Mail-Worker bleibt pausiert**, damit ein altes Backup nicht bereits versandte Beitragsrechnungen erneut verschickt. Vor der Freigabe die Warteschlange mit den SMTP-Nachweisen abgleichen; Details unter [INVOICE_EMAIL.md](INVOICE_EMAIL.md). Danach:

```bash
./ocm resume-mailer
./ocm check
./ocm schedule
```

## Releases als Projektbetreiber veröffentlichen

Der Workflow `.github/workflows/release.yml` startet bei der Veröffentlichung eines GitHub-Releases mit Tag `vMAJOR.MINOR.PATCH`. Er führt zunächst die bestehenden Tests und die Docker-Produktionsprüfung aus, baut Images für amd64/arm64 und lädt sie unter `ghcr.io/OWNER/REPOSITORY` hoch. Das Installationsarchiv und seine SHA-256-Datei werden dem Release angehängt. `release.json` enthält den festen Registry-Digest, keinen beweglichen `latest`-Tag.

GitHub Actions benötigt für den Veröffentlichungsjob `packages: write` und `contents: write`; dafür wird der vorhandene `GITHUB_TOKEN` verwendet. Das neue GHCR-Paket nach der ersten Veröffentlichung in den GitHub-Paketeinstellungen **öffentlich** machen, damit Vereinsbetreiber ohne Registry-Anmeldung installieren können. Dieser Code allein veröffentlicht noch kein Release. Grundlagen: [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
