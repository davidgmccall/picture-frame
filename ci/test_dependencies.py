"""Offline tests of the lock and audit report validation boundaries."""
import copy
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dependencies as dep


class DependencyLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patch = patch.object(dep, 'ROOT', self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.sha = 'a' * 64
        self.url = 'https://github.com/davidgmccall/source-monitor/releases/download/v1.0.0/dgm_source_monitor-1.0.0-py3-none-any.whl'
        (self.root / dep.INPUTS[0]).write_text(f'Pillow\npytz\nrequests>=2.33.0\npsutil\ndgm-source-monitor @ {self.url}#sha256={self.sha}\n')
        (self.root / dep.INPUTS[1]).write_text('coverage>=7.10\n')
        self.report = {'version': '1', 'environment': {'implementation_name': 'cpython', 'python_version': '3.13', 'sys_platform': 'linux', 'platform_machine': 'x86_64'}, 'install': []}
        for name in ('Pillow', 'pytz', 'requests', 'psutil', 'coverage', 'dgm-source-monitor', 'urllib3'):
            self.report['install'].append(self.item(name, name != 'urllib3'))

    def item(self, name, requested=True):
        direct = name == 'dgm-source-monitor'
        return {'metadata': {'name': name, 'version': '1.0.0'}, 'requested': requested,
                'is_direct': direct, 'is_yanked': False, 'download_info': {
                    'url': self.url if direct else f'https://files.pythonhosted.org/packages/{name}-1.0.0-py3-none-any.whl',
                    'archive_info': {'hashes': {'sha256': self.sha}}}}

    def test_application_lock_round_trip_and_staleness(self):
        lock = self.root / dep.LOCKS[0]
        lock.write_text(dep.from_report(self.report, False))
        targets = dep.read_lock(lock, False)
        self.assertIn(f'urllib3==1.0.0 --hash=sha256:{self.sha}', targets)
        self.assertNotIn('dgm-source-monitor', targets)
        self.assertIn(f'{self.url}#sha256={self.sha} --hash=sha256:{self.sha}', lock.read_text())
        (self.root / dep.INPUTS[1]).write_text('coverage>=8\n')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            dep.read_lock(lock, False)

    def test_reject_untrusted_or_incomplete_resolution(self):
        changes = [lambda r: r.update(version='2'),
                   lambda r: r['environment'].update(platform_machine='aarch64'),
                   lambda r: r['install'].pop(0),
                   lambda r: r['install'].append(r['install'][0]),
                   lambda r: r['install'][0].update(is_yanked=True),
                   lambda r: r['install'][0]['download_info'].update(url='https://untrusted.example/a.whl'),
                   lambda r: r['install'][0]['download_info'].update(url='https://files.pythonhosted.org/a.tar.gz'),
                   lambda r: r['install'][5]['download_info']['archive_info']['hashes'].update(sha256='b'*64),
                   lambda r: r['install'][0]['metadata'].update(version='1\n--index-url other')]
        for change in changes:
            report = copy.deepcopy(self.report)
            change(report)
            with self.subTest(change=change), self.assertRaises(ValueError):
                dep.from_report(report, False)

    def test_report_order_and_normalized_duplicate_precedence(self):
        expected = dep.from_report(self.report, False)
        report = copy.deepcopy(self.report)
        report['install'].reverse()
        self.assertEqual(dep.from_report(report, False), expected)
        duplicate = self.item('PILLOW', False)
        duplicate['download_info'] = {}
        report['install'].append(duplicate)
        with self.assertRaisesRegex(ValueError, 'Invalid or duplicate package metadata'):
            dep.from_report(report, False)

    def test_report_wheel_origin_and_direct_pin_boundaries(self):
        report = copy.deepcopy(self.report)
        report['install'][0]['download_info']['url'] += '?download=1'
        with self.assertRaisesRegex(ValueError, 'Expected HTTPS wheel'):
            dep.from_report(report, False)
        report = copy.deepcopy(self.report)
        report['install'][0]['download_info']['url'] = 'https://user@files.pythonhosted.org/a.whl'
        with self.assertRaisesRegex(ValueError, 'Expected HTTPS wheel'):
            dep.from_report(report, False)
        report = copy.deepcopy(self.report)
        report['install'][0]['is_direct'] = True
        with self.assertRaisesRegex(ValueError, 'Unexpected artifact origin'):
            dep.from_report(report, False)
        report = copy.deepcopy(self.report)
        report['install'][5]['download_info']['url'] += '#sha256=' + self.sha
        self.assertEqual(dep.from_report(report, False), dep.from_report(self.report, False))
        report['install'][5]['is_direct'] = False
        with self.assertRaisesRegex(ValueError, 'Source Monitor release checksum/URL mismatch'):
            dep.from_report(report, False)

    def test_auditor_lock_and_audit_validation(self):
        self.report['install'] = [self.item('pip-audit'), self.item('requests', False)]
        lock = self.root / dep.LOCKS[1]
        lock.write_text(dep.from_report(self.report, True))
        targets = dep.read_lock(lock, True)
        report = self.root / 'audit.json'
        result = {'dependencies': [{'name': 'pip-audit', 'version': '1.0.0', 'vulns': []}, {'name': 'requests', 'version': '1.0.0', 'vulns': []}]}
        report.write_text(json.dumps(result))
        dep.verify_audit(report, targets)
        for change in (lambda r: r['dependencies'].pop(),
                       lambda r: r['dependencies'][0].update(skip_reason='unavailable'),
                       lambda r: r['dependencies'][0].update(vulns=[{'id': 'test'}]),
                       lambda r: r['dependencies'][0].update(version='0')):
            data = copy.deepcopy(result)
            change(data)
            report.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                dep.verify_audit(report, targets)
        valid = lock.read_text()
        for invalid in (valid + '--index-url https://example.invalid\n', valid + targets, dep.header(True)):
            lock.write_text(invalid)
            with self.assertRaises(ValueError):
                dep.read_lock(lock, True)

    def write_locks(self):
        (self.root / dep.LOCKS[0]).write_text(dep.from_report(self.report, False))
        auditor = dict(self.report, install=[self.item('pip-audit'), self.item('requests', False)])
        (self.root / dep.LOCKS[1]).write_text(dep.from_report(auditor, True))
        return auditor

    def test_target_and_process_commands(self):
        with patch.object(dep.sys, 'version_info', (3, 13)), \
                patch.object(dep.sys, 'platform', 'linux'), \
                patch.object(dep.platform, 'machine', return_value='x86_64'):
            dep.target_check()
        with patch.object(dep.platform, 'machine', return_value='aarch64'):
            with self.assertRaisesRegex(ValueError, 'CI locks require'):
                dep.target_check()
        directory = self.root / 'venv'
        python = directory / 'bin/python'
        with patch.object(dep.subprocess, 'run') as run:
            self.assertEqual(dep.new_env(directory), python)
            run.assert_called_once_with([sys.executable, '-m', 'venv', str(directory)], cwd=self.root, check=True)
            run.reset_mock()
            lock, report = self.root / 'lock', self.root / 'report.json'
            dep.install(python, lock, report)
            calls = run.call_args_list
            self.assertEqual(len(calls), 2)
            prefix = [str(python), '-m', 'pip', '--isolated', '--require-virtualenv']
            self.assertEqual(calls[0].args[0], prefix + ['install', '--only-binary=:all:', '--require-hashes', '--ignore-installed', '--index-url', 'https://pypi.org/simple', '--report', str(report), '-r', str(lock)])
            self.assertEqual(calls[1].args[0], prefix + ['check'])
            for call in calls:
                self.assertEqual(call.kwargs['cwd'], self.root)
                self.assertTrue(call.kwargs['check'])
                self.assertEqual(call.kwargs['env']['PIP_CONFIG_FILE'], os.devnull)
            run.side_effect = subprocess.CalledProcessError(1, 'pip')
            with self.assertRaises(subprocess.CalledProcessError):
                dep.install(python, lock, report)

    def test_audit_orchestration(self):
        self.write_locks()
        locks = [self.root / name for name in dep.LOCKS]
        output = self.root / 'reports'
        output.mkdir()
        python = self.root / 'audit-env/bin/python'
        for label in ('application', 'auditor'):
            (output / f'ci-{label}-audit.json').write_text('stale')

        def audit_command(*args):
            self.assertEqual(args[:3], (python, '-m', 'pip_audit'))
            self.assertIn('--strict', args)
            self.assertIn('--require-hashes', args)
            self.assertIn('--disable-pip', args)
            report = args[args.index('--output') + 1]
            self.assertFalse(report.exists())
            targets = args[-1].read_text()
            self.assertNotIn('dgm-source-monitor', targets)
            entries = [{'name': dep.PIN.fullmatch(line)[1], 'version': dep.PIN.fullmatch(line)[2], 'vulns': []} for line in targets.splitlines()]
            report.write_text(json.dumps({'dependencies': entries}))

        with patch.object(dep, 'new_env', return_value=python) as env, \
                patch.object(dep, 'install') as install, patch.object(dep, 'run', side_effect=audit_command) as run:
            dep.audit_locks(locks, self.root, output)
            env.assert_called_once_with(self.root / 'audit-env')
            install.assert_called_once_with(python, locks[1], output / 'ci-auditor-install.json')
            self.assertEqual(run.call_count, 2)
            self.assertEqual((self.root / 'application.txt').read_text(), dep.read_lock(locks[0], False))
            self.assertEqual((self.root / 'auditor.txt').read_text(), dep.read_lock(locks[1], True))

    def test_generate_publication_after_success_only(self):
        auditor = self.write_locks()
        locks = [self.root / name for name in dep.LOCKS]
        before = [p.read_bytes() for p in locks]
        candidate = copy.deepcopy(self.report)
        candidate['install'][0]['metadata']['version'] = '2.0.0'
        work, output = self.root / 'work', self.root / 'reports'
        work.mkdir()
        output.mkdir()

        def resolve(python, *args):
            self.assertEqual(python, work / 'resolver/bin/python')
            self.assertIn('--dry-run', args)
            self.assertIn('--only-binary=:all:', args)
            report = args[args.index('--report') + 1]
            report.write_text(json.dumps(auditor if args[-1] == dep.AUDITOR else candidate))

        with patch.object(dep, 'new_env', side_effect=lambda directory: directory / 'bin/python'), \
                patch.object(dep, 'pip', side_effect=resolve), patch.object(dep, 'install') as install, \
                patch.object(dep, 'audit_locks', side_effect=ValueError('audit failed')) as audit:
            with self.assertRaisesRegex(ValueError, 'audit failed'):
                dep.generate(work, output)
            self.assertEqual([p.read_bytes() for p in locks], before)
            install.assert_called_once_with(work / 'test-env/bin/python', work / dep.LOCKS[0], output / 'ci-python-install.json')
            audit.side_effect = None
            dep.generate(work, output)
            self.assertEqual(locks[0].read_text(), dep.from_report(candidate, False))
            self.assertEqual(locks[1].read_text(), dep.from_report(auditor, True))

    def test_cli_dispatch_and_entry_failure(self):
        self.write_locks()
        locks = [self.root / name for name in dep.LOCKS]
        output = self.root / 'reports'
        with patch.object(dep, 'target_check'), patch.object(dep, 'generate') as generate, \
                patch.object(dep, 'install') as install, patch.object(dep, 'audit_locks') as audit:
            for action in ('check', 'generate', 'install', 'audit'):
                with self.subTest(action=action), patch('sys.argv', ['dependencies.py', action, '--output', str(output)]):
                    dep.main()
            self.assertFalse(Path(generate.call_args.args[0]).exists())
            self.assertEqual(generate.call_args.args[1], output)
            install.assert_called_once_with(sys.executable, locks[0], output / 'ci-python-install.json')
            self.assertEqual(audit.call_args.args[0], locks)
            self.assertFalse(Path(audit.call_args.args[1]).exists())
            self.assertEqual(audit.call_args.args[2], output)
        with patch('sys.argv', ['dependencies.py', 'check']), patch.object(dep.platform, 'machine', return_value='aarch64'):
            with self.assertRaises(SystemExit) as exit_:
                runpy.run_path(dep.__file__, run_name='__main__')
        self.assertIn('CI dependency verification failed: CI locks require', str(exit_.exception.code))


if __name__ == '__main__':
    unittest.main()
