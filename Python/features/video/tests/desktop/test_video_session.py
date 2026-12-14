"""Portable controls and authenticated durable progress across player lifetimes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from services.documents.video_settings import SettingsStore
from features.video.playback.session import (
    FolderQueue,
    PlaybackSettings,
    parse_time,
)
from services.documents.video_state import DesktopCipher, MobileCipher, RemoteProgress, desktop_key
from features.video.playback.buffering import BufferingPolicy, MemoryRanges


class VideoSessionTests(unittest.TestCase):
    def test_classic_pip_default_and_explicit_subtitle_mode_round_trip(self):
        self.assertFalse(PlaybackSettings.from_dict({}).pip_subtitles)
        with TemporaryDirectory() as root:
            store = SettingsStore(root)
            for enabled in (True, False):
                values = asdict(PlaybackSettings(pip_subtitles=enabled))
                store.save(values)
                self.assertEqual(SettingsStore(root).load().pip_subtitles, enabled)
        for invalid in (1, 0, 'true', None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                PlaybackSettings.from_dict({'pip_subtitles': invalid})

    def test_time_entry_rejects_invalid_segments(self):
        for text, expected in [
            ("12:34", 754000),
            ("1:02:03.125", 3723125),
            ("90", 90000),
            ("0", 0),
        ]:
            self.assertEqual(parse_time(text), expected)
        for text in ("1:60", "1.5:20", "-10", "nan", "1:2:3:4", "1e8", ""):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_time(text)

    def test_queue_natural_order_and_same_folder(self):
        rows = [
            dict(path=path, directory=False)
            for path in (
                "Show/ep10.avi",
                "Show/ep2.mkv",
                "Elsewhere/ep3.mkv",
                "Show/readme.txt",
            )
        ]
        queue = FolderQueue("Show/ep1.mp4", rows)
        self.assertEqual(queue.paths, ["Show/ep1.mp4", "Show/ep2.mkv", "Show/ep10.avi"])
        self.assertIsNone(queue.adjacent(-1))
        self.assertEqual(queue.adjacent(1), "Show/ep2.mkv")

    def test_settings_round_trip_and_validation(self):
        with TemporaryDirectory() as root:
            store = SettingsStore(root)
            values = asdict(
                PlaybackSettings(rate=1.5, autoplay_next=True, audio_language="fr", subtitle_brightness="dim")
            )
            store.save(values)
            self.assertEqual(asdict(SettingsStore(root).load()), values)
            for key, value in [
                ("rate", float("nan")),
                ("aspect", "stretch"),
                ("subtitle_delay_ms", 1.5),
                ("subtitle_brightness", ["bright"]),
                ("subtitle_brightness", "maximum"),
                ("autoplay_next", 1),
                ("audio_language", "fr:injected"),
                ("audio_track", True),
                ("subtitle_file", "bad\x00path"),
            ]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    store.save(dict(values, **{key: value}))
            Path(store.path).write_text("invalid")
            self.assertEqual(store.load(), PlaybackSettings())
            self.assertEqual(PlaybackSettings.from_dict({}).subtitle_brightness, "default")

    def test_desktop_resume_key_and_progress_file_are_unchanged(self):
        from features.rclone.credentials import application_session as session

        values = {"type": "sftp", "host": "example.invalid", "user": "synthetic"}
        context = Path("/fixture/import.session")
        content = SimpleNamespace(
            provider=SimpleNamespace(context=context, remote="Secret", identity="account"),
            path="Movies/title.mkv",
            source=SimpleNamespace(expected={"size": 123}),
        )
        # rclone answers through the connection-credentials hook it provides.
        with patch.object(session, "credentials", lambda path: values if path == context else None):
            self.assertEqual(
                desktop_key(content).hex(),
                "0a887f6fb24e1f14f84343278a8cb22b6d9d1fc1ece1dd03763e1a8ce92f8994",
            )
            progress = RemoteProgress(content, Path("/fixture/root"), DesktopCipher(content))
        self.assertEqual(
            progress.path,
            Path("/fixture/root/Remote/646a2aa6b3f7874f4e9ccb206679856e59e4fc486825de2bdfbe36472abcd0e8.bin"),
        )
        with patch.object(session, "credentials", lambda path: None), self.assertRaises(ValueError):
            desktop_key(content)

    def test_mobile_video_key_vault_location_and_names_are_unchanged(self):
        from commonUtils.runtime.platform import OS

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            native = SimpleNamespace(getNoBackupFilesDir=lambda: SimpleNamespace(getAbsolutePath=lambda: str(root)))
            app = SimpleNamespace(_impl=SimpleNamespace(native=native), private_root=root / "private")
            url = SimpleNamespace(setResourceValue=lambda *args, **kwargs: True)
            objc = SimpleNamespace(ObjCClass=lambda name: SimpleNamespace(fileURLWithPath=lambda path: url))
            locked = SimpleNamespace(unlock=lambda create: None)
            with (
                patch("commonUtils.runtime.platform.get_os", return_value=OS.ANDROID),
                patch("commonUtils.runtime.protected_keys.AndroidKeys", return_value="android-keys") as keys,
                patch("services.protected_vault.ProtectedVault", return_value=locked) as vault,
                self.assertRaises(ValueError),
            ):
                MobileCipher(app).transform(b"", "identity", decode=True)
            keys.assert_called_once_with(alias_prefix="Logistics.video.", aad_prefix="Logistics video v1:")
            vault.assert_called_once_with(root / "LogisticsVideoState", "android-keys", "android")
            with (
                patch("commonUtils.runtime.platform.get_os", return_value=OS.IOS),
                patch.dict("sys.modules", {"rubicon.objc": objc}),
                patch("commonUtils.runtime.protected_keys.IOSKeys", return_value="ios-keys") as keys,
                patch("services.protected_vault.ProtectedVault", return_value=locked) as vault,
                self.assertRaises(ValueError),
            ):
                MobileCipher(app).transform(b"", "identity", decode=True)
            keys.assert_called_once_with(
                service="io.github.ispaure.logisticsmobile.video",
                label="Logistics — video progress",
                label_prefix="Logistics — ",
            )
            vault.assert_called_once_with(root / "private" / "VideoState", "ios-keys", "ios")

    def test_encrypted_progress_authentication_revision_and_revocation(self):
        with (
            TemporaryDirectory() as root,
            patch("services.documents.video_state.desktop_key", return_value=b"x" * 32),
        ):
            content = SimpleNamespace(
                provider=SimpleNamespace(identity="account", remote="Secret"),
                path="private-title.mkv",
                source=SimpleNamespace(expected={"size": 123}),
                check_access=lambda: None,
            )
            first = RemoteProgress(content, root, DesktopCipher(content))
            first.settings = PlaybackSettings(rate=1.75, aspect="fill", audio_track=2, subtitle_track=-1)
            first.save(123456)
            content.provider.config_path = Path("/another-import.session")
            second = RemoteProgress(content, root, DesktopCipher(content))
            self.assertEqual(second.load(), 123456)
            self.assertEqual(second.settings, first.settings)
            raw = first.path.read_bytes()
            self.assertNotIn(b"private-title", raw)
            self.assertNotIn(b"123456", raw)
            self.assertNotIn(b"audio_track", raw)
            first.path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            self.assertEqual(second.load(), 0)
            first.path.write_bytes(raw)
            content.source.expected = {"size": 124}
            self.assertEqual(
                RemoteProgress(content, root, DesktopCipher(content)).load(), 0
            )

            def revoked():
                raise PermissionError("locked")

            content.check_access = revoked
            with self.assertRaises(PermissionError):
                second.load()
            with self.assertRaises(PermissionError):
                second.save(1)

    def test_cached_ranges_coalesce_and_evict(self):
        memory = MemoryRanges(
            16,
            BufferingPolicy(memory_bytes=8, range_bytes=4, chunk_bytes=4),
            lambda: None,
        )
        stream = BytesIO(b"0123456789abcdef")
        memory.read(0, 4, stream)
        memory.read(4, 4, stream)
        self.assertEqual(memory.ranges(), [[0, 0.5]])
        memory.read(12, 4, stream)
        self.assertEqual(memory.ranges(), [[0.25, 0.5], [0.75, 1.0]])
        memory.close()
        self.assertEqual(memory.ranges(), [])
