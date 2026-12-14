"""Credential publication keeps invalidation fail-safe across mobile scenes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import unittest
from unittest.mock import patch

from features.rclone.credentials.mobile.state import NativeCredentialState
from features.rclone.localcrypt.backend import CryptResources
from features.rclone.localcrypt.read_cache import PrivateReadCache


class CredentialPublicationTests(unittest.TestCase):
    def test_publication_notifies_all_scenes_after_observer_failure(self):
        state = NativeCredentialState()
        notified = []
        class Observer:
            def __init__(self, name):
                self.name = name
            def credentials_changed(self):
                notified.append(self.name)
                raise ValueError(self.name)
        first, second = Observer('first'), Observer('second')
        state.observers.add(first)
        state.document_observers.add(second)
        with self.assertRaisesRegex(ValueError, 'first'):
            state.publish('clear', {}, {'epoch': 1})
        self.assertEqual(notified, ['first', 'second'])
        self.assertEqual(state.generation, 1)
        self.assertEqual(state.package_records, ())
        state.publish('clear', {}, {'epoch': 1})
        self.assertEqual(notified, ['first', 'second'])

    def test_closed_localcrypt_discards_plaintext_even_if_notification_fails(self):
        provider = CryptResources.__new__(CryptResources)
        provider.context = '/synthetic/reader'
        provider._cache = PrivateReadCache('root', lambda: None)
        provider._cache.remember_block(('file', ('revision',), 0, 19), b'synthetic plaintext')
        provider._cache.remember_size('file', ('revision',), 10)
        provider._cache.remember_path('file', 'ciphertext')
        with patch('features.rclone.credentials.application_session.forget', side_effect=ValueError('synthetic observer failure')):
            with self.assertRaisesRegex(ValueError, 'synthetic observer failure'):
                provider.close()
        self.assertTrue(provider.closed)
        self.assertEqual(provider._cache._blocks, {})
        self.assertEqual(provider._cache._sizes, {})
        self.assertEqual(provider._cache._paths, {})
        self.assertEqual(provider._cache._directories, {})
        self.assertEqual(provider._cache._bytes, 0)
        provider.close()
