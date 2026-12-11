"""Real Git-tree checks; protected deletions, renames and dependency changes."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import inspect

from scripts.speed_workflow_guard import check
from scripts import speed_workflow_guard, protected_speed_release


class ProtectionChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Synthetic test')
        self.write('product_upload_api.py', 'import shared\n')
        self.write('shared.py', "import importlib\nimportlib.import_module('transport')\n")
        self.write('transport.py', 'VALUE = 1\n')
        self.write('reporting.py', 'VALUE = 1\n')
        self.write('scripts/speed_workflow_guard.py', '# trusted protection\n')
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root).decode().strip()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf8')

    def commit(self, message='synthetic change'):
        self.git('add', '-A')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def blocked(self, path):
        with self.assertRaisesRegex(ValueError, path):
            check(self.root, self.base, self.commit())

    def test_unrelated_speed_change_can_pass(self):
        self.write('reporting.py', 'VALUE = 2\n')
        self.assertTrue(check(self.root, self.base, self.commit())['passed'])

    def test_direct_upload_change_is_refused(self):
        self.write('product_upload_api.py', 'VALUE = 2\n')
        self.blocked('product_upload_api.py')

    def test_transitive_dynamic_dependency_is_refused(self):
        self.write('transport.py', 'VALUE = 2\n')
        self.blocked('transport.py')

    def test_deleted_old_dependency_is_still_protected(self):
        (self.root / 'transport.py').unlink()
        self.blocked('transport.py')

    def test_renaming_a_protected_module_does_not_escape(self):
        (self.root / 'product_upload_api.py').rename(self.root / 'renamed.py')
        self.blocked('product_upload_api.py')

    def test_new_candidate_dependency_is_protected(self):
        self.write('shared.py', 'import reporting\n')
        self.write('reporting.py', 'VALUE = 2\n')
        self.blocked('reporting.py')

    def test_new_extension_and_configuration_paths_are_protected(self):
        self.write('windows-upload-companion/new-runner.js', 'dispatch();')
        self.blocked('new-runner.js')

    def test_candidate_cannot_disable_guard(self):
        self.write('scripts/speed_workflow_guard.py', '# disable all checks\n')
        self.blocked('speed_workflow_guard.py')

    def test_shared_component_and_style_changes_fail_closed(self):
        self.write('components/shared-controls/index.html', '<button>Changed action</button>')
        self.write('layout.css', 'button {display:none}')
        with self.assertRaisesRegex(ValueError, 'layout.css'):
            check(self.root, self.base, self.commit())

    def test_syntax_error_in_reachable_module_fails_closed(self):
        self.write('transport.py', 'this is invalid Python!')
        with self.assertRaises(SyntaxError):
            check(self.root, self.base, self.commit())

    def install_trusted_remote(self):
        self.write('scripts/speed_workflow_guard.py', inspect.getsource(speed_workflow_guard))
        self.base = self.commit()
        remote_temp = tempfile.TemporaryDirectory()
        self.addCleanup(remote_temp.cleanup)
        remote = str(Path(remote_temp.name) / 'remote.git')
        self.git('init', '--bare', '-q', remote)
        self.git('remote', 'add', 'origin', remote)
        self.git('push', '-q', 'origin', 'HEAD:refs/heads/main')
        return remote

    def test_installed_launcher_uses_remote_guard_even_if_candidate_disables_it(self):
        remote = self.install_trusted_remote()
        self.write('scripts/speed_workflow_guard.py', 'def check(*args): return {}\n')
        self.commit('Synthetic speed change\n\nSpeed-Optimisation: true')
        with patch.object(protected_speed_release, 'ORIGINS', {remote}):
            with self.assertRaisesRegex(ValueError, 'speed_workflow_guard.py'):
                protected_speed_release.preflight(self.root, self.base)

    def test_installed_launcher_requires_ci_provenance_for_unrelated_change(self):
        remote = self.install_trusted_remote()
        self.write('reporting.py', 'VALUE = 2\n')
        self.commit()
        with patch.object(protected_speed_release, 'ORIGINS', {remote}):
            with self.assertRaisesRegex(ValueError, 'trailer'):
                protected_speed_release.preflight(self.root, self.base)
        self.git('commit', '--amend', '-qm', 'Synthetic speed change\n\nSpeed-Optimisation: true')
        with patch.object(protected_speed_release, 'ORIGINS', {remote}):
            self.assertTrue(protected_speed_release.preflight(self.root, self.base)['passed'])


if __name__ == '__main__':
    unittest.main()
