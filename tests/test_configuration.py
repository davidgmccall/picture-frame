import configparser
import tempfile
import unittest
from pathlib import Path
from pictureframe.configuration import ConfigurationError, FRAME_REQUIRED, DATABASE_REQUIRED, load_config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.script = Path(self.tmp.name) / 'picture-frame.py'
        self.ini = self.script.with_suffix('.ini')

    def load(self, keys=('A',)):
        return load_config(self.script, 'host', keys, configparser.ConfigParser)

    def test_missing_file(self):
        with self.assertRaisesRegex(ConfigurationError, 'file not found'):
            self.load()

    def test_missing_section(self):
        self.ini.write_text('[other]\nA=1\n')
        with self.assertRaisesRegex(ConfigurationError, 'missing section'):
            self.load()

    def test_defaults_and_override(self):
        self.ini.write_text('[DEFAULT]\nA=1\nB=2\n[host]\nA=3\n')
        config = self.load(('A', 'B'))
        self.assertEqual(config['host']['A'], '3')
        self.assertEqual(config['host']['B'], '2')

    def test_reports_all_missing(self):
        self.ini.write_text('[host]\nsecret=private\n')
        with self.assertRaisesRegex(ConfigurationError, 'missing options: A, B') as cm:
            self.load(('A', 'B'))
        self.assertNotIn('private', str(cm.exception))

    def test_malformed_file(self):
        self.ini.write_text('secret=private\n')
        with self.assertRaisesRegex(ConfigurationError, 'Unable to read') as cm:
            self.load()
        self.assertNotIn('private', str(cm.exception))

    def test_invalid_interpolation(self):
        self.ini.write_text('[host]\nA=%(missing)s\n')
        with self.assertRaisesRegex(ConfigurationError, 'invalid options: A'):
            self.load()

    def test_obsolete_time_options_not_required(self):
        self.ini.write_text('[host]\n' + ''.join(f'{key}=1\n' for key in FRAME_REQUIRED
                                                  if key not in ('AFTER_TIME_HOME', 'AFTER_TIME_NOT_HOME')))
        config = self.load(FRAME_REQUIRED)
        self.assertEqual(config['host']['ANIMATION_DURATION'], '1')
        self.assertNotIn('AFTER_TIME_HOME', config['host'])
        self.assertNotIn('AFTER_TIME_NOT_HOME', config['host'])

    def test_unused_frame_options_not_required(self):
        obsolete = {'FRAME_FILE', 'JSON_FILE', 'LOG_NUMBER', 'LOG_SIZE',
                    'NUM_IMAGES', 'WEBSERVER_LOG_FILE', 'IMGUR_CLIENT_ID',
                    'IMGUR_CLIENT_SECRET'}
        self.assertTrue(obsolete.isdisjoint(FRAME_REQUIRED))
        self.assertIn('FRAME_FILE', DATABASE_REQUIRED)
        self.ini.write_text('[host]\n' + ''.join(f'{key}=1\n' for key in FRAME_REQUIRED))
        config = self.load(FRAME_REQUIRED)
        self.assertTrue(all(key not in config['host'] for key in obsolete))

    def test_obsolete_options_not_required_by_either_application(self):
        obsolete = {'AFTER_TIME_HOME', 'AFTER_TIME_NOT_HOME', 'DROPBOX_DIR',
                    'JSON_FILE', 'LOG_SIZE', 'LOG_NUMBER', 'NUM_IMAGES',
                    'IMGUR_CLIENT_ID', 'IMGUR_CLIENT_SECRET'}
        for required in (FRAME_REQUIRED, DATABASE_REQUIRED):
            with self.subTest(required=required):
                self.assertTrue(obsolete.isdisjoint(required))
                self.ini.write_text('[host]\n' + ''.join(f'{key}=1\n' for key in required))
                config = self.load(required)
                self.assertTrue(all(key not in config['host'] for key in obsolete))

    def test_invalid_numeric_ranges_are_reported_together(self):
        self.ini.write_text('[host]\nNEW_IMAGE_STEPS=0\nANIMATION_DURATION=-1\nVIEW_DURATION=nan\nWAIT_SECS=-2\n')
        with self.assertRaisesRegex(ConfigurationError, 'invalid options: NEW_IMAGE_STEPS, ANIMATION_DURATION, VIEW_DURATION, WAIT_SECS'):
            self.load(('NEW_IMAGE_STEPS', 'ANIMATION_DURATION', 'VIEW_DURATION', 'WAIT_SECS'))

    def test_valid_numeric_boundaries(self):
        self.ini.write_text('[host]\nNEW_IMAGE_STEPS=1\nANIMATION_DURATION=0\nVIEW_DURATION=0.5\nWAIT_SECS=0\n')
        self.load(('NEW_IMAGE_STEPS', 'ANIMATION_DURATION', 'VIEW_DURATION', 'WAIT_SECS'))

    def test_typed_numeric_validation(self):
        from pictureframe.configuration import _validate_option
        for value in (True, None, 1.5, float('inf'), -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _validate_option('NEW_IMAGE_STEPS', value)
        _validate_option('VIEW_DURATION', 0.5)

    def test_production_parser_defaults_without_hostname_section(self):
        from unittest.mock import patch
        import os
        self.ini.write_text('[DEFAULT]\nNEW_IMAGE_STEPS=3\nWAIT_SECS=0\n')
        with patch.dict(os.environ):
            config = load_config(self.script, 'unlisted-host', ('NEW_IMAGE_STEPS', 'WAIT_SECS'))
        self.assertEqual(config['unlisted-host']['NEW_IMAGE_STEPS'], 3)
        self.assertEqual(config['unlisted-host']['WAIT_SECS'], 0)

    def test_messaging_recipients(self):
        from pictureframe.configuration import messaging_recipients
        self.assertEqual(messaging_recipients({}), ({}, ''))
        self.ini.write_text('[DEFAULT]\nTEXT_RECIPIENTS={"One":"+15550100001","Two":"002"}\nTEXT_DEFAULT_RECIPIENT=Two\n')
        from unittest.mock import patch
        import os
        with patch.dict(os.environ):
            config = load_config(self.script, 'host', ())
        self.assertEqual(messaging_recipients(config['host']), ({'One':'+15550100001','Two':'002'}, 'Two'))
        self.assertEqual(messaging_recipients({'TEXT_RECIPIENTS':'{"One":"001"}'}), ({'One':'001'}, 'One'))

    def test_invalid_messaging_recipients(self):
        from pictureframe.configuration import messaging_recipients
        for raw, default in [('bad', ''), ('null', ''), ('[]', ''), ('{"":"001"}', ''), ('{"One":123}', ''), ('{"One":""}', ''), ('{"One":"001"}', 'Unknown')]:
            with self.subTest(raw=raw), self.assertRaisesRegex(ConfigurationError, 'Invalid TEXT_RECIPIENTS'):
                messaging_recipients({'TEXT_RECIPIENTS':raw, 'TEXT_DEFAULT_RECIPIENT':default})

    def test_combined_required_errors_keep_order_and_hide_values(self):
        self.ini.write_text('[host]\nWAIT_SECS=private-value\nNEW_IMAGE_STEPS=0\n')
        with self.assertRaises(ConfigurationError) as cm:
            self.load(('B', 'WAIT_SECS', 'A', 'NEW_IMAGE_STEPS'))
        self.assertIn('missing options: B, A; invalid options: WAIT_SECS, NEW_IMAGE_STEPS', str(cm.exception))
        self.assertNotIn('private-value', str(cm.exception))

    def test_frame_settings_keep_live_section_and_independent_recipients(self):
        import os
        from unittest.mock import patch
        from pictureframe.configuration import load_frame_settings
        defaults = {key: '1' for key in FRAME_REQUIRED}
        defaults.update(TEXT_RECIPIENTS='{"One":"001","Two":"002"}',
                        TEXT_DEFAULT_RECIPIENT='Two',
                        WEATHER_API_KEY='${PF_TEST_WEATHER_KEY}')
        self.ini.write_text('[DEFAULT]\n' + ''.join(
            f'{key}={value}\n' for key, value in defaults.items())
            + '[host]\nVIEW_DURATION=7\n')
        with patch.dict(os.environ, {'PF_TEST_WEATHER_KEY': 'first'}, clear=True):
            first, recipients, default = load_frame_settings(self.script, 'host')
            self.assertEqual(first['VIEW_DURATION'], 7)
            self.assertEqual(first['WEATHER_API_KEY'], 'first')
            self.assertEqual(os.environ['NEW_IMAGE_STEPS'], '1')
            self.assertEqual(default, 'Two')
            self.assertEqual(recipients, {'One': '001', 'Two': '002'})
            os.environ['PF_TEST_WEATHER_KEY'] = 'second'
            self.assertEqual(first['WEATHER_API_KEY'], 'second')
            recipients['One'] = 'changed'
            second, other, other_default = load_frame_settings(self.script, 'host')
            self.assertIsNot(first, second)
            self.assertEqual(other, {'One': '001', 'Two': '002'})
            self.assertEqual(other_default, 'Two')
            second['VIEW_DURATION'] = '9'
            self.assertEqual(first['VIEW_DURATION'], 7)
            self.assertEqual(second['VIEW_DURATION'], 9)

    def test_disappearing_required_option_is_reported_missing(self):
        from pictureframe.configuration import _required_option_problems
        class Disappearing(dict):
            def __getitem__(self, key):
                raise KeyError(key)
        self.assertEqual(_required_option_problems(Disappearing(WAIT_SECS=1), ('WAIT_SECS',)),
                         ['missing options: WAIT_SECS'])

    def test_missing_startup_paths_fall_back(self):
        from pictureframe.configuration import resolve_frame_paths, log_paths
        from unittest.mock import patch
        with patch.object(log_paths, 'fallback_log_path', return_value='fallback.log') as fallback:
            self.assertEqual(resolve_frame_paths('/nonexistent-directory/frame.log',
                                                 '/nonexistent-directory/temperature'),
                             ('fallback.log', None))
        fallback.assert_called_once_with('picture-frame.log')
