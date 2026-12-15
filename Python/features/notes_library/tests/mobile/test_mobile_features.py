"""Feature selection persists, gates real openings and preserves user documents."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from mobile.app.application import LogisticsMobile
from mobile.app.preferences import Preferences
from mobile.documents.choices import available_choices
from mobile.settings.feature_pages.pages import show_feature
from services.mobile_features import FEATURES, enabled
from features.notebooks.documents.mobile.workspace import open_notebook


class MobileFeatureTests(unittest.TestCase):
    def test_startup_does_not_scan_hidden_libraries_before_documents_is_opened(self):
        app = self.app
        self.assertNotIn('readers', app.__dict__)
        self.assertIsNone(getattr(app, '_notes_discovery_task', None))
        self.assertIsNone(getattr(app.hub_controller(), '_document_books_discovery', None))
        app.show_documents_hub()
        self.assertEqual(app.documents_view, 'Libraries')
        self.assertIsNotNone(app._notes_discovery_task)
        self.run_async(app._notes_discovery_task)
        self.run_async(app.hub_controller()._document_books_discovery)
        self.run_async(app.hub_controller()._document_comics_discovery)

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        LogisticsMobile.storage_root = self.root
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.app.show_home()

    def tearDown(self):
        self.app.main_window.close()
        self.app.loop.run_until_complete(self.app.loop.shutdown_default_executor())
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def run_async(self, action):
        return self.app.loop.run_until_complete(action)

    def test_notes_library_preference_migrates_once_and_does_not_gate_text_authoring(self):
        from services.mobile_features import enabled
        legacy = self.root / 'legacy-notes'
        legacy.mkdir()
        (legacy / 'preferences.ini').write_text('[Mobile]\ndisabled_features = ["text_editor"]\n')
        preferences = Preferences(legacy)
        self.assertFalse(enabled(preferences, 'notes_library'))
        preferences.save(disabled_features='["text_editor"]')
        self.assertTrue(enabled(Preferences(legacy), 'notes_library'))
        self.assertFalse(enabled(Preferences(legacy), 'text_editor'))
        self.app.set_feature_enabled('notes_library', False, refresh=False)
        self.assertTrue(self.app.feature_enabled('text_editor'))
        from services.documents.authoring.markdown_editor import FormattedMarkdownInput
        self.assertIsNotNone(FormattedMarkdownInput)

    def test_library_session_is_gated_by_library_feature_instead_of_text_editor(self):
        from services.mobile_features import session_enabled
        from mobile.documents.workspace import Session
        session = Session('test', 'notes-library', 'root', 'markdown', title='Library')
        self.app.set_feature_enabled('text_editor', False, refresh=False)
        self.assertTrue(session_enabled(self.app.preferences, session))
        self.app.set_feature_enabled('notes_library', False, refresh=False)
        self.assertFalse(session_enabled(self.app.preferences, session))

    def test_existing_preferences_and_new_installs_enable_every_current_feature(self):
        self.assertTrue(all(enabled(self.app.preferences, feature.name) for feature in FEATURES))
        root = self.root / 'old-install'
        root.mkdir()
        (root / 'preferences.ini').write_text('[Mobile]\ntext_font_size = 24\n')
        old = Preferences(root)
        self.assertEqual(old.values['text_font_size'], '24')
        self.assertTrue(all(enabled(old, feature.name) for feature in FEATURES))

    def test_switches_persist_and_stay_on_the_feature_page(self):
        app = self.app
        app.show_settings()
        app.settings_navigation.choose('Features')
        page = show_feature(app, 'reading')
        self.assertTrue(page.settings_body.children)
        page.feature_switch.value = False
        self.run_async(asyncio.sleep(0))
        self.assertFalse(app.feature_enabled('reading'))
        self.assertTrue(app.feature_enabled('notebooks'))
        self.assertFalse(enabled(Preferences(self.root), 'reading'))
        self.assertEqual(app.settings_navigation.selected, 'Features')
        self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-feature')
        self.assertFalse(page.feature_switch.value)
        self.assertFalse(page.settings_body.children, 'a feature that is off shows only its switch')
        features = app.settings_navigation.sections['Features']
        self.assertNotIn('books', features.feature_buttons)
        self.assertEqual(features.feature_buttons['reading'].text, 'Reading · Off')
        page.feature_switch.value = True
        self.run_async(asyncio.sleep(0))
        self.assertTrue(app.feature_enabled('reading'))
        self.assertTrue(page.settings_body.children)

    def test_sub_features_have_one_switch_each_with_a_way_back_to_the_default(self):
        import toga
        from services import sub_features as slots
        from services.mobile_features import MobileSubFeature, sub_feature_enabled
        part = MobileSubFeature('notes_library.example', 'Example', 'An optional part.')
        self.addCleanup(slots.reset_states)
        with patch('mobile.settings.feature_pages.pages.sub_features', return_value=(part,)), \
                patch.object(slots, 'packaged_default_disabled', return_value=set()), \
                patch.object(slots, 'discover', side_effect=lambda parent, *args: [part.name] * (parent == 'notes_library')):
            app = self.app
            app.show_settings()
            app.settings_navigation.choose('Features')
            page = show_feature(app, 'notes_library')
            switch = page.sub_feature_switches['notes_library.example']
            self.assertTrue(switch.value)
            def defaults():
                # The ↶ beside the sub-feature switch; hidden, with its space kept, while the default applies.
                found, pending = [], list(page.settings_body.children)
                while pending:
                    child = pending.pop()
                    pending.extend(getattr(child, 'children', ()))
                    if (isinstance(child, toga.Button) and getattr(child, '_preference_reset', None) is not None
                            and child.style.visibility == 'visible'):
                        found.append(child)
                return found
            self.assertFalse(defaults())
            switch.value = False
            self.run_async(asyncio.sleep(0))
            self.assertFalse(sub_feature_enabled(Preferences(self.root), 'notes_library.example'))
            self.assertFalse(slots.enabled('notes_library.example'))
            self.assertFalse(page.sub_feature_switches['notes_library.example'].value)
            default, = defaults()
            self.assertEqual(default.accessible_name, 'Reset Example to default')
            default.on_press()
            self.run_async(asyncio.sleep(0))
            self.assertEqual(json.loads(Preferences(self.root).values['sub_features']), {})
            self.assertFalse(defaults())
            self.assertTrue(slots.enabled('notes_library.example'))
            page.feature_switch.value = False
            self.run_async(asyncio.sleep(0))
            self.assertFalse(slots.enabled('notes_library.example'), 'sub-features follow their feature')
            self.assertFalse(page.settings_body.children)

    def test_disabling_a_reader_keeps_its_saved_values(self):
        app = self.app
        app.preferences.save(epub_font_size='24', magnifier_zoom='225')
        app.show_settings()
        app.settings_navigation.choose('Features')
        app.set_feature_enabled('reading', False)
        self.run_async(asyncio.sleep(0))
        self.assertNotIn('Reading', app.settings_navigation.buttons)
        self.assertEqual(Preferences(self.root).values['magnifier_zoom'], '225')
        app.set_feature_enabled('reading', True)
        self.run_async(asyncio.sleep(0))
        page = show_feature(app, 'reading')
        self.assertIsNotNone(page.epub_section)
        self.assertEqual(app.epub_font_size_choice.value, '24')
        self.assertEqual(app.magnifier_choice.value, 225)

    def test_former_reader_choices_move_to_reading_which_stays_on_if_any_was_on(self):
        self.app.preferences.save(disabled_features='["books", "comics", "pdf"]')
        self.assertFalse(self.app.feature_enabled('reading'))
        self.app.show_settings()
        self.app.settings_navigation.choose('Features')
        control = show_feature(self.app, 'reading').feature_switch
        self.assertFalse(control.value)
        control.value = True
        self.run_async(asyncio.sleep(0))
        self.assertTrue(self.app.feature_enabled('reading'))
        self.assertEqual(json.loads(Preferences(self.root).values['disabled_features']), [])
        for stored in ('["books", "comics"]', '["pdf"]', '["comics", "media"]'):
            with self.subTest(stored=stored):
                self.app.preferences.save(disabled_features=stored)
                self.assertTrue(enabled(Preferences(self.root), 'reading'))

    def test_book_group_refuses_disable_when_a_comic_is_open(self):
        from mobile.documents.workspace import Session
        app = self.app
        app.workspace.sessions['comic'] = Session('comic', 'comic', 'a' * 32, 'comic', title='Issue.cbz')
        with self.assertRaisesRegex(ValueError, 'Close the open Reading'):
            app.set_feature_enabled('reading', False, refresh=False)
        self.assertTrue(app.feature_enabled('reading'))

    def test_notebook_off_removes_creation_type_and_blocks_open_without_writing(self):
        app = self.app
        app.set_feature_enabled('notebooks', False, refresh=False)
        self.assertNotIn('rmdoc', dict(available_choices(app)).values())
        self.assertFalse(self.run_async(open_notebook(app, name='Blocked')))
        self.assertFalse(getattr(app, '_notebook_views', {}))
        self.assertFalse(list((self.root / 'notebooks').glob('*/base.rmdoc')))
        app.set_feature_enabled('notebooks', True, refresh=False)
        self.assertIn('rmdoc', dict(available_choices(app)).values())
        self.assertTrue(self.run_async(open_notebook(app, name='Allowed')))

    def test_disabled_reading_does_not_construct_a_library_on_launch(self):
        app = self.app
        app.set_feature_enabled('reading', False, refresh=False)
        app.show_library()
        self.assertNotIn('readers', app.__dict__)
        app.set_feature_enabled('reading', True, refresh=False)
        app.show_library()
        self.assertIn('readers', app.__dict__)
        self.assertTrue(hasattr(app.readers.catalog, 'library_store'))
        self.run_async(app.readers.catalog.wait_for_refresh())

    def test_disable_refuses_open_notebook_and_keeps_edits_and_preference(self):
        app = self.app
        self.assertTrue(self.run_async(open_notebook(app, name='Keep me')))
        panel = app.notebook_panel
        panel.editor.apply(dict(op='stroke', points=[[1,2,.5],[4,6,.8]], tool=12, width=2))
        with self.assertRaisesRegex(ValueError, 'Close the open Notebooks'):
            app.set_feature_enabled('notebooks', False, refresh=False)
        self.assertTrue(app.feature_enabled('notebooks'))
        self.assertEqual(len(panel.editor.notebook.page(0).strokes), 1)
        self.assertIn(panel.session.id, app.workspace.sessions)

    def test_chat_tab_tracks_feature_switch_and_keeps_other_tab_indices(self):
        app = self.app
        app.show_settings()
        app.settings_navigation.choose('Features')
        control = show_feature(app, 'lm').feature_switch
        control.value = False
        self.run_async(asyncio.sleep(0))
        self.assertFalse(app.navigation.content[3].enabled)
        self.assertEqual(app.native_host.state.destination, 'settings')
        self.assertFalse(app.select_destination('chat'))
        self.assertFalse(hasattr(app.chat_controller(), 'chat_store'))
        self.assertEqual(app.navigation.content[4].text, 'Settings')
        control.value = True
        self.run_async(asyncio.sleep(0))
        self.assertTrue(app.navigation.content[3].enabled)
        app.show_chat()
        self.assertIsNone(app.chat_controller().state.client)

    def test_feature_refresh_keeps_wide_sidebar_and_feature_scroll_independent(self):
        app = self.app
        with patch.object(app.adaptive, 'content_width', return_value=900):
            app.show_settings()
            nav = app.settings_navigation
            nav.choose('Features')
            self.assertTrue(nav.wide)
            nav.sidebar.vertical_position = 48
            nav.options['Features'].vertical_position = 640
            app.set_feature_enabled('lm', False)
            self.run_async(asyncio.sleep(0))
            nav = app.settings_navigation
            features = nav.options['Features']
            self.assertIs(features.parent, nav.detail)
            self.assertEqual(features.vertical_position, 640)
            self.assertEqual(nav.sidebar.vertical_position, 48)
            self.assertEqual(nav.sections['Features'].feature_buttons['lm'].text, 'LM Chat · Off')

    def test_disabling_selected_chat_returns_home_and_preserves_conversation(self):
        app = self.app
        app.show_chat()
        chat = app.chat_controller()
        chat.chat_prompt.value = 'Keep this draft'
        app.set_feature_enabled('lm', False)
        self.run_async(asyncio.sleep(0))
        self.assertEqual(app.native_host.state.destination, 'home')
        self.assertFalse(app.navigation.content[3].enabled)
        app.set_feature_enabled('lm', True)
        self.run_async(asyncio.sleep(0))
        app.show_chat()
        self.assertEqual(chat.chat_prompt.value, 'Keep this draft')

    def test_persisted_disabled_chat_is_hidden_on_startup(self):
        app = self.app
        app.set_feature_enabled('lm', False, refresh=False)
        other = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        try:
            self.assertFalse(other.navigation.content[3].enabled)
            self.assertEqual(other.native_host.state.destination, 'home')
        finally:
            other.main_window.close()
            close_loop(other.loop)

    def test_explicit_chat_command_while_hidden_offers_enable_in_current_tab(self):
        app = self.app
        app.show_settings()
        app.set_feature_enabled('lm', False)
        self.run_async(asyncio.sleep(0))
        app.show_chat()
        self.assertEqual(app.native_host.state.destination, 'settings')
        self.assertEqual(app.routes.screens['settings'][-1][0], 'feature-disabled:lm')
        self.assertFalse(app.navigation.content[3].enabled)
        self.assertFalse(hasattr(app.chat_controller(), 'chat_store'))

    def test_cloud_off_keeps_local_text_creation_and_hides_remote_sources(self):
        app = self.app
        app.set_feature_enabled('rclone', False)
        self.run_async(asyncio.sleep(0))
        self.assertIsNone(app.start_cloud_restore())
        self.assertEqual(app.existing_crypt_locations(), {})
        app.show_folder_picker(initialize=False)
        # Server stays for the reMarkable tablet, which needs only Notebooks.
        self.assertEqual(set(app.folder_source_buttons), {'Local', 'Network shares'})
        app.show_home()
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='txt')):
            self.run_async(app.choose_document_type())
        picker = app.editor_picker()
        picker.save_as_name.value = 'Offline'
        self.run_async(picker.choose_creation_location())
        self.run_async(picker.browser_editor_location(('Local', '')))
        self.run_async(picker.confirm_editor_file())
        self.assertEqual((self.root / 'LocalFiles/Offline.txt').read_bytes(), b'')
        self.assertIsNotNone(app.private_sessions.active)
        app.set_feature_enabled('rclone', False, refresh=False)
        self.run_async(picker.show_crypt_save_as(owner=app.private_sessions.active))
        # The source folder is inside Local, so Save As opens there.
        self.assertEqual((picker.save_as_storage.value, picker.picker_folder.value), ('Local', ''))
        picker.save_as_name.value = 'Offline copy.txt'
        self.run_async(picker.confirm_editor_file())
        self.assertTrue((self.root / 'LocalFiles/Offline copy.txt').is_file())

    def test_disabled_cloud_hides_remote_recent_references(self):
        from mobile.documents.workspace import Session
        from services.mobile_features import session_enabled
        self.app.set_feature_enabled('rclone', False, refresh=False)
        reference = Session('', 'file-reference', 'a' * 64, 'markdown', title='Remote.md')
        reference.source = dict(type='remote', remote='Drive', key='Remote.md')
        self.assertFalse(session_enabled(self.app.preferences, reference))
        reference.source = dict(type='local', path=str(self.root / 'Remote.md'))
        self.assertTrue(session_enabled(self.app.preferences, reference))

    def test_disabling_cloud_retires_retained_remote_routes(self):
        import toga
        app = self.app
        app.show_view(toga.Box(), destination='files', route='remote-browser', title='Remote files')
        app.show_settings()
        app.set_feature_enabled('rclone', False)
        self.run_async(asyncio.sleep(0))
        self.assertFalse(app.routes.screens['files'])
        app.select_destination('files')
        self.assertEqual(set(app.folder_source_buttons), {'Local', 'Network shares'})
        app.set_feature_enabled('notebooks', False)
        self.run_async(asyncio.sleep(0))
        app.select_destination('files')
        self.assertEqual(set(app.folder_source_buttons), {'Local'})

    def test_disabled_readers_are_rejected_before_reading_source_bytes(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from services.documents.mobile_storage import TextDocumentCopies
        from unittest.mock import Mock
        app = self.app
        copies = TextDocumentCopies(LocalFiles(self.root))
        copies.open = Mock(side_effect=AssertionError('Disabled reader must not read the file'))
        for name, feature in [('Book.epub', 'reading'), ('Comic.cbz', 'reading'),
                              ('Document.pdf', 'reading'), ('Photo.png', 'images'), ('Note.md', 'text_editor')]:
            with self.subTest(feature=feature):
                app.set_feature_enabled(feature, False, refresh=False)
                self.assertFalse(self.run_async(app.provider_sessions().open(copies, name)))
                copies.open.assert_not_called()
                self.assertFalse(app.workspace.sessions)
                app.set_feature_enabled(feature, True, refresh=False)

    def test_rejected_save_restores_switch_and_does_not_disable_feature(self):
        app = self.app
        app.show_settings()
        app.settings_navigation.choose('Features')
        control = show_feature(app, 'reading').feature_switch
        with patch.object(app.preferences, 'save', side_effect=OSError('Disk full')):
            control.value = False
        self.assertTrue(control.value)
        self.assertTrue(app.feature_enabled('reading'))
        self.assertIn('Disk full', app.settings_status.text)

    def test_scene_windows_share_feature_choices_and_device_preferences(self):
        from types import SimpleNamespace
        from mobile.app.feature_settings import set_enabled
        from mobile.app.preferences import WindowPreferences
        from mobile.documents.workspace import Workspace, Session
        app = self.app
        directory = self.root / 'Windows/secondary'
        app.preferences.save(text_font_size='24')
        other = SimpleNamespace(workspace=Workspace(directory), scene_manager=app.scene_manager)
        other.preferences = WindowPreferences(app.preferences, other)
        with patch.object(app.scene_manager.owners, 'hosts', {'primary': app, 'secondary': other}):
            set_enabled(other, 'notebooks', False, refresh=False)
            self.assertFalse(app.feature_enabled('notebooks'))
            self.assertFalse(enabled(other.preferences, 'notebooks'))
            self.assertFalse(enabled(Preferences(self.root), 'notebooks'))
            self.assertEqual(other.preferences.values['text_font_size'], '24')
            other.workspace.sessions['active'] = Session('active', 'notebook', 'a' * 32, 'notebook', title='Drawing')
            with self.assertRaisesRegex(ValueError, 'Close the open Notebooks'):
                app.set_feature_enabled('notebooks', False, refresh=False)

    def test_invalid_feature_file_is_preserved_and_defaults_remain_on(self):
        path = self.root / 'preferences.ini'
        data = '[Mobile]\ndisabled_features = ["unknown-feature"]\n'
        path.write_text(data)
        settings = Preferences(self.root)
        self.assertTrue(settings.error)
        self.assertEqual(path.read_text(), data)
        self.assertEqual(json.loads(settings.values['disabled_features']), [])


if __name__ == '__main__':
    unittest.main()
