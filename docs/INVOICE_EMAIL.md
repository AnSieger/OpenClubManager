# Beitragsrechnungen per E-Mail

## Bedienung

Administration, Vorstand und Kassenwart/in können unter **Beiträge & Kasse** offene Beiträge markieren und **Rechnungen per E-Mail** öffnen. Alternativ den Button ohne Vorauswahl öffnen und auf der Versandseite auswählen. Pro Auftrag sind höchstens 100 Beiträge erlaubt.

1. Zahlungsart wählen und einen kurzen Betreff und Begleittext eingeben. Die Vorgaben für die Nachricht und für unbearbeitete Briefvorlagen folgen der ausgewählten Sprache. Individuell geschriebene Texte werden wie eingegeben versandt. Das erzeugte Beitragsschreiben speichert Inhalt und Sprache für spätere Downloads.
2. **Vorschau anzeigen** anklicken. Empfängerliste und individuelle Schreiben prüfen. Die Empfängeradresse stammt aus den Mitgliedsstammdaten, nicht aus dem Benutzerkonto. Bei einer fehlenden oder ungültigen Adresse wird die gesamte Auswahl zurückgewiesen. Auch für Familien gibt es keine automatische Weiterleitung an Erziehungsberechtigte; im Mitglied muss die gewünschte Empfängeradresse hinterlegt sein.
3. Den Versand bestätigen und **E-Mails zum Versand vormerken** anklicken. Jede Nachricht geht an genau eine Adresse und enthält genau das zu diesem Beitrag gehörende PDF. Andere Empfänger erscheinen weder in CC noch in BCC. Mehrere Beiträge desselben Mitglieds ergeben jeweils eigene Nachrichten.
4. Unter **Schreiben & Exporte** den Status verfolgen. **Vom Mailserver angenommen** bedeutet, dass das konfigurierte SMTP-Backend die Nachricht akzeptiert hat; es ist keine Empfangs- oder Lesebestätigung. Unzustellbarkeitsmeldungen im Absenderpostfach bzw. SMTP-Dienst prüfen.

Die Briefvorlage, Nummerierung und PDFs sind dieselben wie bei **Rechnung erzeugen**. Vorhandene Schreiben behalten ihre Nummer und ihren Inhalt. Ein wiederholter Klick erzeugt keinen weiteren Versandauftrag für dieselbe Rechnung. Rechnungen werden dadurch nicht als bezahlt markiert.

**SEPA:** Ein Lastschriftschreiben enthält die vorhandene Vorabinformation. Das Feld **Vorabinformation versandt am** wird bewusst nicht automatisch gesetzt. Den tatsächlichen, fristgerechten Versand prüfen und dokumentieren; SMTP-Annahme allein bestätigt keine Zustellung. Der E-Mail-Versand führt keine Bankeinreichung aus.

## Selbsthosting und Aktualisierung

Die vorhandenen Einstellungen `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_TIMEOUT` und `DEFAULT_FROM_EMAIL` gelten auch für Beitrags-E-Mails. Einen geeigneten Absender sowie SPF, DKIM und DMARC beim Mailanbieter einrichten und dessen Versandlimits beachten. Anhang und Inhalt werden über SMTP übertragen; die PDFs selbst sind nicht passwortgeschützt. Für vertrauliche Rechnungen einen geeigneten Maildienst verwenden und Empfänger besonders sorgfältig prüfen.

Bei einem Update zuerst ein geprüftes Backup anlegen, dann:

```bash
python3 scripts/production.py compose up --build -d --wait
python3 scripts/production.py compose ps
python3 scripts/production.py compose exec -T app python manage.py check_production
```

Der neue Compose-Dienst **mailer** nutzt dasselbe App-Image, dieselben Schlüssel und dieselbe SMTP-Konfiguration. Er wartet auf die gesunde App nach den Migrationen, läuft ohne Rootrechte, ohne öffentliche Ports und mit schreibgeschütztem Dateisystem. Ein Heartbeat überwacht den Prozess; die Produktionsüberwachung erwartet jetzt auch diesen Dienst. Migration `0007_invoiceemail` wird beim App-Start angewendet. SMTP-Zustellung mit fiktiven Daten und einem eigenen Testpostfach vor dem ersten echten Versand abnehmen.

Außerhalb von Docker einen eigenen Prozess mit `python manage.py send_invoice_emails --watch` betreiben. Für eine einmalige Verarbeitung von bis zu 100 vorgemerkten Nachrichten `python manage.py send_invoice_emails` aufrufen. Diese Befehle versenden tatsächlich vorhandene Versandaufträge. Ohne Worker bleiben Aufträge vorgemerkt.

## Fehler und Wiederherstellung

Empfängeradresse, Absender, Betreff und Text liegen verschlüsselt in der Datenbank; PDF-Inhalte stammen aus den bestehenden verschlüsselten Rechnungssnapshots. Backups enthalten die Warteschlange. Fehlermeldungen und Betriebslogs speichern keine SMTP-Geheimnisse oder Nachrichteninhalte. Vor dem Versand werden Vereinszuordnung, aktuelle Finanzberechtigung, Kontostatus, gegebenenfalls MFA und unveränderte Empfängeradresse nochmals geprüft.

- **Nicht versandt:** Die Verarbeitung ist vor Beginn der SMTP-Übertragung fehlgeschlagen, etwa bei fehlender Berechtigung, geänderter Empfängeradresse oder gescheiterter SMTP-Anmeldung. Konfiguration und Stammdaten prüfen. Im Archiv kann der Auftrag nach Bestätigung erneut vorgemerkt werden; Empfänger, Text und Rechnungsinhalt bleiben erhalten.
- **Versandstatus unklar:** Während der SMTP-Übertragung trat ein Fehler auf oder der Worker wurde unterbrochen. Nach zehn Minuten werden unterbrochene Aufträge so gekennzeichnet. Es findet keine automatische Wiederholung statt. Zuerst SMTP-Protokolle oder das Zielpostfach prüfen; ein ausdrücklich bestätigter erneuter Versand kann eine doppelte E-Mail erzeugen.
- **Vom Mailserver angenommen:** Der Auftrag kann nicht nochmals vorgemerkt werden. Das PDF bleibt separat herunterladbar.

Nach einer Wiederherstellung eines Backups zunächst den `mailer` stoppen bzw. die App ohne ihn starten und die Warteschlange mit den tatsächlichen SMTP-Versandnachweisen abgleichen. Ein älteres Backup kann bereits zugestellte Nachrichten wieder als vorgemerkt enthalten. Die isolierte Restore-Prüfung startet keinen Mailer und versendet keine Rechnungen.
