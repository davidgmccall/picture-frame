"""Optional environmental hardware; no hardware is needed to display pictures."""
import importlib
import logging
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
