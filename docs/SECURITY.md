# Sicherheitsmodell

Der CSRF-geschützte Sprachwechsel akzeptiert die in `config/locales.py` aufgeführten
Sprachcodes und die automatische Sprachauswahl. Vor der Weiterleitung prüft die
Anwendung Zielhost und Protokoll. Ein explizit gewählter Sprachcode wird in einem
`HttpOnly`-Cookie mit `SameSite=Lax` gespeichert. In Produktion ist zusätzlich
`Secure` gesetzt. „Systemeinstellung“ löscht die gespeicherte Präferenz. Der
Sprachwechsel ist auch während der verpflichtenden MFA-Einrichtung erreichbar.
Übersetzungen kommen aus lokalen Katalogen. Vertrauliche Texte werden nicht an externe
Übersetzungsdienste übertragen.

## Vertrauensgrenzen

OpenClubManager verarbeitet vertrauliche Mitgliederdaten. Der Browser ist nicht vertrauenswürdig: Vereins-ID, Rolle, Zuordnungen und Objektzugriff werden aus der serverseitigen Sitzung und der Datenbank geprüft. Alle Datenabfragen begrenzen den Verein vor der Objektauflösung. Fremde und unberechtigte Objekte liefern denselben Status 404. Exporte, Formulare und Rückmeldungen durchlaufen dieselben Grenzen.

Serveradministratoren und Personen mit Zugriff auf PostgreSQL, Docker, `.env`, Backups oder das Betriebssystem können grundsätzlich auf die Daten zugreifen. Die Anwendung bietet keine Ende-zu-Ende-Verschlüsselung. Adressen, Geburtstage und weitere Vereinsdaten liegen in der Datenbank im Klartext; **Datenträger-/Volume-Verschlüsselung ist Aufgabe des Betreibers**. Der MFA-Schlüssel ist mit einem aus `DJANGO_SECRET_KEY` abgeleiteten Fernet-Schlüssel verschlüsselt. Finanz-IBANs, Beitragsschreiben-Snapshots und gespeicherte SEPA-Dateien werden ebenfalls authentifiziert mit Fernet verschlüsselt, mit separater Schlüsselableitung für Finanzdaten. Dieser Schutz ist keine Absicherung gegen einen kompromittierten Anwendungsserver.

## Umgesetzte Schutzmaßnahmen

- Argon2-Passworthashes, mindestens zwölf Zeichen und weitere Django-Passwortprüfungen. Keine produktiven Defaultkonten oder Passwörter.
- Serverseitige Sitzungen; HttpOnly, SameSite=Lax, Secure-Cookies im Produktionsmodus. Sitzungsrotation bei Anmeldung, maximal acht Stunden Gesamtzeit und 30 Minuten Inaktivität. Eine Auflösung der Sitzung durch den Browser beendet sie ebenfalls.
- Privilegierte Vereinsrollen benötigen in Produktion einen verifizierten Faktor. Zur Wahl stehen TOTP mit Passwort und WebAuthn-Passkeys mit Benutzerverifikation. Bei aktivierter TOTP-Prüfung erscheint die Code-Abfrage erst nach erfolgreicher Prüfung von E-Mail-Adresse und Passwort. Die Person ist erst mit gültigem Code angemeldet. TOTP-Secrets werden verschlüsselt, bereits verwendete Codes abgewiesen. Die TOTP-Aktivierung verlangt das aktuelle Passwort und einen gültigen Code.
- Passkeys verwenden auffindbare FIDO2-Zugangsdaten. Die Anwendung speichert den öffentlichen Schlüssel, der private Schlüssel bleibt beim Authenticator. Bei der Anmeldung prüft der Server die Signatur, den Webursprung, die Bindung an die Domain, die Benutzerverifikation und eine kurzlebige Einmal-Challenge. Besitz und PIN oder Biometrie erfüllen gemeinsam die MFA-Anforderung. [Yubico-Dokumentation](https://developers.yubico.com/WebAuthn/WebAuthn_Developer_Guide/Resident_Keys.html)
- Datenbankgestützte Anmeldesperren pro normalisierter E-Mail sowie eine zusätzliche globale/IP-Grenze. Kontoschwelle: fünf Versuche je 15 Minuten. Die IP-Grenze verwendet bewusst `REMOTE_ADDR`, keine ungeprüften Forwarded-Header. Hinter dem enthaltenen Proxy teilen Clients dessen Grenze von 60 Versuchen je 15 Minuten; bei größeren Installationen ist zusätzliches Rate-Limiting am vertrauenswürdigen Proxy sinnvoll.
- Einladungen: 256 Bit zufälliger Token, nur SHA-256-Hash in der Datenbank, sieben Tage Gültigkeit, Widerruf und atomare Einmalverwendung. Der Link trägt den Token im URL-Fragment; JavaScript entfernt das Fragment und übergibt ihn nur im geschützten POST. Der Token erscheint nicht im normalen HTTP-Pfad. Die E-Mail und Rolle stammen aus der Einladung, nicht aus dem Registrierungsformular.
- CSRF-Prüfung bei jeder Änderung einschließlich Anmeldung und Abmeldung. Löschaktionen werden über eine separate Bestätigungsseite per POST durchgeführt.
- ORM-Parameterbindung, Django-Template-Escaping, Content Security Policy ohne Inline-Skripte, Clickjacking-Schutz, HSTS und explizite Hostprüfung. Die Referrer-Policy `same-origin` verhindert Weitergabe an andere Ursprünge und lässt die Origin-/CSRF-Prüfung in Safari zuverlässig funktionieren.
- Private Ansichten: `Cache-Control: no-store, private`. Kein Service Worker und kein Offline-Cache für Mitgliedsdaten. Alle statischen Assets werden vom eigenen Server ausgeliefert.
- XLSX-Import: begrenzte Datei-, ZIP- und Zeilenzahl, `defusedxml`, keine Ausführung von Formeln, Validierung vor Vorschau und erneut vor atomarer Übernahme. XLSX-Exporte schreiben Benutzereingaben ausdrücklich als Text statt als Formeln.
- Auditprotokoll enthält Aktion, Akteur, Zeit und Objekt-ID, keine Passwörter, Sitzungstokens oder Stammdatenwerte. Eine Änderungshistorie ist eine Ereignishistorie, keine Speicherung vollständiger früherer Datensätze. Auditdatensätze sind gegen normale Webnutzer schreibgeschützt, aber nicht manipulationssicher gegenüber Datenbank-/Serveradministratoren.
- Datenbank und App haben keine veröffentlichten Ports. App läuft als unprivilegierter Benutzer, mit entfernten Linux-Capabilities, eingeschränkter Prozess-/Speicherzahl und schreibgeschütztem Root-Dateisystem.
- Produktionskonfiguration verweigert fehlende/kurze Installationsschlüssel und Wildcard-Hosts. Debugmodus ist standardmäßig deaktiviert.

HSTS ist in Produktion aktiviert. `check --deploy` meldet bewusst `security.W021`, weil `SECURE_HSTS_PRELOAD=False` gesetzt ist. Die irreversible Aufnahme einer Betreiber-Domain in Browser-Preload-Listen ist keine Standardeinstellung dieser selbst hostbaren Anwendung.

## Betriebspflichten und Grenzen

TLS, Updates, sicherer Hostzugriff, verschlüsselte Festplatten, verschlüsselte Offsite-Backups, Rechtevergabe und Aufbewahrungsregeln müssen vom Betreiber umgesetzt werden. `DJANGO_SECRET_KEY` gehört zum Backup: Ohne ihn lassen sich MFA-Schlüssel und Finanzdaten nicht entschlüsseln. Ein einfaches Ändern dieses Schlüssels invalidiert bestehende MFA-Konfigurationen und verschlüsselte Finanzdaten. Die Schlüsselrotation benötigt ein eigenes, geplantes Reverschlüsselungsverfahren.

## Finanzdaten und SEPA

Nur Administration, Vorstand und Kassenwart/in erreichen Mandate, Kontodaten,
Vorlagen, Beitragsschreiben und SEPA-Dateien. Die Finanzdaten werden nicht in
allgemeine Mitgliederexporte oder die Familien-Selbstverwaltung aufgenommen.
Mandatslisten zeigen nur maskierte IBANs; Bearbeitungsformulare senden
gespeicherte IBANs nicht als Vorgabewert an den Browser. Leere Eingaben behalten
die gespeicherte IBAN bei. Das Audit speichert weder IBANs noch XML/PDF-Inhalte.

XML wird mit einem XML-Builder erzeugt, niemals durch Stringverkettung mit
ungeprüften Daten. Das vertrauenswürdige, beim Build hashgeprüfte XSD wird ohne
Netzwerkzugriff, DTDs oder Entity-Auflösung geladen. Fachliche Prüfungen laufen
zusätzlich. Briefvorlagen erlauben nur eine feste Menge einfacher Platzhalter;
es gibt keine Template-Engine, Attributzugriffe oder benutzerdefinierten Code.
Django maskiert Nutzereingaben beim Rendern der PDF-Vorlagen. Der PDF-Renderer erhält als Bildquelle ausschließlich das mitgelieferte Vereinslogo.

Finanzschreibzugriffe und Exporte werden je Verein in PostgreSQL durch eine
Zeilensperre serialisiert. Ein zweiter Export derselben offenen Beiträge wird
abgewiesen. Wiederholte Downloads liefern die gespeicherte XML-Datei mit
derselben Message-ID. Nicht mehrere Kopien bei der Bank einreichen. Das interne
Verwerfen eines Exports ist keine Bankstornierung. PDF- und XML-Downloads
enthalten vertrauliche Daten und verlassen nach dem Download den Schutz der
Anwendung; Browser-Downloadordner und Weitergabe müssen geschützt werden.

Bei Verlust eines Schlüssels kann der Kontoinhaber einen weiteren registrierten Passkey oder die eingerichtete Kombination aus Passwort und TOTP verwenden. Fehlt jeder verfügbare Faktor, kann die Serveradministration nach Identitätsprüfung mit `reset_mfa` alle registrierten Passkeys und TOTP des Kontos entfernen und dessen Sitzungen beenden. Nach einem Passwortreset bleiben die registrierten Faktoren erforderlich. Der initiale Administrator richtet MFA direkt nach dem Bootstrap ein.

Die Anwendung ist keine vollständige Buchhaltung, führt keinen Zahlungsverkehr aus und erfüllt Datenschutzpflichten nicht automatisch. Ein Austritt ist keine Datenschutzlöschung. Für Löschbegehren müssen Vereinsverantwortliche gesetzliche Aufbewahrung und abhängige Daten individuell prüfen. Datenschutzlöschung ist in dieser Version kein automatisierter Workflow.

Es gibt keine unabhängige Sicherheitsprüfung oder Zertifizierung. Vor Nutzung mit echten Daten die Infrastruktur, Rollenmatrix, Wiederherstellung und den Quellcode prüfen lassen. Die dokumentierten automatisierten Tests decken zentrale Missbrauchsfälle ab, nicht jede mögliche Schwachstelle.

## Sicherheitsprobleme melden

Bis ein öffentliches Repository mit privatem Meldekanal eingerichtet ist, Probleme vertraulich an die jeweilige Projekt-/Serveradministration melden. Keine personenbezogenen Datensätze oder gültigen Tokens in öffentliche Issues schreiben. Eine öffentliche Disclosure-Adresse wurde nicht erfunden.

Grundlagen: [Django-Sicherheitsfunktionen](https://docs.djangoproject.com/en/5.2/topics/security/), [Django-Deployment-Checkliste](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) und [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).

## Vereinslogos

Nur Administration und Vorstand ändern das Logo ihres aktuellen Vereins. Der Bild-Endpunkt verlangt eine angemeldete Sitzung und einen bestehenden Zugang zum angefragten Verein; dies gilt auch für Logos weiterer Vereine in der Vereinsauswahl. Logos sind Vereinskennzeichen und wie die Vereinsauswahl schon vor Abschluss der verpflichtenden MFA-Einrichtung sichtbar. Es gibt weder öffentliche Medien-URLs noch eine Ablage ungeprüfter Uploads. Antworten verwenden `image/png`, `nosniff` und `Cache-Control: no-store, private`.

Der Server prüft PNG-, JPEG- und WebP-Inhalte unabhängig von Dateiname und mitgeliefertem MIME-Typ. Uploads sind auf 2 MB, 4 Millionen Pixel und 8192 Pixel je Seite begrenzt; die Pixelgrenzen werden vor der vollständigen Dekodierung geprüft. SVG, andere Formate und Animationen werden abgewiesen. Nach Integritätsprüfung und EXIF-Ausrichtung wird ein neues Bild ausschließlich aus den dekodierten Pixeln erzeugt. EXIF, Kommentare, Farbprofile und angehängte Inhalte werden dabei verworfen. Das gespeicherte PNG behält Transparenz und Seitenverhältnis, umfasst höchstens 512 × 512 Pixel und 64 KiB; bei Bedarf wird es weiter verkleinert. Die kompakten Bilder liegen in der Vereinsdatenbank, nicht im öffentlichen Static-Verzeichnis oder einem schreibbaren Medien-Volume.

Neue Beitragsschreiben übernehmen das Logo in ihren verschlüsselten Snapshot. Spätere Logoänderungen oder das Entfernen ändern archivierte Schreiben nicht; ältere Schreiben ohne Logo bleiben herunterladbar. Audit-Einträge enthalten nur die Logoänderung und den Verein, keine Bilddaten oder ursprünglichen Dateinamen.

Grundlagen: [Django zu untrusted Uploads](https://docs.djangoproject.com/en/5.2/topics/security/#user-uploaded-content), [Pillow: Image und Größenprüfung](https://pillow.readthedocs.io/en/stable/reference/Image.html), [Pillow: EXIF-Ausrichtung](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html).

## Produktionswerkzeuge und Betriebsprotokolle

`scripts/production.py` verwendet eine separate, benutzereigene `.env.production` mit Rechten 600 und ein eigenes Docker-Projekt. Konfiguration wird als Daten gelesen, nie als Shell-Code ausgeführt. Unbekannte/doppelte Variablen, Demo-Domains, schwache Installationsschlüssel, unsichere SMTP-TLS-Kombinationen sowie öffentlich veröffentlichte App-/DB-Ports werden abgewiesen. Host-Variablen für Compose können das Produktionsprojekt oder die Compose-Datei nicht ersetzen. Produktionsstart mit deaktivierter MFA-Pflicht scheitert auch direkt in den Django-Einstellungen.

Caddy verlangt übereinstimmende TLS-SNI- und HTTP-Host-Angaben. Der globale Request-Body bleibt auf 3 MB beschränkt, damit 2-MiB-Dateien einschließlich Multipart-Hülle transportiert werden können; die einzelnen Import-/Logodateien bleiben in der Anwendung auf 2 MiB begrenzt. Die Admin-API für den Proxy-Healthcheck wird nicht veröffentlicht.

Neue Produktionsvolumes verwenden eine eigene Anwendungsrolle ohne PostgreSQL-Superuser-, CREATEDB-, CREATEROLE-, Replikations- oder BYPASSRLS-Rechte und ohne Mitgliedschaft in administrativen Rollen. Sie besitzt die Anwendungsdatenbank für Migrationen und Wiederherstellung. Netzwerkverbindungen verlangen SCRAM; die Bootstrap-Administration hat kein Passwort und bleibt ausschließlich über den internen Unix-Socket für vertrauenswürdige Docker-Betreiber zugänglich. Das lokale Demo-Override behält Datenbankerstellungsrechte für Testdatenbanken. `check_production` verweigert administrative Anwendungsrollen auch bei bereits vorhandenen Volumes. Grundlage: [PostgreSQL Rollenrechte](https://www.postgresql.org/docs/17/sql-alterrole.html).

Fehlerseiten im Produktionsmodus geben weder Stacktraces noch Konfigurationswerte aus. 500-Seiten benötigen keine Datenbankabfrage. Betriebsereignisse enthalten Status, HTTP-Methode, Route als statisches Muster und eine neu erzeugte Referenz; übermittelte Anfrage-IDs werden nicht vertraut. Django-Anfrage-/Security-Logger geben keine unredigierten Ausnahmegründe oder URL-Werte aus. Im Debugmodus gelten weiterhin Djangos Entwicklungs-Fehlerseiten; deshalb darf das lokale Override nicht öffentlich verwendet werden. Externe Logger, Host- und Proxy-Debugging dürfen keine persönlichen Anfragedaten protokollieren.

Backups enthalten zwei age-verschlüsselte Dateien: PostgreSQL-Custom-Dump und Installationskonfiguration. Ein Dump liegt nie unverschlüsselt auf dem Host. Die Laufzeit-Installationsschlüssel werden über intern ermittelte Hashes mit der zu sichernden Konfiguration verglichen. Erst nach vollständig erfolgreichen Teilsicherungen wird das Manifest geschrieben. Unvollständige eigene Teilsicherungen werden entfernt; ältere Backups bleiben erhalten. Das Manifest enthält Image-IDs und Ciphertext-Prüfsummen. Es ist nicht separat signiert und ersetzt keine Herkunftsprüfung; ausschließlich eigene, geschützte Backups und vertrauenswürdige lokale Images verwenden.

Der Restore-Test wählt immer ein neues zufälliges Projekt mit neuen Volumes, internem Netzwerk und ohne Proxy/Portfreigaben. Vor dem Restore wird die leere Datenbank geprüft. PostgreSQL führt den Restore mit Fehlerabbruch und einer Transaktion aus. Danach werden Migrationen, MFA und alle vorhandenen verschlüsselten Finanzfelder geprüft. Bericht und Bereinigung betreffen nur die selbst erzeugten Prüfressourcen. Für die Docker-Konfiguration muss der Installationsschlüssel kurzfristig in einer geschützten temporären Datei vorliegen; Datenträger-Verschlüsselung bleibt eine Betreiberaufgabe. Der private Recovery-Schlüssel gehört auf ein getrenntes System.

Monitoring-Alarme enthalten nur eine generische Betriebsstörung. Sie werden erst bei explizit angegebener Alarmadresse und Ausführung/Aktivierung des Monitors versandt. Der lokale Prüfablauf ruft keinen SMTP-Versand auf. Monitoring auf demselben Host erkennt keinen vollständigen Hostausfall zuverlässig; externe Erreichbarkeitsüberwachung bleibt nötig.

Vorbereitung, reale Abnahme und verbleibende Betreiberpflichten: [Produktionsablauf](PRODUCTION.md). Diese Maßnahmen und die Tests sind keine unabhängige Sicherheitsprüfung.
