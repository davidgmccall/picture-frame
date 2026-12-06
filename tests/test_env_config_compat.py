"""Regression tests for the bundled EnvConfigParser."""
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pictureframe.configuration import ConfigurationError, load_config
from envconfigparser import EnvConfigParser


class EnvConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.script = Path(tmp.name) / 'picture-frame.py'
        self.host = socket.gethostname()
        env = patch.dict(os.environ, {'PF_TEST_ROOT': tmp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def load(self, content, required):
        self.script.with_suffix('.ini').write_text(content)
        return load_config(self.script, self.host, required)

    def test_typed_values_and_environment(self):
        cfg = self.load(f'[DEFAULT]\nCOUNT=2\n[{self.host}]\nCOUNT=3\nFLAG=yes\nRATE=1.5\nITEMS=[1, 2]\nEMPTY=none\nIMAGE_DIR=${{PF_TEST_ROOT}}\nDOUBLE=2*3\n', ('COUNT','FLAG','RATE','ITEMS','EMPTY','IMAGE_DIR','DOUBLE'))
        section = cfg[self.host]
        self.assertEqual(section['COUNT'], 3)
        self.assertIs(section['FLAG'], True)
        self.assertEqual(section['RATE'], 1.5)
        self.assertEqual(section['ITEMS'], [1, 2])
        self.assertIsNone(section['EMPTY'])
        self.assertTrue(section['IMAGE_DIR'].endswith('/'))
        self.assertEqual(section['DOUBLE'], 6)
        self.assertEqual(os.environ['COUNT'], '3')

    def test_missing_options(self):
        with self.assertRaisesRegex(ConfigurationError, 'missing options: A, B'):
            self.load(f'[{self.host}]\nPRESENT=none\n', ('A','B'))

    def test_default_only(self):
        cfg = self.load('[DEFAULT]\nCOUNT=2\n', ('COUNT',))
        self.assertEqual(cfg[self.host]['COUNT'], 2)

    def test_invalid_expression(self):
        with self.assertRaises(ConfigurationError):
            self.load(f'[{self.host}]\nITEMS=[invalid_name]\n', ('ITEMS',))

    def test_boolean_and_arithmetic_variants(self):
        cfg = EnvConfigParser()
        cfg.read_string('[DEFAULT]\nOFF=no\nEXPR=2*3 + -4 + +5\nBAD=2*3 + unknown\n')
        self.assertIs(cfg['DEFAULT']['OFF'], False)
        self.assertEqual(cfg['DEFAULT']['EXPR'], 7)
        with self.assertRaisesRegex(ValueError, 'Unsupported configuration arithmetic'):
            cfg['DEFAULT']['BAD']

    def test_path_expansion_and_unmatched_paths(self):
        root = self.script.parent
        (root / 'photo.jpg').touch()
        cfg = EnvConfigParser()
        cfg.read_string(f'[DEFAULT]\nPHOTO_FILE={root}//*.jpg\nMISSING_FILE={root}/missing*\nEMPTY_DIR=\nREADY_DIR={root}/\n')
        section = cfg['DEFAULT']
        self.assertEqual(section['PHOTO_FILE'], str(root / 'photo.jpg'))
        self.assertEqual(section['MISSING_FILE'], str(root / 'missing*'))
        self.assertEqual(section['EMPTY_DIR'], '')
        self.assertEqual(section['READY_DIR'], str(root) + '/')

    def test_read_missing_and_existing_environment(self):
        cfg = EnvConfigParser()
        self.assertEqual(cfg.read(self.script.with_suffix('.missing')), [])
        os.environ['COUNT'] = 'existing'
        path = self.script.with_suffix('.ini')
        path.write_text('[DEFAULT]\nCOUNT=3\n')
        self.assertEqual(cfg.read(path), [str(path)])
        self.assertEqual(os.environ['COUNT'], 'existing')
        self.assertEqual(cfg['DEFAULT']['COUNT'], 3)

    def test_get_fallback_and_raw_values(self):
        cfg = EnvConfigParser()
        cfg.read_string('[DEFAULT]\nCOUNT=3\n[other]\nCOUNT=4\n')
        self.assertIsNone(cfg.get('DEFAULT', 'missing'))
        self.assertEqual(cfg.get('DEFAULT', 'missing', fallback=7), 7)
        self.assertEqual(cfg.get('DEFAULT', 'COUNT', raw=True), '3')
        self.assertEqual(cfg['other']['COUNT'], 4)
        self.assertEqual(cfg['unknown']['COUNT'], 3)

    def test_conversion_precedes_path_expansion(self):
        cfg = EnvConfigParser()
        cfg.read_string('[DEFAULT]\nCOUNT_DIR=+12\nFLAG_FILE=no\nEXPR_DIR=2*3\nVALUE_DIR=none\nLIST_FILE=[1, 2]\nTEXT=plain//text\n')
        section = cfg['DEFAULT']
        self.assertEqual(section['COUNT_DIR'], 12)
        self.assertIs(section['FLAG_FILE'], False)
        self.assertEqual(section['EXPR_DIR'], 6)
        self.assertIsNone(section['VALUE_DIR'])
        self.assertEqual(section['LIST_FILE'], [1, 2])
        self.assertEqual(section['TEXT'], 'plain//text')
