"""Shared notification switch for the frame and picture database."""

import importlib

_enabled = True


def configure(args):
    """Disable Pushover for this process when requested."""
    global _enabled
    _enabled = not any(arg in ('--nopushover', '-nopushover', 'nopushover') for arg in args)


def push_message(*args, **kwargs):
    """Forward notifications unchanged unless disabled."""
    if _enabled:
        try:
            send = importlib.import_module('pushover').pushMessage
        except (ImportError, OSError, AttributeError):
            return None
        return send(*args, **kwargs)
    return None
