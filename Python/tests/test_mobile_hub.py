"""Mobile preferences and offline preview contracts, runnable on real devices."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mobile.app.preferences import Preferences
from mobile.ui.markdown_preview import markdown_preview


class MobileHubTests(unittest.TestCase):
    def test_mobile_preferences_survive_restart_without_hard_links(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            store = Preferences(root)
            self.assertFalse(store.path.exists())
            with patch('os.link', side_effect=PermissionError('No hard links')):
                store.save(font_size='20', document_restart='home')
            loaded = Preferences(root)
            self.assertEqual(loaded.values['font_size'], '20')
            self.assertEqual(loaded.values['document_restart'], 'home')
            data = store.path.read_bytes()
            with self.assertRaises(ValueError):
                loaded.save(font_size='200')
            self.assertEqual(store.path.read_bytes(), data)

    def test_old_restart_switches_migrate_to_one_choice(self):
        for close, restore, mode in (
                ('true', 'true', 'resume'), ('true', 'false', 'home'),
                ('false', 'true', 'keep_open'), ('false', 'false', 'keep_open')):
            with self.subTest(close=close, restore=restore), TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                store = Preferences(root)
                store.path.write_text('[Mobile]\nnotes_library_migrated=true\n'
                                      f'clear_unmodified_documents_on_restart={close}\n'
                                      f'restore_last_document={restore}\n')
                store.reload()
                self.assertEqual(store.values['document_restart'], mode)
                store.save(document_restart='resume')
                self.assertEqual(Preferences(root).values['document_restart'], 'resume')

    def test_legacy_visibility_never_survives_restart_or_save(self):
        with TemporaryDirectory() as directory:
            store = Preferences(Path(directory).resolve())
            store.path.write_text('[Mobile]\nshow_legacy=true\nfont_size=20\n')
            store.reload()
            self.assertEqual(store.values['show_legacy'], 'false')
            self.assertEqual(store.values['font_size'], '20')
            store.save(show_legacy='true', font_size='22')
            self.assertIn('show_legacy=false', store.path.read_text().replace(' ', ''))
            self.assertEqual(Preferences(store.path.parent).values['show_legacy'], 'false')

    def test_preference_writes_filter_session_only_credential_associations(self):
        with TemporaryDirectory() as directory:
            store = Preferences(Path(directory).resolve())
            saved = dict(zip='Saved.zip', remotes=['Saved remote'], session_only=False)
            transient = dict(zip='Session.zip', remotes=['Private remote'], session_only=True)
            store.save(remote_packages=json.dumps([saved, transient]))
            self.assertEqual(json.loads(store.values['remote_packages']), [saved])
            self.assertNotIn('Session.zip', store.path.read_text())
            self.assertNotIn('Private remote', store.path.read_text())
            store.save(font_size='23')
            self.assertEqual(json.loads(Preferences(store.path.parent).values['remote_packages']), [saved])

    def test_mobile_preferences_preserve_invalid_and_concurrent_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            store = Preferences(root)
            store.save(font_size='18')
            store.path.write_text('; retained comment\n[Mobile]\nfont_size=24\n[Other]\nkeep=yes\n')
            with self.assertRaises(OSError):
                store.save(font_size='20')
            store.reload()
            store.save(document_restart='home')
            self.assertIn('; retained comment', store.path.read_text())
            self.assertIn('keep=yes', store.path.read_text())
            store.path.write_bytes(b'not an INI\xff')
            bad = Preferences(root)
            self.assertTrue(bad.error)
            with self.assertRaises(ValueError):
                bad.save(font_size='20')
            self.assertEqual(store.path.read_bytes(), b'not an INI\xff')

    def test_mobile_markdown_preview_is_offline_and_escapes_active_content(self):
        html = markdown_preview('# Title\n- **bold**\n```\n<script>alert(1)</script>\n```\n'
                                '<img src="https://example.invalid/x">\n[link](https://example.invalid)')
        self.assertIn('<h1 id="title">Title</h1>', html)
        self.assertIn('<strong>bold</strong>', html)
        self.assertNotIn('<script>', html)
        self.assertNotIn('<img ', html)
        self.assertNotIn('<a ', html)
        self.assertIn("default-src 'none'", html)
        with self.assertRaises(ValueError):
            markdown_preview('x' * (1024 * 1024 + 1))

