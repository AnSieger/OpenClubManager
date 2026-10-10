#!/usr/bin/env python3
import argparse
import os
import re
import secrets

parser = argparse.ArgumentParser(description='Lokale .env mit zufälligen Installationsschlüsseln erzeugen.')
parser.add_argument('--domain', required=True)
parser.add_argument('--output', default='.env', help='Für Produktion .env.production verwenden; vorhandene Dateien werden nie überschrieben.')
args = parser.parse_args()
if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]|localhost', args.domain): parser.error('Domain ohne Protokoll oder Pfad angeben.')
content = '\n'.join([f'CLUB_DOMAIN={args.domain}', 'DJANGO_SECRET_KEY=' + secrets.token_urlsafe(64), 'POSTGRES_PASSWORD=' + secrets.token_urlsafe(32), 'EMAIL_HOST=', 'EMAIL_PORT=587', 'EMAIL_HOST_USER=', 'EMAIL_HOST_PASSWORD=', 'EMAIL_USE_TLS=1', 'EMAIL_USE_SSL=0', f'DEFAULT_FROM_EMAIL=OpenClubManager <noreply@{args.domain}>', ''])
try:
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError: parser.error('Zieldatei existiert bereits. Keine Datei überschrieben.')
with os.fdopen(fd, 'w') as file: file.write(content)
print('Konfigurationsdatei erstellt (nur für deinen Benutzer lesbar). SMTP-Einstellungen ergänzen.')
