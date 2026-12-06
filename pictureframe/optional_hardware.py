"""Optional environmental hardware; no hardware is needed to display pictures."""
import importlib
import logging
import os
import sys
from types import SimpleNamespace


def load_optional(module, *names):
    try:
        backend = importlib.import_module(module)
        return tuple(getattr(backend, name) for name in names)
    except Exception as exc:
        logging.getLogger(__name__).debug('%s unavailable: %s', module, exc)
        return (None,) * len(names)


def create_sensor(factory, filename):
    if factory is None:
        return SimpleNamespace(valid=False)
    try:
        return factory(filename)
    except Exception as exc:
        logging.getLogger(__name__).warning('Environmental sensor unavailable: %s', exc)
    return SimpleNamespace(valid=False)


def noop(*args, **kwargs):
    pass


def append_pi_module_path(script_path):
    """Search the sibling pi checkout after existing Python search paths."""
    pi_dir = os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(script_path)), "..", "pi"))
    sys.path.append(pi_dir)


def load_environment_backend():
    """Resolve optional callbacks and sensor factory without constructing a sensor."""
    add_lux, add_temp, update_display = load_optional(
        "enviro_display", "add_lux", "add_temp", "update_enviro_display")
    add_lux = add_lux or noop
    add_temp = add_temp or noop
    update_display = update_display or noop
    factory, = load_optional("lux_temp", "LuxTemp")
    return add_lux, add_temp, update_display, factory
