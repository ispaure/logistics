"""The cache manager alone decides whether a document's data is plain, sealed or memory-only."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from services.location_cache import sealing

TEST_STAGE = TestStage.REGRESSION


class Cipher:
    def __init__(self, identity):
        self._identity = identity

    @property
    def identity(self):
        if self._identity is None:
            raise PermissionError('locked')
        return self._identity


class SealingDecisionTests(unittest.TestCase):
    def test_ordinary_sources_are_plain(self):
        self.assertEqual(sealing.keeping_for(SimpleNamespace(session_only=False)).mode, sealing.PLAIN)
        app = SimpleNamespace(cloud_client=None)
        self.assertEqual(sealing.keeping_for(source=dict(type='local'), app=app).mode, sealing.PLAIN)

    def test_session_only_sources_are_sealed_or_refused_when_locked(self):
        provider = SimpleNamespace(session_only=True)
        with patch.object(sealing, 'cipher_for', return_value=Cipher('key')):
            keep = sealing.keeping_for(provider, required=True)
        self.assertTrue(keep.sealed)
        with patch.object(sealing, 'cipher_for', return_value=Cipher(None)):
            self.assertEqual(sealing.keeping_for(provider).mode, sealing.MEMORY)
            with self.assertRaises(PermissionError):
                sealing.keeping_for(provider, required=True)

    def test_mobile_remote_sources_follow_their_saved_connection(self):
        app = SimpleNamespace(cloud_client=SimpleNamespace(package_records=[
            dict(remotes=['Saved'], saved=True, identities={'Saved': 'a'})]))
        saved = dict(type='remote', remote='Saved', identity='a')
        session = dict(type='remote', remote='Other', identity='b')
        self.assertFalse(sealing.session_only(source=saved, app=app))
        self.assertTrue(sealing.session_only(source=session, app=app))

    def test_unlocked_lists_each_key_once_and_skips_locked_ones(self):
        ciphers = iter([Cipher('one'), Cipher('one'), Cipher(None)])
        with patch.object(sealing, '_session_sources', return_value=[1, 2, 3]), \
                patch.object(sealing, 'cipher_for', side_effect=lambda *a, **k: next(ciphers)):
            found = sealing.unlocked()
        self.assertEqual([keep.cipher.identity for keep in found], ['one'])


if __name__ == '__main__':
    unittest.main()
