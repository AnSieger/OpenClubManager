#!/usr/bin/env python3
"""Disposable end-to-end production/TLS/backup verification; no real .env is read."""
import importlib.util
import json
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import tarfile
import urllib.parse
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('production', ROOT / 'scripts/production.py')
ops = importlib.util.module_from_spec(spec); spec.loader.exec_module(ops)


def main():
    for program in ('docker', 'age', 'age-keygen', 'curl'):
        if not shutil.which(program): raise ops.OperationError('Prüfwerkzeug fehlt: ' + program)
    project = 'openclubmanager-prod-verification-' + uuid.uuid4().hex[:12]
    domain = 'club.production-qa.test'
    stack = None
    with tempfile.TemporaryDirectory(prefix='ocm-production-verification-') as temporary:
        folder = Path(temporary)
        env_file = folder / 'verification.env'
        image_tag = project + ':verification'
        env_file.write_text('\n'.join([f'CLUB_DOMAIN={domain}', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64),
            'POSTGRES_PASSWORD='+secrets.token_urlsafe(32), 'EMAIL_HOST=smtp.fixture.invalid', 'EMAIL_PORT=587',
            'EMAIL_USE_TLS=1', 'EMAIL_USE_SSL=0', 'DEFAULT_FROM_EMAIL=fixture@production-qa.test', 'OCM_APP_IMAGE='+image_tag]))
        env_file.chmod(0o600)
        stack = ops.Stack(env_file, project)
        stack.prefix += ['-f', str(ROOT / 'tests/compose.verification.yaml')]
        started = False
        try:
            stack.preflight()
            if stack.run('ps', '-aq').strip(): raise ops.OperationError('Prüfprojekt ist bereits belegt.')
            started = True
            try: stack.run('up', '--build', '-d', '--wait')
            except ops.OperationError:
                # Only this script's synthetic startup data; redact its generated keys.
                diagnostic = stack.run('logs', '--tail', '30', 'db', 'app').decode(errors='replace')
                for key in ('DJANGO_SECRET_KEY', 'POSTGRES_PASSWORD'):
                    diagnostic = diagnostic.replace(stack.values[key], '[redacted]')
                print('Startup-Diagnose der ausschließlich synthetischen Prüfinstallation:\n' + diagnostic, file=sys.stderr)
                raise
            print('Isolierter Produktionsstack gestartet: Debug aus, MFA an, TLS nur auf Loopback.', flush=True)
            stack.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production', '--configuration-only')
            # Database ownership permits migrations and restores, but no server administration.
            for sql in ('CREATE ROLE forbidden_role', 'SET ROLE openclubmanager_bootstrap'):
                try: stack.run('exec', '-T', 'db', 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'openclubmanager', '-d', 'openclubmanager', '-c', sql)
                except ops.OperationError: pass
                else: raise AssertionError('Application database role can administer the server')
            try: stack.run('exec', '-T', 'db', 'psql', '-h', '127.0.0.1', '-w', '-U', 'openclubmanager_bootstrap', '-d', 'openclubmanager', '-c', 'SELECT 1')
            except ops.OperationError: pass
            else: raise AssertionError('Bootstrap administrator can authenticate through TCP')
            # Provision only a disposable test database using trusted Unix-socket administration.
            # All application tests then run as the restricted application database role.
            stack.run('exec', '-T', 'db', 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'openclubmanager_bootstrap', '-d', 'openclubmanager',
                '-c', 'CREATE DATABASE test_openclubmanager OWNER openclubmanager')
            from importlib.util import find_spec
            pdf_module = Path(next(iter(find_spec('pypdf').submodule_search_locations)))
            stack.run('exec', '-T', 'app', 'python', '-c', "import os; os.mkdir('/tmp/qa-deps')")
            # Stream trusted installed test code through exec into tmpfs. Docker cp cannot
            # reliably populate tmpfs on a container whose root filesystem is read-only.
            with tempfile.TemporaryFile() as archive:
                with tarfile.open(fileobj=archive, mode='w') as package:
                    package.add(pdf_module, arcname='pypdf')
                archive.seek(0)
                stack.run('exec', '-T', 'app', 'python', '-c',
                    "import sys,tarfile; tarfile.open(fileobj=sys.stdin.buffer,mode='r|').extractall('/tmp/qa-deps',filter='data')", input=archive.read())
            stack.run('exec', '-T', '-e', 'DJANGO_DEBUG=1', '-e', 'REQUIRE_PRIVILEGED_MFA=0', '-e', 'PYTHONPATH=/tmp/qa-deps',
                'app', 'python', 'manage.py', 'test', 'club', '--keepdb', '--verbosity', '1')
            print('Anwendungstests mit eingeschränkter PostgreSQL-Rolle und eigener Testdatenbank bestanden.', flush=True)
            fixture = json.loads(stack.run('exec', '-T', 'app', 'python', input=(ROOT / 'tests/production_fixture.py').read_bytes()))
            stack.run('exec', '-T', 'app', 'python', 'manage.py', 'check_production')
            certificate = folder / 'root.crt'
            certificate.write_bytes(stack.run('exec', '-T', 'proxy', 'cat', '/data/caddy/pki/authorities/local/root.crt'))
            port = int(stack.run('port', 'proxy', '443').decode().strip().rsplit(':', 1)[1])
            origin = f'https://{domain}:{port}'
            cookie_file = folder / 'cookies'; cookie_file.touch(mode=0o600)
            def request(path, data=None, hostname=None):
                headers_file, body_file = folder / 'headers', folder / 'body'
                command = ['curl', '--silent', '--show-error', '--max-time', '20', '--noproxy', '*', '--cacert', str(certificate),
                    '--resolve', f'{domain}:{port}:127.0.0.1', '-b', str(cookie_file), '-c', str(cookie_file), '-D', str(headers_file),
                    '-o', str(body_file), '--write-out', '%{http_code}', '-e', origin + '/', origin + path]
                if data is not None: command += ['--data-binary', '@-', '-H', 'Content-Type: application/x-www-form-urlencoded']
                if hostname: command += ['-H', 'Host: ' + hostname]
                result = subprocess.run(command, input=urllib.parse.urlencode(data).encode() if data is not None else None, capture_output=True)
                if result.returncode: raise ops.OperationError('Lokale TLS-Anfrage fehlgeschlagen.')
                return int(result.stdout), headers_file.read_text().lower(), body_file.read_bytes()
            status, headers, body = request('/healthz/')
            assert status == 200 and json.loads(body) == {'status': 'ok'}
            assert 'strict-transport-security: max-age=31536000' in headers
            assert 'x-request-id:' in headers and 'content-security-policy:' in headers
            status, _, body = request('/mitglieder/')
            assert status == 302 and b'VERIFY-001' not in body
            status, headers, body = request('/anmelden/')
            assert status == 200 and 'httponly' in headers and 'secure' in headers and 'samesite=lax' in headers
            assert b'name="password"' in body and b'name="otp"' not in body
            token = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', body).group(1).decode()
            data = {'email': 'verification@fixture.invalid', 'password': fixture['password'], 'csrfmiddlewaretoken': token}
            status, _, body = request('/anmelden/', {**data, 'password': 'incorrect-fixture-password'})
            assert status == 200 and b'name="password"' in body and b'name="otp"' not in body
            status, headers, _ = request('/anmelden/', data)
            assert status == 302 and 'location: /anmelden/code/' in headers.splitlines()
            assert request('/mitglieder/')[0] == 302
            status, _, body = request('/anmelden/code/')
            assert status == 200 and b'name="otp"' in body and b'name="password"' not in body
            token = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', body).group(1).decode()
            import pyotp
            status, headers, _ = request('/anmelden/code/', {
                'csrfmiddlewaretoken': token, 'otp': pyotp.TOTP(fixture['otp_secret']).now(),
            })
            assert status == 302
            session_cookie = next(line for line in headers.splitlines() if line.startswith('set-cookie: sessionid='))
            assert 'httponly' in session_cookie and 'secure' in session_cookie and 'samesite=lax' in session_cookie
            status, _, body = request('/mitglieder/')
            assert status == 200 and b'VERIFY-001' in body
            status, _, body = request('/missing-page/')
            assert status == 404 and b'Traceback' not in body
            status, _, body = request('/', hostname='untrusted.invalid')
            assert status == 421 and b'Synthetic Production Verification' not in body and b'DJANGO_SECRET_KEY' not in body
            print('HTTPS, HSTS, sichere Cookies, Anmelde-/MFA-Schutz und Fehlerseiten geprüft.', flush=True)
            identity = folder / 'recovery.key'
            result = subprocess.run(['age-keygen', '-o', str(identity)], capture_output=True)
            if result.returncode: raise ops.OperationError('Prüfschlüssel konnte nicht erzeugt werden.')
            identity.chmod(0o600)
            recipient = subprocess.run(['age-keygen', '-y', str(identity)], capture_output=True, check=True).stdout.decode().strip()
            directory = ops.backup(stack, folder / 'backups', recipient)
            ops.restore_check(directory, identity, folder / 'reports/restore.json')
            assert json.loads((folder / 'reports/restore.json').read_text())['result'] == 'passed'
            wrong_identity = folder / 'wrong.key'
            subprocess.run(['age-keygen', '-o', str(wrong_identity)], capture_output=True, check=True)
            wrong_identity.chmod(0o600)
            try: ops.restore_check(directory, wrong_identity, folder / 'reports/wrong.json')
            except ops.OperationError: pass
            else: raise AssertionError('Wrong recovery key accepted')
            assert not (folder / 'reports/wrong.json').exists()
            # Corrupted encrypted bytes must be rejected before starting any restore stack.
            with (directory / 'database.dump.age').open('ab') as stream: stream.write(b'corrupted')
            try: ops.load_manifest(directory)
            except ops.OperationError: pass
            else: raise AssertionError('Corrupted backup accepted')
            print('Vollständiger verschlüsselter Backup-/Restore-Durchlauf mit MFA, Finanzschreiben, E-Mail-Auftrag und Logo bestanden.', flush=True)
        finally:
            if started: stack.run('down', '--volumes', '--remove-orphans')
            subprocess.run(['docker', 'image', 'rm', image_tag], capture_output=True)
    print('Alle ausschließlich erzeugten Prüfcontainer, Volumes, Schlüssel und Dateien entfernt.')
    return 0


if __name__ == '__main__':
    try: sys.exit(main())
    except Exception as error:
        import traceback
        frame = traceback.extract_tb(error.__traceback__)[-1]
        print(str(error) if isinstance(error, ops.OperationError) else f'Produktionsabnahme fehlgeschlagen: {type(error).__name__} in {Path(frame.filename).name}:{frame.lineno}. Keine Anfragedaten ausgegeben.', file=sys.stderr)
        sys.exit(1)
