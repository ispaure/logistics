"""Phone drawers and Duo panes retain the actual document/chat owners."""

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
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from toga.types import Size

from mobile_build.tests.support.app import create_app

# Width patches below model a full-height landscape viewport. Toga dummy's
# default 480-point height is compact and intentionally cannot show two panes.
WORKSPACE_HEIGHT = 500


class WorkspaceNavigationTests(unittest.TestCase):
    def test_synchronous_route_render_consumes_its_deferred_refresh(self):
        import asyncio
        from unittest.mock import Mock

        navigation, app = self.navigation, self.app
        with patch.object(navigation, '_sync_native_allocation') as render_work:
            navigation.schedule_render()
            navigation.schedule_render()
            navigation.render()
            app.loop.run_until_complete(asyncio.sleep(0))
            render_work.assert_called_once_with(None)

        with patch.object(navigation, 'render', Mock()) as render:
            navigation.schedule_render()
            navigation.schedule_render()
            app.loop.run_until_complete(asyncio.sleep(0))
            render.assert_called_once_with()

    def test_file_markdown_reader_has_no_drawer_but_keeps_document_actions(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from services.documents.provider_documents import ProviderDocuments
        app = self.app
        path = Path(self.directory.name) / 'Standalone.md'
        path.write_text('# Standalone note')
        async def exercise():
            await app.open_crypt(copies=ProviderDocuments(LocalFiles(path.parent)), key=path.name)
        app.loop.run_until_complete(exercise())
        owner = app.private_sessions.active
        self.assertIsNotNone(owner)
        self.assertTrue(owner.crypt_view._standalone_markdown)
        self.assertFalse(hasattr(owner.crypt_view, '_workspace_frame'))
        self.assertFalse(hasattr(owner.crypt_view, '_workspace_menu_button'))
        self.assertIsNotNone(owner.crypt_actions)

    def test_standalone_markdown_preview_has_no_file_drawer_button(self):
        import toga
        preview = toga.Box(children=[toga.WebView()])
        toolbar = toga.Box()
        preview.insert(0, toolbar)
        preview._workspace_toolbar = toolbar
        prepared = self.navigation.prepare(preview, 'documents', route='preview')
        self.assertIs(prepared, preview)
        self.assertFalse(hasattr(preview, '_workspace_menu_button'))
        self.assertFalse(hasattr(preview, '_workspace_frame'))
        self.assertEqual(list(toolbar.children), [])

    def test_reselecting_each_tab_returns_to_root_and_keeps_sessions(self):
        import toga
        app = self.app
        app.editor.value = 'Keep this draft'
        editor = app.editor_view
        for destination in app.native_host.destinations:
            with self.subTest(destination=destination):
                app.native_host.activate(destination)
                app.select_destination(destination)
                app.show_view(toga.Label('Nested page'), destination=destination, route='nested-test')
                if destination == 'documents':
                    self.navigation.menu_open['documents'] = True
                with patch.object(app.main_window, 'dialog') as dialog:
                    app.native_host._selected(app.native_host.root)
                dialog.assert_not_called()
                self.assertFalse(app.routes.screens[destination])
                self.assertFalse(app.native_host.state.routes[destination])
                self.assertIs(app.body, app.routes.roots[destination])
                if destination in self.navigation.menu_open:
                    self.assertFalse(self.navigation.menu_open[destination])
        self.assertIs(app.editor_view, editor)
        self.assertEqual(editor.editor.value, 'Keep this draft')

    def test_reselecting_workspaces_cancels_review_and_closes_drawer(self):
        import toga
        from unittest.mock import Mock
        app = self.app
        app.show_workspaces()
        app.show_view(toga.Label('Review Pull'), destination='files', route='transfer-review')
        app._cancel_transfer_review = cancel = Mock()
        self.navigation.menu_open['files'] = True
        app.native_host._selected(app.native_host.root)
        cancel.assert_called_once_with()
        self.assertFalse(app.routes.screens['files'])
        self.assertFalse(self.navigation.menu_open['files'])
        self.assertIs(app.body, app.routes.roots['files'])
        app._cancel_transfer_review = None

    def test_rotating_a_reader_with_explicit_file_browser_keeps_it_open(self):
        self.app.create_chosen_document('md')
        owner = self.app.editor_view
        owner.editor.value = '# Keep this draft open'
        frame = owner.document_view._workspace_frame
        with patch.object(self.navigation, 'width', return_value=900):
            self.navigation.menu_open['documents'] = True
            self.navigation.render()
            self.assertEqual(len(frame.row.children), 2)
        with patch.object(self.navigation, 'width', return_value=390):
            self.navigation.render()
            self.assertTrue(self.navigation.menu_open['documents'])
            self.assertEqual(len(frame.row.children), 2)
            self.assertTrue(frame.compact_open)
            self.navigation.toggle('documents')
            self.assertFalse(self.navigation.menu_open['documents'])
            self.assertEqual(list(frame.row.children), [frame.main])
        self.assertEqual(owner.editor.value, '# Keep this draft open')

    def test_readers_use_the_same_native_menu_slot_as_documents(self):
        from unittest.mock import PropertyMock
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        from commonUtils.runtime.resources.documents import LocalDocuments
        folder = Path(self.directory.name) / 'fixtures'
        folder.mkdir()
        epub, _ = make_books(folder)
        record = self.app.reader_manager().catalog.library_store.import_book(LocalDocuments(), epub)
        self.app.loop.run_until_complete(self.app.open_book(record['id']))
        owner = self.app.readers.active
        menu = owner.library_view._workspace_menu_button
        with patch.object(type(self.app.routes), 'apple', new_callable=PropertyMock, return_value=True):
            self.navigation.prepare(owner.library_view, 'documents', route='reader:test')
            self.assertNotIn(menu, owner.reader_header.children)
            with patch('mobile.documents.workspace_navigation.mount_native_menu') as mount, patch(
                'mobile.documents.workspace_navigation.sync_reader_toolbar'
            ) as toolbar:
                self.navigation.render()
                mount.assert_not_called()
                toolbar.assert_called_once_with(self.app, owner.library_view, 'documents')

    def test_reader_frame_does_not_overwrite_cached_close_and_browse_group(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        from mobile.documents.workspace_frame import WorkspaceFrame
        frame = object.__new__(WorkspaceFrame)
        nav = NS(leftBarButtonItem='retained-close-and-browse')
        controller = NS(navigationItem=nav)
        app = NS(routes=NS(apple=True), main_window=object(),
                 native_host=NS(adapter=NS(content_controller=Mock(return_value=controller))))
        frame.navigation = NS(app=app, menu_open={'documents': False})
        frame.destination = 'documents'
        frame.header, frame.menu, frame.compact_toolbar = object(), NS(), None
        frame.view = lambda: NS(children=[], _native_reader_buttons=lambda: [])
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=Mock(), SEL=lambda name: name)}), \
                patch('commonUtils.ui.native.appearance.accessible_name') as label, \
                patch('mobile.documents.workspace_frame.mount_native_menu') as mount:
            for opened in (False, True, False):
                frame.navigation.menu_open['documents'] = opened
                frame.sync_native_header()
                self.assertEqual(nav.leftBarButtonItem, 'retained-close-and-browse')
            mount.assert_not_called()
            label.assert_called_with(frame.menu, 'Browse files')

    def test_incoming_workspace_toolbar_uses_destination_before_tab_commit(self):
        app = self.app
        app.show_workspaces()
        app.select_destination('documents')
        app.native_host.activate('documents')
        self.assertEqual(app.native_host.state.destination, 'documents')
        with patch('mobile.documents.workspace_navigation.sync_reader_toolbar') as toolbar:
            self.navigation.render(destination='files')
        toolbar.assert_called_once_with(app, app.routes.body('files').children[0], 'files')
        self.assertEqual(app.native_host.state.destination, 'documents')

    def test_native_frame_header_uses_its_navigation_owner(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        from mobile.documents.workspace_frame import WorkspaceFrame
        frame = object.__new__(WorkspaceFrame)
        controller = NS(navigationItem=NS(leftBarButtonItem=None))
        app = NS(routes=NS(apple=True), main_window=object(),
                 native_host=NS(adapter=NS(content_controller=Mock(return_value=controller))))
        frame.navigation = NS(app=app, menu_open={'files': False})
        frame.destination = 'files'
        frame.header, frame.menu, frame.compact_toolbar = object(), NS(), None
        frame.view = lambda: NS(children=[])
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=Mock(), SEL=lambda name: name)}), \
                patch('mobile.documents.workspace_frame.mount_native_menu', return_value=NS()) as mount:
            frame.sync_native_header()
        mount.assert_not_called()
        app.native_host.adapter.content_controller.assert_called_once_with('files')
        self.assertIsNone(controller.navigationItem.leftBarButtonItem)

    def test_toolbar_cleanup_targets_rendered_tab_and_retained_controller(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        from mobile.documents.navigation_bar_items import sync_reader_toolbar
        # Selection callbacks render the incoming tab before state commits.
        reader = Mock(ptr=NS(value=101))
        files = Mock(ptr=NS(value=102))
        files.navigationItem.title = 'Workspaces'
        files.navigationItem.titleView = 'stale comic title'
        files.navigationItem.rightBarButtonItems = ['stale reader actions']
        files.navigationItem.trailingItemGroups = ['stale reader group']
        files.navigationItem.pinnedTrailingGroup = None
        files.navigationItem.additionalOverflowItems = None
        app = NS(refresh_reader_exit=Mock(), routes=NS(apple=True), native_host=NS(
            state=NS(destination='documents'), destinations=('documents', 'files'),
            adapter=NS(navigation=[NS(topViewController=reader), NS(topViewController=files)],
                       content_controller=lambda destination: files if destination == 'files' else reader)),
            _reader_toolbar_controllers={101, 102}, _reader_toolbar_controller=reader,
            _reader_title_controller=reader, _reader_toolbar_state='retained reader')
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=Mock(), CGRect=Mock(), SEL=lambda name: name)}):
            sync_reader_toolbar(app, NS(), 'files')
        self.assertIsNone(files.navigationItem.titleView)
        self.assertIsNone(files.navigationItem.rightBarButtonItems)
        self.assertIsNone(files.navigationItem.prompt)
        self.assertEqual(files.navigationItem.title, 'Workspaces')
        self.assertEqual(app._reader_toolbar_controllers, {101})
        self.assertEqual(app._reader_toolbar_state, 'retained reader')
        self.assertIs(app._reader_toolbar_controller, reader)
        self.assertIs(app._reader_title_controller, reader)

    def test_notebook_warning_moves_between_inline_label_and_native_prompt(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        import toga
        from mobile.documents.navigation_bar_items import sync_reader_toolbar

        navigation_item = NS(title='Notebook', titleView=None, prompt=None)
        controller = NS(ptr=NS(value=101), navigationItem=navigation_item)
        app = NS(refresh_reader_exit=Mock(), routes=NS(apple=True), native_host=NS(
            state=NS(destination='documents'),
            adapter=NS(content_controller=lambda destination: controller)))
        header, canvas, toolbar = toga.Box(), toga.Box(), toga.Box()
        view = toga.Box(children=[header, canvas, toolbar])
        status = toga.Label('Save failed: storage is unavailable')
        wide = Mock(return_value=True)
        view._native_reader_buttons = lambda: []
        view._native_reader_status = status
        view._native_reader_toolbar = toolbar
        view._native_drawing_tools = NS(wide_landscape=wide)
        view._notebook_canvas = canvas
        view._document_title_header = header

        with patch('mobile.platform.ios.toolbar.mount_actions') as mount:
            sync_reader_toolbar(app, view)
            self.assertEqual(list(view.children), [header, status, canvas])
            self.assertIs(view._notebook_inline_notice, status)
            self.assertIsNone(navigation_item.prompt)

            wide.return_value = False
            sync_reader_toolbar(app, view)
            self.assertEqual(list(view.children), [header, canvas])
            self.assertIsNone(view._notebook_inline_notice)
            self.assertIsNone(status.parent)
            self.assertEqual(navigation_item.prompt, status.text)

            wide.return_value = True
            sync_reader_toolbar(app, view)
            self.assertEqual(list(view.children), [header, status, canvas])
            self.assertIsNone(navigation_item.prompt)

            status.text = 'Saved'
            sync_reader_toolbar(app, view)
            self.assertEqual(list(view.children), [header, canvas])
            self.assertIsNone(view._notebook_inline_notice)
            self.assertIsNone(navigation_item.prompt)
            mount.assert_called_once_with(controller, view, [], overflow=False)

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = create_app(self, root=Path(self.directory.name))
        self.app.main_window.size = Size(self.app.main_window.size.width, WORKSPACE_HEIGHT)
        self.app.show_documents(destination='documents')
        self.navigation = self.app.adaptive

    def tearDown(self):
        for drawer in self.navigation.browsers.values():
            if drawer.task is not None and not drawer.task.done():
                drawer.task.cancel()
            self.app.loop.run_until_complete(drawer.browser.close())

    def test_system_metadata_is_hidden_in_folders_and_file_lists(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from mobile.files.browser.file_browser import FileBrowser
        app = self.app
        root = Path(self.directory.name) / 'metadata-fixture'
        root.mkdir()
        for name in ('.DS_Store', 'Thumbs.db', 'THUMBS.DB', 'note.md'):
            (root / name).write_text('fixture')
        browser = FileBrowser(folder_visible=app.folder_path_visible)
        browser.set_entries(LocalFiles(root), '', [
            dict(name=p.name, path=p.name, directory=False, size=p.stat().st_size) for p in root.iterdir()])
        self.assertEqual([row.label for row in browser.entries], ['note.md'])
        for path in ('a/.DS_Store', 'Thumbs.db', 'nested/THUMBS.DB'):
            self.assertFalse(app.folder_path_visible(path, directory=False))
            self.assertFalse(app.folder_path_visible(path))
        app.loop.run_until_complete(browser.close())

    def test_legacy_session_toggle_save_reload_and_platform_scope(self):
        from mobile.app.preferences import Preferences
        app = self.app
        backend = type(app._impl)
        with patch.object(backend, '__module__', 'toga_iOS.app'), patch('mobile.system.external_display.sync'), \
                patch.object(app, 'refresh_native_theme'):
            # Show Legacy lists Legacy- locations; folders inside a location never hide.
            self.assertFalse(app.location_visible(workspace='Legacy-old'))
            self.assertTrue(app.folder_path_visible('Books/Legacy-old'))
            self.assertTrue(app.folder_path_visible('Legacy-old/book.cbz', directory=False))
            app.show_settings()
            app.settings_navigation.choose('Workspaces')
            app.show_legacy_choice.value = True
            self.assertTrue(app.location_visible(workspace='Legacy-old'))
            self.assertEqual(Preferences(app.preferences.path.parent).values['show_legacy'], 'false')
            app.save_preferences()
            self.assertEqual(Preferences(app.preferences.path.parent).values['show_legacy'], 'false')
            app.show_legacy_choice.value = False
            self.assertFalse(app.location_visible(workspace='Legacy-old'))
            app.reload_preferences()
            self.assertFalse(app.location_visible(workspace='Legacy-old'))
            app.settings_navigation.choose('Workspaces')
            app.show_legacy_choice.value = True
            app.reload_preferences()
            self.assertTrue(app.location_visible(workspace='Legacy-old'))
        app.show_legacy_session = False
        self.assertFalse(app.location_visible(workspace='Legacy-old'))
        self.assertTrue(app.folder_path_visible('Legacy-old'))

    def test_android_legacy_toggle_filters_folders_and_credentials(self):
        from types import SimpleNamespace
        app = self.app
        app.show_settings()
        app.settings_navigation.choose('Workspaces')
        self.assertIsNotNone(app.show_legacy_choice.parent)
        for backend in ('toga_android.app', 'toga_iOS.app'):
            with self.subTest(backend=backend), patch.object(type(app._impl), '__module__', backend), patch('mobile.system.external_display.sync'):
                app.change_show_legacy(SimpleNamespace(value=False))
                self.assertFalse(app.location_visible(workspace='Legacy-old'))
                self.assertFalse(app.location_visible(credential='LegacyArchive.zip'))
                self.assertTrue(app.location_visible(credential='MyLegacy.zip'))
                self.assertTrue(app.folder_path_visible('Books/Legacy-old'))
                self.assertTrue(app.folder_path_visible('Books/Legacy-file.cbz', directory=False))
                app.change_show_legacy(SimpleNamespace(value=True))
                self.assertTrue(app.location_visible(workspace='Legacy-old'))
                self.assertTrue(app.location_visible(credential='LegacyArchive.zip'))

    def test_legacy_credentials_use_prefix_without_dash_and_toggle_in_place(self):
        import json
        from types import SimpleNamespace
        app = self.app
        packages = [dict(zip=name, remotes=[remote], session_only=True) for name, remote in
                    [('Personal.zip', 'Main'), ('LegacyArchive.zip', 'Old'),
                     ('legacy.zip', 'Old2'), ('MyLegacy.zip', 'Other')]]
        app.show_cloud(present=False)
        app.cloud_client = SimpleNamespace(generation=0, cancel=lambda: None, package_records=[
            dict(package_name=item['zip'], remotes=item['remotes']) for item in packages])
        for package in packages:
            app.remember_credential_association(package['zip'], package['remotes'], session_only=True)
        app.set_loaded_remote_names(['Main', 'Old', 'Old2', 'Other'])
        app.show_workspaces()
        with patch.object(type(app._impl), '__module__', 'toga_iOS.app'), patch('mobile.system.external_display.sync'):
            app.change_show_legacy(SimpleNamespace(value=False))
            self.assertEqual(list(app.folder_credentials), ['All', 'Personal', 'MyLegacy'])
            self.assertEqual([row.value for row in app.folder_credential.items], list(app.folder_credentials))
            app.change_show_legacy(SimpleNamespace(value=True))
            self.assertIn('LegacyArchive', app.folder_credentials)
            app.folder_credential.value = 'LegacyArchive'
            app.change_show_legacy(SimpleNamespace(value=False))
            self.assertEqual(app.folder_credential.value, 'All')
            self.assertEqual(app.folder_credential_name, 'All')
            self.assertEqual(app.session_credential_packages, packages)
            self.assertEqual(json.loads(app.preferences.values['remote_packages']), [])
        # The same rule on every platform: hidden until Show Legacy is on.
        self.assertNotIn('LegacyArchive', app.credential_groups())
        app.change_show_legacy(SimpleNamespace(value=True))
        self.assertIn('LegacyArchive', app.credential_groups())

    def test_retained_zip_unlock_chooser_skips_legacy_prefix(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        app = self.app
        app.show_cloud(present=False)
        cache = SimpleNamespace(matching=lambda remote, identity: [
            ('old', dict(zip='LegacyArchive.zip')), ('current', dict(zip='Personal.zip'))])
        with patch.object(type(app._impl), '__module__', 'toga_iOS.app'), \
                patch('mobile.system.external_display.sync'), \
                patch.object(app, 'cloud_client', SimpleNamespace(
                    connection_identity=Mock(side_effect=ValueError('Locked')))), \
                patch.object(app, 'retained_packages', return_value=cache), \
                patch.object(app, 'show_retained_unlock', new_callable=Mock) as unlock:
            app.require_remote_credentials('Main')
            unlock.assert_called_once_with('current', 'Main', identity=None, resume=None)
            app.show_legacy_session = True
            app.require_remote_credentials('Main')
            self.assertEqual(unlock.call_count, 1)
            self.assertEqual(app.routes.screens['files'][-1][0], 'choose-credential')

    def test_browser_never_hides_legacy_named_folders_for_any_provider(self):
        # Show Legacy is about locations; inside one, only system files are left out.
        from types import SimpleNamespace
        from mobile.files.browser.file_browser import FileBrowser
        from commonUtils.runtime.resources.selection import ResourceSelection
        app = self.app
        with patch.object(type(app._impl), '__module__', 'toga_iOS.app'), patch('mobile.system.external_display.sync'):
            browser = FileBrowser(selected=lambda row: None, folder_visible=app.folder_path_visible)
            for remote in ('', 'ordinary', 'Legacy-remote'):
                provider = SimpleNamespace(root=Path('/virtual'), relative=lambda path: path, remote=remote)
                rows = [dict(path=path, name=Path(path).name, directory=directory)
                        for path, directory in [('Legacy-old', True), ('Books', True),
                            ('Books/Legacy-file.cbz', False), ('Legacy-old/book.cbz', False),
                            ('Books/.DS_Store', False)]]
                for show in (False, True):
                    app.change_show_legacy(SimpleNamespace(value=show))
                    browser.set_entries(ResourceSelection(provider), '', rows)
                    # A browser open on a Legacy- remote itself empties while Show Legacy is off.
                    expected = ([] if remote.startswith('Legacy-') and not show
                                else ['Books', 'Legacy-file.cbz', 'Legacy-old', 'book.cbz'])
                    self.assertEqual(sorted(entry.label for entry in browser.entries), expected)
            app.change_show_legacy(SimpleNamespace(value=False))
            app.loop.run_until_complete(browser.close())

    def test_private_open_failure_is_visible_in_the_browser(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        app = self.app
        app.show_cloud(present=False)
        drawer = self.navigation.browser('documents')
        drawer.provider = SimpleNamespace(private=True)
        drawer.provider_client = app.cloud_client
        drawer.provider_generation = getattr(app.cloud_client, 'generation', None)
        app.cloud_status.value = 'Private reading failed: fixture archive is damaged'
        with patch.object(app, 'cloud_client', SimpleNamespace(generation=1)):
            drawer.provider_client = app.cloud_client
            drawer.provider_generation = 1
            with patch('features.rclone.localcrypt.mobile.resources.ManagedCopies', return_value=object()),                     patch.object(app, 'open_crypt', new_callable=AsyncMock, return_value=False):
                self.assertFalse(app.loop.run_until_complete(drawer.open_file({'path': 'comic.cbz'})))
        self.assertIn('archive is damaged', drawer.status.text)

    def test_main_page_action_projection_has_no_duplicate_heading(self):
        import toga
        for destination, show in (('home', self.app.show_home), ('files', self.app.show_workspaces),
                                  ('documents', self.app.show_documents_hub)):
            with self.subTest(destination=destination):
                show()
                view = self.app.routes.roots[destination].children[0]
                self.assertEqual(view._ios_toolbar_title, '')
                header, buttons = view._destination_actions
                titles = [child.text for child in header.children if isinstance(child, toga.Label)]
                self.assertEqual(titles, [self.app.native_host.labels[self.app.native_host.destinations.index(destination)]])
                # Existing commands and destination labels remain available.
                self.assertTrue(buttons)
                self.assertEqual(self.app.native_host.labels[self.app.native_host.destinations.index(destination)],
                                 {'home': 'Home', 'files': 'Workspaces', 'documents': 'Documents'}[destination])

    def test_root_native_titles_clear_without_changing_reader_or_nested_titles(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        original = self.app.native_host.adapter
        item = SimpleNamespace(title='Root heading')
        bar = Mock(viewControllers=[object()])
        bar.isNavigationBarHidden.return_value = True
        self.app.native_host.adapter = SimpleNamespace(navigation=[bar], navigation_for=lambda destination: bar,
            content_controller=lambda destination: SimpleNamespace(navigationItem=item))
        try:
            for destination in self.app.native_host.destinations:
                with self.subTest(destination=destination):
                    screens = self.app.routes.screens[destination]
                    saved = list(screens)
                    screens.clear()
                    try:
                        item.title = 'Root heading'
                        self.navigation.sync_destination_bar(destination)
                        self.assertEqual(item.title, '')
                        screens.append(('reader-fixture', None, None))
                        item.title = 'My notebook.rmdoc'
                        self.navigation.sync_destination_bar(destination)
                        self.assertEqual(item.title, 'My notebook.rmdoc')
                        screens.clear()
                        bar.viewControllers = [object(), object()]
                        item.title = 'Native More route'
                        self.navigation.sync_destination_bar(destination)
                        self.assertEqual(item.title, 'Native More route')
                        bar.viewControllers = [object()]
                    finally:
                        screens[:] = saved
        finally:
            self.app.native_host.adapter = original

    def test_root_bars_follow_actions_and_nested_routes_restore_them(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        original = self.app.native_host.adapter
        item = SimpleNamespace()
        bar = Mock(viewControllers=[object()])
        bar.isNavigationBarHidden.return_value = False
        self.app.native_host.adapter = SimpleNamespace(navigation=[bar],
            navigation_for=lambda destination: bar,
            content_controller=lambda destination: SimpleNamespace(navigationItem=item))
        try:
            for destination in self.app.native_host.destinations:
                with self.subTest(destination=destination):
                    screens = self.app.routes.screens[destination]
                    saved = list(screens)
                    screens.clear()
                    try:
                        bar.setNavigationBarHidden.reset_mock()
                        hidden = True  # These roots render actions in their shared header.
                        bar.isNavigationBarHidden.return_value = not hidden
                        self.navigation.sync_destination_bar(destination)
                        bar.setNavigationBarHidden.assert_called_once_with(hidden, animated=False)
                        bar.setNavigationBarHidden.reset_mock()
                        bar.isNavigationBarHidden.return_value = hidden
                        self.navigation.sync_destination_bar(destination)
                        bar.setNavigationBarHidden.assert_not_called()  # No layout flicker.
                        screens.append(('fixture', None, None))
                        bar.isNavigationBarHidden.return_value = True
                        self.navigation.sync_destination_bar(destination)
                        bar.setNavigationBarHidden.assert_called_once_with(False, animated=False)
                    finally:
                        screens[:] = saved
        finally:
            self.app.native_host.adapter = original

    def test_inline_reader_close_reclaims_empty_native_bar(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import toga

        header = toga.Box(children=[toga.Button('Close')])
        view = toga.Box(children=[header])
        view._reader_close_button = header.children[0]
        view._document_title_controls = (view._reader_close_button,)
        view._document_title_header = header
        item = SimpleNamespace(hidesBackButton=True)
        bar = Mock(viewControllers=[object(), object()])
        bar.isNavigationBarHidden.return_value = False
        adapter = SimpleNamespace(navigation=[bar], navigation_for=lambda destination: bar,
            content_controller=lambda destination: SimpleNamespace(navigationItem=item))
        with patch.object(self.app.native_host, 'adapter', adapter), \
                patch.object(self.app.routes, 'body', return_value=SimpleNamespace(children=[view])):
            self.navigation.sync_destination_bar('files')
            bar.setNavigationBarHidden.assert_called_once_with(True, animated=False)
            bar.isNavigationBarHidden.return_value = True
            bar.setNavigationBarHidden.reset_mock()
            item.prompt = 'Save failed'
            self.navigation.sync_destination_bar('files')
            bar.setNavigationBarHidden.assert_called_once_with(False, animated=False)

    def test_apple_destinations_coalesce_native_bar_layout_until_the_route_returns(self):
        from types import SimpleNamespace
        host = self.app.native_host
        adapter = host.adapter
        destination = host.state.destination
        other = next(item for item in host.destinations if item != destination)
        try:
            for sidebar in (False, True):
                with self.subTest(sidebar=sidebar), \
                        patch.object(self.app.loop, 'call_soon') as schedule, \
                        patch.object(self.navigation, 'sync_destination_bar') as apply:
                    host.adapter = SimpleNamespace(navigation=[], sidebar_used=sidebar)
                    self.navigation.update_destination_bar(destination)
                    self.navigation.update_destination_bar(other)
                    self.navigation.update_destination_bar(destination)
                    schedule.assert_called_once()
                    apply.assert_not_called()
                    schedule.call_args.args[0]()
                    apply.assert_called_once_with(destination)

                    apply.reset_mock()
                    self.navigation.update_destination_bar(destination)
                    host.state.select(other)
                    schedule.call_args.args[0]()
                    apply.assert_not_called()

                    host.state.select(destination)
                    self.navigation.update_destination_bar(destination)
                    host.adapter = SimpleNamespace(navigation=[], sidebar_used=sidebar)
                    schedule.call_args.args[0]()
                    apply.assert_not_called()
        finally:
            host.state.select(destination)
            host.adapter = adapter

    def test_root_bars_keep_actions_native_back_and_fullscreen_ownership(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        original = self.app.native_host.adapter
        bar = Mock(viewControllers=[object()])
        bar.isNavigationBarHidden.return_value = True
        item = SimpleNamespace()
        self.app.native_host.adapter = SimpleNamespace(navigation=[bar],
            navigation_for=lambda destination: bar,
            content_controller=lambda destination: SimpleNamespace(navigationItem=item))
        try:
            for name in ('leftBarButtonItems', 'rightBarButtonItems', 'leadingItemGroups',
                         'trailingItemGroups', 'pinnedTrailingGroup', 'additionalOverflowItems'):
                with self.subTest(action=name):
                    setattr(item, name, [object()] if name.endswith(('Items', 'Groups')) else object())
                    bar.setNavigationBarHidden.reset_mock()
                    self.navigation.sync_destination_bar('chat')
                    bar.setNavigationBarHidden.assert_called_once_with(False, animated=False)
                    delattr(item, name)
            bar.viewControllers = [object(), object()]  # UIKit More owns Back.
            bar.setNavigationBarHidden.reset_mock()
            self.navigation.sync_destination_bar('chat')
            bar.setNavigationBarHidden.assert_called_once_with(False, animated=False)
            bar.setNavigationBarHidden.reset_mock()
            with patch.object(self.app, '_reader_chrome_hidden', True, create=True):
                self.navigation.sync_destination_bar('chat')
            bar.setNavigationBarHidden.assert_not_called()
        finally:
            self.app.native_host.adapter = original

    def test_apple_workspace_return_prepares_header_and_tabs_before_pop_commits(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, call
        import toga

        app, routes = self.app, self.app.routes
        app.show_workspaces()
        overview = routes.roots['files'].children[0]
        routes.show(toga.Box(), destination='files', route='folder:fixture')
        root = SimpleNamespace(view=Mock())
        folder = object()
        navigation = Mock(topViewController=folder)
        navigation.isNavigationBarHidden.return_value = False
        calls = Mock()
        container = object()
        adapter = SimpleNamespace(navigation=[navigation],
            containers=[(container, root) for _ in app.native_host.destinations],
            navigation_for=lambda _: navigation, content_controller=Mock(),
            destination_for_navigation=lambda _: 'files', route_depth=lambda _: 1,
            controller=SimpleNamespace(tabBar=SimpleNamespace(setNeedsLayout=calls.invalidate_tabs)),
            layout_content=calls.layout_content)
        root.view.layoutIfNeeded = calls.layout
        with (patch.object(app.native_host, 'adapter', adapter),
              patch('mobile.reading.reader_chrome.set_document_tabs_hidden', calls.show_tabs),
              patch('mobile.reading.reader_chrome.sync_document_tabs', calls.restore_tabs),
              patch('mobile.app.destination_header.sync_native_host', calls.prepare_chrome),
              patch('mobile.platform.ios.toolbar.sync_screen', calls.prepare_actions)):
            routes.prepare_workspace_return(navigation, folder, True)
            routes.prepare_workspace_return(navigation, root, False)
            self.assertEqual(calls.mock_calls, [])

            routes.prepare_workspace_return(navigation, root, True)
            self.assertEqual(calls.mock_calls, [
                call.show_tabs(app, False),
                call.prepare_chrome(app, overview, 'files', preparing_return=True),
                call.prepare_actions(app, overview, 'files', returning_to=root),
                call.invalidate_tabs(), call.layout_content(container), call.layout(),
            ])
            self.assertEqual(routes.screens['files'][-1][0], 'folder:fixture')
            app.adaptive.sync_destination_bar('files')
            adapter.content_controller.assert_not_called()

            navigation.isNavigationBarHidden.return_value = True
            routes.native_popped(navigation)
            navigation.setNavigationBarHidden.assert_called_once_with(False, animated=False)
            calls.restore_tabs.assert_called_once()
            self.assertIsNone(routes.workspace_return)
            self.assertEqual(routes.screens['files'][-1][0], 'folder:fixture')

    def test_first_apple_tap_waits_for_committed_selection_on_phone_and_ipad(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        original = app.native_host.adapter
        for sidebar in (False, True):
            for destination in ('files', 'documents', 'chat', 'settings'):
                with self.subTest(sidebar=sidebar, destination=destination):
                    app.native_host.adapter = original
                    app.show_home()
                    controller = SimpleNamespace(view=Mock())
                    delegate = SimpleNamespace(owner=None)
                    factory = Mock()
                    factory.alloc.return_value.init.return_value = delegate
                    app.native_host.adapter = SimpleNamespace(
                        navigation=[], controller=controller, sidebar_used=sidebar)
                    try:
                        with patch('mobile.app.navigation.apple_selection_delegate', return_value=factory):
                            install_apple_selection(app)
                        # Only the bridge is native in this portable fixture;
                        # queued application layout still uses the dummy host.
                        app.native_host.adapter = original
                        with patch.object(app, 'select_destination', wraps=app.select_destination) as callback:
                            app.native_host.on_select = callback
                            # The legacy tab-bar callback can run a whole Python
                            # loop turn before UIKit commits the selected screen.
                            app.native_host.root.on_select()
                            app.loop.run_until_complete(asyncio.sleep(0))
                            callback.assert_not_called()
                            self.assertIs(controller.delegate, delegate)
                            app.native_host.root._impl._set_value(
                                'current_tab_index', app.native_host.destinations.index(destination))
                            app.native_host.root.on_select(native_selection=True)
                            # A duplicate legacy notification must not cancel
                            # the authoritative post-selection notification.
                            app.native_host.root.on_select()
                            app.native_host.adapter = original
                            app.loop.run_until_complete(asyncio.sleep(0))
                            callback.assert_called_once_with(destination)
                            self.assertEqual(app.native_host.state.destination, destination)
                            self.assertIs(app.body, app.routes.body(destination))
                    finally:
                        app.native_host.adapter = original
                        app.native_host.on_select = app.select_destination

    def test_apple_reselect_with_pushed_pages_is_routed_instead_of_native_pop(self):
        # UIKit's own pop-to-root on a second tap raced the route trim and
        # left the released page's empty view over Settings' list.
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import apple_reselect_handled
        destinations = self.app.native_host.destinations
        controller = lambda value: SimpleNamespace(ptr=SimpleNamespace(value=value))
        controllers = [controller(index + 1) for index in range(len(destinations))]
        depth = Mock(return_value=1)
        on_select = Mock()
        # A plain host: Toga would pass the widget to a real on_select handler.
        app = SimpleNamespace(native_host=SimpleNamespace(
            destinations=destinations, root=SimpleNamespace(on_select=on_select),
            adapter=SimpleNamespace(
                impl=SimpleNamespace(sub_containers=[SimpleNamespace(controller=item) for item in controllers]),
                navigation_for=Mock(), route_depth=depth)))
        settings = controllers[destinations.index('settings')]
        other = controllers[destinations.index('settings') - 1]
        tabs = SimpleNamespace(selectedViewController=settings)
        self.assertFalse(apple_reselect_handled(app, tabs, other), 'Another tab is a normal selection')
        depth.return_value = 0
        self.assertFalse(apple_reselect_handled(app, tabs, settings), 'A tab at its root has nothing to pop')
        on_select.assert_not_called()
        depth.return_value = 1
        self.assertTrue(apple_reselect_handled(app, tabs, settings))
        on_select.assert_called_once_with(native_selection=True, native_destination='settings')

    def test_apple_selection_keeps_intent_when_layout_resets_before_queued_commit(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        app.show_home()
        original = app.native_host.adapter
        app.native_host.adapter = SimpleNamespace(navigation=[], controller=SimpleNamespace(view=Mock()))
        with patch('mobile.app.navigation.apple_selection_delegate'):
            install_apple_selection(app)
        app.native_host.adapter = original
        index = app.native_host.destinations.index('files')
        app.native_host.root._impl._set_value('current_tab_index', index)
        app.native_host.root.on_select(native_selection=True, native_destination='files')
        # A bar-axis rebuild runs after didSelect but before Python's callback.
        app.native_host.root._impl._set_value('current_tab_index', 0)
        app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(app.native_host.state.destination, 'files')
        self.assertEqual(app.native_host.root.current_tab.index, index)
        self.assertIs(app.body, app.routes.body('files'))

    def test_newer_programmatic_navigation_wins_over_a_queued_native_selection(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        app.show_home()
        original = app.native_host.adapter
        app.native_host.adapter = SimpleNamespace(navigation=[], controller=SimpleNamespace(view=Mock()))
        with patch('mobile.app.navigation.apple_selection_delegate'):
            install_apple_selection(app)
        app.native_host.adapter = original
        app.native_host.root._impl._set_value('current_tab_index', 1)
        app.native_host.root.on_select(native_selection=True, native_destination='files')
        app.show_settings()
        app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(app.native_host.state.destination, 'settings')
        self.assertEqual(app.native_host.root.current_tab.text, 'Settings')
        self.assertIs(app.body, app.routes.body('settings'))

    def test_first_apple_selection_survives_root_render_resetting_native_tab(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        app.show_home()
        original = app.native_host.adapter
        app.native_host.adapter = SimpleNamespace(navigation=[], controller=SimpleNamespace(view=Mock()))
        try:
            with patch('mobile.app.navigation.apple_selection_delegate'):
                install_apple_selection(app)
            app.native_host.adapter = original
            def render(destination):
                result = app.select_destination(destination)
                # UIKit can reset selectedViewController while the first lazy
                # destination root is attached/rebuilds its native tab items.
                app.native_host.root._impl._set_value('current_tab_index', 0)
                return result
            app.native_host.on_select = render
            index = app.native_host.destinations.index('files')
            app.native_host.root._impl._set_value('current_tab_index', index)
            app.native_host.root.on_select(native_selection=True)
            app.loop.run_until_complete(asyncio.sleep(0))
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertEqual(app.native_host.root.current_tab.index, index)
            self.assertIs(app.body, app.routes.body('files'))
        finally:
            app.native_host.adapter = original
            app.native_host.on_select = app.select_destination

    def test_ipad_tab_delegate_keeps_native_and_route_destinations_in_sync(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        app.native_host.activate('files')
        original = app.native_host.adapter
        controller = SimpleNamespace(view=Mock())
        delegate = SimpleNamespace(owner=None)
        factory = Mock()
        factory.alloc.return_value.init.return_value = delegate
        app.native_host.adapter = SimpleNamespace(navigation=[], controller=controller, sidebar_used=True)
        try:
            with patch('mobile.app.navigation.apple_selection_delegate', return_value=factory):
                install_apple_selection(app)
            self.assertIs(controller.delegate, delegate)
            self.assertIs(delegate.owner, app)
            # A modern iPad tab selected Home without the legacy tab-bar event.
            app.native_host.root._impl._set_value('current_tab_index', 0)
            app.native_host.root.on_select(native_selection=True)
            app.native_host.root.on_select()  # Ignore an accompanying legacy notification.
            app.native_host.adapter = original
            app.loop.run_until_complete(__import__('asyncio').sleep(0))
            self.assertEqual(app.native_host.state.destination, 'home')
            self.assertIs(app.body, app.routes.roots['home'])
        finally:
            app.native_host.adapter = original

    def test_queued_first_chat_tap_initializes_and_return_keeps_the_draft(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from mobile.app.navigation import install_apple_selection
        app = self.app
        app.show_home()
        original = app.native_host.adapter
        app.native_host.adapter = SimpleNamespace(navigation=[], controller=SimpleNamespace(view=Mock()))
        with patch('mobile.app.navigation.apple_selection_delegate'):
            install_apple_selection(app)
        app.native_host.adapter = original
        self.assertFalse(hasattr(app, 'chat_view'))
        app.native_host.root.on_select()
        app.native_host.root._impl._set_value('current_tab_index', app.native_host.destinations.index('chat'))
        app.native_host.root.on_select(native_selection=True)
        app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertIn(app.chat_view, app.body.children)
        self.assertIn(app.chat_messages, app.chat_workspace.children)
        app.chat_prompt.value = 'Keep this draft on the next first tap'
        view = app.chat_view
        app.show_home()
        app.native_host.root.on_select()
        app.native_host.root._impl._set_value('current_tab_index', app.native_host.destinations.index('chat'))
        app.native_host.root.on_select(native_selection=True)
        app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertIs(app.chat_view, view)
        self.assertEqual(app.chat_prompt.value, 'Keep this draft on the next first tap')

    def test_menu_opens_without_credential_queries_or_leaving_a_draft(self):
        app = self.app
        app.editor.value = 'Retained while the menu opens'
        frame = app.document_view._workspace_frame
        with patch.object(app, 'existing_crypt_locations', side_effect=AssertionError('No bridge calls in tap')):
            with patch.object(app, 'linked_crypt_locations', side_effect=AssertionError('No bridge calls in tap')):
                with patch.object(app, 'checkpoint', return_value=False):
                    frame.menu.on_press()
                    self.assertTrue(self.navigation.menu_open['documents'])
                    self.assertIn(self.navigation.browser('documents').widget, frame.row.children)
        self.assertEqual(app.editor.value, 'Retained while the menu opens')
        # Preparing the same retained view restores its children; render must
        # rebuild the open drawer even though frame/width/menu state match.
        self.navigation.prepare(app.document_view, 'documents', route='editor')
        self.navigation.render()
        self.assertIn(self.navigation.browser('documents').widget, frame.row.children)
        frame.menu.on_press()
        self.assertFalse(self.navigation.menu_open['documents'])

    def test_connection_query_failure_does_not_break_future_menu_refreshes(self):
        drawer = self.navigation.browser('documents')
        with patch.object(self.app, 'existing_crypt_locations', side_effect=ValueError('Connection locked')):
            self.assertFalse(self.app.loop.run_until_complete(drawer.refresh()))
        self.assertEqual(drawer.status.text, 'Connection locked')
        self.assertTrue(self.app.loop.run_until_complete(drawer.refresh()))

    def test_documents_and_library_paths_read_private_files_during_transfer(self):
        from threading import Event
        from unittest.mock import AsyncMock
        from mobile_build.tests.support.localcrypt import CryptClient
        from features.rclone.localcrypt.mobile.resources import CryptFiles
        app = self.app
        app.show_cloud(present=False)
        client = app.cloud_client = CryptClient()
        client.cancel = lambda: None
        app.cloud_crypt_remotes = {'Remote'}
        provider = CryptFiles(app.private_root / 'LocalCryptFolders', client, 'Remote')
        folder = provider._physical('Collection', directory=True)
        (folder / client.request('crypt_path', path='Comics', directory=True)['path']).mkdir(parents=True)
        (folder / client.request('crypt_path', path='remoteConfig.ini')['path']).write_bytes(
            b'[LogisticsComics]\nlibraries=Comics\n'[::-1])
        logical = 'Collection/Comics/note.md'
        provider._physical(logical).write_bytes(b'# Offline note'[::-1])
        cancel = app.transfer_controller()._transfer_cancel = Event()
        app.cloud_busy = app.transfer_busy = True
        drawer = self.navigation.browser('documents')
        async def exercise():
            self.assertIn('Remote - Encrypted Copy', drawer.available_roots())
            self.assertTrue(await drawer.show_main_browser('Remote - Encrypted Copy', folder='Collection/Comics'))
            self.assertEqual([row.label for row in drawer.browser.entries], ['note.md'])
            with patch.object(app, 'open_crypt', new=AsyncMock(return_value=True)) as opened:
                self.assertTrue(await drawer.open_file({'path': logical}))
                self.assertTrue(opened.call_args.kwargs['copies'].offline)
                self.assertEqual(opened.call_args.kwargs['key'], logical)
            catalog = app.reader_manager().catalog
            await catalog.refresh_library_folders()
            button = next(button for button in catalog.library_row_buttons if button.text == 'Comics')
            await button.on_press()
            self.assertEqual(app.file_path, 'Collection/Comics')
            self.assertTrue(app.file_provider.private)
            drawer.refresh_menu()
            await next(button for button in drawer.library_buttons if button.text == 'Comics').on_press()
            self.assertEqual(drawer.folder, 'Collection/Comics')
            self.assertTrue(drawer.provider.private)
            self.assertTrue(app.cloud_busy and app.transfer_busy)
            self.assertIs(app.transfer_controller()._transfer_cancel, cancel)
            self.assertFalse(cancel.is_set())
            client.generation += 1
            with patch.object(app, 'open_crypt', new=AsyncMock()) as opened:
                self.assertFalse(await drawer.open_file({'path': logical}))
                opened.assert_not_awaited()
            self.assertIn('Unlock', drawer.status.text)
            app.transfer_busy = False
            self.assertNotIn('Remote - Encrypted Copy', drawer.available_roots())
        try:
            app.loop.run_until_complete(exercise())
        finally:
            app.cloud_busy = app.transfer_busy = False
            app.transfer_controller()._transfer_cancel = None

    def test_documents_menu_has_only_comics_and_browse_uses_main_area(self):
        app = self.app
        app.name.value = 'Recent.md'
        app.editor.value = '# Keep this draft'
        key = app.editor_view.session.id
        resource = app.current.id
        app.save_workspace()
        app.close_session(key, choice='keep')
        drawer = self.navigation.browser('documents')
        drawer.refresh_menu()
        labels = [getattr(child, 'text', '') for child in drawer.menu_content.children]
        self.assertIn('Comics Library', labels)
        for label in ('Recent', 'Recent.md', 'Shortcuts', 'Browse Local Files', 'Workspaces', 'New text document'):
            self.assertNotIn(label, labels)
        self.assertTrue(app.open_document(resource))
        self.assertEqual(app.editor.value, '# Keep this draft')
        local = app.private_root / 'LocalFiles'
        local.mkdir(exist_ok=True)
        (local / 'note.md').write_text('# Note')
        (local / 'other.txt').write_text('Other')
        app.loop.run_until_complete(app.open_document_category('Markdown Editor'))
        self.assertEqual(app.routes.screens['documents'][-1][0], 'workspace-browser')
        self.assertEqual([row.label for row in drawer.browser.entries], ['note.md'])
        self.assertFalse(self.navigation.menu_open['documents'])
        self.assertIs(drawer.browser_widget.parent, app.body.children[0]._workspace_frame.main)
        self.assertEqual(app.editor.value, '# Keep this draft')

    def test_workspace_status_pairs_tree_at_center_and_collapses_on_phone(self):
        app = self.app
        app.show_workspaces()
        with patch.object(self.navigation, 'width', return_value=669):
            app.folder_controller().show_workspace_status({'name': 'Remote'}, 'Waiting for online browsing')
            frame = app.body.children[0]._workspace_frame
            self.assertEqual(list(frame.row.children), [frame.folder_master, frame.main])
            self.assertLessEqual(abs(frame.folder_master.style.width - frame.main.style.width), 1)
            self.assertEqual(frame.main.style.margin_left, 16)
            self.assertEqual(app.routes.screens['files'][-1][0], 'workspace-status')
            with patch.object(self.navigation, 'width', return_value=390):
                self.navigation.render()
                self.assertEqual(list(frame.row.children), [frame.main])
                self.assertEqual(frame.main.style.margin_left, 0)
            self.navigation.render()
            self.assertEqual(list(frame.row.children), [frame.folder_master, frame.main])

    def test_workspace_browser_keeps_the_actual_overview_through_rotation_and_back(self):
        app = self.app
        with patch.object(self.navigation, 'width', return_value=900):
            app.show_workspaces()
            overview = app.body.children[0]._workspace_frame
            controls = app.folder_source_tabs
            self.assertEqual(list(overview.row.children), [overview.main, overview.folder_placeholder])
            prompt = overview.folder_placeholder.children[0]
            tabs = app._files_status_row
            self.assertEqual(prompt.layout.absolute_content_top, tabs.layout.absolute_content_top)
            self.assertEqual(prompt.layout.content_height, tabs.layout.content_height)
            app.loop.run_until_complete(app.show_files(local_root=True))
            browser = app.files_view._workspace_frame
            self.assertEqual(list(browser.row.children), [overview.main, browser.main])
            self.assertIs(app.folder_source_tabs, controls)
            with patch.object(self.navigation, 'width', return_value=390):
                self.navigation.render()
                self.assertEqual(list(browser.row.children), [browser.main])
                self.assertEqual(list(overview.row.children), [overview.main])
            self.navigation.render()
            self.assertEqual(list(browser.row.children), [overview.main, browser.main])
            app.routes.back()
            self.assertEqual(list(overview.row.children), [overview.main, overview.folder_placeholder])
            self.assertIs(app.folder_source_tabs, controls)
        app.loop.run_until_complete(app.file_browser.close())

    def test_workspace_search_keeps_its_pane_attached_when_keyboard_changes_height(self):
        app = self.app
        with patch.object(self.navigation, 'width', return_value=1100):
            app.show_workspaces()
            app.loop.run_until_complete(app.show_files(local_root=True))
            frame = app.files_view._workspace_frame
            browser = app.file_browser
            search = browser.open_search()
            with patch.object(frame.row.layout, 'content_height', 700):
                self.navigation.render()
            with patch.object(frame.row, 'remove', wraps=frame.row.remove) as remove:
                for height in (500, 360, 500, 700):
                    with patch.object(frame.row.layout, 'content_height', height):
                        self.navigation.render()
                    remove.assert_not_called()
            self.assertTrue(browser.search_open)
            self.assertIs(browser.search_panel.parent, browser.widget)
            self.assertIs(app.routes.body().children[0], search.view)
            self.assertIs(browser.widget.parent, search.view)
            search.close()
        app.loop.run_until_complete(browser.close())

    def test_workspace_hinge_reflows_without_a_window_resize(self):
        app = self.app
        with patch.object(self.navigation, 'width', return_value=900):
            app.show_workspaces()
            app.loop.run_until_complete(app.show_files(local_root=True))
            frame = app.files_view._workspace_frame
            from mobile.ui.fold_layout import Division
            available = self.navigation.content_width('files', margin=24)
            fold = Division(available * .52, 0, 30, 700)
            with patch('mobile.ui.fold_layout.division', return_value=fold):
                self.navigation.render()
                self.assertAlmostEqual(frame.folder_master.style.width, fold.x, delta=1)
                self.assertAlmostEqual(frame.main.style.width, available - fold.x - 30, delta=1)
                self.assertEqual(frame.main.style.margin_left, 30)
            self.navigation.render()
            self.assertAlmostEqual(frame.folder_master.style.width, frame.main.style.width)
        app.loop.run_until_complete(app.file_browser.close())

    def test_browser_priority_on_boox_and_flat_duo_keeps_retained_folder(self):
        app = self.app
        with patch.object(self.navigation, 'width', return_value=900):
            app.show_workspaces()
            app.loop.run_until_complete(app.show_files(local_root=True))
            frame = app.files_view._workspace_frame
            browser = app.file_browser
            app.preferences.values['android_eink'] = 'true'
            self.navigation.last_layout = None
            self.navigation.render()
            self.assertGreater(frame.main.style.width, frame.folder_master.style.width)
            self.assertIs(app.file_browser, browser)
            with patch.object(self.navigation, 'content_width', return_value=600):
                self.navigation.render()
                self.assertTrue(self.navigation.wide)
                self.assertGreater(frame.main.style.width, frame.folder_master.style.width)
            app.preferences.values['android_eink'] = 'false'
            with patch('mobile.ui.fold_layout.has_fold', return_value=True):
                self.navigation.last_layout = None
                self.navigation.render()
                self.assertGreater(frame.main.style.width, frame.folder_master.style.width)
            from mobile.ui.fold_layout import Division
            with patch('mobile.ui.fold_layout.division', return_value=Division(0, 300, 900, 36)), \
                    patch.object(frame.row.layout, 'content_height', 700):
                self.navigation.render()
                self.assertEqual(frame.row.style.direction, 'column')
                self.assertEqual(frame.main.style.margin_top, 36)
                self.assertEqual(frame.folder_master.style.height, 300)
                with patch.object(frame.row.layout, 'content_height', 600):
                    self.navigation.render()
                    self.assertEqual(frame.main.style.height, 264)
            self.navigation.render()
            self.assertEqual(frame.row.style.direction, 'row')
            self.assertEqual(frame.main.style.margin_top, 0)
            self.assertIs(app.file_browser, browser)
        app.loop.run_until_complete(browser.close())

    def test_duo_repeated_folds_restore_forty_percent_without_remounting(self):
        from mobile.ui.fold_layout import Division
        app = self.app
        with patch.object(self.navigation, 'width', return_value=1000):
            app.show_workspaces()
            frame = app.body.children[0]._workspace_frame
            # Inactive regions can become available after the first layout,
            # with no change in active fold or window width.
            with patch('mobile.ui.fold_layout.has_fold', return_value=False):
                self.navigation.render()
                self.assertAlmostEqual(frame.main.style.width, frame.folder_placeholder.style.width)
            with patch('mobile.ui.fold_layout.has_fold', return_value=True), patch.object(
                    frame.row, 'remove', wraps=frame.row.remove) as remove:
                view = frame.view()
                available = self.navigation.content_width('files',
                    margin=view.style.margin_left + view.style.margin_right)
                for _ in range(3):
                    self.navigation.render()
                    self.assertAlmostEqual(frame.main.style.width, (available - 16) * .4, delta=1)
                    with patch('mobile.ui.fold_layout.division', return_value=Division(480, 0, 36, 700)):
                        self.navigation.render()
                        self.assertEqual(frame.main.style.width, 480)
                        self.assertEqual(frame.folder_placeholder.style.margin_left, 36)
                self.navigation.render()
                self.assertAlmostEqual(frame.main.style.width, (available - 16) * .4, delta=1)
                remove.assert_not_called()

    def test_workspace_uses_allocated_width_after_the_tablet_rail(self):
        app = self.app
        app.show_workspaces()
        with patch.object(self.navigation, 'width', return_value=700), patch.object(
                self.navigation, 'content_width', return_value=600):
            app.folder_controller().show_workspace_status({'name': 'Remote'}, 'Waiting for online browsing')
            frame = app.body.children[0]._workspace_frame
            self.assertEqual(list(frame.row.children), [frame.main])

    def test_remote_and_scoped_browsers_share_the_retained_workspace_list(self):
        import toga
        from toga.style import Pack
        app = self.app
        app.show_workspaces()
        overview = app.body.children[0]._workspace_frame
        controls = app.folder_source_tabs
        with patch.object(self.navigation, 'width', return_value=900):
            for route in ('remote-browser', 'workspace-browser', 'workspace-status'):
                view = toga.Box(style=Pack(flex=1))
                app.show_view(view, destination='files', route=route)
                frame = view._workspace_frame
                self.assertEqual(list(frame.row.children), [overview.main, frame.main])
                self.assertIs(app.folder_source_tabs, controls)
                app.change_folder_source('rclone')
                self.assertIs(app.folder_source_tabs, controls)
                app.routes.back()
                self.assertEqual(list(overview.row.children), [overview.main, overview.folder_placeholder])

    def test_phone_file_drawer_opens_a_nested_file_without_losing_editor_draft(self):
        app = self.app
        app.editor.value = 'Keep the original draft'
        first = app.editor_view
        with patch.object(self.navigation, 'width', return_value=390):
            first.document_view._workspace_frame.menu.on_press()
            drawer = self.navigation.browser('documents')
            (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True, exist_ok=True)
            (app.private_root / 'LocalFiles' / 'Notes' / 'Another.md').write_text('# Other file')
            app.loop.run_until_complete(drawer.task)
            frame = first.document_view._workspace_frame
            self.assertEqual(list(frame.row.children), [drawer.widget, frame.main])
            app.loop.run_until_complete(drawer.open_folder({'path': 'Notes'}))
            entry = next(item for item in drawer.browser.entries if item.label == 'Another.md')
            app.loop.run_until_complete(drawer.browser.activate_entry(entry))
            self.assertEqual(app.native_host.state.destination, 'documents')
            self.assertFalse(self.navigation.menu_open['documents'])
            self.assertEqual(first.document.text, 'Keep the original draft')
            self.assertEqual(app.private_sessions.active.crypt_text.value, '# Other file')
            opened = app.private_sessions.active.session.id
            self.assertTrue(app.routes.back())
            self.assertNotIn(opened, app.workspace.sessions)
            self.assertIn(first.session.id, app.workspace.sessions)
            self.assertEqual(first.document.text, 'Keep the original draft')
            self.assertIs(app.body.children[0], first.document_view)
            self.assertTrue(self.navigation.menu_open['documents'])
            self.assertEqual(drawer.folder, 'Notes')

    def test_duo_switches_browser_and_two_editors_and_collapses_without_copying_widgets(self):
        app = self.app
        first = app.editor_view
        first.editor.value = 'A draft'
        app.new_document()
        second = app.editor_view
        second.editor.value = 'B draft'
        self.navigation.pinned = first.session.id
        with patch.object(self.navigation, 'width', return_value=1100):
            self.navigation.render()
            frame = second.document_view._workspace_frame
            self.assertEqual(list(frame.row.children), [first.document_view._workspace_frame.main, frame.main])
            self.assertEqual(self.navigation.diagnostics()['layout'], 'two-documents')
            frame.menu.on_press()
            drawer = self.navigation.browser('documents')
            self.assertEqual(list(frame.row.children), [drawer.widget, frame.main])
            frame.menu.on_press()
            self.assertEqual(list(frame.row.children), [first.document_view._workspace_frame.main, frame.main])
            first.editor.value = 'Edited on left'
            self.assertEqual(second.document.text, 'B draft')
            self.assertEqual(app.store.open(first.document.id).text, 'Edited on left')
        # The wider Duo portrait display is narrower than a regular iPad.
        with patch.object(self.navigation, 'width', return_value=669):
            self.navigation.render()
            self.assertEqual(self.navigation.diagnostics()['layout'], 'two-documents')
            self.assertEqual(list(frame.row.children), [first.document_view._workspace_frame.main, frame.main])
        with patch.object(self.navigation, 'width', return_value=390):
            self.navigation.render()
            self.assertEqual(list(frame.row.children), [frame.main])
            self.assertEqual(first.document.text, 'Edited on left')
        app.close_session(first.session.id)
        self.assertIsNone(self.navigation.pinned)
        self.assertEqual(second.document.text, 'B draft')

    def test_files_drawer_retains_current_folder_and_native_back_route(self):
        app = self.app
        app.show_cloud(present=False)
        with patch.object(self.navigation, 'width', return_value=390):
            app.loop.run_until_complete(app.show_files())
            frame = app.files_view._workspace_frame
            original = app.file_browser
            frame.menu.on_press()
            self.assertEqual(list(frame.row.children), [self.navigation.browser('files').widget, frame.main])
            frame.menu.on_press()
            self.assertEqual(list(frame.row.children), [frame.main])
            self.assertIs(app.file_browser, original)
            self.assertTrue(app.routes.back())
            self.assertEqual(app.native_host.state.destination, 'files')

    def test_focused_overview_keeps_overview_and_editor_draft(self):
        app = self.app
        owner = app.editor_view
        owner.editor.value = 'Draft before opening the overview'
        app.show_documents_hub()
        overview = app.body.children[0]
        self.assertFalse(hasattr(overview, '_workspace_frame'))
        with patch.object(self.navigation, 'width', return_value=390):
            app.document_view_buttons['Recent'].on_press()
            self.assertIs(app.body.children[0], overview)
            self.assertEqual(list(app.document_results.children), [app.document_recent_list])
            search = app.open_document_search()
            app.document_search.value = 'Draft'
            self.assertIsNotNone(app.document_views.parent)
            self.assertIs(app.routes.body().children[0], search.view)
            search.close()
            self.assertEqual(list(app.document_results.children), [app.document_recent_list])
            self.assertEqual(owner.editor.value, 'Draft before opening the overview')

    def test_files_hamburger_works_on_first_tab_selection_without_refresh(self):
        app = self.app
        app.show_home()
        with patch.object(self.navigation, 'width', return_value=390):
            # Match native selection ordering: the callback precedes state.select.
            self.assertTrue(app.select_destination('files'))
            app.native_host.state.select('files')
            frame = app.routes.body('files').children[0]._workspace_frame
            self.assertEqual(self.navigation.last_layout[0], id(frame))
            frame.menu.on_press()
            drawer = self.navigation.browser('files')
            app.loop.run_until_complete(drawer.task)
            self.assertTrue(self.navigation.menu_open['files'])
            self.assertIsNotNone(drawer.provider)
            self.assertEqual(list(frame.row.children), [drawer.widget, frame.main])
            self.assertEqual(len(app.routes.screens['files']), 0)
            frame.menu.on_press()
            self.assertEqual(list(frame.row.children), [frame.main])

    def test_split_picker_can_open_a_retained_session_without_an_existing_editor(self):
        app = self.app
        first = app.editor_view
        stored = app.store.create('Retained second.txt')
        second = app.workspace.open('managed-text', stored.id, 'text', stored.name)
        app.workspace.activate(first.session.id)
        self.assertNotIn(second.id, app.text_views)
        with patch.object(self.navigation, 'width', return_value=669):
            first.document_view._workspace_frame.pair.on_press()
            content = app.body.children[0].content
            next(button for button in content.children if getattr(button, 'text', '') == stored.name).on_press()
            self.assertEqual(app.workspace.active, second.id)
            self.assertEqual(self.navigation.pinned, first.session.id)
            self.assertIn(second.id, app.text_views)
            self.assertEqual(self.navigation.diagnostics()['layout'], 'two-documents')

    def test_chat_conversation_drawer_is_full_height_on_phone_and_half_on_duo(self):
        app = self.app
        with patch.object(self.navigation, 'width', return_value=390):
            app.show_chat()
            first = app.chat_current['id']
            app.chat_prompt.value = 'Unsent first conversation'
            app.new_chat()
            second = app.chat_current['id']
            app.chat_prompt.value = 'Unsent second conversation'
            app.toggle_chat_conversations()
            self.assertEqual(list(app.chat_workspace.children), [app.chat_sidebar])
            app.open_chat(first)
            self.assertEqual(app.chat_prompt.value, 'Unsent first conversation')
            self.assertEqual(list(app.chat_workspace.children), [app.chat_messages])
            self.assertEqual(app.chat_store.load(second)['draft'], 'Unsent second conversation')
        with patch.object(self.navigation, 'width', return_value=1100):
            app.toggle_chat_conversations()
            self.assertEqual(list(app.chat_workspace.children), [app.chat_sidebar, app.chat_messages])
            app.show_chat_configuration()
            self.assertIs(app.body.children[0], app.chat_config_view)
            self.assertTrue(app.routes.back())
            self.assertIs(app.body.children[0], app.chat_view)
        app.show_settings()
        self.assertEqual(app.native_host.state.destination, 'settings')
        self.assertIs(app.body, app.routes.roots['settings'])
