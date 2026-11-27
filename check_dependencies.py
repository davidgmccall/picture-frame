#!/usr/bin/env python3
"""Check real runtime imports without starting the GUI or accessing hardware."""
import argparse
import importlib
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nopushover', action='store_true')
    args = parser.parse_args()
    sys.path.append(str(Path(__file__).resolve().parent.parent / 'pi'))
    required = {
        'PIL.ImageTk': (), 'tkinter': (), 'pytz': (), 'requests': (),
        'psutil': (),
        'envconfigparser': ('EnvConfigParser',),
        'tkdialogs': ('ConfirmDialog', 'NumberDialog', 'TwoNumberDialog'),
        'openweather': ('fetch_weather',),
        'unbuflogger': ('UnbufferedLogger', 'startEnd'),
    }
    optional = {'twilio.rest': ('Client',), 'imgbbpy': (), 'clicksend_client': (),
                'libxmp.utils': ('file_to_dict',), 'lux_temp': ('LuxTemp',),
                'enviro_display': ('add_lux', 'add_temp', 'update_enviro_display')}
    if not args.nopushover:
        optional['pushover'] = ('pushMessage',)
    failures = []
    for modules, mandatory in ((required, True), (optional, False)):
        for name, symbols in modules.items():
            try:
                module = importlib.import_module(name)
                for symbol in symbols:
                    getattr(module, symbol)
            except Exception as exc:
                print(f"{'ERROR' if mandatory else 'OPTIONAL'}: {name}: {exc}")
                if mandatory:
                    failures.append(name)
            else:
                print(f'OK: {name}')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
