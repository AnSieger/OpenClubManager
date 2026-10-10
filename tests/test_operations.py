import contextlib
import importlib.util
import io
import json
import os
import secrets
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('production', ROOT / 'scripts/production.py')
ops = importlib.util.module_from_spec(spec); spec.loader.exec_module(ops)


def config():
    return '\n'.join(['CLUB_DOMAIN=club.operators.test', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64),
        'POSTGRES_PASSWORD='+secrets.token_urlsafe(32), 'EMAIL_HOST=smtp.operators.test',
        'EMAIL_PORT=587', 'EMAIL_USE_TLS=1', 'EMAIL_USE_SSL=0', 'DEFAULT_FROM_EMAIL=OpenClubManager <sender@operators.test>'])


class OperationsTests(unittest.TestCase):
    def test_unsafe_or_ambiguous_configuration_is_rejected_without_values(self):
        good = config()
        for bad in (good+'\nCOMPOSE_FILE=compose.local.yaml', good+'\nCLUB_DOMAIN=evil.test',
            good.replace('club.operators.test', 'localhost'), good.replace('club.operators.test', 'verein.example.org'),
            good.replace('EMAIL_USE_SSL=0', 'EMAIL_USE_SSL=1'), good.replace('EMAIL_PORT=587', 'EMAIL_PORT=not-a-port'),
            good+'\nEMAIL_HOST_PASSWORD=${SECRET}', good+'\nEMAIL_HOST_USER=user'):
            with self.subTest(case=bad[-35:]):
                with self.assertRaises(ops.OperationError) as failure: ops.parse_env(bad)
                self.assertNotIn('DJANGO_SECRET_KEY=', str(failure.exception))

    def test_quoted_dollar_password_is_literal_not_expansion(self):
        values = ops.parse_env(config()+"\nEMAIL_HOST_USER=operator\nEMAIL_HOST_PASSWORD='literal$SMTP-password'")
        self.assertEqual(values['EMAIL_HOST_PASSWORD'], 'literal$SMTP-password')

    def test_env_and_backup_file_permissions_are_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'configuration'; path.write_text(config()); path.chmod(0o644)
            with self.assertRaises(ops.OperationError): ops.read_env(path)
            path.chmod(0o600); self.assertEqual(ops.read_env(path)[0]['CLUB_DOMAIN'], 'club.operators.test')
            link = Path(folder) / 'link'; link.symlink_to(path)
            with self.assertRaises(ops.OperationError): ops.read_env(link)

    def test_shell_compose_options_and_secrets_cannot_override_config(self):
        with patch.dict(os.environ, {'COMPOSE_FILE':'compose.local.yaml', 'COMPOSE_PROJECT_NAME':'openclubmanager', 'DJANGO_SECRET_KEY':'attacker', 'DJANGO_DEBUG':'1'}):
            values = ops.parse_env(config()); environment = ops.child_env(values)
        self.assertNotIn('COMPOSE_FILE', environment)
        self.assertNotIn('COMPOSE_PROJECT_NAME', environment)
        self.assertNotIn('DJANGO_DEBUG', environment)
        self.assertEqual(environment['DJANGO_SECRET_KEY'], values['DJANGO_SECRET_KEY'])

    def test_production_stack_cannot_select_demo_project(self):
        with self.assertRaises(ops.OperationError): ops.Stack(Path('.env'), 'openclubmanager')

    def test_preflight_rejects_exposed_database_and_wrong_runtime_secret(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'config';path.write_text(config());path.chmod(0o600)
            stack=ops.Stack(path,'openclubmanager-prod')
            configuration={'services':{'db':{'environment':{'POSTGRES_USER':'openclubmanager_bootstrap',
                'POSTGRES_INITDB_ARGS':'--auth-host=scram-sha-256 --auth-local=trust'}},'app':{'read_only':True,'cap_drop':['ALL'],'environment':{
                'DJANGO_DEBUG':'0','REQUIRE_PRIVILEGED_MFA':'1','DJANGO_SECRET_KEY':stack.values['DJANGO_SECRET_KEY'],
                'POSTGRES_PASSWORD':stack.values['POSTGRES_PASSWORD'],'CSRF_TRUSTED_ORIGINS':'https://club.operators.test'}},'proxy':{}},'volumes':{}}
            configuration['services']['mailer']={'read_only':True,'cap_drop':['ALL'],
                'environment':dict(configuration['services']['app']['environment']),
                'command':['python','manage.py','send_invoice_emails','--watch']}
            with patch.object(stack,'run',side_effect=lambda *args:json.dumps(configuration).encode()):
                stack.preflight()
                configuration['services']['mailer']['ports']=[{'published':8000}]
                with self.assertRaises(ops.OperationError):stack.preflight()
                configuration['services']['mailer']['ports']=[]
                configuration['services']['db']['ports']=[{'published':5432}]
                with self.assertRaises(ops.OperationError):stack.preflight()
                configuration['services']['db']['ports']=[]
                configuration['services']['db']['environment']['OCM_DEV_DATABASE']='1'
                with self.assertRaises(ops.OperationError):stack.preflight()
                configuration['services']['db']['environment']['OCM_DEV_DATABASE']='0'
                configuration['services']['app']['environment']['DJANGO_SECRET_KEY']='attacker'
                with self.assertRaises(ops.OperationError):stack.preflight()

    def test_partial_or_corrupted_backup_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            with self.assertRaises(ops.OperationError):ops.load_manifest(path)
            for name in ('database.dump.age','config.env.age'):(path/name).write_bytes(b'encrypted-fixture')
            manifest={'format':1,'images':{'app':'sha256:'+'a'*64,'db':'sha256:'+'b'*64},'files':{name:ops.sha256(path/name) for name in ('database.dump.age','config.env.age')}}
            (path/'manifest.json').write_text(json.dumps(manifest));ops.load_manifest(path)
            (path/'database.dump.age').write_bytes(b'tampered')
            with self.assertRaises(ops.OperationError):ops.load_manifest(path)

    def test_changed_env_key_cannot_be_backed_up_with_old_runtime_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'config'; path.write_text(config()); path.chmod(0o600)
            stack = ops.Stack(path, 'openclubmanager-prod')
            with patch.object(stack, 'run', return_value=b'{"DJANGO_SECRET_KEY":"old","POSTGRES_PASSWORD":"old"}'):
                with self.assertRaisesRegex(ops.OperationError, 'unterschiedliche Schlüssel'): stack.verify_runtime_secrets()

    def test_health_requires_recent_complete_backup_and_healthy_containers(self):
        stack = Mock(values={'CLUB_DOMAIN': 'club.operators.test'})
        rows = [{'Service': service, 'State': 'running', 'Health': 'healthy'} for service in ('app', 'db', 'mailer', 'proxy')]
        stack.run.return_value = json.dumps(rows).encode()
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            with self.assertRaisesRegex(ops.OperationError, 'Backup fehlt'): ops.health(stack, directory, 36)
            snapshot = directory / 'snapshot'; snapshot.mkdir()
            (snapshot / 'manifest.json').write_text('{}')
            manifest = {'created_at': datetime.now(timezone.utc).isoformat()}
            with patch.object(ops, 'load_manifest', return_value=manifest), patch.object(ops, 'check_https') as https:
                ops.health(stack, directory, 36); https.assert_called_once_with('club.operators.test')
                for timestamp in ((datetime.now(timezone.utc)-timedelta(hours=37)).isoformat(),
                    (datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(), datetime.now().isoformat(), 123):
                    manifest['created_at'] = timestamp
                    with self.assertRaises(ops.OperationError): ops.health(stack, directory, 36)
                rows[0]['Health'] = 'unhealthy'; stack.run.return_value = json.dumps(rows).encode()
                with self.assertRaisesRegex(ops.OperationError, 'nicht gesund'): ops.health(stack, directory, 36)

    def test_monitor_deduplicates_alerts_and_recovers_without_sending_mail(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / 'reports' / 'monitor.json'
            argv = ['monitor', '--state-file', str(state), '--alert-to', 'operator@operators.test']
            with patch.object(ops, 'Stack'), patch.object(ops, 'health', side_effect=ops.OperationError('Backup fehlt.')) as health, \
                patch.object(ops, 'alert') as alert, contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ops.main(argv), 1); alert.assert_called_once()
                self.assertEqual(ops.main(argv), 1); self.assertEqual(alert.call_count, 1)
                data = json.loads(state.read_text())
                data['alert_sent_at'] = (datetime.now(timezone.utc)-timedelta(hours=25)).isoformat()
                ops.write_json(state, data)
                self.assertEqual(ops.main(argv), 1); self.assertEqual(alert.call_count, 2)
                health.side_effect = ops.OperationError('HTTPS fehlgeschlagen.')
                self.assertEqual(ops.main(argv), 1); self.assertEqual(alert.call_count, 3)
                ops.write_json(state, ['invalid-state'])
                self.assertEqual(ops.main(argv), 1); self.assertEqual(alert.call_count, 4)
                health.side_effect = None
                self.assertEqual(ops.main(argv), 0); self.assertEqual(alert.call_count, 4)
                self.assertIsNone(json.loads(state.read_text())['failure'])
                self.assertEqual(state.stat().st_mode & 0o777, 0o600)

    def test_failed_backup_removes_only_its_incomplete_snapshot(self):
        stack = Mock(prefix=['docker', 'compose'], environment={}, raw='synthetic-config')
        dump = Mock(); dump.wait.return_value = 0; dump.poll.return_value = 0
        encrypt = Mock(); encrypt.wait.return_value = 1; encrypt.poll.return_value = 1
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / 'backups'; directory.mkdir(mode=0o700)
            previous = directory / 'previous'; previous.mkdir(); (previous / 'retained').write_text('old-backup')
            with patch.object(ops.shutil, 'which', return_value='/usr/bin/age'), \
                patch.object(ops.subprocess, 'Popen', side_effect=[dump, encrypt]):
                with self.assertRaisesRegex(ops.OperationError, 'Datenbankbackup fehlgeschlagen'):
                    ops.backup(stack, directory, 'age1syntheticrecipient')
            self.assertEqual(list(directory.iterdir()), [previous])
            self.assertEqual((previous / 'retained').read_text(), 'old-backup')

    def test_generate_production_env_does_not_overwrite_existing_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'.env.production'
            command=['python3',str(ROOT/'scripts/generate_env.py'),'--domain','club.operators.test','--output',str(target)]
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,0)
            original=target.read_bytes();self.assertEqual(target.stat().st_mode & 0o777,0o600)
            self.assertNotEqual(subprocess.run(command,capture_output=True).returncode,0)
            self.assertEqual(original,target.read_bytes())

    def test_production_settings_fail_closed_for_disabled_mfa(self):
        environment=ops.child_env(ops.parse_env(config()))
        environment.update(DJANGO_ALLOWED_HOSTS='club.operators.test',POSTGRES_HOST='db',REQUIRE_PRIVILEGED_MFA='0',DJANGO_DEBUG='0')
        result=subprocess.run([str(ROOT/'.venv/bin/python') if (ROOT/'.venv/bin/python').exists() else 'python', '-c','import config.settings'],env=environment,cwd=ROOT,capture_output=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn(b'Privileged MFA must remain enabled',result.stderr)


if __name__=='__main__':unittest.main()
