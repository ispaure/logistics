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

    def test_an_existing_users_file_loads_and_saves_as_it_always_has(self):
        # Bytes written by the INI layer before it moved onto commonUtils
        # INIPreferenceFile: comments, other sections, a BOM, legacy keys.
        written_before = (b'\xef\xbb\xbf; written by an older Logistics\n[Other]\nkeep = yes\n\n[Mobile]\n'
                          b'; my sizes\nfont_size = 20\nepub_font_size = 14\nrestore_last_document = false\n'
                          b'show_legacy = true\nnotes_library_migrated = true\n')
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'preferences.ini').write_bytes(written_before)
            store = Preferences(root)
            self.assertEqual(store.error, '')
            self.assertEqual({key: store.values[key] for key in (
                'font_size', 'markdown_font_size', 'text_font_size', 'epub_font_size', 'document_restart', 'show_legacy')},
                dict(font_size='20', markdown_font_size='20', text_font_size='20', epub_font_size='14',
                     document_restart='home', show_legacy='false'))
            self.assertTrue(store.is_set('document_restart'))
            self.assertTrue(store.is_set('markdown_font_size'), 'it still follows the size chosen before')
            self.assertFalse(store.is_set('reading_theme'))
            self.assertEqual(store.path.read_bytes(), written_before, 'loading never rewrites a current file')
            store.save(reading_theme='dark')
            self.assertEqual(store.path.read_bytes(), (
                b'\xef\xbb\xbf; written by an older Logistics\n[Other]\nkeep = yes\n\n[Mobile]\n; my sizes\n'
                b'font_size = 20\nepub_font_size = 14\nrestore_last_document = false\nshow_legacy = false\n'
                b'notes_library_migrated = true\nreading_theme = dark\ndocument_card_overview = false\n'))
            store.reset('markdown_font_size', 'document_restart')
            self.assertEqual(store.path.read_bytes(), (
                b'\xef\xbb\xbf; written by an older Logistics\n[Other]\nkeep = yes\n\n[Mobile]\n; my sizes\n'
                b'epub_font_size = 14\nshow_legacy = false\nnotes_library_migrated = true\nreading_theme = dark\n'
                b'document_card_overview = false\ntext_font_size = 20\n'),
                'the text size the person had keeps following their old shared size')
            self.assertEqual((store.values['markdown_font_size'], store.values['document_restart']), ('16', 'resume'))
            reread = Preferences(root)
            self.assertEqual(reread.values, store.values)
            self.assertEqual(reread.explicit, store.explicit)

    def test_a_stored_default_stays_chosen_and_observers_hear_each_change(self):
        with TemporaryDirectory() as directory:
            store = Preferences(Path(directory).resolve())
            heard = []
            store.observe(heard.append)
            self.assertEqual(store.default('markdown_font_size'), '16')
            store.save(markdown_font_size='16')
            self.assertTrue(store.is_set('markdown_font_size'), 'a size chosen to equal the default is still chosen')
            self.assertIn('markdown_font_size', heard[-1])
            store.reset('markdown_font_size')
            self.assertFalse(store.is_set('markdown_font_size'))
            self.assertIn('markdown_font_size', heard[-1])
            self.assertIn('[Mobile]', store.path.read_text())
            self.assertNotIn('markdown_font_size', store.path.read_text())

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

