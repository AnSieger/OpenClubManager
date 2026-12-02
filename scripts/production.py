#!/usr/bin/env python3
"""Production operations. Secrets are read privately, never sourced or printed."""
import argparse
import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from config.cli_i18n import _, configure_argparse

KEYS = {'CLUB_DOMAIN', 'DJANGO_SECRET_KEY', 'POSTGRES_PASSWORD', 'EMAIL_HOST', 'EMAIL_PORT',
    'EMAIL_HOST_USER', 'EMAIL_HOST_PASSWORD', 'EMAIL_USE_TLS', 'EMAIL_USE_SSL', 'DEFAULT_FROM_EMAIL', 'OCM_APP_IMAGE'}


class OperationError(Exception): pass


def decode_quoted_env(value):
    """Decode Compose double quotes without accepting variable expansion."""
    result = []
    escapes = {'\\': '\\', '"': '"', '$': '$', 'n': '\n', 'r': '\r', 't': '\t'}
    index = 0
    while index < len(value):
        char = value[index]
        if char == '$' or char == '"':
            raise OperationError(_('Variablenexpansion oder ungültige Anführungszeichen sind nicht erlaubt.'))
        if char == '\\':
            index += 1
            if index == len(value) or value[index] not in escapes:
                raise OperationError(_('Ungültige Escape-Sequenz in der Produktionsdatei.'))
            char = escapes[value[index]]
        result.append(char)
        index += 1
    return ''.join(result)


def parse_env(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'): continue
        key, separator, value = line.partition('=')
        key, value = key.strip(), value.strip()
        if not separator or key not in KEYS or key in values:
            raise OperationError(_('Konfiguration enthält unbekannte, doppelte oder ungültige Einträge.'))
        quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'")
        if quoted:
            value = value[1:-1].replace("\\'", "'") if value[0] == "'" else decode_quoted_env(value[1:-1])
        if ('$' in value and not quoted) or any(ord(char) < 32 for char in value):
            raise OperationError(_('Variablenexpansion und Steuerzeichen sind in der Produktionsdatei nicht erlaubt.'))
        values[key] = value
    domain = values.get('CLUB_DOMAIN', '').lower()
    if len(domain) > 253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', domain):
        raise OperationError(_('Eine gültige Domain ohne Protokoll, Port oder Pfad ist erforderlich.'))
    if domain.endswith(('.localhost', '.example.org', '.example.com', '.example.net')) or domain in ('example.org', 'example.com', 'example.net'):
        raise OperationError(_('Eine echte Betreiber-Domain statt einer Demo-/Beispieldomain ist erforderlich.'))
    for key, length in (('DJANGO_SECRET_KEY', 50), ('POSTGRES_PASSWORD', 24)):
        value = values.get(key, '')
        if len(value) < length or len(set(value)) < 12:
            raise OperationError(_('Zufällige Installationsschlüssel erforderlich; %(script)s verwenden.') % {'script': 'generate_env.py'})
    if values.get('EMAIL_HOST', '') in ('', 'localhost', '127.0.0.1'):
        raise OperationError(_('SMTP-Host ist noch nicht eingerichtet.'))
    try:
        port = int(values.get('EMAIL_PORT', '587'))
        if not 1 <= port <= 65535: raise ValueError
    except ValueError: raise OperationError(_('SMTP-Port ist ungültig.'))
    tls, direct = values.get('EMAIL_USE_TLS', '1'), values.get('EMAIL_USE_SSL', '0')
    if (tls, direct) not in (('1', '0'), ('0', '1')):
        raise OperationError(_('Genau eine SMTP-TLS-Variante aktivieren: STARTTLS oder SSL.'))
    from email.utils import parseaddr
    sender = parseaddr(values.get('DEFAULT_FROM_EMAIL', ''))[1]
    if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', sender) or sender.endswith('@localhost'):
        raise OperationError(_('Eine gültige SMTP-Absenderadresse ist erforderlich.'))
    if bool(values.get('EMAIL_HOST_USER')) != bool(values.get('EMAIL_HOST_PASSWORD')):
        raise OperationError(_('SMTP-Benutzer und Passwort müssen gemeinsam gesetzt sein.'))
    values['CLUB_DOMAIN'] = domain
    values.setdefault('OCM_APP_IMAGE', 'openclubmanager-prod-app:local')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./:@_-]*', values['OCM_APP_IMAGE']):
        raise OperationError(_('Ungültiger Container-Image-Verweis.'))
    return values


def read_env(path):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise OperationError(_('Produktionsdatei muss dem Benutzer gehören, regulär sein und Rechte 600 besitzen.'))
        if info.st_size > 65536: raise OperationError(_('Produktionsdatei ist zu groß.'))
        text = path.read_text()
    except (OSError, UnicodeError):
        raise OperationError(_('Produktionsdatei fehlt oder ist nicht lesbar. %(config)s separat erzeugen und ausfüllen.') % {'config': '.env.production'})
    return parse_env(text), text


def child_env(values):
    # The caller's COMPOSE_FILE, COMPOSE_PROJECT_NAME and shell secrets cannot override the file.
    result = {key: value for key, value in os.environ.items()
        if not key.startswith('COMPOSE_') and key not in KEYS and key not in ('DJANGO_DEBUG', 'REQUIRE_PRIVILEGED_MFA')}
    result.update(values)
    return result


def private_directory(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OperationError(_('Backup-/Berichtsverzeichnis muss dem Benutzer gehören und Rechte 700 besitzen.'))


def write_json(path, data):
    private_directory(path.parent)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.pending-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, indent=2); stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''): digest.update(chunk)
    return digest.hexdigest()


class Stack:
    def __init__(self, env_file, project, compose_file=ROOT / 'compose.yaml'):
        if not re.fullmatch(r'openclubmanager-prod(?:-[a-z0-9-]+)?', project):
            raise OperationError(_('Für Produktion einen eigenen Projektnamen %(project)s verwenden.') % {'project': 'openclubmanager-prod[-NAME]'})
        self.project, self.env_file = project, env_file.absolute()
        self.values, self.raw = read_env(self.env_file)
        self.environment = child_env(self.values)
        self.prefix = ['docker', 'compose', '--env-file', str(self.env_file), '-p', project, '-f', str(compose_file)]

    def run(self, *args, capture=True, input=None):
        result = subprocess.run(self.prefix + list(args), env=self.environment, cwd=ROOT,
            input=input, stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
        if result.returncode: raise OperationError(_('Docker-Operation %(command)s fehlgeschlagen. Details auf dem Server prüfen; keine Konfigurationswerte werden ausgegeben.') % {'command': args[0]})
        return result.stdout

    def preflight(self):
        try: config = json.loads(self.run('config', '--format', 'json'))
        except (ValueError, KeyError): raise OperationError(_('Docker-Compose-Konfiguration ist ungültig.'))
        services = config.get('services', {})
        if set(services) != {'db', 'app', 'mailer', 'proxy'}: raise OperationError(_('Unerwartete Produktionsdienste.'))
        app, db = services['app'], services['db']
        environment = app.get('environment', {})
        if str(environment.get('DJANGO_DEBUG')) != '0' or str(environment.get('REQUIRE_PRIVILEGED_MFA')) != '1':
            raise OperationError(_('Debugmodus oder MFA-Pflicht unsicher konfiguriert.'))
        if environment.get('DJANGO_SECRET_KEY') != self.values['DJANGO_SECRET_KEY'] or environment.get('POSTGRES_PASSWORD') != self.values['POSTGRES_PASSWORD']:
            raise OperationError(_('Docker-Konfiguration verwendet andere Installationsschlüssel.'))
        if environment.get('CSRF_TRUSTED_ORIGINS') != 'https://' + self.values['CLUB_DOMAIN']:
            raise OperationError(_('HTTPS-/Domain-Konfiguration stimmt nicht überein.'))
        if app.get('ports') or db.get('ports') or not app.get('read_only') or 'ALL' not in app.get('cap_drop', []):
            raise OperationError(_('App-/Datenbankisolation oder Containerrechte sind unsicher.'))
        mailer = services['mailer']
        if (mailer.get('ports') or not mailer.get('read_only') or 'ALL' not in mailer.get('cap_drop', [])
                or mailer.get('environment') != environment or mailer.get('image') != app.get('image')
                or mailer.get('command') != ['python','manage.py','send_invoice_emails','--watch']):
            raise OperationError(_('E-Mail-Worker ist unsicher oder abweichend konfiguriert.'))
        database_environment = db.get('environment', {})
        if database_environment.get('POSTGRES_USER') != 'openclubmanager_bootstrap' or database_environment.get('OCM_DEV_DATABASE', '0') != '0':
            raise OperationError(_('Produktionsdatenbank darf nicht mit der Demo-/Anwendungsrolle initialisiert werden.'))
        if database_environment.get('POSTGRES_INITDB_ARGS') != '--auth-host=scram-sha-256 --auth-local=trust':
            raise OperationError(_('PostgreSQL-Netzwerkanmeldung muss SCRAM verlangen.'))
        if any(value.get('external') for value in config.get('volumes', {}).values()):
            raise OperationError(_('Produktionsvolumes dürfen keine externen Demo-Volumes verwenden.'))
        return config

    def container_images(self):
        images = {}
        for service in ('app', 'db'):
            container = self.run('ps', '-q', service).decode().strip()
            if not container: raise OperationError(_('App und Datenbank müssen für ein Backup laufen.'))
            result = subprocess.run(['docker', 'inspect', '--format', '{{.Image}}', container], capture_output=True)
            image = result.stdout.decode().strip()
            if result.returncode or not re.fullmatch(r'sha256:[a-f0-9]{64}', image): raise OperationError(_('Container-Image konnte nicht bestimmt werden.'))
            images[service] = image
        return images

    def image_references(self, images):
        """Registry digests allow recovery on a replacement host of the same architecture."""
        references = {}
        for service, image in images.items():
            result = subprocess.run(['docker', 'image', 'inspect', '--format', '{{json .RepoDigests}}', image], capture_output=True)
            try:
                digests = json.loads(result.stdout)
                reference = digests[0] if digests else image
                if result.returncode or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./:_-]*@sha256:[a-f0-9]{64}|sha256:[a-f0-9]{64}', reference): raise ValueError
            except (ValueError, TypeError, IndexError):
                raise OperationError(_('Release-Image-Verweise konnten nicht bestimmt werden.'))
            references[service] = reference
        return references

    def verify_runtime_secrets(self):
        code = b"import os,hashlib,json; print(json.dumps({key:hashlib.sha256(os.environ[key].encode()).hexdigest() for key in ('DJANGO_SECRET_KEY','POSTGRES_PASSWORD')}))"
        try: actual = json.loads(self.run('exec', '-T', 'app', 'python', input=code))
        except (ValueError, KeyError): raise OperationError(_('Laufende Installationskonfiguration konnte nicht geprüft werden.'))
        expected = {key: hashlib.sha256(self.values[key].encode()).hexdigest() for key in ('DJANGO_SECRET_KEY', 'POSTGRES_PASSWORD')}
        if actual != expected:
            raise OperationError(_('Laufender Container und Produktionsdatei verwenden unterschiedliche Schlüssel. Kein verwendbares Backup möglich.'))


def backup(stack, directory, recipient):
    if not shutil.which('age'): raise OperationError(_('age ist auf dem Host erforderlich.'))
    if not recipient.startswith('age1') or not re.fullmatch(r'age1[a-z0-9]+', recipient):
        raise OperationError(_('Einen öffentlichen age-Empfängerschlüssel angeben.'))
    stack.preflight()
    images = stack.container_images()
    stack.verify_runtime_secrets()
    private_directory(directory)
    destination = Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'), dir=directory))
    dump = encrypt = None
    try:
        # A custom pg_dump streams directly to age. Never write a plaintext dump.
        with tempfile.TemporaryFile() as dump_errors, tempfile.TemporaryFile() as age_errors:
            dump = subprocess.Popen(stack.prefix + ['exec', '-T', 'db', 'pg_dump', '--format=custom', '--no-owner', '--no-acl', '-U', 'openclubmanager', 'openclubmanager'],
                env=stack.environment, cwd=ROOT, stdout=subprocess.PIPE, stderr=dump_errors)
            database = destination / 'database.dump.age'
            encrypt = subprocess.Popen(['age', '-r', recipient, '-o', str(database)], stdin=dump.stdout, stderr=age_errors)
            dump.stdout.close()
            encryption_status, dump_status = encrypt.wait(), dump.wait()
            if encryption_status or dump_status: raise OperationError(_('Verschlüsseltes Datenbankbackup fehlgeschlagen.'))
        result = subprocess.run(['age', '-r', recipient, '-o', str(destination / 'config.env.age')], input=stack.raw.encode(), capture_output=True)
        if result.returncode: raise OperationError(_('Verschlüsselung der Installationskonfiguration fehlgeschlagen.'))
        for name in ('database.dump.age', 'config.env.age'): (destination / name).chmod(0o600)
        manifest = {'format': 1, 'created_at': datetime.now(timezone.utc).isoformat(), 'project': stack.project,
            'images': images, 'image_references': stack.image_references(images),
            'files': {name: sha256(destination / name) for name in ('database.dump.age', 'config.env.age')}}
        write_json(destination / 'manifest.json', manifest)
        print(_('Verschlüsseltes Backup vollständig: %(destination)s') % {'destination': destination})
        return destination
    except BaseException:
        for process in (encrypt, dump):
            if process is not None and process.poll() is None: process.terminate(); process.wait()
        shutil.rmtree(destination)
        raise


def load_manifest(directory):
    try:
        manifest = json.loads((directory / 'manifest.json').read_text())
        expected = {'database.dump.age', 'config.env.age'}
        if manifest['format'] != 1 or set(manifest['files']) != expected or set(manifest['images']) != {'app', 'db'}: raise ValueError
        if any(not re.fullmatch(r'sha256:[a-f0-9]{64}', value) for value in manifest['images'].values()): raise ValueError
        if 'image_references' in manifest:
            references = manifest['image_references']
            if set(references) != {'app', 'db'} or any(not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./:_-]*@sha256:[a-f0-9]{64}|sha256:[a-f0-9]{64}', value) for value in references.values()): raise ValueError
        for name, digest in manifest['files'].items():
            path = directory / name
            if path.is_symlink() or not path.is_file() or sha256(path) != digest: raise ValueError
        return manifest
    except (KeyError, ValueError, OSError, TypeError): raise OperationError(_('Backup ist unvollständig oder seine Prüfsummen stimmen nicht.'))


def ensure_backup_images(manifest):
    for service, image in manifest['images'].items():
        result = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', image], capture_output=True)
        if result.returncode:
            reference = manifest.get('image_references', {}).get(service, image)
            if reference.startswith('sha256:'):
                raise OperationError(_('Ein lokal gebautes Backup-Image fehlt. Gesicherte Images mit %(command)s importieren.') % {'command': 'docker load'})
            result = subprocess.run(['docker', 'pull', reference], capture_output=True)
            if result.returncode: raise OperationError(_('Ein Backup-Image konnte nicht heruntergeladen werden.'))
            result = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', reference], capture_output=True)
        if result.returncode or result.stdout.decode().strip() != image:
            raise OperationError(_('Backup-Image stimmt nicht überein. Gleiche Serverarchitektur und gesicherte Images verwenden.'))


def restore_check(directory, identity, report):
    if not shutil.which('age'): raise OperationError(_('age ist auf dem Host erforderlich.'))
    manifest = load_manifest(directory)
    ensure_backup_images(manifest)
    identity_info = identity.lstat()
    if not stat.S_ISREG(identity_info.st_mode) or identity_info.st_mode & 0o077:
        raise OperationError(_('Privaten age-Schlüssel mit Rechten 600 bereitstellen.'))
    # Always a new project, no ports and no proxy. No production target can be selected.
    project = 'openclubmanager-restore-' + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix='ocm-restore-') as temporary:
        with tempfile.TemporaryFile() as errors:
            decrypt_config = subprocess.Popen(['age', '-d', '-i', str(identity), str(directory / 'config.env.age')], stdout=subprocess.PIPE, stderr=errors)
            try:
                decrypted = decrypt_config.stdout.read(65537)
                if len(decrypted) > 65536: raise OperationError(_('Backupkonfiguration ist zu groß.'))
                if decrypt_config.wait(): raise OperationError(_('Backupkonfiguration lässt sich nicht entschlüsseln.'))
            finally:
                decrypt_config.stdout.close()
                if decrypt_config.poll() is None: decrypt_config.terminate(); decrypt_config.wait()
        env_file = Path(temporary) / 'config.env'; env_file.write_bytes(decrypted); env_file.chmod(0o600)
        values, _raw_config = read_env(env_file)
        environment = child_env(values)
        environment.update(OCM_RESTORE_APP_IMAGE=manifest['images']['app'], OCM_RESTORE_DB_IMAGE=manifest['images']['db'])
        prefix = ['docker', 'compose', '--env-file', str(env_file), '-p', project, '-f', str(ROOT / 'ops/compose.restore.yaml')]
        def run(*args, input=None):
            result = subprocess.run(prefix + list(args), env=environment, cwd=ROOT, input=input, capture_output=True)
            if result.returncode: raise OperationError(_('Wiederherstellungsprüfung fehlgeschlagen: %(command)s.') % {'command': args[0]})
            return result.stdout
        started = False
        try:
            if run('ps', '-aq').strip(): raise OperationError(_('Prüfprojekt ist wider Erwarten bereits belegt.'))
            started = True
            run('up', '-d', '--wait', 'db')
            tables = run('exec', '-T', 'db', 'psql', '-U', 'openclubmanager', '-d', 'openclubmanager', '-Atc', "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
            if tables.strip() != b'0': raise OperationError(_('Wiederherstellungsziel ist nicht leer.'))
            with tempfile.TemporaryFile() as errors:
                decrypt = subprocess.Popen(['age', '-d', '-i', str(identity), str(directory / 'database.dump.age')], stdout=subprocess.PIPE, stderr=errors)
                try:
                    restore = subprocess.Popen(prefix + ['exec', '-T', 'db', 'pg_restore', '--exit-on-error', '--single-transaction', '--no-owner', '--no-acl', '-U', 'openclubmanager', '-d', 'openclubmanager'],
                        env=environment, cwd=ROOT, stdin=decrypt.stdout, stdout=errors, stderr=errors)
                    decrypt.stdout.close()
                    restore_status, decrypt_status = restore.wait(), decrypt.wait()
                    if restore_status or decrypt_status: raise OperationError(_('Datenbankwiederherstellung oder Entschlüsselung fehlgeschlagen.'))
                finally:
                    if decrypt.poll() is None: decrypt.terminate(); decrypt.wait()
            run('up', '-d', '--wait', 'app')
            run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
            verified = {'verified_at': datetime.now(timezone.utc).isoformat(), 'backup_manifest_sha256': sha256(directory / 'manifest.json'),
                'key_fingerprint': hashlib.sha256(values['DJANGO_SECRET_KEY'].encode()).hexdigest(), 'images': manifest['images'], 'result': 'passed'}
        finally:
            if started: run('down', '--volumes', '--remove-orphans')
        write_json(report, verified)
    print(_('Wiederherstellung, Migrationen, MFA und Entschlüsselung im getrennten Prüfprojekt bestanden.'))


def check_https(domain):
    # Default TLS verification, no redirects to another domain and no bypass switch.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs): return None
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirect())
    try:
        with opener.open('https://' + domain + '/healthz/', timeout=15) as response:
            if response.status != 200 or json.loads(response.read(1024)) != {'status': 'ok'}: raise ValueError
            if not response.headers.get('Strict-Transport-Security', '').startswith('max-age='): raise ValueError
    except Exception: raise OperationError(_('Externer HTTPS-/Zertifikats-/Gesundheitscheck fehlgeschlagen.'))


def health(stack, directory, maximum_hours, *, mailer_paused=False):
    raw = stack.run('ps', '--format', 'json').decode().strip()
    try:
        containers = json.loads(raw) if raw.startswith('[') else [json.loads(line) for line in raw.splitlines()]
        expected = {'app', 'db', 'proxy'} if mailer_paused else {'app', 'db', 'mailer', 'proxy'}
        if len(containers) != len(expected) or {row['Service'] for row in containers} != expected: raise ValueError
        if any(row['State'] != 'running' or row.get('Health') != 'healthy' for row in containers): raise ValueError
    except (KeyError, TypeError, ValueError): raise OperationError(_('Mindestens ein Produktionscontainer fehlt oder ist nicht gesund.'))
    candidates = sorted(directory.glob('*/manifest.json'), key=lambda path: path.stat().st_mtime, reverse=True)
    if not candidates: raise OperationError(_('Ein vollständiges verschlüsseltes Backup fehlt.'))
    manifest = load_manifest(candidates[0].parent)
    try: created = datetime.fromisoformat(manifest['created_at'])
    except (KeyError, ValueError, TypeError): raise OperationError(_('Backup-Zeitangabe ist ungültig.'))
    if created.tzinfo is None or not timedelta(0) <= datetime.now(timezone.utc) - created <= timedelta(hours=maximum_hours):
        raise OperationError(_('Das letzte vollständige Backup ist zu alt oder seine Uhrzeit ungültig.'))
    check_https(stack.values['CLUB_DOMAIN'])


def alert(stack, recipient):
    from email.message import EmailMessage
    from email.utils import parseaddr
    import smtplib
    if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', recipient): raise OperationError(_('Ungültige Alarm-Empfängeradresse.'))
    values = stack.values
    message = EmailMessage()
    message['Subject'] = _('OpenClubManager: Betriebsprüfung fehlgeschlagen')
    message['From'], message['To'] = values['DEFAULT_FROM_EMAIL'], recipient
    message.set_content(_('Ein Container-, Backup- oder HTTPS-Check ist fehlgeschlagen. Bitte die lokalen Betriebsprotokolle prüfen. Diese Nachricht enthält keine Mitgliederdaten oder Zugangsdaten.'))
    try:
        options = {'host': values['EMAIL_HOST'], 'port': int(values.get('EMAIL_PORT', '587')), 'timeout': 15}
        connection = smtplib.SMTP_SSL(**options, context=ssl.create_default_context()) if values.get('EMAIL_USE_SSL', '0') == '1' else smtplib.SMTP(**options)
        with connection:
            if values.get('EMAIL_USE_TLS', '1') == '1': connection.starttls(context=ssl.create_default_context())
            if values.get('EMAIL_HOST_USER'): connection.login(values['EMAIL_HOST_USER'], values['EMAIL_HOST_PASSWORD'])
            connection.send_message(message, from_addr=parseaddr(values['DEFAULT_FROM_EMAIL'])[1], to_addrs=[recipient])
    except Exception: raise OperationError(_('Alarm konnte nicht per SMTP versendet werden; lokale Protokolle prüfen.'))


def main(argv=None):
    configure_argparse()
    parser = argparse.ArgumentParser(description=_('Produktionsbetrieb für OpenClubManager.'))
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env.production')
    parser.add_argument('--project', default='openclubmanager-prod')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('preflight')
    compose = commands.add_parser('compose'); compose.add_argument('args', nargs=argparse.REMAINDER)
    check = commands.add_parser('check'); check.add_argument('--backup-dir', type=Path, default=ROOT / 'backups/production'); check.add_argument('--restore-report', type=Path, default=ROOT / 'ops/reports/restore.json')
    backup_parser = commands.add_parser('backup'); backup_parser.add_argument('--recipient', required=True); backup_parser.add_argument('--directory', type=Path, default=ROOT / 'backups/production')
    restore = commands.add_parser('restore-check'); restore.add_argument('--backup', type=Path, required=True); restore.add_argument('--identity', type=Path, required=True); restore.add_argument('--report', type=Path, default=ROOT / 'ops/reports/restore.json')
    monitor = commands.add_parser('monitor'); monitor.add_argument('--backup-dir', type=Path, default=ROOT / 'backups/production'); monitor.add_argument('--max-backup-hours', type=int, default=36); monitor.add_argument('--alert-to'); monitor.add_argument('--state-file', type=Path, default=ROOT / 'ops/reports/monitor.json')
    args = parser.parse_args(argv)
    try:
        if args.command == 'restore-check': restore_check(args.backup, args.identity, args.report); return 0
        stack = Stack(args.env_file, args.project)
        stack.preflight()
        if args.command == 'preflight': print(_('Produktionskonfiguration geprüft. Eigene Volumes, Debug aus, MFA an, SMTP mit TLS. Es wurde kein Dienst gestartet.'))
        elif args.command == 'compose':
            if not args.args or args.args[0] not in ('up', 'ps', 'logs', 'exec', 'build', 'pull', 'stop', 'restart'):
                raise OperationError(_('Erlaubte Compose-Aktionen: %(commands)s. Keine automatische Volume-Löschung.') % {'commands': 'up, ps, logs, exec, build, pull, stop, restart'})
            stack.run(*args.args, capture=False)
        elif args.command == 'backup': backup(stack, args.directory, args.recipient)
        elif args.command == 'check':
            stack.verify_runtime_secrets()
            stack.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
            health(stack, args.backup_dir, 36)
            try:
                report = json.loads(args.restore_report.read_text())
                elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(report['verified_at'])
                if report['result'] != 'passed' or report['key_fingerprint'] != hashlib.sha256(stack.values['DJANGO_SECRET_KEY'].encode()).hexdigest() or not timedelta(0) <= elapsed <= timedelta(days=7): raise ValueError
            except (OSError, ValueError, KeyError, TypeError): raise OperationError(_('Eine erfolgreiche Wiederherstellungsprüfung der letzten 7 Tage mit diesem Installationsschlüssel fehlt.'))
            print(_('Produktionsprüfung einschließlich HTTPS, Konten, Backup und Wiederherstellungsnachweis bestanden. SMTP-Empfang und externe Sicherheitsabnahme zusätzlich prüfen.'))
        elif args.command == 'monitor':
            failure = None
            try: health(stack, args.backup_dir, args.max_backup_hours)
            except OperationError as error: failure = str(error)
            if failure and args.alert_to:
                try: previous = json.loads(args.state_file.read_text())
                except (OSError, ValueError): previous = {}
                if not isinstance(previous, dict): previous = {}
                last_sent = previous.get('alert_sent_at')
                repeat = True
                if last_sent:
                    try: repeat = datetime.now(timezone.utc) - datetime.fromisoformat(last_sent) >= timedelta(hours=24)
                    except (ValueError, TypeError): pass
                if previous.get('failure') != failure or repeat:
                    alert(stack, args.alert_to)
                    last_sent = datetime.now(timezone.utc).isoformat()
            else: last_sent = None
            write_json(args.state_file, {'checked_at': datetime.now(timezone.utc).isoformat(), 'failure': failure, 'alert_sent_at': last_sent})
            if failure: raise OperationError(failure)
            print(_('Container, Backup und HTTPS sind gesund.'))
    except (OperationError, OSError) as error:
        # OSError messages may contain filenames; don't accidentally expose their content.
        print(str(error) if isinstance(error, OperationError) else _('Betriebswerkzeug nicht verfügbar oder Dateizugriff fehlgeschlagen.'), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__': sys.exit(main())
