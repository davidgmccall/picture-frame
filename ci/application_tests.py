"""Run application tests with a verified, offline Pushover integration backend."""
import argparse
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
REVISION = 'e6696c496234ff406dfc3c00e55b8ad83a333630'  # Pushover v1.1.0
URL = f'https://raw.githubusercontent.com/davidgmccall/pushover/{REVISION}/pushover.py'
SHA256 = '172cf6438491122bf3fd584401a940ce54153780e666245879f42fa8867960ad'
MAX_BYTES = 128 * 1024
REQUIRED = frozenset('test_pushover_integration.PushoverIntegrationTests.' + name for name in (
    'test_corrupt_metadata', 'test_disabled', 'test_network_failure_and_recovery',
    'test_success_and_duplicate_threshold'))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Unexpected Pushover source redirect')


def verified_source(local=None):
    """Verify the exact upstream bytes before making them available to tests."""
    stream = (build_opener(NoRedirect()).open(URL, timeout=30)
              if local is None else local.open('rb'))
    with stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('Pushover source size or SHA-256 mismatch')
    return data


def test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_ids(item)
        else:
            yield item.id()


def run_suite(data):
    # Copy verified bytes to private storage; never import an unverified local path.
    with tempfile.TemporaryDirectory(prefix='picture-frame-pushover-') as directory:
        source = Path(directory) / 'pushover.py'
        source.write_bytes(data)
        with patch.dict(os.environ, {'PUSHOVER_TEST_SOURCE': str(source)}):
            suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
            missing = REQUIRED.difference(test_ids(suite))
            if missing:
                print(f'FAIL: Missing required tests: {sorted(missing)}', file=sys.stderr)
                return 1
            result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:
        print('FAIL: Application test failures or skips', file=sys.stderr)
        return 1
    print(f'PASS: {result.testsRun} application tests; no skips; all required Pushover tests discovered')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pushover-source', type=Path, help='Offline copy; must match pinned SHA-256')
    args = parser.parse_args(argv)
    try:
        data = verified_source(args.pushover_source)
    except (OSError, ValueError) as error:
        print(f'FAIL: Pushover source verification: {error}', file=sys.stderr)
        return 1
    print(f'PASS: Verified Pushover v1.1.0 ({REVISION}), SHA-256 {SHA256}', flush=True)
    return run_suite(data)


if __name__ == '__main__':
    sys.exit(main())
