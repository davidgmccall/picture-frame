"""Regression tests for the narrowly scoped application audit exception."""
from datetime import date
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import dependencies as dep


class AuditExceptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.report = self.root / 'audit.json'
        self.targets = 'pillow==13.0.0 --hash=sha256:' + 'a' * 64 + '\n'
        self.finding = {'id': 'CVE-2026-137940', 'aliases': ['GHSA-rr9w-vmjp-9cg9'],
                        'fix_versions': [], 'description': 'Original finding retained'}
        self.entry = {'name': 'pillow', 'version': '13.0.0', 'vulns': [self.finding]}
        expiry = patch.object(dep, 'EXCEPTION_EXPIRES', date.max)
        expiry.start()
        self.addCleanup(expiry.stop)

    def save(self, entries):
        self.report.write_text(json.dumps({'dependencies': entries}))

    def test_exact_finding_retained_and_clean_audit(self):
        self.save([self.entry])
        before = self.report.read_bytes()
        with patch('builtins.print') as printed:
            dep.verify_audit(self.report, self.targets, audit=False, returncode=1)
        self.assertIn('CVE-2026-137940', printed.call_args.args[0])
        self.assertEqual(self.report.read_bytes(), before)
        self.save([dict(self.entry, vulns=[])])
        dep.verify_audit(self.report, self.targets, audit=False)
        dep.verify_audit(self.report, self.targets, audit=True)

    def test_reject_all_other_findings_and_bad_reports(self):
        cases = [
            (dict(self.entry, name='requests'), self.targets.replace('pillow', 'requests')),
            (dict(self.entry, version='13.0.1'), self.targets.replace('13.0.0', '13.0.1')),
            (dict(self.entry, vulns=[dict(self.finding, id='CVE-other')]), self.targets),
            (dict(self.entry, vulns=[dict(self.finding, fix_versions=['13.1.0'])]), self.targets),
            (dict(self.entry, vulns=[{'id': self.finding['id']}]), self.targets),
            (dict(self.entry, vulns=[self.finding, {'id': 'CVE-other'}]), self.targets),
            (dict(self.entry, vulns=[self.finding, self.finding]), self.targets),
            (dict(self.entry, skip_reason='failed'), self.targets),
            (dict(self.entry, vulns=None), self.targets),
        ]
        for entry, targets in cases:
            with self.subTest(entry=entry):
                self.save([entry])
                with self.assertRaises(ValueError):
                    dep.verify_audit(self.report, targets, audit=False, returncode=1)
        for entries in ([], [self.entry, self.entry], [dict(self.entry, vulns=[])],
                        [self.entry, {'name': 'extra', 'version': '1', 'vulns': []}]):
            self.save(entries)
            with self.assertRaises(ValueError):
                dep.verify_audit(self.report, self.targets, audit=False, returncode=1)
        self.save([self.entry])
        with self.assertRaises(ValueError):
            dep.verify_audit(self.report, self.targets, audit=False, returncode=0)
        with self.assertRaises(ValueError):
            dep.verify_audit(self.report, self.targets, audit=True, returncode=1)
        with patch.object(dep, 'EXCEPTION_EXPIRES', date.min), self.assertRaises(ValueError):
            dep.verify_audit(self.report, self.targets, audit=False, returncode=1)

    def test_audit_process_status_and_both_locks(self):
        output = self.root / 'reports'
        output.mkdir()
        locks = [self.root / 'application.lock', self.root / 'auditor.lock']
        auditor_targets = 'pip-audit==2.10.1 --hash=sha256:' + 'b' * 64 + '\n'
        auditor_entry = {'name': 'pip-audit', 'version': '2.10.1', 'vulns': []}
        scenario = {'app': 1, 'auditor': 0, 'missing': False}
        def fake_run(*args):
            report = args[args.index('--output') + 1]
            application = report.name == 'ci-application-audit.json'
            if not (application and scenario['missing']):
                report.write_text(json.dumps({'dependencies': [self.entry if application else auditor_entry]}))
            status = scenario['app' if application else 'auditor']
            if status:
                raise subprocess.CalledProcessError(status, 'pip_audit')
        with patch.object(dep, 'new_env'), patch.object(dep, 'install'), \
                patch.object(dep, 'read_lock', side_effect=lambda lock, audit: auditor_targets if audit else self.targets), \
                patch.object(dep, 'run', side_effect=fake_run) as run:
            dep.audit_locks(locks, self.root, output)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(json.loads((output / 'ci-application-audit.json').read_text())['dependencies'], [self.entry])
            scenario['app'] = 2
            with self.assertRaises(subprocess.CalledProcessError):
                dep.audit_locks(locks, self.root, output)
            scenario.update(app=1, auditor=1)
            with self.assertRaises(subprocess.CalledProcessError):
                dep.audit_locks(locks, self.root, output)
            scenario.update(auditor=0, missing=True)
            with self.assertRaises(FileNotFoundError):
                dep.audit_locks(locks, self.root, output)
            scenario.update(missing=False, app=0)
            with self.assertRaises(ValueError):
                dep.audit_locks(locks, self.root, output)
