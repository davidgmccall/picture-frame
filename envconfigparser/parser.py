"""Configuration parser with typed values and environment expansion."""
import ast
import configparser
import glob
import operator
import os
import re
import socket

HOSTNAME = socket.gethostname()

_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub,
              ast.Mult: operator.mul, ast.Div: operator.truediv,
              ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}


def _arithmetic(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_arithmetic(node.left), _arithmetic(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _arithmetic(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    raise ValueError('Unsupported configuration arithmetic')


class EnvInterpolation(configparser.BasicInterpolation):
    """Expand references and convert recognized configuration values."""

    def before_get(self, parser, section, option, value, defaults):
        value = re.sub(r'\$\{([^}]+)\}',
                       lambda m: defaults.get(m[1].lower(), m[0]), value)
        value = os.path.expandvars(value)
        return _convert_value(option, value)


def _convert_value(option, value):
    lowered = value.lower()
    if lowered in ('true', 'yes', 't', 'y'):
        return True
    if lowered in ('false', 'no', 'f', 'n'):
        return False
    if lowered == 'none':
        return None
    if re.fullmatch(r'[-+]?\d+', value):
        return int(value)
    if re.fullmatch(r'[-+]?\d+\.\d*', value):
        return float(value)
    if value.startswith('[') and value.endswith(']'):
        return ast.literal_eval(value)
    if re.search(r'\d+\s*\*\s*\d+', value):
        return _arithmetic(ast.parse(value, mode='eval').body)
    return _expand_path(option, value)


def _expand_path(option, value):
    option = option.lower()
    is_dir = option.endswith('_dir')
    if value and (is_dir or option.endswith('_file')):
        if is_dir and not value.endswith('/'):
            value += '/'
        value = re.sub(r'/{2,}', '/', value)
        value = next(iter(glob.glob(value)), value)
    return value


class EnvConfigParser(configparser.ConfigParser):
    """Typed configuration with hostname defaults and environment export."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('interpolation', EnvInterpolation())
        super().__init__(*args, **kwargs)

    def read(self, filenames, encoding=None):
        loaded = super().read(filenames, encoding=encoding)
        if loaded:
            section = self[HOSTNAME]
            for key in sorted(section):
                name = key.upper()
                if name not in os.environ:
                    os.environ[name] = str(section[key])
        return loaded

    def get(self, section, option, *, raw=False, vars=None, fallback=None):
        # Preserve the historical None fallback for missing options.
        return super().get(section, option, raw=raw, vars=vars, fallback=fallback)

    def __getitem__(self, key):
        if key != self.default_section and not self.has_section(key):
            key = self.default_section
        return super().__getitem__(key)
