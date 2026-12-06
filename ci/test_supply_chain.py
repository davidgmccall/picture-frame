"""Offline checks for the registry verification paths."""
import hashlib
import io
import runpy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import supply_chain as sc


class SupplyChainTests(unittest.TestCase):
    def setUp(self):
        self.data = b'fixture tarball bytes'
        self.lock = json.dumps({'lockfileVersion': 3, 'packages': {'': {},
            'node_modules/array-flatten': {'version': '1.1.1',
                'resolved': 'https://registry.npmjs.org/array-flatten/-/array-flatten-1.1.1.tgz',
                'integrity': sc.sri(self.data, 'sha1')}}}, indent=2)
        self.gitlab = 'python-tests:\n  image: python:3.13-bookworm\njavascript-tests:\n  image: node:22-bookworm\n'
        self.index = json.dumps({'schemaVersion': 2, 'mediaType': sc.INDEX_TYPES[0],
            'manifests': [{'platform': {'os': 'linux', 'architecture': 'amd64'},
                           'digest': 'sha256:' + 'a' * 64}]}).encode()

    def test_upgrade_and_check(self):
        with patch.object(sc, 'fetch', return_value=(self.data, {})) as fetch:
            result = sc.npm_lock(self.lock, generate=True)
            fetch.assert_called_once()
            self.assertEqual(result, self.lock.replace(sc.sri(self.data, 'sha1'), sc.sri(self.data, 'sha512')))
            self.assertEqual(sc.npm_lock(result), result)
            self.assertEqual(sc.npm_lock(result, generate=True), result)
            fetch.assert_called_once()

    def test_reject_wrong_bytes(self):
        with patch.object(sc, 'fetch', return_value=(b'changed', {})):
            with self.assertRaisesRegex(ValueError, 'SHA-1 mismatch'):
                sc.npm_lock(self.lock, generate=True)

    def test_reject_legacy_in_check(self):
        with self.assertRaisesRegex(ValueError, 'SHA-512'):
            sc.npm_lock(self.lock)

    def test_reject_unexpected_origin_and_version(self):
        for text in (self.lock.replace('registry.npmjs.org', 'example.com'), self.lock.replace('1.1.1', '2.0.0')):
            with patch.object(sc, 'fetch') as fetch:
                with self.assertRaises(ValueError):
                    sc.npm_lock(text, generate=True)
                fetch.assert_not_called()

    def test_origin_validation_precedes_integrity_and_download(self):
        valid = self.lock.replace(sc.sri(self.data, 'sha1'), sc.sri(self.data, 'sha512'))
        for url in ('http://registry.npmjs.org/a.tgz',
                    'https://user@registry.npmjs.org/a.tgz',
                    'https://registry.npmjs.org/a.tgz?download=1',
                    'https://registry.npmjs.org/a.tgz#fragment'):
            lock = json.loads(valid)
            lock['packages']['node_modules/array-flatten']['resolved'] = url
            with self.subTest(url=url), patch.object(sc, 'fetch') as fetch:
                with self.assertRaisesRegex(ValueError, 'Unexpected npm package origin'):
                    sc.npm_lock(json.dumps(lock), generate=True)
                fetch.assert_not_called()

    def test_ambiguous_legacy_hash_refuses_publication(self):
        lock = json.loads(self.lock)
        lock['packages']['']['fixture'] = sc.sri(self.data, 'sha1')
        original = json.dumps(lock, indent=4) + '\n'
        with TemporaryDirectory() as tmp:
            lock_file = Path(tmp) / 'package-lock.json'
            gitlab = Path(tmp) / '.gitlab-ci.yml'
            lock_file.write_text(original)
            gitlab.write_text(self.gitlab)
            with patch.object(sc, 'LOCK', lock_file), patch.object(sc, 'GITLAB', gitlab), \
                    patch('sys.argv', ['supply_chain.py', 'generate']), \
                    patch.object(sc, 'fetch', return_value=(self.data, {})) as fetch, \
                    patch.object(sc, 'image_digest') as resolve:
                with self.assertRaisesRegex(ValueError, 'Ambiguous legacy integrity'):
                    sc.main()
                fetch.assert_called_once_with(lock['packages']['node_modules/array-flatten']['resolved'])
                resolve.assert_not_called()
            self.assertEqual(lock_file.read_text(), original)
            self.assertEqual(gitlab.read_text(), self.gitlab)

    def test_reject_malformed_hash(self):
        self.assertFalse(sc.valid_sri('sha512-!', 'sha512'))
        self.assertFalse(sc.valid_sri('sha512-YQ==', 'sha512'))

    def test_pin_images(self):
        with patch.object(sc, 'image_digest', return_value='sha256:' + 'b' * 64) as resolve:
            pinned = sc.gitlab_images(self.gitlab, generate=True)
            self.assertEqual(resolve.call_count, 2)
            self.assertEqual(sc.gitlab_images(pinned), pinned)
            self.assertEqual(sc.gitlab_images(pinned, generate=True), pinned)
            self.assertEqual(resolve.call_count, 2)
        with self.assertRaisesRegex(ValueError, 'Unpinned'):
            sc.gitlab_images(self.gitlab)

    def test_reject_unexpected_image(self):
        with self.assertRaisesRegex(ValueError, 'one image'):
            sc.gitlab_images(self.gitlab.replace('node:22-bookworm', 'node:latest'), generate=True)

    def test_verify_registry_index(self):
        digest = 'sha256:' + hashlib.sha256(self.index).hexdigest()
        headers = {'Docker-Content-Digest': digest}
        with patch.object(sc, 'fetch', side_effect=[(b'{"token":"fixture"}', {}), (self.index, headers), (self.index, headers)]) as fetch:
            self.assertEqual(sc.image_digest('python:3.13-bookworm'), digest)
            self.assertTrue(fetch.call_args_list[-1].args[0].endswith(digest))

    def test_reject_registry_digest_mismatch(self):
        with patch.object(sc, 'fetch', side_effect=[(b'{"token":"fixture"}', {}), (self.index, {})]):
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                sc.image_digest('python:3.13-bookworm')

    def test_reject_missing_amd64_and_changed_pin(self):
        for data, message in ((self.index.replace(b'amd64', b'arm64'), 'No Linux amd64'), (self.index, 'Pinned manifest')):
            headers = {'Docker-Content-Digest': 'sha256:' + hashlib.sha256(data).hexdigest()}
            with patch.object(sc, 'fetch', side_effect=[(b'{"token":"fixture"}', {}), (data, headers), (b'changed', headers)]):
                with self.assertRaisesRegex(ValueError, message):
                    sc.image_digest('node:22-bookworm')

    def test_generation_failure_leaves_inputs_unchanged(self):
        with TemporaryDirectory() as tmp:
            lock = Path(tmp) / 'package-lock.json'
            gitlab = Path(tmp) / '.gitlab-ci.yml'
            lock.write_text(self.lock)
            gitlab.write_text(self.gitlab)
            with patch.object(sc, 'LOCK', lock), patch.object(sc, 'GITLAB', gitlab), \
                    patch('sys.argv', ['supply_chain.py', 'generate']), \
                    patch.object(sc, 'fetch', return_value=(self.data, {})), \
                    patch.object(sc, 'image_digest', side_effect=['sha256:' + 'b' * 64, ValueError('registry unavailable')]):
                with self.assertRaisesRegex(ValueError, 'registry unavailable'):
                    sc.main()
            self.assertEqual(lock.read_text(), self.lock)
            self.assertEqual(gitlab.read_text(), self.gitlab)

    def test_fetch_limits_and_redirect(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = self.data
        response.headers = {'fixture': 'header'}
        url = 'https://registry.npmjs.org/example.tgz'
        with patch.object(sc, 'build_opener') as build:
            opener = build.return_value
            opener.open.return_value = response
            self.assertEqual(sc.fetch(url), (self.data, response.headers))
            self.assertIsInstance(build.call_args.args[0], sc.NoRedirect)
            self.assertEqual(opener.open.call_args.args[0].full_url, url)
            self.assertEqual(opener.open.call_args.kwargs, {'timeout': 45})
            response.read.assert_called_once_with(16 * 1024 * 1024 + 1)
            response.read.return_value = b'x' * (16 * 1024 * 1024 + 1)
            with self.assertRaisesRegex(ValueError, 'size limit'):
                sc.fetch(url, {'Authorization': 'Bearer fixture'})
            self.assertEqual(opener.open.call_args.args[0].get_header('Authorization'), 'Bearer fixture')
        with self.assertRaisesRegex(ValueError, 'redirect'):
            sc.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid')

    def test_publication_and_input_drift(self):
        with TemporaryDirectory() as tmp:
            lock = Path(tmp) / 'package-lock.json'
            gitlab = Path(tmp) / '.gitlab-ci.yml'
            lock.write_text(self.lock)
            gitlab.write_text(self.gitlab)
            with patch.object(sc, 'LOCK', lock), patch.object(sc, 'GITLAB', gitlab), \
                    patch('sys.argv', ['supply_chain.py', 'generate']), \
                    patch.object(sc, 'fetch', return_value=(self.data, {})), \
                    patch.object(sc, 'image_digest', return_value='sha256:' + 'b' * 64):
                sc.main()
                self.assertEqual(lock.read_text(), self.lock.replace(sc.sri(self.data, 'sha1'), sc.sri(self.data, 'sha512')))
                self.assertIn('@sha256:' + 'b' * 64, gitlab.read_text())
                with patch.object(Path, 'write_text', side_effect=AssertionError('unexpected write')):
                    sc.main()
                    with patch('sys.argv', ['supply_chain.py', 'check']):
                        sc.main()
                original = gitlab.read_text()
                def changed(contents, **kwargs):
                    gitlab.write_text(original + '# concurrent edit\n')
                    return contents
                with patch.object(sc, 'gitlab_images', side_effect=changed):
                    with self.assertRaisesRegex(ValueError, 'Inputs changed'):
                        sc.main()
                self.assertEqual(gitlab.read_text(), original + '# concurrent edit\n')

    def test_cli_help(self):
        with patch('sys.argv', ['supply_chain.py', '--help']), patch('sys.stdout', new_callable=io.StringIO) as out:
            with self.assertRaises(SystemExit) as exit_:
                runpy.run_path(sc.__file__, run_name='__main__')
            self.assertEqual(exit_.exception.code, 0)
            self.assertIn('generate,check', out.getvalue())
