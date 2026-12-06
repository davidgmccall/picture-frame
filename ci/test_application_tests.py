"""Offline checks of the CI application-test gate."""
import hashlib
import io
import os
import runpy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import application_tests as app


class ApplicationTestGateTests(unittest.TestCase):
    def setUp(self):
        self.data = b'# verified test source\n'
        self.digest = patch.object(app, 'SHA256', hashlib.sha256(self.data).hexdigest())
        self.digest.start()
        self.addCleanup(self.digest.stop)

    def test_pinned_download_and_hash(self):
        with patch.object(app, 'build_opener') as build:
            opener = build.return_value
            opener.open.return_value = io.BytesIO(self.data)
            self.assertEqual(app.verified_source(), self.data)
            opener.open.assert_called_once_with(app.URL, timeout=30)
            self.assertIn(app.REVISION, app.URL)
            self.assertIsInstance(build.call_args.args[0], app.NoRedirect)
            opener.open.return_value = io.BytesIO(b'changed')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                app.verified_source()
            opener.open.return_value = io.BytesIO(b'x' * (app.MAX_BYTES + 1))
            with self.assertRaisesRegex(ValueError, 'size'):
                app.verified_source()
        with self.assertRaisesRegex(ValueError, 'redirect'):
            app.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid')

    def test_offline_source_and_failure_before_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'pushover.py'
            path.write_bytes(self.data)
            with patch.object(app, 'run_suite', return_value=0) as run, patch.object(app, 'build_opener') as build:
                self.assertEqual(app.main(['--pushover-source', str(path)]), 0)
                run.assert_called_once_with(self.data)
                path.write_bytes(b'changed')
                self.assertEqual(app.main(['--pushover-source', str(path)]), 1)
                path.unlink()
                self.assertEqual(app.main(['--pushover-source', str(path)]), 1)
                self.assertEqual(run.call_count, 1)
                build.assert_not_called()
        with patch.object(app, 'verified_source', side_effect=OSError('offline')), patch.object(app, 'run_suite') as run:
            self.assertEqual(app.main([]), 1)
            run.assert_not_called()

    def test_required_discovery_and_private_verified_copy(self):
        cases = [Mock(spec=unittest.TestCase) for _ in app.REQUIRED]
        for case, name in zip(cases, sorted(app.REQUIRED), strict=True):
            case.id.return_value = name
        suite = unittest.TestSuite([unittest.TestSuite(cases)])
        seen = []

        def run(discovered):
            self.assertIs(discovered, suite)
            path = Path(os.environ['PUSHOVER_TEST_SOURCE'])
            self.assertEqual(path.read_bytes(), self.data)
            seen.append(path)
            return Mock(wasSuccessful=Mock(return_value=True), skipped=[], testsRun=4)

        with patch.dict(os.environ, {'PUSHOVER_TEST_SOURCE': 'original'}), \
                patch.object(app.unittest.defaultTestLoader, 'discover', return_value=suite) as discover, \
                patch.object(app.unittest, 'TextTestRunner') as runner:
            runner.return_value.run.side_effect = run
            self.assertEqual(app.run_suite(self.data), 0)
            self.assertEqual(os.environ['PUSHOVER_TEST_SOURCE'], 'original')
            self.assertFalse(seen[0].exists())
            discover.assert_called_once_with(str(app.ROOT / 'tests'))
            runner.return_value.run.reset_mock()
            discover.return_value = unittest.TestSuite(cases[:-1])
            self.assertEqual(app.run_suite(self.data), 1)
            runner.return_value.run.assert_not_called()

    def test_skips_and_failures_fail_gate(self):
        cases = [Mock(spec=unittest.TestCase) for _ in app.REQUIRED]
        for case, name in zip(cases, sorted(app.REQUIRED), strict=True):
            case.id.return_value = name
        suite = unittest.TestSuite(cases)
        with patch.object(app.unittest.defaultTestLoader, 'discover', return_value=suite), \
                patch.object(app.unittest, 'TextTestRunner') as runner:
            for success, skipped in ((True, [(cases[0], 'skip')]), (False, [])):
                with self.subTest(success=success, skipped=bool(skipped)):
                    runner.return_value.run.return_value = Mock(wasSuccessful=Mock(return_value=success), skipped=skipped)
                    self.assertEqual(app.run_suite(self.data), 1)

    def test_cli_rejects_unverified_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.py'
            with patch('sys.argv', ['application_tests.py', '--pushover-source', str(path)]):
                with self.assertRaises(SystemExit) as exit_:
                    runpy.run_path(app.__file__, run_name='__main__')
            self.assertEqual(exit_.exception.code, 1)
