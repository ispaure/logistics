"""Real native password-backed metadata and explicit old-password migration."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.documents import LocalDocuments
from features.rclone.mobile.cloud import CloudClient
from services.documents.credential_state import CredentialState, MobileCredentialCipher
from services.documents.state_migration import migrate
from services.documents.history_controls import (
    clear_saved_positions,
    clear_recent_files,
)


@unittest.skipUnless(
    os.environ.get("LOGISTICS_MOBILE_BRIDGE"), "Host mobile bridge required"
)
class NativeCredentialStateTests(unittest.TestCase):
    def load_package(self, root, client, password):
        import pyzipper

        package = root / "Credentials.zip"
        with pyzipper.AESZipFile(package, "w", encryption=pyzipper.WZ_AES) as archive:
            archive.setpassword(password.encode())
            archive.writestr("Drive.txt", "[Drive]\ntype=memory\n")
        client.import_package(LocalDocuments(), package, password, remember=False)
        return SimpleNamespace(
            client=client, remote="Drive", identity=client.connection_identity("Drive")
        )

    def test_password_change_migrates_positions_bookmarks_and_recent_with_real_native_crypto(
        self,
    ):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            package = root / "Credentials.zip"
            client = CloudClient(library=os.environ["LOGISTICS_MOBILE_BRIDGE"])
            client.clear()
            self.addCleanup(client.clear)
            app = SimpleNamespace(private_root=root, cloud_client=client)

            provider = self.load_package(root, client, "previous-password")
            state = CredentialState(
                provider, "Private book.epub", root, kind="epub", app=app
            )
            state.save(dict(page=12, bookmarks=[4, 8]))
            self.assertEqual(state.load(), dict(page=12, bookmarks=[4, 8]))
            old_key = client.package_records[0]["document_cache_id"]
            history = dict(
                version=1,
                credential=old_key,
                open=[],
                recent=[
                    dict(
                        provider="file-reference",
                        resource="x",
                        kind="epub",
                        title="Private book",
                        source=dict(
                            type="remote",
                            identity=provider.identity,
                            remote="Drive",
                            key="Private book.epub",
                        ),
                    )
                ],
            )
            encoded = client.request(
                "document_lists_seal",
                id=old_key,
                data=base64.b64encode(json.dumps(history).encode()).decode(),
            )
            cached = root / "CredentialDocumentLists" / old_key / ("a" * 64 + ".zip")
            cached.parent.mkdir(parents=True)
            cached.write_bytes(base64.b64decode(encoded))
            from services.location_cache.sealing import counts_path, read_counts
            counts_path(cached).write_text('{"version": 1, "places": []}')
            provider = self.load_package(root, client, "updated-password")
            current = CredentialState(
                provider, "Private book.epub", root, kind="epub", app=app
            )
            self.assertEqual(current.load(), {})
            with self.assertRaises(PermissionError):
                current.save(dict(page=0))
            result = migrate(root, "wrong-password", app=app)
            self.assertEqual(result, dict(migrated=0, preserved=5))
            result = migrate(root, "previous-password", app=app)
            self.assertEqual(result, dict(migrated=5, preserved=0))
            self.assertEqual(current.load(), dict(page=12, bookmarks=[4, 8]))
            new_key = client.package_records[0]["document_cache_id"]
            self.assertNotEqual(old_key, new_key)
            self.assertFalse(cached.exists())
            migrated = root / "CredentialDocumentLists" / new_key / cached.name
            self.assertFalse(counts_path(cached).exists(), "The manifest moves with its list")
            self.assertIsNotNone(read_counts(migrated))
            decoded = client.request(
                "document_lists_open",
                id=new_key,
                data=base64.b64encode(migrated.read_bytes()).decode(),
            )
            self.assertEqual(
                json.loads(base64.b64decode(decoded))["recent"][0]["title"],
                "Private book",
            )
            client.clear()
            clear_recent_files(root, mobile=True)
            self.assertFalse(list((root / "CredentialDocumentLists").glob("*/*.zip")))
            self.assertTrue(list((root / "ReaderPositions").glob("*.zip")))
            clear_saved_positions(root, mobile=True)
            self.assertFalse(list((root / "ReaderPositions").glob("*.zip")))
            self.assertTrue(list((root / "ReaderBookmarks").glob("*.zip")))
            for path in root.rglob("*.zip"):
                if path == package:
                    continue
                self.assertNotIn(b"Private book", path.read_bytes())

    def test_history_conflict_and_retry_after_published_target(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            client = CloudClient(library=os.environ["LOGISTICS_MOBILE_BRIDGE"])
            client.clear()
            self.addCleanup(client.clear)
            app = SimpleNamespace(cloud_client=client)
            provider = self.load_package(root, client, "previous-password")
            cipher = MobileCredentialCipher(provider, app)

            def entry(resource, opened):
                return dict(resource=resource, opened=opened, source=dict(identity=provider.identity))

            previous = dict(
                version=1, credential=cipher.identity, open=[],
                recent=[entry("previous-only", 2), entry("shared", 1)],
            )
            source = root / "CredentialDocumentLists" / cipher.identity / ("a" * 64 + ".zip")
            source.parent.mkdir(parents=True)
            original = cipher.transform(json.dumps(previous).encode())
            source.write_bytes(original)

            provider = self.load_package(root, client, "updated-password")
            cipher = MobileCredentialCipher(provider, app)
            current = dict(
                version=1, credential=cipher.identity, open=[entry("open", 4)],
                recent=[entry("shared", 3)],
            )
            target = source.parent.parent / cipher.identity / source.name
            target.parent.mkdir()
            conflict = cipher.transform(json.dumps({**current, "credential": previous["credential"]}).encode())
            target.write_bytes(conflict)
            self.assertEqual(migrate(root, "previous-password", app=app), dict(migrated=0, preserved=2))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(target.read_bytes(), conflict)

            target.write_bytes(cipher.transform(json.dumps(current).encode()))
            expected = {**current, "recent": [entry("shared", 3), entry("previous-only", 2)]}
            unlink = Path.unlink

            def fail_source_unlink(path, *args, **kwargs):
                if path == source:
                    raise OSError("Simulated failure removing the previous archive")
                return unlink(path, *args, **kwargs)

            with patch.object(Path, "unlink", fail_source_unlink):
                self.assertEqual(migrate(root, "previous-password", app=app), dict(migrated=0, preserved=2))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(json.loads(cipher.transform(target.read_bytes(), True)), expected)

            self.assertEqual(migrate(root, "previous-password", app=app), dict(migrated=1, preserved=1))
            self.assertFalse(source.exists())
            self.assertEqual(json.loads(cipher.transform(target.read_bytes(), True)), expected)
