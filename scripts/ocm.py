#!/usr/bin/env python3
"""Guided installation and explicit operations for OpenClubManager."""
import argparse
import contextlib
import fcntl
import getpass
import json
import os
import pwd
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import production as ops

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / '.env.production'
STATE_FILE = ROOT / '.ocm/installation.json'
PROJECT = 'openclubmanager-prod'
DIGEST_IMAGE = re.compile(r'[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}')


def run(command, message, *, capture=True, input=None):
    result = subprocess.run(command, input=input, cwd=ROOT, capture_output=capture)
    if result.returncode:
        raise ops.OperationError(message)
    return result.stdout


def prompt(label, default=None, *, secret=False, optional=False):
    while True:
        suffix = f' [{default}]' if default is not None else ''
        value = (getpass.getpass if secret else input)(label + suffix + ': ')
        if not value and default is not None:
            value = default
        if not value and not optional:
            print('Bitte einen Wert eingeben.')
            continue
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            print('Bitte einen einzeiligen Wert ohne Steuerzeichen eingeben.')
            continue
        return value if secret else value.strip()


def yes(label, default=True):
    while True:
        answer = prompt(label + ' (j/n)', 'j' if default else 'n').lower()
        if answer in ('j', 'ja', 'y', 'yes'): return True
        if answer in ('n', 'nein', 'no'): return False


def serialize_env(values):
    lines = []
    for key, value in values.items():
        if key not in ops.KEYS or any(char in str(value) for char in ('\n', '\r', '\0')):
            raise ops.OperationError('Ungültiger Konfigurationseintrag.')
        value = json.dumps(str(value), ensure_ascii=False).replace('$', '\\$')
        lines.append(f'{key}={value}')
    text = '\n'.join(lines) + '\n'
    ops.parse_env(text)
    return text


def write_private(path, content, *, replace=False):
    """Exclusive creation; replacement requires a verified private existing file."""
    if not replace:
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.ocm-write-')
        try:
            with os.fdopen(fd, 'w') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            # Linking is atomic and cannot replace an existing file or symlink.
            os.link(temporary, path)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
        return
    ops.read_env(path)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.ocm-env-')
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


@contextlib.contextmanager
def operation_lock():
    ops.private_directory(STATE_FILE.parent)
    fd = os.open(STATE_FILE.parent / 'operation.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ops.OperationError('Eine Installation, Sicherung oder Aktualisierung läuft bereits.') from None
        yield


def prerequisites(*, backup_tools=True):
    if sys.version_info < (3, 9):
        raise ops.OperationError('Python 3.9 oder neuer ist erforderlich.')
    names = ('docker', 'age', 'age-keygen') if backup_tools else ('docker',)
    for name in names:
        if not shutil.which(name):
            hint = 'Docker mit Compose installieren: https://docs.docker.com/engine/install/' if name == 'docker' else 'age installieren, z. B. auf Debian/Ubuntu: sudo apt install age'
            raise ops.OperationError(f'{name} fehlt. {hint}')
    version = run(['docker', 'compose', 'version', '--short'], 'Docker Compose fehlt. Compose 2.24.4 oder neuer installieren.').decode().strip()
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?', version)
    if not match or tuple(map(int, match.groups())) < (2, 24, 4):
        raise ops.OperationError('Docker Compose 2.24.4 oder neuer ist erforderlich.')
    run(['docker', 'info', '--format', '{{.ServerVersion}}'], 'Docker ist nicht erreichbar. Docker starten und Zugriffsrechte des Benutzers prüfen.')


def read_state():
    try:
        info = STATE_FILE.lstat()
        if STATE_FILE.is_symlink() or info.st_mode & 0o077 or info.st_uid != os.getuid(): raise ValueError
        state = json.loads(STATE_FILE.read_text())
        if state['format'] != 1 or not Path(state['backup_directory']).is_absolute(): raise ValueError
        if not re.fullmatch(r'age1[a-z0-9]+', state['recipient']): raise ValueError
        return state
    except (OSError, ValueError, KeyError, TypeError):
        raise ops.OperationError('Einrichtung fehlt oder ist ungültig. ./ocm install ausführen.') from None


def stack():
    result = ops.Stack(ENV_FILE, PROJECT)
    if (ROOT / '.ocm/restore-images.yaml').exists():
        result.prefix.extend(['-f', str(ROOT / '.ocm/restore-images.yaml')])
    result.preflight()
    return result


def private_path(label, default):
    while True:
        path = Path(prompt(label, str(default))).expanduser().absolute()
        try:
            ops.private_directory(path)
            return path
        except ops.OperationError as error:
            print(str(error))


def backup_configuration():
    directory = private_path('Verzeichnis für tägliche Backups (auch ein eingebundenes Sicherungslaufwerk möglich)', ROOT / 'backups/production')
    if yes('Hast du bereits einen öffentlichen age-Backup-Schlüssel?', default=False):
        while True:
            recipient = prompt('Öffentlicher Schlüssel (age1…)')
            if re.fullmatch(r'age1[a-z0-9]+', recipient):
                result = subprocess.run(['age', '-r', recipient], input=b'OCM key check', capture_output=True)
                if result.returncode == 0: break
            print('Der öffentliche age-Schlüssel ist ungültig.')
    else:
        print('Der Wiederherstellungsschlüssel gehört anschließend auf ein getrenntes Gerät.')
        folder = private_path('Verzeichnis für das Wiederherstellungspaket (Dateien werden nicht überschrieben)', ROOT / 'secrets/recovery')
        identity = folder / 'recovery.key'
        if identity.exists() or identity.is_symlink():
            info = identity.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ops.OperationError('Vorhandener Wiederherstellungsschlüssel ist nicht ausreichend geschützt. Keine Datei verändert.')
            print('Vorhandener Wiederherstellungsschlüssel wird weiterverwendet.')
        else:
            run(['age-keygen', '-o', str(identity)], 'Wiederherstellungsschlüssel konnte nicht erzeugt werden.')
            identity.chmod(0o600)
        recipient = run(['age-keygen', '-y', str(identity)], 'Öffentlicher Schlüssel konnte nicht gelesen werden.').decode().strip()
        if not (folder / 'ANLEITUNG.txt').exists():
            write_private(folder / 'ANLEITUNG.txt', 'OpenClubManager Wiederherstellung\n\nDieses gesamte Verzeichnis auf ein getrenntes Gerät kopieren und dort geschützt aufbewahren.\nDen privaten Schlüssel anschließend vom Produktionsserver entfernen.\nOhne recovery.key lassen sich Backups nicht entschlüsseln.\n\nVollständige Backupordner ebenfalls auf ein getrenntes Gerät kopieren.\nIm Projektverzeichnis: ./ocm restore-check --backup BACKUPORDNER --identity recovery.key\nBei Verlust des Servers auf einer neuen Installation: ./ocm restore --backup BACKUPORDNER --identity recovery.key\nSiehe docs/INSTALLATION.md und docs/PRODUCTION.md.\n')
        print(f'Wiederherstellungspaket: {folder}\nÖffentlicher Backup-Empfänger: {recipient}\nJetzt getrennt sichern. Der private Schlüssel wird nicht in der Betriebskonfiguration gespeichert.')
    return {'backup_directory': str(directory), 'recipient': recipient}


def collect_env(image=None):
    values = {'DJANGO_SECRET_KEY': secrets.token_urlsafe(64), 'POSTGRES_PASSWORD': secrets.token_urlsafe(32)}
    while True:
        values['CLUB_DOMAIN'] = prompt('Domain des Vereins (ohne https://)').lower()
        values['EMAIL_HOST'] = prompt('SMTP-Server für E-Mail-Versand')
        values['EMAIL_PORT'] = prompt('SMTP-Port', '587')
        values['EMAIL_USE_SSL'] = '1' if yes('Verwendet dein Anbieter direktes TLS (üblicherweise Port 465)?', values['EMAIL_PORT'] == '465') else '0'
        values['EMAIL_USE_TLS'] = '0' if values['EMAIL_USE_SSL'] == '1' else '1'
        values['EMAIL_HOST_USER'] = prompt('SMTP-Benutzer (leer bei autorisiertem Relay)', optional=True)
        values['EMAIL_HOST_PASSWORD'] = prompt('SMTP-Passwort', secret=True) if values['EMAIL_HOST_USER'] else ''
        values['DEFAULT_FROM_EMAIL'] = prompt('Absenderadresse', f'noreply@{values["CLUB_DOMAIN"]}')
        if image: values['OCM_APP_IMAGE'] = image
        try:
            serialize_env(values)
            return values
        except ops.OperationError as error:
            print(str(error) + ' Bitte Angaben erneut prüfen.')


def release_image(override):
    if override:
        image = override
    elif (ROOT / 'release.json').exists():
        try: image = json.loads((ROOT / 'release.json').read_text())['image']
        except (ValueError, KeyError): raise ops.OperationError('Release-Metadaten sind ungültig.') from None
    else:
        return None
    if not isinstance(image, str) or not DIGEST_IMAGE.fullmatch(image):
        raise ops.OperationError('Ein festes Release-Image mit @sha256:… ist erforderlich.')
    return image


def check_new_host(domain):
    try: socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ops.OperationError('Die Domain ist noch nicht im DNS erreichbar. DNS auf diesen Server einstellen und erneut starten.') from None
    for port in (80, 443):
        with socket.socket() as listener:
            try: listener.bind(('0.0.0.0', port))
            except PermissionError: pass  # Docker publishes privileged ports as root.
            except OSError:
                raise ops.OperationError(f'Port {port} ist belegt. Den bestehenden Webserver prüfen, bevor du installierst.') from None
    if shutil.disk_usage(ROOT).free < 1024 ** 3:
        raise ops.OperationError('Weniger als 1 GiB freier Speicher. Platz für Images und Daten schaffen.')


def account_details():
    while True:
        club = prompt('Vereinsname')
        name = prompt('Dein Vorname', 'Administration')
        email = prompt('E-Mail des Administrationszugangs').lower()
        if 1 <= len(club) <= 160 and 1 <= len(name) <= 80 and len(email) <= 150 and re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', email):
            return {'club': club, 'name': name, 'email': email}
        print('Bitte eine gültige E-Mail und kürzere Namen eingeben.')


def setup_link(current, state):
    if installation_complete(current) or not all(key in state for key in ('email', 'club', 'name')):
        raise ops.OperationError('Installation ist bereits eingerichtet. Es wird kein neuer Einrichtungszugang erstellt.')
    link = current.run('exec', '-T', 'app', 'python', 'manage.py', 'prepare_installation', '--email', state['email'], '--club', state['club'], '--name', state['name']).decode().strip()
    print(f'Öffne diesen einmaligen Link innerhalb einer Stunde:\n\n{link}\n\nWähle dein Passwort und aktiviere die Zwei-Faktor-Anmeldung. Danach: ./ocm check')


def installation_complete(current):
    output = current.run('exec', '-T', 'app', 'python', 'manage.py', 'installation_status')
    try: return json.loads(output)['completed']
    except (ValueError, KeyError): raise ops.OperationError('Einrichtungsstatus konnte nicht gelesen werden.') from None


def install(args):
    if not sys.stdin.isatty():
        raise ops.OperationError('Der Assistent benötigt ein interaktives Terminal. sh install.sh direkt ausführen.')
    prerequisites()
    print('OpenClubManager einrichten\nBenötigt: Domain mit DNS auf diesen Server und extern erreichbare Ports 80/443.')
    state = read_state() if STATE_FILE.exists() else None
    image = release_image(args.image)
    if ENV_FILE.exists() or ENV_FILE.is_symlink():
        ops.read_env(ENV_FILE)
        print('Vorhandene Produktionskonfiguration wird weiterverwendet.')
    else:
        if state:
            raise ops.OperationError('Produktionskonfiguration fehlt bei vorhandener Einrichtung. Aus Backup wiederherstellen; keine neuen Schlüssel erzeugt.')
        existing = run(['docker', 'volume', 'ls', '-q', '--filter', f'name=^{PROJECT}_postgres_data$'], 'Docker-Volumes konnten nicht geprüft werden.')
        if existing.strip():
            raise ops.OperationError('Produktionsdaten sind bereits vorhanden, aber die Konfiguration fehlt. ./ocm restore auf einem neuen Server verwenden.')
        values = collect_env(image)
        check_new_host(values['CLUB_DOMAIN'])
        write_private(ENV_FILE, serialize_env(values))
    if state is None:
        state = {'format': 1, **account_details(), **backup_configuration(), 'timer_enabled': False}
        ops.write_json(STATE_FILE, state)
    current = stack()
    if image and current.values['OCM_APP_IMAGE'] != image:
        raise ops.OperationError('Die vorhandene Installation verwendet ein anderes Image. Für einen Versionswechsel ./ocm update verwenden.')
    if current.values['OCM_APP_IMAGE'].startswith('sha256:'):
        current.run('up', '-d', '--wait', '--no-build', '--pull', 'never', '--wait-timeout', '240')
    elif DIGEST_IMAGE.fullmatch(current.values['OCM_APP_IMAGE']):
        print('Release-Images herunterladen und Dienste starten …')
        current.run('pull')
        current.run('up', '-d', '--wait', '--no-build', '--wait-timeout', '240')
    else:
        print('Quellcode-Installation: Anwendung einmalig bauen und Dienste starten …')
        current.run('up', '--build', '-d', '--wait', '--wait-timeout', '600')
    current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production', '--configuration-only')
    print('Öffentliches HTTPS prüfen …')
    ops.check_https(current.values['CLUB_DOMAIN'])
    snapshot = ops.backup(current, Path(state['backup_directory']), state['recipient'])
    print(f'Erste verschlüsselte Sicherung erstellt: {snapshot}')
    if not state['timer_enabled']:
        if sys.platform == 'linux' and shutil.which('systemctl'):
            if yes('Tägliche Sicherung um 03:15 Uhr automatisch einrichten (benötigt sudo)?'):
                schedule(state)
        else:
            print('Automatische Sicherung noch nicht aktiviert. Unter Linux: ./ocm schedule; sonst ./ocm backup in der Aufgabenplanung eintragen.')
    if installation_complete(current):
        print(f'Die Installation ist bereits eingerichtet: https://{current.values["CLUB_DOMAIN"]}\nMit ./ocm check prüfen.')
    else:
        setup_link(current, state)


def unit_quote(value, *, executable=False):
    value = str(value)
    if any(ord(char) < 32 for char in value): raise ops.OperationError('Ungültiger Pfad für Aufgabenplanung.')
    value = value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%')
    if executable: value = value.replace('$', '$$')
    return '"' + value + '"'


def schedule(state):
    if sys.platform != 'linux' or not shutil.which('systemctl'):
        raise ops.OperationError('Automatische Planung benötigt Linux mit systemd. ./ocm backup in der Aufgabenplanung dieses Systems eintragen.')
    user = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', user): raise ops.OperationError('Betriebsbenutzer kann nicht in systemd verwendet werden.')
    service = '\n'.join([
        '# Generated by OpenClubManager ocm', '[Unit]', 'Description=OpenClubManager daily encrypted backup', 'After=docker.service', 'Requires=docker.service', '',
        '[Service]', 'Type=oneshot', f'User={user}', f'WorkingDirectory={unit_quote(ROOT)}',
        f'ExecStart={unit_quote(sys.executable, executable=True)} {unit_quote(ROOT / "scripts/ocm.py", executable=True)} backup',
        f'Environment={unit_quote("PATH=" + os.environ.get("PATH", os.defpath))}',
        'UMask=0077', 'NoNewPrivileges=true', '',
    ])
    timer = '[Unit]\nDescription=OpenClubManager daily backup\n\n[Timer]\nOnCalendar=*-*-* 03:15:00 Europe/Berlin\nRandomizedDelaySec=15m\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n'
    installed = Path('/etc/systemd/system/openclubmanager-backup.service')
    if installed.exists():
        previous = installed.read_text()
        if not previous.startswith('# Generated by OpenClubManager ocm\n') or f'WorkingDirectory={unit_quote(ROOT)}\n' not in previous or f'User={user}\n' not in previous:
            raise ops.OperationError('Ein anderer OpenClubManager-Backupdienst ist bereits installiert. Bestehende Aufgabenplanung prüfen; sie wird nicht überschrieben.')
    folder = ROOT / '.ocm/systemd'
    ops.private_directory(folder)
    for name, content in (('openclubmanager-backup.service', service), ('openclubmanager-backup.timer', timer)):
        path = folder / name
        # Generated files contain no secrets, but only the operator may edit them.
        path.write_text(content); path.chmod(0o600)
    prefix = [] if os.geteuid() == 0 else ['sudo']
    for name in ('openclubmanager-backup.service', 'openclubmanager-backup.timer'):
        run(prefix + ['install', '-m', '644', str(folder / name), '/etc/systemd/system/' + name], 'Backup-Timer konnte nicht installiert werden.', capture=False)
    run(prefix + ['systemctl', 'daemon-reload'], 'systemd konnte nicht neu geladen werden.', capture=False)
    run(prefix + ['systemctl', 'enable', '--now', 'openclubmanager-backup.timer'], 'Backup-Timer konnte nicht aktiviert werden.', capture=False)
    state['timer_enabled'] = True
    ops.write_json(STATE_FILE, state)
    print('Tägliche Sicherung aktiviert. Vollständige Backupordner zusätzlich auf getrennten Speicher kopieren.')


def update(args):
    image = release_image(args.image)
    state = read_state()
    current = stack()
    if current.values['OCM_APP_IMAGE'] == image:
        print('Dieses Release-Image ist bereits eingestellt. ./ocm check prüft den Betrieb.')
        return
    current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
    print('Backup und Wiederherstellung vor der Aktualisierung prüfen …')
    snapshot = ops.backup(current, Path(state['backup_directory']), state['recipient'])
    identity = args.identity or Path(prompt('Pfad zum privaten Wiederherstellungsschlüssel auf getrenntem/eingebundenem Speicher')).expanduser()
    ops.restore_check(snapshot, identity, ROOT / 'ops/reports/restore.json')
    # Pull first. Download failure must not change the active configuration.
    run(['docker', 'pull', image], 'Release-Image konnte nicht geladen werden. Die laufende Installation bleibt erhalten.')
    database_image = current.container_images()['db']
    write_image_override(database_image, mailer_paused=state.get('mailer_paused', False))
    write_private(ROOT / '.ocm/previous.env', current.raw, replace=(ROOT / '.ocm/previous.env').exists())
    values = dict(current.values)
    values['OCM_APP_IMAGE'] = image
    write_private(ENV_FILE, serialize_env(values), replace=True)
    try:
        candidate = stack()
        candidate.run('up', '-d', '--wait', '--no-build', '--pull', 'never', '--wait-timeout', '240')
        candidate.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
        ops.check_https(candidate.values['CLUB_DOMAIN'])
    except (ops.OperationError, OSError, KeyboardInterrupt):
        raise ops.OperationError(f'Update nach Beginn fehlgeschlagen. Backup: {snapshot}. Vorherige Konfiguration: .ocm/previous.env. Wegen möglicher Migrationen mit ./ocm restore auf einer neuen Installation wiederherstellen.') from None
    print('Update abgeschlossen. HTTPS, MFA und Daten geprüft.')


def decrypt_config(backup, identity):
    info = identity.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077: raise ops.OperationError('Wiederherstellungsschlüssel muss eine reguläre geschützte Datei mit Rechten 600 sein.')
    raw = run(['age', '-d', '-i', str(identity), str(backup / 'config.env.age')], 'Backup-Konfiguration konnte nicht entschlüsselt werden.')
    if len(raw) > 65536: raise ops.OperationError('Backup-Konfiguration ist zu groß.')
    try: text = raw.decode()
    except UnicodeError: raise ops.OperationError('Backup-Konfiguration ist ungültig.') from None
    return ops.parse_env(text)


def write_image_override(database_image, *, mailer_paused=False):
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', database_image): raise ops.OperationError('Ungültiges Datenbank-Image.')
    override = ROOT / '.ocm/restore-images.yaml'
    fd, temporary = tempfile.mkstemp(dir=override.parent, prefix='.ocm-db-')
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write('services:\n  db:\n    image: ' + database_image + '\n')
            if mailer_paused: stream.write('  mailer:\n    scale: 0\n')
        os.replace(temporary, override)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def resume_mailer(current, state):
    if not state.get('mailer_paused'):
        print('E-Mail-Worker ist bereits freigegeben.')
        return
    print('Ein älteres Backup kann bereits versandte Rechnungen erneut als vorgemerkt enthalten. Zuerst die Warteschlange mit SMTP-Versandnachweisen abgleichen; siehe docs/INVOICE_EMAIL.md.')
    if not yes('Warteschlange geprüft und E-Mail-Worker jetzt freigeben?', default=False):
        return
    write_image_override(current.container_images()['db'])
    candidate = stack()
    candidate.run('up', '-d', '--wait', '--no-build', '--pull', 'never', 'mailer')
    state['mailer_paused'] = False
    ops.write_json(STATE_FILE, state)
    print('E-Mail-Worker freigegeben.')


def restore(args):
    if ENV_FILE.exists() or ENV_FILE.is_symlink() or STATE_FILE.exists():
        raise ops.OperationError('Restore benötigt ein neues Installationsverzeichnis ohne Konfiguration. Bestehende Installation wird nicht überschrieben.')
    manifest = ops.load_manifest(args.backup)
    existing = run(['docker', 'volume', 'ls', '-q', '--filter', f'name=^{PROJECT}_postgres_data$'], 'Docker-Volumes konnten nicht geprüft werden.')
    if existing.strip(): raise ops.OperationError('Produktionsvolume existiert bereits. Wiederherstellung auf einem neuen Server durchführen.')
    # Prove decryption and a disposable restore before creating the real target.
    ops.restore_check(args.backup, args.identity, ROOT / 'ops/reports/restore.json')
    values = decrypt_config(args.backup, args.identity)
    values['OCM_APP_IMAGE'] = manifest['images']['app']
    write_private(ENV_FILE, serialize_env(values))
    write_image_override(manifest['images']['db'], mailer_paused=True)
    current = stack()
    try:
        current.run('up', '-d', '--wait', '--no-build', '--pull', 'never', 'db')
        tables = current.run('exec', '-T', 'db', 'psql', '-U', 'openclubmanager', '-d', 'openclubmanager', '-Atc', "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
        if tables.strip() != b'0': raise ops.OperationError('Restore-Zieldatenbank ist nicht leer.')
        with tempfile.TemporaryFile() as errors:
            decrypt = subprocess.Popen(['age', '-d', '-i', str(args.identity), str(args.backup / 'database.dump.age')], stdout=subprocess.PIPE, stderr=errors)
            restore_process = None
            try:
                restore_process = subprocess.Popen(current.prefix + ['exec', '-T', 'db', 'pg_restore', '--exit-on-error', '--single-transaction', '--no-owner', '--no-acl', '-U', 'openclubmanager', '-d', 'openclubmanager'], env=current.environment, cwd=ROOT, stdin=decrypt.stdout, stdout=errors, stderr=errors)
                decrypt.stdout.close()
                restored, decrypted = restore_process.wait(), decrypt.wait()
                if restored or decrypted: raise ops.OperationError('Datenbank konnte nicht vollständig wiederhergestellt werden.')
            finally:
                for process in (restore_process, decrypt):
                    if process is not None and process.poll() is None: process.terminate(); process.wait()
        current.run('up', '-d', '--wait', '--no-build', '--pull', 'never')
        current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
        state = {'format': 1, 'backup_directory': str(ROOT / 'backups/production'), 'recipient': run(['age-keygen', '-y', str(args.identity)], 'Backup-Empfänger konnte nicht bestimmt werden.').decode().strip(), 'timer_enabled': False, 'restored': True, 'mailer_paused': True}
        ops.write_json(STATE_FILE, state)
        ops.backup(current, Path(state['backup_directory']), state['recipient'])
        print('Wiederherstellung abgeschlossen. DNS auf diesen Server umstellen. E-Mail-Worker bleibt pausiert: Warteschlange mit SMTP-Nachweisen abgleichen, dann ./ocm resume-mailer, ./ocm check und ./ocm schedule ausführen.')
    except (ops.OperationError, OSError, KeyboardInterrupt):
        current.run('stop')
        raise ops.OperationError('Wiederherstellung fehlgeschlagen. Ziel wurde gestoppt; Backup bleibt erhalten. Für einen neuen Versuch einen neuen Server verwenden.') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description='OpenClubManager einfach installieren und betreiben.')
    commands = parser.add_subparsers(dest='command', required=True)
    installer = commands.add_parser('install', help='Geführte Einrichtung oder unterbrochene Einrichtung fortsetzen')
    installer.add_argument('--image', help='Veröffentlichtes Release-Image mit @sha256:…')
    commands.add_parser('status', help='Dienste, HTTPS und Backup prüfen')
    commands.add_parser('check', help='Vollständige Produktionsabnahme prüfen')
    commands.add_parser('setup-link', help='Abgelaufenen Einrichtungslink ersetzen (nur vor Ersteinrichtung)')
    commands.add_parser('backup', help='Verschlüsseltes Backup erstellen')
    commands.add_parser('schedule', help='Täglichen Backup-Timer auf Linux aktivieren')
    commands.add_parser('resume-mailer', help='Nach Restore und Versandabgleich den E-Mail-Worker freigeben')
    smtp = commands.add_parser('smtp-test', help='Ausdrücklich eine Test-E-Mail an dein eigenes Postfach senden')
    smtp.add_argument('--to', required=True)
    updater = commands.add_parser('update', help='Nach Backup und Restore-Test ein Release-Image einspielen')
    updater.add_argument('--image', required=True)
    updater.add_argument('--identity', type=Path)
    for name in ('restore', 'restore-check'):
        restorer = commands.add_parser(name, help='Auf neuem Server wiederherstellen' if name == 'restore' else 'Backup in getrennten Testressourcen prüfen')
        restorer.add_argument('--backup', type=Path, required=True)
        restorer.add_argument('--identity', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        with operation_lock():
            if args.command == 'install': install(args)
            else:
                prerequisites(backup_tools=args.command not in ('status', 'check', 'setup-link', 'smtp-test'))
                if args.command == 'restore': restore(args)
                elif args.command == 'restore-check': ops.restore_check(args.backup, args.identity, ROOT / 'ops/reports/restore.json')
                elif args.command == 'update': update(args)
                else:
                    state = read_state()
                    current = stack()
                    if args.command == 'backup': ops.backup(current, Path(state['backup_directory']), state['recipient'])
                    elif args.command == 'schedule': schedule(state)
                    elif args.command == 'setup-link': setup_link(current, state)
                    elif args.command == 'resume-mailer': resume_mailer(current, state)
                    elif args.command == 'smtp-test':
                        current.run('exec', '-T', 'app', 'python', 'manage.py', 'test_smtp', '--to', args.to)
                        print('SMTP-Server hat die Testnachricht angenommen. Empfang im Postfach prüfen.')
                    else:
                        current.verify_runtime_secrets()
                        ops.health(current, Path(state['backup_directory']), 36, mailer_paused=state.get('mailer_paused', False))
                        if state.get('mailer_paused'):
                            print('E-Mail-Worker nach Restore bewusst pausiert. Nach Versandabgleich: ./ocm resume-mailer')
                            if args.command == 'check': raise ops.OperationError('Für die vollständige Abnahme den E-Mail-Worker nach Versandabgleich freigeben.')
                        print(f'Dienste, HTTPS und Backup sind gesund: https://{current.values["CLUB_DOMAIN"]}')
                        print('Täglicher Backup-Timer: ' + ('eingerichtet' if state.get('timer_enabled') else 'noch nicht eingerichtet'))
                        if args.command == 'check':
                            current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
                            # Reuse production.py's full restore-report validation.
                            result = ops.main(['--env-file', str(ENV_FILE), 'check', '--backup-dir', state['backup_directory']])
                            if result: raise ops.OperationError('Produktionsabnahme noch unvollständig. Hinweise oben prüfen.')
    except (ops.OperationError, OSError, EOFError, KeyboardInterrupt) as error:
        print(str(error) if isinstance(error, ops.OperationError) else 'Vorgang abgebrochen oder Werkzeug/Datei nicht verfügbar. Status und Konfiguration prüfen; eine unterbrochene Einrichtung lässt sich mit ./ocm install fortsetzen.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
