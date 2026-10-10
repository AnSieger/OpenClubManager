# Beiträge zu OpenClubManager

Lokale Einrichtung und Prüfkommandos stehen in `README.md`. Änderungen sollen die Rechte- und Vereinsgrenzen auch in Formularen, Exporten und direkten Objektzugriffen einhalten. Benutzerrollen oder Vereins-IDs aus dem Browser niemals ungeprüft übernehmen.

Für Sicherheitsänderungen einen Test mit erlaubtem und unerlaubtem Zugriff ergänzen. Neue Datenfelder erfordern eine Migration und eine Entscheidung, welche Rollen sie lesen und ändern dürfen. Ausschließlich fiktive Beispieldaten verwenden. Keine Zugangsdaten, Backups oder `.env` committen.

Die deutsche Oberfläche verwendet lokale Systemschriftarten, gemeinsam genutzte Stile in `static/app.css` und kleine progressive JavaScript-Ergänzungen. Neue Formulare müssen auch ohne JavaScript funktionieren, außer der ausdrücklich auf JavaScript angewiesenen Einladungs-Tokenübergabe.

Beiträge werden unter AGPL-3.0-only veröffentlicht. Vor Freigabe die automatisierten Tests, die Migrationsprüfung und die Abhängigkeitsprüfung ausführen. Informationen zu vertraulichen Sicherheitsmeldungen stehen in `docs/SECURITY.md`.
