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
from config.cli_i18n import _, configure_argparse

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
            print(_('Bitte einen Wert eingeben.'))
            continue
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            print(_('Bitte einen einzeiligen Wert ohne Steuerzeichen eingeben.'))
            continue
        return value if secret else value.strip()


def yes(label, default=True):
    yes_label, no_label = _('Ja'), _('Nein')
    while True:
        answer = prompt(f'{label} ({yes_label}/{no_label})', yes_label if default else no_label).casefold()
        if answer in (yes_label.casefold(), 'j', 'ja', 'y', 'yes'):
            return True
        if answer in (no_label.casefold(), 'n', 'nein', 'no'):
            return False


def serialize_env(values):
    lines = []
    for key, value in values.items():
        if key not in ops.KEYS or any(char in str(value) for char in ('\n', '\r', '\0')):
            raise ops.OperationError(_('Ungültiger Konfigurationseintrag.'))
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
            raise ops.OperationError(_('Eine Installation, Sicherung oder Aktualisierung läuft bereits.')) from None
        yield


def prerequisites(*, backup_tools=True):
    if sys.version_info < (3, 9):
        raise ops.OperationError(_('Python 3.9 oder neuer ist erforderlich.'))
    names = ('docker', 'age', 'age-keygen') if backup_tools else ('docker',)
    for name in names:
        if not shutil.which(name):
            hint = _('Docker mit Compose installieren: %(url)s') % {'url': 'https://docs.docker.com/engine/install/'} if name == 'docker' else _('age installieren, z. B. auf Debian/Ubuntu: %(command)s') % {'command': 'sudo apt install age'}
            raise ops.OperationError(_('%(name)s fehlt. %(hint)s') % {'name': name, 'hint': hint})
    version = run(['docker', 'compose', 'version', '--short'], _('Docker Compose fehlt. Compose 2.24.4 oder neuer installieren.')).decode().strip()
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?', version)
    if not match or tuple(map(int, match.groups())) < (2, 24, 4):
        raise ops.OperationError(_('Docker Compose 2.24.4 oder neuer ist erforderlich.'))
    run(['docker', 'info', '--format', '{{.ServerVersion}}'], _('Docker ist nicht erreichbar. Docker starten und Zugriffsrechte des Benutzers prüfen.'))


def read_state():
    try:
        info = STATE_FILE.lstat()
        if STATE_FILE.is_symlink() or info.st_mode & 0o077 or info.st_uid != os.getuid(): raise ValueError
        state = json.loads(STATE_FILE.read_text())
        if state['format'] != 1 or not Path(state['backup_directory']).is_absolute(): raise ValueError
        if not re.fullmatch(r'age1[a-z0-9]+', state['recipient']): raise ValueError
        return state
    except (OSError, ValueError, KeyError, TypeError):
        raise ops.OperationError(_('Einrichtung fehlt oder ist ungültig. %(install_command)s ausführen.') % {'install_command': './ocm install'}) from None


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
    directory = private_path(_('Verzeichnis für tägliche Backups (auch ein eingebundenes Sicherungslaufwerk möglich)'), ROOT / 'backups/production')
    if yes(_('Hast du bereits einen öffentlichen age-Backup-Schlüssel?'), default=False):
        while True:
            recipient = prompt(_('Öffentlicher Schlüssel (age1…)'))
            if re.fullmatch(r'age1[a-z0-9]+', recipient):
                result = subprocess.run(['age', '-r', recipient], input=b'OCM key check', capture_output=True)
                if result.returncode == 0: break
            print(_('Der öffentliche age-Schlüssel ist ungültig.'))
    else:
        print(_('Der Wiederherstellungsschlüssel gehört anschließend auf ein getrenntes Gerät.'))
        folder = private_path(_('Verzeichnis für das Wiederherstellungspaket (Dateien werden nicht überschrieben)'), ROOT / 'secrets/recovery')
        identity = folder / 'recovery.key'
        if identity.exists() or identity.is_symlink():
            info = identity.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ops.OperationError(_('Vorhandener Wiederherstellungsschlüssel ist nicht ausreichend geschützt. Keine Datei verändert.'))
            print(_('Vorhandener Wiederherstellungsschlüssel wird weiterverwendet.'))
        else:
            run(['age-keygen', '-o', str(identity)], _('Wiederherstellungsschlüssel konnte nicht erzeugt werden.'))
            identity.chmod(0o600)
        recipient = run(['age-keygen', '-y', str(identity)], _('Öffentlicher Schlüssel konnte nicht gelesen werden.')).decode().strip()
        if not (folder / 'ANLEITUNG.txt').exists():
            write_private(folder / 'ANLEITUNG.txt', _('OpenClubManager Wiederherstellung\n\nDieses gesamte Verzeichnis auf ein getrenntes Gerät kopieren und dort geschützt aufbewahren.\nDen privaten Schlüssel anschließend vom Produktionsserver entfernen.\nOhne %(key_file)s lassen sich Backups nicht entschlüsseln.\n\nVollständige Backupordner ebenfalls auf ein getrenntes Gerät kopieren.\nIm Projektverzeichnis: %(check_command)s\nBei Verlust des Servers auf einer neuen Installation: %(restore_command)s\nSiehe %(install_doc)s und %(production_doc)s.\n') % {'check_command': './ocm restore-check --backup BACKUPORDNER --identity recovery.key', 'restore_command': './ocm restore --backup BACKUPORDNER --identity recovery.key', 'install_doc': 'docs/INSTALLATION.md', 'production_doc': 'docs/PRODUCTION.md', 'key_file': 'recovery.key'})
        print(_('Wiederherstellungspaket: %(folder)s\nÖffentlicher Backup-Empfänger: %(recipient)s\nJetzt getrennt sichern. Der private Schlüssel wird nicht in der Betriebskonfiguration gespeichert.') % {'folder': folder, 'recipient': recipient})
    return {'backup_directory': str(directory), 'recipient': recipient}


def collect_env(image=None):
    values = {'DJANGO_SECRET_KEY': secrets.token_urlsafe(64), 'POSTGRES_PASSWORD': secrets.token_urlsafe(32)}
    while True:
        values['CLUB_DOMAIN'] = prompt(_('Domain des Vereins (ohne %(scheme)s)') % {'scheme': 'https://'}).lower()
        values['EMAIL_HOST'] = prompt(_('SMTP-Server für E-Mail-Versand'))
        values['EMAIL_PORT'] = prompt(_('SMTP-Port'), '587')
        values['EMAIL_USE_SSL'] = '1' if yes(_('Verwendet dein Anbieter direktes TLS (üblicherweise Port 465)?'), values['EMAIL_PORT'] == '465') else '0'
        values['EMAIL_USE_TLS'] = '0' if values['EMAIL_USE_SSL'] == '1' else '1'
        values['EMAIL_HOST_USER'] = prompt(_('SMTP-Benutzer (leer bei autorisiertem Relay)'), optional=True)
        values['EMAIL_HOST_PASSWORD'] = prompt(_('SMTP-Passwort'), secret=True) if values['EMAIL_HOST_USER'] else ''
        values['DEFAULT_FROM_EMAIL'] = prompt(_('Absenderadresse'), f'noreply@{values["CLUB_DOMAIN"]}')
        if image: values['OCM_APP_IMAGE'] = image
        try:
            serialize_env(values)
            return values
        except ops.OperationError as error:
            print(_('%(error)s Bitte Angaben erneut prüfen.') % {'error': error})


def release_image(override):
    if override:
        image = override
    elif (ROOT / 'release.json').exists():
        try: image = json.loads((ROOT / 'release.json').read_text())['image']
        except (ValueError, KeyError): raise ops.OperationError(_('Release-Metadaten sind ungültig.')) from None
    else:
        return None
    if not isinstance(image, str) or not DIGEST_IMAGE.fullmatch(image):
        raise ops.OperationError(_('Ein festes Release-Image mit %(digest)s ist erforderlich.') % {'digest': '@sha256:…'})
    return image


def check_new_host(domain):
    try: socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ops.OperationError(_('Die Domain ist noch nicht im DNS erreichbar. DNS auf diesen Server einstellen und erneut starten.')) from None
    for port in (80, 443):
        with socket.socket() as listener:
            try: listener.bind(('0.0.0.0', port))
            except PermissionError: pass  # Docker publishes privileged ports as root.
            except OSError:
                raise ops.OperationError(_('Port %(port)s ist belegt. Den bestehenden Webserver prüfen, bevor du installierst.') % {'port': port}) from None
    if shutil.disk_usage(ROOT).free < 1024 ** 3:
        raise ops.OperationError(_('Weniger als 1 GiB freier Speicher. Platz für Images und Daten schaffen.'))


def account_details():
    while True:
        club = prompt(_('Vereinsname'))
        name = prompt(_('Dein Vorname'), _('Administration'))
        email = prompt(_('E-Mail des Administrationszugangs')).lower()
        if 1 <= len(club) <= 160 and 1 <= len(name) <= 80 and len(email) <= 150 and re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', email):
            return {'club': club, 'name': name, 'email': email}
        print(_('Bitte eine gültige E-Mail und kürzere Namen eingeben.'))


def setup_link(current, state):
    if installation_complete(current) or not all(key in state for key in ('email', 'club', 'name')):
        raise ops.OperationError(_('Installation ist bereits eingerichtet. Es wird kein neuer Einrichtungszugang erstellt.'))
    link = current.run('exec', '-T', 'app', 'python', 'manage.py', 'prepare_installation', '--email', state['email'], '--club', state['club'], '--name', state['name']).decode().strip()
    print(_('Öffne diesen einmaligen Link innerhalb einer Stunde:\n\n%(link)s\n\nWähle dein Passwort und aktiviere die Zwei-Faktor-Anmeldung. Danach: %(check_command)s') % {'link': link, 'check_command': './ocm check'})


def installation_complete(current):
    output = current.run('exec', '-T', 'app', 'python', 'manage.py', 'installation_status')
    try: return json.loads(output)['completed']
    except (ValueError, KeyError): raise ops.OperationError(_('Einrichtungsstatus konnte nicht gelesen werden.')) from None


def install(args):
    if not sys.stdin.isatty():
        raise ops.OperationError(_('Der Assistent benötigt ein interaktives Terminal. %(command)s direkt ausführen.') % {'command': 'sh install.sh'})
    prerequisites()
    print(_('OpenClubManager einrichten\nBenötigt: Domain mit DNS auf diesen Server und extern erreichbare Ports 80/443.'))
    state = read_state() if STATE_FILE.exists() else None
    image = release_image(args.image)
    if ENV_FILE.exists() or ENV_FILE.is_symlink():
        ops.read_env(ENV_FILE)
        print(_('Vorhandene Produktionskonfiguration wird weiterverwendet.'))
    else:
        if state:
            raise ops.OperationError(_('Produktionskonfiguration fehlt bei vorhandener Einrichtung. Aus Backup wiederherstellen; keine neuen Schlüssel erzeugt.'))
        existing = run(['docker', 'volume', 'ls', '-q', '--filter', f'name=^{PROJECT}_postgres_data$'], _('Docker-Volumes konnten nicht geprüft werden.'))
        if existing.strip():
            raise ops.OperationError(_('Produktionsdaten sind bereits vorhanden, aber die Konfiguration fehlt. %(restore_command)s auf einem neuen Server verwenden.') % {'restore_command': './ocm restore'})
        values = collect_env(image)
        check_new_host(values['CLUB_DOMAIN'])
        write_private(ENV_FILE, serialize_env(values))
    if state is None:
        state = {'format': 1, **account_details(), **backup_configuration(), 'timer_enabled': False}
        ops.write_json(STATE_FILE, state)
    current = stack()
    if image and current.values['OCM_APP_IMAGE'] != image:
        raise ops.OperationError(_('Die vorhandene Installation verwendet ein anderes Image. Für einen Versionswechsel %(update_command)s verwenden.') % {'update_command': './ocm update'})
    if current.values['OCM_APP_IMAGE'].startswith('sha256:'):
        current.run('up', '-d', '--wait', '--no-build', '--pull', 'never', '--wait-timeout', '240')
    elif DIGEST_IMAGE.fullmatch(current.values['OCM_APP_IMAGE']):
        print(_('Release-Images herunterladen und Dienste starten …'))
        current.run('pull')
        current.run('up', '-d', '--wait', '--no-build', '--wait-timeout', '240')
    else:
        print(_('Quellcode-Installation: Anwendung einmalig bauen und Dienste starten …'))
        current.run('up', '--build', '-d', '--wait', '--wait-timeout', '600')
    current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production', '--configuration-only')
    print(_('Öffentliches HTTPS prüfen …'))
    ops.check_https(current.values['CLUB_DOMAIN'])
    snapshot = ops.backup(current, Path(state['backup_directory']), state['recipient'])
    print(_('Erste verschlüsselte Sicherung erstellt: %(snapshot)s') % {'snapshot': snapshot})
    if not state['timer_enabled']:
        if sys.platform == 'linux' and shutil.which('systemctl'):
            if yes(_('Tägliche Sicherung um 03:15 Uhr automatisch einrichten (benötigt sudo)?')):
                schedule(state)
        else:
            print(_('Automatische Sicherung noch nicht aktiviert. Unter Linux: %(schedule_command)s; sonst %(backup_command)s in der Aufgabenplanung eintragen.') % {'schedule_command': './ocm schedule', 'backup_command': './ocm backup'})
    if installation_complete(current):
        print(_('Die Installation ist bereits eingerichtet: %(scheme)s%(domain)s\nMit %(check_command)s prüfen.') % {'domain': current.values['CLUB_DOMAIN'], 'check_command': './ocm check', 'scheme': 'https://'})
    else:
        setup_link(current, state)


def unit_quote(value, *, executable=False):
    value = str(value)
    if any(ord(char) < 32 for char in value): raise ops.OperationError(_('Ungültiger Pfad für Aufgabenplanung.'))
    value = value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%')
    if executable: value = value.replace('$', '$$')
    return '"' + value + '"'


def schedule(state):
    if sys.platform != 'linux' or not shutil.which('systemctl'):
        raise ops.OperationError(_('Automatische Planung benötigt Linux mit systemd. %(backup_command)s in der Aufgabenplanung dieses Systems eintragen.') % {'backup_command': './ocm backup'})
    user = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', user): raise ops.OperationError(_('Betriebsbenutzer kann nicht in systemd verwendet werden.'))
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
            raise ops.OperationError(_('Ein anderer OpenClubManager-Backupdienst ist bereits installiert. Bestehende Aufgabenplanung prüfen; sie wird nicht überschrieben.'))
    folder = ROOT / '.ocm/systemd'
    ops.private_directory(folder)
    for name, content in (('openclubmanager-backup.service', service), ('openclubmanager-backup.timer', timer)):
        path = folder / name
        # Generated files contain no secrets, but only the operator may edit them.
        path.write_text(content); path.chmod(0o600)
    prefix = [] if os.geteuid() == 0 else ['sudo']
    for name in ('openclubmanager-backup.service', 'openclubmanager-backup.timer'):
        run(prefix + ['install', '-m', '644', str(folder / name), '/etc/systemd/system/' + name], _('Backup-Timer konnte nicht installiert werden.'), capture=False)
    run(prefix + ['systemctl', 'daemon-reload'], _('systemd konnte nicht neu geladen werden.'), capture=False)
    run(prefix + ['systemctl', 'enable', '--now', 'openclubmanager-backup.timer'], _('Backup-Timer konnte nicht aktiviert werden.'), capture=False)
    state['timer_enabled'] = True
    ops.write_json(STATE_FILE, state)
    print(_('Tägliche Sicherung aktiviert. Vollständige Backupordner zusätzlich auf getrennten Speicher kopieren.'))


def update(args):
    image = release_image(args.image)
    state = read_state()
    current = stack()
    if current.values['OCM_APP_IMAGE'] == image:
        print(_('Dieses Release-Image ist bereits eingestellt. %(check_command)s prüft den Betrieb.') % {'check_command': './ocm check'})
        return
    current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
    print(_('Backup und Wiederherstellung vor der Aktualisierung prüfen …'))
    snapshot = ops.backup(current, Path(state['backup_directory']), state['recipient'])
    identity = args.identity or Path(prompt(_('Pfad zum privaten Wiederherstellungsschlüssel auf getrenntem/eingebundenem Speicher'))).expanduser()
    ops.restore_check(snapshot, identity, ROOT / 'ops/reports/restore.json')
    # Pull first. Download failure must not change the active configuration.
    run(['docker', 'pull', image], _('Release-Image konnte nicht geladen werden. Die laufende Installation bleibt erhalten.'))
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
        raise ops.OperationError(_('Update nach Beginn fehlgeschlagen. Backup: %(snapshot)s. Vorherige Konfiguration: %(config)s. Wegen möglicher Migrationen mit %(restore_command)s auf einer neuen Installation wiederherstellen.') % {'snapshot': snapshot, 'restore_command': './ocm restore', 'config': '.ocm/previous.env'}) from None
    print(_('Update abgeschlossen. HTTPS, MFA und Daten geprüft.'))


def decrypt_config(backup, identity):
    info = identity.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077: raise ops.OperationError(_('Wiederherstellungsschlüssel muss eine reguläre geschützte Datei mit Rechten 600 sein.'))
    raw = run(['age', '-d', '-i', str(identity), str(backup / 'config.env.age')], _('Backup-Konfiguration konnte nicht entschlüsselt werden.'))
    if len(raw) > 65536: raise ops.OperationError(_('Backup-Konfiguration ist zu groß.'))
    try: text = raw.decode()
    except UnicodeError: raise ops.OperationError(_('Backup-Konfiguration ist ungültig.')) from None
    return ops.parse_env(text)


def write_image_override(database_image, *, mailer_paused=False):
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', database_image): raise ops.OperationError(_('Ungültiges Datenbank-Image.'))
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
        print(_('E-Mail-Worker ist bereits freigegeben.'))
        return
    print(_('Ein älteres Backup kann bereits versandte Rechnungen erneut als vorgemerkt enthalten. Zuerst die Warteschlange mit SMTP-Versandnachweisen abgleichen; siehe %(doc)s.') % {'doc': 'docs/INVOICE_EMAIL.md'})
    if not yes(_('Warteschlange geprüft und E-Mail-Worker jetzt freigeben?'), default=False):
        return
    write_image_override(current.container_images()['db'])
    candidate = stack()
    candidate.run('up', '-d', '--wait', '--no-build', '--pull', 'never', 'mailer')
    state['mailer_paused'] = False
    ops.write_json(STATE_FILE, state)
    print(_('E-Mail-Worker freigegeben.'))


def restore(args):
    if ENV_FILE.exists() or ENV_FILE.is_symlink() or STATE_FILE.exists():
        raise ops.OperationError(_('Restore benötigt ein neues Installationsverzeichnis ohne Konfiguration. Bestehende Installation wird nicht überschrieben.'))
    manifest = ops.load_manifest(args.backup)
    existing = run(['docker', 'volume', 'ls', '-q', '--filter', f'name=^{PROJECT}_postgres_data$'], _('Docker-Volumes konnten nicht geprüft werden.'))
    if existing.strip(): raise ops.OperationError(_('Produktionsvolume existiert bereits. Wiederherstellung auf einem neuen Server durchführen.'))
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
        if tables.strip() != b'0': raise ops.OperationError(_('Restore-Zieldatenbank ist nicht leer.'))
        with tempfile.TemporaryFile() as errors:
            decrypt = subprocess.Popen(['age', '-d', '-i', str(args.identity), str(args.backup / 'database.dump.age')], stdout=subprocess.PIPE, stderr=errors)
            restore_process = None
            try:
                restore_process = subprocess.Popen(current.prefix + ['exec', '-T', 'db', 'pg_restore', '--exit-on-error', '--single-transaction', '--no-owner', '--no-acl', '-U', 'openclubmanager', '-d', 'openclubmanager'], env=current.environment, cwd=ROOT, stdin=decrypt.stdout, stdout=errors, stderr=errors)
                decrypt.stdout.close()
                restored, decrypted = restore_process.wait(), decrypt.wait()
                if restored or decrypted: raise ops.OperationError(_('Datenbank konnte nicht vollständig wiederhergestellt werden.'))
            finally:
                for process in (restore_process, decrypt):
                    if process is not None and process.poll() is None: process.terminate(); process.wait()
        current.run('up', '-d', '--wait', '--no-build', '--pull', 'never')
        current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
        state = {'format': 1, 'backup_directory': str(ROOT / 'backups/production'), 'recipient': run(['age-keygen', '-y', str(args.identity)], _('Backup-Empfänger konnte nicht bestimmt werden.')).decode().strip(), 'timer_enabled': False, 'restored': True, 'mailer_paused': True}
        ops.write_json(STATE_FILE, state)
        ops.backup(current, Path(state['backup_directory']), state['recipient'])
        print(_('Wiederherstellung abgeschlossen. DNS auf diesen Server umstellen. E-Mail-Worker bleibt pausiert: Warteschlange mit SMTP-Nachweisen abgleichen, dann %(mailer_command)s, %(check_command)s und %(schedule_command)s ausführen.') % {'mailer_command': './ocm resume-mailer', 'check_command': './ocm check', 'schedule_command': './ocm schedule'})
    except (ops.OperationError, OSError, KeyboardInterrupt):
        current.run('stop')
        raise ops.OperationError(_('Wiederherstellung fehlgeschlagen. Ziel wurde gestoppt; Backup bleibt erhalten. Für einen neuen Versuch einen neuen Server verwenden.')) from None


def main(argv=None):
    configure_argparse()
    parser = argparse.ArgumentParser(description=_('OpenClubManager einfach installieren und betreiben.'))
    commands = parser.add_subparsers(dest='command', required=True)
    installer = commands.add_parser('install', help=_('Geführte Einrichtung oder unterbrochene Einrichtung fortsetzen'))
    installer.add_argument('--image', help=_('Veröffentlichtes Release-Image mit %(digest)s') % {'digest': '@sha256:…'})
    commands.add_parser('status', help=_('Dienste, HTTPS und Backup prüfen'))
    commands.add_parser('check', help=_('Vollständige Produktionsabnahme prüfen'))
    commands.add_parser('setup-link', help=_('Abgelaufenen Einrichtungslink ersetzen (nur vor Ersteinrichtung)'))
    commands.add_parser('backup', help=_('Verschlüsseltes Backup erstellen'))
    commands.add_parser('schedule', help=_('Täglichen Backup-Timer auf Linux aktivieren'))
    commands.add_parser('resume-mailer', help=_('Nach Restore und Versandabgleich den E-Mail-Worker freigeben'))
    smtp = commands.add_parser('smtp-test', help=_('Ausdrücklich eine Test-E-Mail an dein eigenes Postfach senden'))
    smtp.add_argument('--to', required=True)
    updater = commands.add_parser('update', help=_('Nach Backup und Restore-Test ein Release-Image einspielen'))
    updater.add_argument('--image', required=True)
    updater.add_argument('--identity', type=Path)
    for name in ('restore', 'restore-check'):
        restorer = commands.add_parser(name, help=_('Auf neuem Server wiederherstellen') if name == 'restore' else _('Backup in getrennten Testressourcen prüfen'))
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
                        print(_('SMTP-Server hat die Testnachricht angenommen. Empfang im Postfach prüfen.'))
                    else:
                        current.verify_runtime_secrets()
                        ops.health(current, Path(state['backup_directory']), 36, mailer_paused=state.get('mailer_paused', False))
                        if state.get('mailer_paused'):
                            print(_('E-Mail-Worker nach Restore bewusst pausiert. Nach Versandabgleich: %(mailer_command)s') % {'mailer_command': './ocm resume-mailer'})
                            if args.command == 'check': raise ops.OperationError(_('Für die vollständige Abnahme den E-Mail-Worker nach Versandabgleich freigeben.'))
                        print(_('Dienste, HTTPS und Backup sind gesund: %(scheme)s%(domain)s') % {'domain': current.values['CLUB_DOMAIN'], 'scheme': 'https://'})
                        print(_('Täglicher Backup-Timer eingerichtet.') if state.get('timer_enabled') else _('Täglicher Backup-Timer noch nicht eingerichtet.'))
                        if args.command == 'check':
                            current.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
                            # Reuse production.py's full restore-report validation.
                            result = ops.main(['--env-file', str(ENV_FILE), 'check', '--backup-dir', state['backup_directory']])
                            if result: raise ops.OperationError(_('Produktionsabnahme noch unvollständig. Hinweise oben prüfen.'))
    except (ops.OperationError, OSError, EOFError, KeyboardInterrupt) as error:
        print(str(error) if isinstance(error, ops.OperationError) else _('Vorgang abgebrochen oder Werkzeug/Datei nicht verfügbar. Status und Konfiguration prüfen; eine unterbrochene Einrichtung lässt sich mit %(install_command)s fortsetzen.') % {'install_command': './ocm install'}, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
