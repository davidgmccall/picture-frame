"""Tests for the DB7c.1a protocol; no actual Dropbox or SQLite access."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_messages as sm


class SyncMessageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.args = dict(sender='raspad', recipient='framepi5', catalog='.frame.dropbox.db',
                         path='Family/été 2026.jpg', changes={'show': False})

    def message(self, **kwargs):
        return sm.new_message(**(self.args | kwargs))

    def test_round_trip_and_field_specific_changes(self):
        for changes in ({'show': False}, {'rotation': -90, 'rotation_mirror': True},
                        {'rotation': 0, 'rotation_mirror': None}, {'keep_text': True}):
            data = self.message(changes=changes)
            decoded = sm.decode_message(data)
            self.assertEqual(decoded['changes'], changes)
            self.assertEqual(decoded['path'], self.args['path'])
            self.assertEqual(decoded['catalog'], self.args['catalog'])
            self.assertEqual(decoded['recipient'], 'framepi5')
            self.assertEqual(sm.read_message(sm.publish_message(self.root, data)), decoded)

    def test_unique_names_for_identical_updates(self):
        messages = [self.message() for _ in range(100)]
        self.assertEqual(len({sm.message_name(m) for m in messages}), 100)
        self.assertEqual(len({sm.decode_message(m)['id'] for m in messages}), 100)

    def test_retry_identical_and_does_not_replace(self):
        data = self.message()
        path = sm.publish_message(self.root, data)
        with patch.object(sm.os, 'replace', side_effect=AssertionError('retry overwrote file')):
            self.assertEqual(sm.publish_message(self.root, data), path)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_corruption_and_truncation_rejected(self):
        data = self.message()
        for invalid in (data[:-3], data.replace(b'false', b'true'), b'garbage', b'{}', data + b' ', b'x' * (sm.MAX_BYTES + 1)):
            with self.subTest(invalid=invalid[:20]), self.assertRaises(ValueError):
                sm.decode_message(invalid)

    def test_filename_and_part_rejection(self):
        data = self.message()
        path = self.root / sm.message_name(self.message())
        path.write_bytes(data)
        with self.assertRaises(ValueError): sm.read_message(path)
        part = self.root / '.pf-update-incomplete.part'
        part.write_bytes(data)
        with self.assertRaises(ValueError): sm.read_message(part)

    def test_invalid_schema_and_values(self):
        invalid = [dict(sender='../host'), dict(recipient='raspad'), dict(catalog='../x.db'),
                   dict(path='/absolute.jpg'), dict(path='a/../b.jpg'), dict(path=''),
                   dict(changes={}), dict(changes={'show': 1}), dict(changes={'keep_text': False}),
                   dict(changes={'rotation': 90}), dict(changes={'rotation_mirror': False}),
                   dict(changes={'rotation': 7, 'rotation_mirror': True}),
                   dict(changes={'rotation': 0, 'rotation_mirror': 1}), dict(changes={'id': 1})]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError): self.message(**kwargs)
        body = sm.decode_message(self.message())
        body['version'] = 2
        with self.assertRaises(ValueError): sm._encode(body)

    def test_failed_rename_leaves_existing_and_cleans_part(self):
        first = sm.publish_message(self.root, self.message())
        before = first.read_bytes()
        with patch.object(sm.os, 'replace', side_effect=OSError('mount unavailable')):
            with self.assertRaises(OSError): sm.publish_message(self.root, self.message())
        self.assertEqual(list(self.root.iterdir()), [first])
        self.assertEqual(first.read_bytes(), before)

    def test_existing_corrupt_file_not_overwritten(self):
        data = self.message()
        path = self.root / sm.message_name(data)
        path.write_bytes(b'corrupt')
        with self.assertRaises(ValueError): sm.publish_message(self.root, data)
        self.assertEqual(path.read_bytes(), b'corrupt')

    def test_content_addressed_names_even_same_id(self):
        first = self.message()
        body = sm.decode_message(first)
        body['changes'] = {'show': True}
        second = sm._encode(body)
        self.assertNotEqual(sm.message_name(first), sm.message_name(second))
        sm.publish_message(self.root, first)
        sm.publish_message(self.root, second)
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_separate_publishers_preserve_all_messages(self):
        code = '''import sys
from pictureframe import sync_messages as sm
for i in range(20):
    data=sm.new_message(sender=sys.argv[2],recipient='framepi5',catalog='.frame.dropbox.db',path=f'photos/{i}.jpg',changes={'show':False})
    sm.publish_message(sys.argv[1],data)
'''
        root = str(Path(sm.__file__).resolve().parent.parent)
        env = os.environ | {'PYTHONPATH': root}
        children = []
        try:
            for sender in ('raspad', 'raspad5', 'clevo'):
                children.append(subprocess.Popen([sys.executable, '-c', code, str(self.root), sender], cwd=root, env=env))
            for child in children:
                self.assertEqual(child.wait(timeout=15), 0)
        finally:
            for child in children:
                if child.poll() is None: child.kill(); child.wait()
        paths = list(self.root.glob('pf-update-v1-*.json'))
        self.assertEqual(len(paths), 60)
        received = {(body['sender'], body['path']) for body in map(sm.read_message, paths)}
        self.assertEqual(received, {(host, f'photos/{i}.jpg') for host in ('raspad','raspad5','clevo') for i in range(20)})
        self.assertFalse(list(self.root.glob('*.part')))

    def test_invalid_envelope_fields_and_encoding(self):
        from uuid import UUID
        body = sm.decode_message(self.message())
        for changes, reason in (({'version': 3}, 'Unsupported message version'),
                                ({'id': 'bad'}, 'Invalid message ID'),
                                ({'id': UUID(int=0).hex}, 'not UUID4'),
                                ({'created_ns': 0}, 'Invalid creation timestamp')):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, reason):
                sm._encode(body | changes)
        with self.assertRaisesRegex(ValueError, 'exceeds size limit'):
            self.message(path='a' * sm.MAX_BYTES)
        envelope = json.loads(self.message())
        envelope['sha256'] = 'bad'
        with self.assertRaisesRegex(ValueError, 'Invalid checksum'):
            sm.decode_message(json.dumps(envelope).encode())
        with self.assertRaisesRegex(ValueError, 'Invalid message encoding'):
            sm.decode_message(b'\xff')

    def test_racing_publication_preserves_existing_bytes(self):
        data = self.message()
        path = self.root / sm.message_name(data)
        real_mkstemp = sm.tempfile.mkstemp
        for contents in (data, b'corrupt'):
            path.unlink(missing_ok=True)
            def racing(*args, **kwargs):
                result = real_mkstemp(*args, **kwargs)
                path.write_bytes(contents)
                return result
            with self.subTest(contents_match=contents == data), patch.object(sm.tempfile, 'mkstemp', side_effect=racing):
                if contents == data:
                    self.assertEqual(sm.publish_message(self.root, data), path)
                else:
                    with self.assertRaisesRegex(ValueError, 'unexpected content'):
                        sm.publish_message(self.root, data)
                self.assertEqual(path.read_bytes(), contents)
                self.assertFalse(list(self.root.glob('*.part')))

if __name__ == '__main__': unittest.main()
