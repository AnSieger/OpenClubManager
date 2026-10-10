# Betrieb

Der geführte Ablauf steht in [Installation und einfache Betriebsbefehle](INSTALLATION.md), die vollständige Abnahme in [Produktionsbetrieb und Abnahme](PRODUCTION.md). Für Produktion `./ocm` oder `scripts/production.py` mit `.env.production` verwenden. Beide verwenden ein eigenes Docker-Projekt und keine Demo-Volumes; sie lesen die Konfiguration ohne Shell-Ausführung und geben keine Konfigurationsgeheimnisse aus. Einmalige Browser-Einrichtungslinks werden bewusst im Terminal angezeigt.

## Regelmäßige Befehle

```bash
python3 scripts/production.py preflight
python3 scripts/production.py compose ps
python3 scripts/production.py compose exec -T app python manage.py prune_security_data
python3 scripts/production.py compose exec -T app python manage.py check_production
python3 scripts/production.py monitor
```

Sicherheitsdaten täglich bereinigen. Linux-Timer für Backup, Bereinigung und Monitoring liegen in `ops/systemd/`. Sie werden erst nach Anpassung und bewusster Aktivierung auf dem Zielserver ausgeführt. Alarmempfänger und öffentlicher age-Empfänger stehen in einer gesonderten geschützten Betriebsdatei; der private Recovery-Schlüssel gehört auf ein getrenntes System. Auf NAS-Systemen dieselben Befehle in der dortigen Aufgabenplanung verwenden.

## Verschlüsselte Backups

```bash
python3 scripts/production.py backup --recipient age1DEIN_OEFFENTLICHER_EMPFAENGER
# Alternativ dieselbe Produktionssicherung:
AGE_RECIPIENT=age1DEIN_OEFFENTLICHER_EMPFAENGER sh scripts/backup.sh
```

Ein vollständiger Backupordner umfasst verschlüsselte Datenbank, verschlüsselte Installationskonfiguration und Manifest. Immer den ganzen Ordner offsite kopieren; nicht nur die Datenbank sichern. Vereinslogos liegen in PostgreSQL und benötigen kein eigenes Medien-Volume. Prüfsummen, Image-IDs und der vollständige Restore werden geprüft. Frühere `.sql.age`-Dateien verwenden das ältere SQL-Format und sind kein vollständiges Backup einschließlich Konfiguration.

```bash
python3 scripts/production.py restore-check --backup /PFAD/ZUM/BACKUPORDNER --identity /GESCHUETZTER/PFAD/recovery.key
python3 scripts/production.py check
```

Der Restore-Test verwendet ein neues, zufälliges Projekt, keine öffentlichen Ports und ausschließlich leere neue Volumes. Er prüft den Dump, Migrationen, MFA und verschlüsselte Daten und entfernt anschließend nur seine Prüfressourcen. Ein Bericht ersetzt weder Offsite-Speicher noch den tatsächlichen Wiederanlaufplan. Echtes Restore und Updates siehe `PRODUCTION.md`.

## Updates und Zugangsprobleme

Vor einem Update Backup, Offsite-Kopie und Restore-Test durchführen. Das passende Release und die konkreten App-/DB-Images behalten. PostgreSQL-Hauptversionen benötigen eine geplante Migration. Den `DJANGO_SECRET_KEY` nicht einfach austauschen; MFA und Finanzdaten hängen davon ab.

```bash
python3 scripts/production.py compose exec app python manage.py changepassword EMAIL
python3 scripts/production.py compose exec app python manage.py reset_mfa --email EMAIL
```

Diese Befehle nur nach Identitätsprüfung mit Serverzugriff verwenden. Passwörter werden interaktiv eingegeben. MFA-Reset beendet Sitzungen; danach den Authenticator neu einrichten. Produktionslogs enthalten die generierte Anfrage-Referenz und Route als Muster; Mitgliederdaten, Passwörter und Konfiguration gehören nicht in Logs oder Issues.
