"""Shared isolated fixtures for headless display and database tests."""
import importlib.util
import os
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest.mock import Mock, patch
from pictureframe import configuration
from PIL import Image

# Load Pillow and its format registry before patch.dict restores sys.modules.
# Otherwise later fixtures can use a different Image module than its plugins.
Image.init()


def load_database(mock_exceptions=True):
    xmp = types.ModuleType('libxmp.utils')
    xmp.file_to_dict = Mock()
    spec = importlib.util.spec_from_file_location('database_under_test', Path(__file__).resolve().parents[1] / 'picturesDB5.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'libxmp': types.ModuleType('libxmp'), 'libxmp.utils': xmp}):
        spec.loader.exec_module(module)
    if mock_exceptions:
        module.log_exception = Mock()
    return module


def temporary_root(test):
    """Create a disposable directory tied to the test cleanup lifecycle."""
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    return Path(directory.name)


def load_display(mock_exceptions=True, *, config_error=None, settings=None):
    modules = {'picturesDB5': load_database()}
    for name, attrs in {'enviro_display': ['add_lux', 'add_temp', 'update_enviro_display'],
                        'lux_temp': ['LuxTemp']}.items():
        modules[name] = types.ModuleType(name)
        for attr in attrs:
            setattr(modules[name], attr, Mock())
    from collections import defaultdict
    config = defaultdict(lambda: defaultdict(lambda: None))
    if settings is not None:
        import socket
        config[socket.gethostname()].update(settings)
    spec = importlib.util.spec_from_file_location('display_under_test', Path(__file__).resolve().parents[1] / 'picture-frame.py')
    module = importlib.util.module_from_spec(spec)
    try:
        with patch.dict(sys.modules, modules), patch.object(configuration, 'load_config', return_value=config, side_effect=config_error), patch.dict(os.environ), patch.object(sys, 'path', sys.path.copy()):
            spec.loader.exec_module(module)
    finally:
        time.tzset()
    module.logger = Mock()
    if mock_exceptions:
        module.logException = Mock()
    return module


def make_display():
    """Return a fresh headless display with its real state lock."""
    module = load_display()
    display = module.Display.__new__(module.Display)
    display._catalog_busy_since = None
    display._catalog_busy_alerted = False
    display.webServerProcess = None
    display.varLock = threading.RLock()
    display.animate = False
    return module, display
