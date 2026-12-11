"""Shared configuration loading and required-option validation."""
from pathlib import Path
import math
import os
import json
from configparser import Error as ParserError
from pictureframe import log_paths


class ConfigurationError(Exception):
    """Configuration cannot be loaded safely."""


FRAME_REQUIRED = (
    'ALLOW_COLLAGE',
    'ALSO_STDOUT',
    'ANIMATION_DURATION',
    'BORDER_COLOR_DAY',
    'BORDER_COLOR_EVENING',
    'BORDER_COLOR_NIGHT',
    'BRIGHTNESS_DAY',
    'BRIGHTNESS_EVENING',
    'BRIGHTNESS_NIGHT',
    'BRIGHTNESS_NIGHT_START',
    'BRIGHTNESS_NIGHT_END',
    'COLOR_BACKGROUND',
    'DEBUG',
    'DEFAULT_HOME_TODAY',
    'IMPORT_DIR',
    'INFO_PANE_WIDTH',
    'FRAME_DB',
    'ICON_DIR',
    'INSIDE_TEMP_SIZE',
    'LOCAL_DIR',
    'LOG_CLEAR_ON_START',
    'LOG_FILE',
    'LUX_EVENING',
    'LUX_NIGHT',
    'NEW_IMAGE_STEPS',
    'PAD_Y',
    'REBOOT_COUNT',
    'WEATHER_API_KEY',
    'WEATHER_LATITUDE',
    'WEATHER_LONGITUDE',
    'WEATHER_UNITS',
    'REPEATS_NIGHT_END',
    'REPEATS_NIGHT_START',
    'REPEATS_WEEKDAY_END',
    'REPEATS_WEEKDAY_START',
    'SHOW_TIME',
    'STARTEND',
    'TEMPERATURE_FILE',
    'TEXT_COLOR_DAY',
    'TEXT_COLOR_EVENING',
    'TEXT_COLOR_NIGHT',
    'THUMBNAIL',
    'TRACE',
    'VIEW_DURATION',
    'WAIT_SECS',
    'WEB_DIR',
    'MMS_DIR',
    'IMGBB_API_KEY',
    'TWILIO_ACCOUNT_SID',
    'TWILIO_AUTH_TOKEN',
    'TWILIO_MSG_SVC_ID',
    'CLICKSEND_USERNAME',
    'CLICKSEND_PASSWORD',
)

DATABASE_REQUIRED = (
    'ALSO_STDOUT',
    'DB_LOG_FILE',
    'DB_LOAD_OLD_JSON',
    'DEBUG',
    'EXCLUDE_FILE',
    'FRAME_DB',
    'FRAME_FILE',
    'IMPORT_DIR',
    'LOCAL_DIR',
    'STARTEND',
    'SCAN_EXTS',
    'TRACE',
)

_VALUE_ERRORS = (ValueError, TypeError, ParserError, SyntaxError, NameError, ArithmeticError)


# Only enforce ranges required by the runtime; zero-duration animation is valid.
_NUMERIC_MINIMUMS = {
    'NEW_IMAGE_STEPS': (1, True),
    'ANIMATION_DURATION': (0, True),
    'VIEW_DURATION': (0, False),
    'WAIT_SECS': (0, False),
}


def _validate_option(key, value):
    if key not in _NUMERIC_MINIMUMS:
        return
    minimum, integer = _NUMERIC_MINIMUMS[key]
    # Standard ConfigParser returns strings; EnvConfigParser returns numbers.
    if isinstance(value, str):
        value = int(value) if integer else float(value)
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < minimum or (integer and type(value) is not int)):
        raise ValueError('Invalid numeric range or type')


def database_journal_mode(section):
    """Return the optional creation policy, not the current database mode."""
    try:
        value = section.get('DATABASE_JOURNAL_MODE', 'DELETE')
        if isinstance(value, str) and value.strip().upper() in ('DELETE', 'WAL'):
            return value.strip().upper()
    except _VALUE_ERRORS:
        pass
    raise ConfigurationError('Invalid DATABASE_JOURNAL_MODE: expected DELETE or WAL')


def load_config(script_path, hostname, required, parser_factory=None):
    """Read the adjacent INI, retaining EnvConfigParser value conversion."""
    path = Path(script_path).absolute().with_suffix('.ini')
    if not path.is_file():
        raise ConfigurationError(f"Configuration file not found: {path}")
    if parser_factory is None:
        from envconfigparser import EnvConfigParser
        parser_factory = EnvConfigParser
    parser = parser_factory()
    try:
        parser.read(str(path))
        section = parser[hostname]
    except KeyError:
        raise ConfigurationError(f"Configuration {path}: missing section [{hostname}]") from None
    except (OSError, UnicodeError, *_VALUE_ERRORS):
        raise ConfigurationError(f"Unable to read configuration: {path}") from None
    problems = _required_option_problems(section, required)
    if problems:
        raise ConfigurationError(f"Configuration {path} [{hostname}]: " + '; '.join(problems))
    try:
        database_journal_mode(section)
    except ConfigurationError as exc:
        raise ConfigurationError(f"Configuration {path} [{hostname}]: {exc}") from None
    return parser


def _required_option_problems(section, required):
    missing = []
    invalid = []
    available = {option.lower() for option in section}
    for key in required:
        if key.lower() not in available:
            missing.append(key)
            continue
        try:
            _validate_option(key, section[key])
        except KeyError:
            missing.append(key)
        except _VALUE_ERRORS:
            invalid.append(key)
    problems = []
    if missing:
        problems.append('missing options: ' + ', '.join(missing))
    if invalid:
        problems.append('invalid options: ' + ', '.join(invalid))
    return problems


def messaging_recipients(section):
    """Return ordered recipient mapping and initial recipient label."""
    try:
        recipients = json.loads(section.get('TEXT_RECIPIENTS') or '{}')
        _validate_recipients(recipients)
        default = section.get('TEXT_DEFAULT_RECIPIENT') or next(iter(recipients), '')
        if default and default not in recipients:
            raise ValueError
    except (ValueError, TypeError, ParserError, AttributeError):
        raise ConfigurationError('Invalid TEXT_RECIPIENTS or TEXT_DEFAULT_RECIPIENT') from None
    return recipients, default


def _validate_recipients(recipients):
    if not isinstance(recipients, dict) or any(
            not isinstance(name, str) or not name.strip() or
            not isinstance(number, str) or not number.strip()
            for name, number in recipients.items()):
        raise ValueError


def load_frame_settings(script_path, hostname):
    """Load one frame configuration and retain its live hostname section."""
    parser = load_config(script_path, hostname, FRAME_REQUIRED)
    section = parser[hostname]
    recipients, default_recipient = messaging_recipients(section)
    return section, recipients, default_recipient


def resolve_frame_paths(log_file, temperature_file):
    """Resolve startup paths without changing the original INI section."""
    if log_file and not os.path.exists(os.path.dirname(log_file)):
        log_file = log_paths.fallback_log_path("picture-frame.log")
    if temperature_file and not os.path.exists(temperature_file):
        temperature_file = None
    return log_file, temperature_file
