#!/usr/bin/env python3
"""Verify installed Pushover through the real frame wrapper, without sending."""
import argparse
from datetime import datetime
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import tomllib
from contextlib import ExitStack
from unittest.mock import patch


def check(condition, message):
    """Enforce verification even when Python optimization is enabled."""
    if not condition:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path, help='Expected Pushover checkout')
    args = parser.parse_args()
    expected = (args.checkout / 'pushover.py').resolve(strict=True)
    frame = Path(__file__).resolve().parents[1]
    if not sys.flags.isolated:
        raise SystemExit('Run with python3 -I to exclude PYTHONPATH and user-site imports')
    if not (frame / 'pictureframe' / 'push_notifications.py').is_file():
        raise SystemExit('Run from the picture-frame repository')
    dist = importlib.metadata.distribution('dgm-pushover')
    with (args.checkout / 'pyproject.toml').open('rb') as stream:
        expected_version = tomllib.load(stream)['project']['version']
    check(dist.version == expected_version, f'Expected distribution {expected_version}, found {dist.version}')
    direct = json.loads(dist.read_text('direct_url.json') or '{}')
    check(direct.get('dir_info', {}).get('editable') is True, 'Not an editable installation')
    spec = importlib.util.find_spec('pushover')
    check(spec and spec.origin and Path(spec.origin).resolve() == expected, 'Unexpected module origin')
    print(f'PASS: editable {dist.version}, module {expected}')
    with ExitStack() as stack:
        for name in ('connect', 'connect_ex', 'sendto'):
            stack.enter_context(patch.object(socket.socket, name, side_effect=AssertionError('Network forbidden')))
        for name in ('getaddrinfo', 'create_connection', 'gethostbyname', 'gethostbyname_ex'):
            stack.enter_context(patch.object(socket, name, side_effect=AssertionError('Network forbidden')))
        home = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='frame-pushover-16f-')))
        config = home / 'private-config.py'
        config.write_text("APP_TOKENS = {'fake-frame': 'framepi'}\nNAME_TOKENS = {'framepi': 'fake-frame'}\nUSER_KEY = 'fake-user'\n", encoding='utf-8')
        config.chmod(0o600)
        stack.enter_context(patch.dict(os.environ, {
            'HOME': str(home), 'XDG_STATE_HOME': str(home / 'state'),
            'PUSHOVER_CONFIG_FILE': str(config), 'PUSHOVER_STORAGE': 'local',
            'PUSHOVER_DEFAULT_APP': 'framepi',
        }, clear=True))
        # Add only the consumer repository, never the Pushover checkout.
        sys.path.insert(0, str(frame))
        import pushover
        from pictureframe import push_notifications as notifications
        check(Path(pushover.__file__).resolve() == expected, 'Imported Pushover module differs from expected source')
        check(not pushover._credentials_loaded, 'Credentials loaded at import')
        check('pushover_secrets' not in sys.modules, 'Legacy configuration loaded')
        network = stack.enter_context(patch.object(pushover.http.client, 'HTTPSConnection'))
        response = network.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"status": 1}'
        stack.enter_context(patch.object(pushover, 'PushOverUnbufferedLogger'))
        clock = stack.enter_context(patch.object(pushover, 'datetime'))
        clock.now.return_value = datetime(2026, 1, 15, 12, 0)
        notifications.configure(['--nopushover'])
        notifications.push_message('disabled')
        network.assert_not_called()
        check(not pushover._credentials_loaded, 'Disabled notifications loaded credentials')
        notifications.configure([])
        for _ in range(12):
            notifications.push_message('offline frame test')
        network.return_value.request.assert_called_once()
        states = list(pushover.metadata_directory().glob('*.json'))
        check(len(states) == 1, 'Expected exactly one metadata file')
        state = json.loads(states[0].read_text(encoding='utf-8'))
        check(state['duplicate_message'] == 11, 'Unexpected duplicate count')
        check(state['last_message'] == 'offline frame test', 'Unexpected last message')
        notifications.push_message('different offline frame test')
        check(network.return_value.request.call_count == 2, 'Expected exactly two simulated requests')
        check('pushover_secrets' not in sys.modules, 'Legacy configuration loaded during probe')
        print('PASS: standard import, disabled notifications, external synthetic config, duplicate suppression')
    print('PASS: installed Pushover works with picture-frame; no live notifications')


if __name__ == '__main__':
    main()
