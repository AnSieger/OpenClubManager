import contextlib
import io
import json
import os
import secrets
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ocm as cli
from build_release import build_release


def values():
    return {'CLUB_DOMAIN': 'club.operators.test', 'DJANGO_SECRET_KEY': secrets.token_urlsafe(64),
            'POSTGRES_PASSWORD': secrets.token_urlsafe(32), 'EMAIL_HOST': 'smtp.operators.test',
            'EMAIL_PORT': '587', 'EMAIL_USE_TLS': '1', 'EMAIL_USE_SSL': '0',
            'EMAIL_HOST_USER': 'test-user', 'EMAIL_HOST_PASSWORD': 'synthetic$SMTP-password',
            'DEFAULT_FROM_EMAIL': 'Verein <sender@operators.test>'}


class InstallerTests(unittest.TestCase):
    def setUp(self):
        language = patch.dict(os.environ, {'LANGUAGE': 'de-DE'})
        language.start()
        self.addCleanup(language.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.override = patch.multiple(cli, ROOT=self.root, ENV_FILE=self.root / '.env.production', STATE_FILE=self.root / '.ocm/installation.json')
        self.override.start()
        self.addCleanup(self.override.stop)

    def prepare_state(self):
        state = {'format': 1, 'backup_directory': str(self.root / 'backups'), 'recipient': 'age1synthetic', 'timer_enabled': False}
        cli.ops.write_json(cli.STATE_FILE, state)
        return state

    def test_environment_roundtrip_preserves_special_smtp_passwords(self):
        for password in ('test$with#hash', "test$with'quote", 'test$with\\backslash', 'test with spaces', "test'ending", 'test\\', "test\\'", '"test"'):
            with self.subTest(password=password):
                config = values()
                config['EMAIL_HOST_PASSWORD'] = password
                text = cli.serialize_env(config)
                self.assertEqual(cli.ops.parse_env(text)['EMAIL_HOST_PASSWORD'], password)
                path = self.root / 'compose-env'
                path.write_text(text)
                # Compose parsing is usable without a running Docker daemon.
                if cli.shutil.which('docker'):
                    result = subprocess.run(['docker', 'compose', '--env-file', str(path), '-f', str(ROOT / 'compose.yaml'), 'config', '--format', 'json'], capture_output=True, env=cli.ops.child_env({}))
                    self.assertEqual(result.returncode, 0, 'Compose could not parse the generated synthetic configuration')
                    parsed = json.loads(result.stdout)
                    # `config` escapes dollar signs so its output can be reused as Compose YAML.
                    self.assertEqual(parsed['services']['app']['environment']['EMAIL_HOST_PASSWORD'], password.replace('$', '$$'))

    def test_private_configuration_cannot_overwrite_or_follow_links(self):
        text = cli.serialize_env(values())
        target = cli.ENV_FILE
        cli.write_private(target, text)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError): cli.write_private(target, 'new secrets')
        self.assertEqual(target.read_text(), text)
        link = self.root / 'link'
        link.symlink_to(target)
        with self.assertRaises(cli.ops.OperationError): cli.write_private(link, text, replace=True)

    def test_operations_serialize_and_preserve_demo_environment(self):
        demo = self.root / '.env'
        demo.write_text('existing demo')
        with cli.operation_lock():
            with self.assertRaises(cli.ops.OperationError):
                with cli.operation_lock(): pass
        self.assertEqual(demo.read_text(), 'existing demo')

    def test_install_checks_prerequisites_before_prompting_or_writing_env(self):
        with patch.object(sys.stdin, 'isatty', return_value=True), patch.object(cli, 'prerequisites', side_effect=cli.ops.OperationError('Docker fehlt')), patch('builtins.input') as ask:
            with self.assertRaises(cli.ops.OperationError): cli.install(Mock(image=None))
        ask.assert_not_called()
        self.assertFalse(cli.ENV_FILE.exists())

    def test_missing_configuration_never_generates_new_keys_for_existing_data(self):
        self.prepare_state()
        with patch.object(sys.stdin, 'isatty', return_value=True), patch.object(cli, 'prerequisites'), patch.object(cli, 'collect_env') as collect, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(cli.ops.OperationError, 'keine neuen Schlüssel'): cli.install(Mock(image=None))
        collect.assert_not_called()

    def test_update_download_failure_preserves_running_configuration(self):
        self.prepare_state()
        text = cli.serialize_env(values())
        cli.write_private(cli.ENV_FILE, text)
        current = Mock(values=cli.ops.parse_env(text), raw=text)
        image = 'ghcr.io/operator/club@sha256:' + 'a' * 64
        with patch.object(cli, 'stack', return_value=current), patch.object(cli.ops, 'backup', return_value=self.root / 'snapshot'), patch.object(cli.ops, 'restore_check') as restore, patch.object(cli, 'run', side_effect=cli.ops.OperationError('Download fehlgeschlagen')), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(cli.ops.OperationError, 'Download'): cli.update(Mock(image=image, identity=Path('offline.key')))
        restore.assert_called_once()
        self.assertEqual(cli.ENV_FILE.read_text(), text)

    def test_failed_migration_keeps_recovery_material_and_does_not_roll_back_database(self):
        self.prepare_state()
        original = values()
        text = cli.serialize_env(original)
        cli.write_private(cli.ENV_FILE, text)
        current = Mock(values=cli.ops.parse_env(text), raw=text)
        current.container_images.return_value = {'db': 'sha256:'+'b'*64}
        candidate = Mock()
        candidate.run.side_effect = cli.ops.OperationError('Migration failed')
        image = 'ghcr.io/operator/club@sha256:'+'a'*64
        with patch.object(cli, 'stack', side_effect=[current, candidate]), patch.object(cli.ops, 'backup', return_value=self.root / 'snapshot'), patch.object(cli.ops, 'restore_check'), patch.object(cli, 'run'), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(cli.ops.OperationError, 'Wegen möglicher Migrationen'):
                cli.update(Mock(image=image, identity=Path('offline.key')))
        actual = cli.ops.read_env(cli.ENV_FILE)[0]
        self.assertEqual(actual['OCM_APP_IMAGE'], image)
        for key in ('DJANGO_SECRET_KEY', 'POSTGRES_PASSWORD', 'EMAIL_HOST_PASSWORD'):
            self.assertEqual(actual[key], original[key])
        self.assertEqual((self.root / '.ocm/previous.env').read_text(), text)
        self.assertIn('sha256:'+'b'*64, (self.root / '.ocm/restore-images.yaml').read_text())
        self.assertEqual(candidate.run.call_count, 1)

    def test_existing_recovery_key_is_reused_after_interruption(self):
        folder = self.root / 'recovery'
        folder.mkdir(mode=0o700)
        identity = folder / 'recovery.key'
        identity.write_text('synthetic private recovery identity')
        identity.chmod(0o600)
        with patch.object(cli, 'private_path', side_effect=[self.root / 'backups', folder]), patch.object(cli, 'yes', return_value=False), patch.object(cli, 'run', return_value=b'age1existingpublickey\n') as run, contextlib.redirect_stdout(io.StringIO()):
            config = cli.backup_configuration()
        self.assertEqual(config['recipient'], 'age1existingpublickey')
        self.assertEqual(identity.read_text(), 'synthetic private recovery identity')
        self.assertEqual(run.call_args.args[0], ['age-keygen', '-y', str(identity)])
        self.assertTrue((folder / 'ANLEITUNG.txt').exists())

    def test_failed_restore_rehearsal_prevents_update_and_real_restore(self):
        self.prepare_state()
        current = Mock(values=cli.ops.parse_env(cli.serialize_env(values())))
        with patch.object(cli, 'stack', return_value=current), patch.object(cli.ops, 'backup', return_value=self.root / 'snapshot'), patch.object(cli.ops, 'restore_check', side_effect=cli.ops.OperationError('Restore fehlgeschlagen')), patch.object(cli, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(cli.ops.OperationError, 'Restore'): cli.update(Mock(image='ghcr.io/operator/club@sha256:'+'a'*64, identity=Path('offline.key')))
        run.assert_not_called()
        cli.STATE_FILE.unlink()
        with patch.object(cli.ops, 'load_manifest', return_value={}), patch.object(cli, 'run', return_value=b''), patch.object(cli.ops, 'restore_check', side_effect=cli.ops.OperationError('Restore fehlgeschlagen')):
            with self.assertRaises(cli.ops.OperationError): cli.restore(Mock(backup=Path('snapshot'), identity=Path('offline.key')))
        self.assertFalse(cli.ENV_FILE.exists())

    def test_real_restore_refuses_existing_config_and_volume(self):
        cli.write_private(cli.ENV_FILE, cli.serialize_env(values()))
        with patch.object(cli, 'run') as run:
            with self.assertRaises(cli.ops.OperationError): cli.restore(Mock())
        run.assert_not_called()
        cli.ENV_FILE.unlink()
        with patch.object(cli.ops, 'load_manifest', return_value={}), patch.object(cli, 'run', return_value=b'openclubmanager-prod_postgres_data'), patch.object(cli.ops, 'restore_check') as restore:
            with self.assertRaises(cli.ops.OperationError): cli.restore(Mock(backup=Path('snapshot')))
        restore.assert_not_called()

    def test_database_pin_preserves_paused_worker_and_worker_needs_explicit_release(self):
        self.prepare_state()
        cli.write_image_override('sha256:'+'b'*64, mailer_paused=True)
        path = self.root / '.ocm/restore-images.yaml'
        self.assertIn('scale: 0', path.read_text())
        current = Mock()
        with patch.object(cli, 'yes', return_value=False), contextlib.redirect_stdout(io.StringIO()):
            cli.resume_mailer(current, {'mailer_paused': True})
        current.run.assert_not_called()
        self.assertIn('scale: 0', path.read_text())

    def test_release_rejects_floating_images(self):
        for image in ('ghcr.io/operator/club:latest', 'ghcr.io/operator/club:v1.0.0', 'bad;command'):
            with self.assertRaises(cli.ops.OperationError): cli.release_image(image)


class ReleaseTests(unittest.TestCase):
    def test_archive_contains_only_committed_sources_and_fixed_release_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            for name in ('ocm', '.env', '.env.production', '.env.example', 'db.sqlite3', 'source.py'):
                (root / name).write_text('synthetic file')
            launcher_files = ('ocm', 'install.sh', 'scripts/ocm.py', 'scripts/production.py',
                              'config/__init__.py', 'config/locales.py', 'config/cli_i18n.py',
                              'locale/en/LC_MESSAGES/ocm.mo', 'locale/de/LC_MESSAGES/ocm.mo')
            for name in launcher_files:
                destination = root / name
                destination.parent.mkdir(exist_ok=True, parents=True)
                destination.write_bytes((ROOT / name).read_bytes())
            subprocess.run(['git', 'add', '.'], cwd=root, check=True)
            subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@operators.test', 'commit', '-qm', 'fixture'], cwd=root, check=True)
            (root / 'untracked-secret').write_text('never include')
            target = build_release('v1.2.3', 'ghcr.io/operator/club@sha256:' + 'a'*64, root / 'assets', root=root)
            with tarfile.open(target) as archive:
                names = archive.getnames()
                self.assertIn('OpenClubManager-v1.2.3/ocm', names)
                self.assertIn('OpenClubManager-v1.2.3/.env.example', names)
                for name in ('.env', '.env.production', 'db.sqlite3', 'untracked-secret'):
                    self.assertNotIn('OpenClubManager-v1.2.3/' + name, names)
                extracted = root / 'extracted'
                for name in launcher_files:
                    dest = extracted / name
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    dest.write_bytes(archive.extractfile(f'OpenClubManager-v1.2.3/{name}').read())
                environment = dict(os.environ, LANGUAGE='en_US.UTF-8', LC_ALL='C')
                result = subprocess.run([sys.executable, '-S', str(extracted / 'scripts/ocm.py'), '--help'],
                    env=environment, cwd=root, text=True, capture_output=True, check=True)
                self.assertIn('Install and operate OpenClubManager.', result.stdout)
                self.assertIn('show this help message and exit', result.stdout)
                environment.update(LANGUAGE='zz_ZZ', LANG='C', LC_MESSAGES='C')
                result = subprocess.run(['sh', str(extracted / 'install.sh')], cwd=root,
                    env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn('interaktives Terminal', result.stderr)
                metadata = json.load(archive.extractfile('OpenClubManager-v1.2.3/release.json'))
                self.assertEqual(metadata['image'], 'ghcr.io/operator/club@sha256:' + 'a'*64)
            self.assertTrue((root / 'assets' / (target.name + '.sha256')).exists())
