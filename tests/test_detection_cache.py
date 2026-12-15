import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import detection_cache as cache


class DetectionCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.photo = Path(self.temp.name) / 'original.jpg'
        self.photo.write_bytes(b'example photograph bytes')
        self.fingerprint = cache.fingerprint_photo(self.photo)
        self.recipe = cache.recipe_id('face', {'algorithm': 1, 'model_sha256': 'a'*64})
        self.record = cache.make_detection('face', self.fingerprint, 90, 0, self.recipe, (.1,.2,.4,.6))

    def test_content_identity_ignores_host_stamp(self):
        peer = self.photo.with_name('peer.jpg')
        shutil.copyfile(self.photo, peer)
        os.utime(peer, ns=(1_000_000_000, 1_000_000_000))
        other = cache.fingerprint_photo(peer)
        self.assertEqual(self.fingerprint.sha256, other.sha256)
        self.assertNotEqual(self.fingerprint.local_stamp, other.local_stamp)
        self.assertEqual(cache.local_binding(self.record, other, 90, False, self.recipe),
                         (other.local_stamp, [.1,.2,.4,.6]))
        peer.write_bytes(b'changed photograph bytes')
        self.assertIsNone(cache.local_binding(self.record, cache.fingerprint_photo(peer), 90, 0, self.recipe))

    def test_invalidations(self):
        for rotation, mirror, recipe in [(0, 0, self.recipe), (90, 1, self.recipe),
                                          (90, None, self.recipe), (90, 0, 'b'*64)]:
            with self.subTest(rotation=rotation, mirror=mirror, recipe=recipe):
                self.assertIsNone(cache.local_binding(self.record, self.fingerprint, rotation, mirror, recipe))

    def test_roundtrip_positive_and_negative(self):
        for kind, value in [('face', [.1,.2,.4,.6]), ('face', None), ('text', True), ('text', False)]:
            recipe = cache.recipe_id(kind, {'algorithm': 1})
            record = cache.make_detection(kind, self.fingerprint, 0, None, recipe, value)
            self.assertEqual(cache.decode_detection(cache.encode_detection(record)), record)
            self.assertEqual(cache.local_binding(record, self.fingerprint, 0, None, recipe),
                             (self.fingerprint.local_stamp, value))
            self.assertNotIn('local_stamp', record)
        self.assertNotEqual(cache.recipe_id('text', {'algorithm': 1}), cache.recipe_id('text', {'algorithm': 2}))
        self.assertEqual(cache.recipe_id('text', {'a': 1, 'b': 2}), cache.recipe_id('text', {'b': 2, 'a': 1}))

    def test_invalid_records(self):
        for fields in [None, {}, {'version': True}, {'version': 2}, {'sha256': 1},
                       {'sha256': 'A'*64}, {'recipe': ''}, {'rotation': True}, {'rotation': 12},
                       {'mirror': 0}, {'kind': 'other'}, {'kind': 'text', 'value': 1},
                       {'value': {}}, {'value': [1]}, {'value': [True,0,1,1]},
                       {'value': [-1,0,1,1]}, {'value': [0,0,float('inf'),1]},
                       {'value': [0,0,float('nan'),1]}, {'value': [.5,.2,.4,.6]},
                       {'value': [.1,.6,.4,.6]}]:
            record = fields if fields is None or fields == {} else dict(self.record, **fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                cache.validate_detection(record)
        for mirror in ('0', 2, 0.0):
            with self.assertRaises(ValueError):
                cache.make_detection('face', self.fingerprint, 0, mirror, self.recipe, None)
        for kind, parameters in [('other', {'v': 1}), ('face', []), ('face', {})]:
            with self.assertRaises(ValueError):
                cache.recipe_id(kind, parameters)

    def test_invalid_encoding(self):
        for data in ('text', b'', b' '*4097, b'\xff', b'['*2000, b'{}',
                     json.dumps(self.record).encode()):
            with self.assertRaises(ValueError):
                cache.decode_detection(data)

    def test_file_race_checks(self):
        identity = cache._identity(self.photo.stat())
        different = identity[:-1] + (identity[-1]+1,)
        for values in [(identity, different), (identity, identity, different),
                       (identity, identity, identity, different)]:
            with self.subTest(values=values), patch.object(cache, '_identity', side_effect=values):
                with self.assertRaises(OSError):
                    cache.fingerprint_photo(self.photo)
        with self.assertRaises(FileNotFoundError):
            cache.fingerprint_photo(self.photo.with_name('absent'))

    def test_nonregular_file(self):
        fifo = self.photo.with_name("fifo")
        os.mkfifo(fifo)
        with self.assertRaises(OSError):
            cache.fingerprint_photo(fifo)
        with self.assertRaises(OSError):
            cache.fingerprint_photo(self.photo.parent)

    def test_actual_mutation_during_hash(self):
        digest = cache.hashlib.file_digest
        def mutate(stream, name):
            result = digest(stream, name)
            self.photo.write_bytes(b'replacement')
            return result
        with patch.object(cache.hashlib, 'file_digest', side_effect=mutate):
            with self.assertRaises(OSError):
                cache.fingerprint_photo(self.photo)
