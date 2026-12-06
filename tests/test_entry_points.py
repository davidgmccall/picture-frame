"""Execute real CLI entry points without opening a GUI or database."""
import os
import runpy
import shutil
import subprocess  # nosec B404 - fixed local entry-point regression fixtures
import sys
import time
import unittest
from collections import defaultdict
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from pictureframe import configuration, push_notifications, web_server
from test_support import load_database, temporary_root

ROOT = Path(__file__).resolve().parents[1]


class EntryPointTests(unittest.TestCase):
    def test_frame_help(self):
        path = str(ROOT / 'picture-frame.py')
        with patch.dict(sys.modules, {'picturesDB5': None}), patch.object(configuration, 'load_config') as config, patch.object(push_notifications, 'configure') as notify, patch.object(sys, 'argv', [path, '--nopushover', '--help']), redirect_stdout(StringIO()) as output:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(path, run_name='__main__')
        self.assertIsNone(caught.exception.code)
        self.assertIn('picture-frame.py [help]', output.getvalue())
        config.assert_not_called()
        notify.assert_not_called()

    def test_real_help_without_configuration_or_application_imports(self):
        work = temporary_root(self)
        path = work / 'picture-frame.py'
        launcher = work / 'start-picture-frame.bash'
        shutil.copyfile(ROOT / path.name, path)
        shutil.copyfile(ROOT / launcher.name, launcher)
        (work / 'picturesDB5.py').write_text('raise RuntimeError("application import attempted")\n')
        env = os.environ.copy()
        env.update(HOME=str(work), PYTHON=sys.executable, XDG_STATE_HOME=str(work / 'state'))
        for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONPYCACHEPREFIX', 'COVERAGE_PROCESS_START'):
            env.pop(key, None)
        for command in ([sys.executable, '-S', str(path), '--help'],
                        ['bash', str(launcher), '--nopushover', 'help'],
                        [sys.executable, '-S', str(path), '-h']):
            with self.subTest(command=command):
                result = subprocess.run(command, cwd=work, env=env, capture_output=True,
                                        text=True, timeout=30, check=False)  # nosec B603
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), 'picture-frame.py [help] [--nopushover] [--no-auto-restart] [--no-deploy]')
                self.assertEqual(result.stderr, '')
                self.assertFalse((work / 'picture-frame.ini').exists())
                self.assertFalse((work / 'state').exists())
        # Non-help still proceeds to the real application import boundary.
        result = subprocess.run([sys.executable, '-S', str(path), '--nopushover'],
                                cwd=work, env=env, capture_output=True, text=True,
                                timeout=30, check=False)  # nosec B603
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('application import attempted', result.stderr)

    def test_real_entry_dispatches_nonhelp(self):
        config = defaultdict(lambda: defaultdict(lambda: None))
        path = str(ROOT / 'picture-frame.py')
        try:
            with patch.dict(sys.modules, {'picturesDB5': load_database(), 'lux_temp': None, 'enviro_display': None}), patch.object(configuration, 'load_config', return_value=config), patch.dict(os.environ), patch.object(sys, 'pycache_prefix', sys.pycache_prefix), patch.object(sys, 'path', sys.path.copy()), patch.object(sys, 'argv', [path, '--nopushover']), patch.object(web_server, 'configure_access', side_effect=SystemExit(23)) as configure:
                with self.assertRaises(SystemExit) as caught:
                    runpy.run_path(path, run_name='__main__')
                self.assertEqual(caught.exception.code, 23)
                configure.assert_called_once()
        finally:
            time.tzset()

    def test_database_missing_xmp(self):
        with patch.dict(sys.modules, {'libxmp': None, 'libxmp.utils': None}), patch.object(configuration, 'load_config') as config, redirect_stderr(StringIO()) as output:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(ROOT / 'picturesDB5.py'), run_name='__main__')
        self.assertEqual(caught.exception.code, 1)
        self.assertIn('Picture scanning unavailable', output.getvalue())
        config.assert_not_called()
