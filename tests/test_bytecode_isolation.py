"""Exercise the real entry point before GUI/application imports, in subprocesses."""
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import shutil
import socket
import subprocess  # nosec B404 - fixed interpreter/launcher regression fixtures
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ENTRY = 'picture-frame.py'
LAUNCHER = 'start-picture-frame.bash'
APP = 'picture-frame'
FIRST_MODULE = 'picturesDB5'

# Stop at the first project import, after observing the real startup block.
# In restart mode replace the process with the same script and arguments.
PROBE = '''import json, os, sys
print(json.dumps([os.getpid(), sys.pycache_prefix,
                  os.environ.get("PYTHONPYCACHEPREFIX"), sys.argv[1:]]), flush=True)
if os.environ.get("BYTECODE_TEST_RESTART") == "first":
    os.environ["BYTECODE_TEST_RESTART"] = "second"
    entry = os.path.abspath(sys.argv[0])
    os.chdir(os.environ["HOME"])
    os.execv(sys.executable, [sys.executable, entry, *sys.argv[1:]])
raise SystemExit(0)
'''


class BytecodeIsolationTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.project = self.root / 'synced source'
        self.project.mkdir()
        # Only fixture contents are required. Synced filesystems can reject
        # extended-attribute reads even when the source contents are readable.
        shutil.copyfile(ROOT / ENTRY, self.project / ENTRY)
        shutil.copyfile(ROOT / LAUNCHER, self.project / LAUNCHER)
        (self.project / LAUNCHER).chmod(0o700)
        shutil.copytree(ROOT / 'envconfigparser', self.project / 'envconfigparser',
                        ignore=shutil.ignore_patterns('__pycache__'))
        (self.project / 'picture-frame.ini').write_text('[DEFAULT]\nWEB_DIR =\n')
        self.env = os.environ.copy()
        for key in ('PYTHONPYCACHEPREFIX', 'PYTHONPATH', 'PYTHONHOME',
                    'PYTHONDONTWRITEBYTECODE', 'PYTHONOPTIMIZE',
                    'COVERAGE_PROCESS_START', 'BYTECODE_TEST_RESTART'):
            self.env.pop(key, None)
        self.env.update(HOME=str(self.home), PYTHON=sys.executable)
        self.default = self.home / '.cache' / APP / 'pycache' / socket.gethostname()
        source = self.project / (FIRST_MODULE + '.py')
        source.write_text(PROBE, encoding='utf-8')
        self.corrupt = (self.project / '__pycache__' /
                        (FIRST_MODULE + '.' + sys.implementation.cache_tag + '.pyc'))
        # A valid magic number and source timestamp, but no marshalled code.
        py_compile.compile(str(source), cfile=str(self.corrupt), doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        self.truncated = self.corrupt.read_bytes()[:16]
        self.assertEqual(self.truncated[:4], importlib.util.MAGIC_NUMBER)
        self.corrupt.write_bytes(self.truncated)

    def invoke(self, *args):
        return subprocess.run(args, cwd=self.project, env=self.env,
                              capture_output=True, text=True, timeout=30,
                              check=False)  # nosec B603 - temporary local fixture

    def verify(self, result, prefix, count=1):
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(rows), count)
        for pid, active, inherited, arguments in rows:
            self.assertEqual(active, str(prefix))
            self.assertEqual(inherited, str(prefix))
            self.assertEqual(arguments, ['--no-auto-restart'])
            self.assertEqual(pid, rows[0][0])
        self.assertEqual(self.corrupt.read_bytes(), self.truncated)
        self.assertTrue(any(prefix.rglob(FIRST_MODULE + '.*.pyc')))

    def test_direct_launch_bypasses_reproduced_corrupt_cache(self):
        failure = self.invoke(sys.executable, '-c', 'import ' + FIRST_MODULE)
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn('EOFError', failure.stderr)
        self.verify(self.invoke(sys.executable, ENTRY, '--no-auto-restart'), self.default)

    def test_public_launcher_bypasses_corrupt_cache(self):
        self.verify(self.invoke('bash', LAUNCHER, '--no-auto-restart'), self.default)

    def test_explicit_environment_prefix_is_preserved(self):
        custom = self.home / 'custom cache'
        self.env['PYTHONPYCACHEPREFIX'] = str(custom)
        self.verify(self.invoke(sys.executable, ENTRY, '--no-auto-restart'), custom)

    def test_explicit_interpreter_prefix_survives_process_replacement(self):
        custom = self.project / '../custom cache'
        self.env['PYTHONPYCACHEPREFIX'] = str(self.home / 'ignored')
        self.env['BYTECODE_TEST_RESTART'] = 'first'
        self.verify(self.invoke(sys.executable, '-X', 'pycache_prefix=' + str(custom),
                                ENTRY, '--no-auto-restart'), custom.resolve(), 2)

    def test_default_prefix_survives_process_replacement(self):
        self.env['BYTECODE_TEST_RESTART'] = 'first'
        self.verify(self.invoke(sys.executable, ENTRY, '--no-auto-restart'), self.default, 2)


if __name__ == '__main__':
    unittest.main()
