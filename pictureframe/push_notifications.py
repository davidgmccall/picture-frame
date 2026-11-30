"""Shared notification switch for the frame and picture database."""

import importlib
import logging

_enabled = True
_logger = logging.getLogger(__name__)


def configure(args):
    """Disable Pushover for this process when requested."""
    global _enabled
    _enabled = not any(arg in ('--nopushover', '-nopushover', 'nopushover') for arg in args)


def push_message(*args, **kwargs):
    """Send optional notifications without allowing backend failures to exit."""
    if not _enabled:
        return None
    try:
        send = importlib.import_module('pushover').pushMessage
    except (ImportError, OSError, AttributeError):
        return None
    except (Exception, SystemExit):
        _logger.warning('Unable to initialize Pushover notifications')
        return None
    # The fifth positional argument is exit_too_many_duplicates in v1.0.0.
    if len(args) < 5:
        kwargs.setdefault('exit_too_many_duplicates', False)
    try:
        return send(*args, **kwargs)
    except (Exception, SystemExit):
        _logger.warning('Unable to send Pushover notification')
        return None
