# Private lokale Instanz für echte Vereinsdaten

Diese Variante läuft ausschließlich auf diesem Computer unter **https://localhost:8443**. Sie verwendet die Produktionskonfiguration mit deaktiviertem Debugmodus, MFA-Pflicht, eingeschränkter PostgreSQL-Rolle und persistenten eigenen Docker-Volumes. Sie ist nicht über das lokale Netzwerk erreichbar.

Die eigene Konfiguration steht in `.env.desktop` (Rechte 600). Das Projekt heißt `openclubmanager-prod-desktop`; die bestehende `.env`, Demo-Volumes und andere Docker-Projekte werden nicht verwendet. Das App-Image ist in `OCM_APP_IMAGE` festgelegt. Die Instanz ist bereits gestartet; der erste Administrationszugang wird über einen einmaligen Einrichtungslink abgeschlossen.

## Starten, stoppen und prüfen

```bash
sh desktop.sh status
sh desktop.sh stop
sh desktop.sh start
sh desktop.sh logs
```

Docker Desktop muss laufen. Die Daten bleiben beim Stoppen, beim Neustart der Container und beim Neustart des Computers im Volume `openclubmanager-prod-desktop_postgres_data` erhalten. Keine Volumes löschen oder mit `down --volumes` entfernen.

## Erster Zugang und HTTPS

Der Einrichtungslink liegt geschützt in `secrets/desktop/setup-link.txt`, gilt eine Stunde und kann einmal verwendet werden. Im Browser Passwort wählen und danach unter **Mein Konto** einen Passkey registrieren oder einen Authenticator-Code einrichten. Erst danach sind die Vereinsbereiche freigeschaltet. Für einen YubiKey im Browser **Sicherheitsschlüssel** wählen. Passkeys der Desktopinstallation sind an `localhost` gebunden. Für einen späteren Umzug auf eine Vereinsdomain dort einen eigenen Schlüsselzugang einrichten.

Falls der Link vor Abschluss abläuft, mit der gewünschten eigenen Adresse und dem Vereinsnamen erneuern:

```bash
sh desktop.sh exec -T app python manage.py prepare_installation \
  --email DEINE_EMAIL --club "DEIN VEREIN" --name "Administration"
```

Caddy erzeugt für localhost ein eigenes HTTPS-Zertifikat. Die öffentliche Zertifizierungsstelle liegt in `secrets/desktop/caddy-root.crt`. Nach ausdrücklicher Freigabe wurde sie für diese Installation im macOS-Benutzerschlüsselbund als vertrauenswürdig hinterlegt. Diese Vertrauenseinstellung gilt für dein Benutzerkonto. Bei einem Neuaufsetzen oder Löschen des Caddy-Volumes entsteht eine neue Zertifizierungsstelle, deren Vertrauen erneut eingerichtet werden muss.

Die Webseite öffnet sich über **localhost**, nicht über `127.0.0.1`, damit Hostname und Zertifikat übereinstimmen. HTTP auf Port 8091 leitet zum HTTPS-Port um.

## E-Mail später einrichten

SMTP ist aktuell nicht eingerichtet. Der E-Mail-Worker ist ausgeschaltet, Einladungslinks lassen sich persönlich weitergeben. Passwortreset per E-Mail und Rechnungsversand sind bis zur SMTP-Einrichtung nicht verfügbar.

Für einen Passwortwechsel ohne E-Mail:

```bash
sh desktop.sh exec app python manage.py changepassword DEINE_EMAIL
```

Zum Einrichten des Versands die SMTP-Werte in `.env.desktop` ergänzen, `scale: 0` beim `mailer` in `compose.desktop.yaml` entfernen und `sh desktop.sh start` ausführen. Ein eigenes Postfach ausdrücklich testen:

```bash
sh desktop.sh exec -T app python manage.py test_smtp --to DEINE_EMAIL
```

## Sicherung

Das Docker-Volume schützt vor Containerneustarts, ersetzt aber keine Sicherung. Wiederherstellungsschlüssel und vollständige Sicherungen auf einem getrennten Gerät aufbewahren. Auch `.env.desktop` sichern: Der Installationsschlüssel ist für MFA und verschlüsselte Finanzdaten erforderlich und darf nicht neu generiert werden.

Mit age lassen sich Datenbank und Konfiguration verschlüsselt sichern. Den öffentlichen Empfängerschlüssel eines getrennt aufbewahrten age-Schlüssels verwenden. Der folgende Ablauf ist für Bash oder Zsh gedacht; `pipefail` prüft auch den Datenbankdump:

```bash
set -o pipefail
umask 077
mkdir -p backups/desktop
sh desktop.sh exec -T db pg_dump --format=custom --no-owner --no-acl \
  -U openclubmanager openclubmanager | age -r age1DEIN_OEFFENTLICHER_SCHLUESSEL \
  -o backups/desktop/database.dump.age
age -r age1DEIN_OEFFENTLICHER_SCHLUESSEL \
  -o backups/desktop/config.env.age .env.desktop
```

Für jede Sicherung einen neuen Ordner verwenden; die Beispieldateien nicht überschreiben. Die lokale Desktop-Konfiguration verwendet bewusst localhost und keinen SMTP-Server. Daher ist sie nicht mit den Domain-/SMTP-Voraussetzungen von `scripts/production.py` oder `./ocm install` austauschbar. Für öffentliches Hosting die getrennte [Produktionsinstallation](INSTALLATION.md) verwenden.
