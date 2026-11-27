"""Execute real CLI entry points without opening a GUI or database."""
import os
import runpy
import sys
import time
import unittest
from collections import defaultdict
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch, Mock
from pictureframe import configuration, push_notifications
from test_support import load_database

ROOT = Path(__file__).resolve().parents[1]


class EntryPointTests(unittest.TestCase):
    def test_frame_help(self):
        config = defaultdict(lambda: defaultdict(lambda: None))
        path = str(ROOT / 'picture-frame.py')
        try:
            with patch.dict(sys.modules, {'picturesDB5': load_database(), 'lux_temp': None, 'enviro_display': None}), patch.object(configuration, 'load_config', return_value=config), patch.dict(os.environ), patch.object(sys, 'path', sys.path.copy()), patch.object(sys, 'argv', [path, '--nopushover', '--help']), patch.object(push_notifications, 'configure'), patch.object(push_notifications, 'push_message'), patch('unbuflogger.UnbufferedLogger'), patch.object(os, 'nice', return_value=0), patch('tkinter.Tk') as tk, redirect_stdout(StringIO()) as output:
                with self.assertRaises(SystemExit) as caught:
                    runpy.run_path(path, run_name='__main__')
                self.assertIsNone(caught.exception.code)
                self.assertIn('picture-frame.py [help]', output.getvalue())
                tk.assert_not_called()
        finally:
            time.tzset()

    def test_database_missing_xmp(self):
        with patch.dict(sys.modules, {'libxmp': None, 'libxmp.utils': None}), patch.object(configuration, 'load_config') as config, redirect_stderr(StringIO()) as output:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(ROOT / 'picturesDB5.py'), run_name='__main__')
        self.assertEqual(caught.exception.code, 1)
        self.assertIn('Picture scanning unavailable', output.getvalue())
        config.assert_not_called()
