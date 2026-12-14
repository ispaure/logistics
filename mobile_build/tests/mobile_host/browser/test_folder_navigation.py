"""Folder Back stacks and explicit reader-to-folder navigation."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import toga
from commonUtils.ui.native.navigation import NativeNavigationHost
from mobile.app.application import LogisticsMobile
from mobile.files.folder_navigation import record
from mobile.app.navigation import DESTINATION_ITEMS
from mobile.app.routes import MobileRoutes
from mobile_build.tests.mobile_host.native.test_native_reader_return import Navigation


class FolderStackTests(TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.addCleanup(close_loop, self.loop)
        self.host = NativeNavigationHost(DESTINATION_ITEMS)
        self.app = SimpleNamespace(loop=self.loop, native_host=self.host, active_host=True,
            select_destination=Mock(return_value=True), visible_reader=Mock(return_value=None),
            reader_tool_back=Mock(return_value=None),
            adaptive=SimpleNamespace(render=Mock()))
        self.routes = self.app.routes = MobileRoutes(self.app, self.host, guard=lambda: True, changed=Mock())
        self.navigation = [Navigation() for _ in self.host.destinations]
        def push(destination, panel, title):
            controller = SimpleNamespace(title=title)
            self.navigation[self.host.destinations.index(destination)].viewControllers.append(controller)
            return SimpleNamespace(controller=controller)
        self.host.adapter = SimpleNamespace(navigation=self.navigation, push=push,
            navigation_for=lambda destination: self.navigation[self.host.destinations.index(destination)],
            destination_for_navigation=lambda nav: self.host.destinations[self.navigation.index(nav)],
            route_depth=lambda nav: len(nav.viewControllers) - 1,
            containers=[(None, nav.viewControllers[0]) for nav in self.navigation], release_pane=Mock())
        self.view = toga.Box()
        self.header = toga.Box(children=[toga.Button('Up')])
        self.header.parent_button = self.header.children[0]
        self.browser = SimpleNamespace(location_bar=self.header, search=SimpleNamespace(value=''),
            selected=None, entries=[], clear_selection=Mock())
        self.loaded = []
        async def navigate(location):
            self.loaded.append(location)
            record(self.app, self.view, self.browser, 'browser', *location, navigate)
            return True
        self.navigate = navigate
        self.routes.show(toga.Label('Workspaces'), destination='files', root=True)

    def show(self, path):
        record(self.app, self.view, self.browser, 'browser', 'Local files', path, self.navigate)
        self.routes.show(self.view, destination='files', route='browser')

    def finish(self):
        self.loop.run_until_complete(self.routes.folders.task)

    def test_direct_entry_builds_ancestors_and_native_pop_loads_parent(self):
        self.show('Projects/Reports')
        self.assertEqual([screen[2].controller.title for screen in self.routes.screens['files']],
                         ['Local files', 'Projects', 'Reports'])
        self.assertTrue(all(panel.children for _, panel, _ in self.routes.screens['files']))
        self.assertNotIn(self.header.parent_button, self.header.children)
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)
        self.finish()
        self.assertEqual(self.loaded, [('Local files', 'Projects')])
        self.assertIs(self.routes.body().children[0], self.view)
        self.routes.back()
        with patch('mobile.files.folder_title.mount') as mount:
            self.finish()
            self.assertIs(mount.call_args.args[0], self.header)
            self.assertEqual(mount.call_args.args[2], 'Local files')
        self.assertEqual(self.loaded[-1], ('Local files', ''))
        self.routes.back()
        self.assertFalse(self.routes.screens['files'])
        self.assertEqual(self.host.state.destination, 'files')

    def test_home_picker_ancestors_keep_the_opening_reader_below_their_scope(self):
        self.host.activate('home')
        reader = toga.Label('Retained Home reader')
        self.routes.show(reader, route='reader:origin')
        self.view._folder_return_count = 1
        self.view._folder_scope = 'picker-one'
        record(self.app, self.view, self.browser, 'workspace-browser', 'Local files',
               'Projects/Reports', self.navigate)
        self.routes.show(self.view, destination='home', route='workspace-browser')
        self.assertEqual(len(self.routes.screens['home']), 4)
        self.assertIs(self.routes.screens['home'][0][1].children[0], reader)
        nav = self.navigation[self.host.destinations.index('home')]
        self.assertEqual([screen[2].controller.title for screen in self.routes.screens['home'][1:]],
                         ['Local files', 'Projects', 'Reports'])
        nav.viewControllers = nav.viewControllers[:2]
        self.routes.native_popped(nav)
        self.assertIs(self.routes.body().children[0], reader)
        self.assertFalse(self.routes.origins)

    def test_workspace_shortcut_back_returns_to_overview_without_storage_ancestors(self):
        self.view._folder_entry_location = ('Local files', 'Projects/Reports')
        self.show('Projects/Reports')
        self.assertEqual([screen[2].controller.title for screen in self.routes.screens['files']], ['Reports'])
        self.show('Projects/Reports/Invoices')
        self.assertEqual([screen[2].controller.title for screen in self.routes.screens['files']],
                         ['Reports', 'Invoices'])
        self.routes.back()
        self.finish()
        self.assertEqual(self.loaded[-1], ('Local files', 'Projects/Reports'))
        self.routes.back()
        self.assertFalse(self.routes.screens['files'])
        self.assertEqual(self.routes.body().children[0].text, 'Workspaces')

    def test_all_files_keeps_shared_root_when_local_provider_changes(self):
        for native in (False, True):
            with self.subTest(native=native):
                self.view._folder_entry_location = ('Shared files', '')
                record(self.app, self.view, self.browser, 'browser', 'Shared files', '', self.navigate)
                self.routes.show(self.view, destination='files', route='browser')
                shared = self.routes.screens['files'][0]
                self.show('')
                self.show('Projects')
                self.assertEqual(len(self.routes.screens['files']), 3)
                self.assertIs(self.routes.screens['files'][0], shared)
                for expected in (('Local files', ''), ('Shared files', '')):
                    if native:
                        nav = self.navigation[self.host.destinations.index('files')]
                        nav.viewControllers.pop()
                        self.routes.native_popped(nav)
                    else:
                        self.routes.back()
                    self.finish()
                    self.assertEqual(self.loaded[-1], expected)
                    self.assertIs(self.routes.body().children[0], self.view)
                self.routes.back()
                self.assertFalse(self.routes.screens['files'])
                self.assertEqual(self.routes.body().children[0].text, 'Workspaces')

    def test_direct_local_shortcut_does_not_gain_shared_root(self):
        self.view._folder_entry_location = ('Local files', '')
        self.show('')
        self.assertEqual(len(self.routes.screens['files']), 1)
        self.routes.back()
        self.assertEqual(self.routes.body().children[0].text, 'Workspaces')

    def test_workspace_shortcut_native_pop_returns_directly_to_overview(self):
        self.view._folder_entry_location = ('Local files', 'Projects')
        self.show('Projects')
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)
        self.assertFalse(self.routes.screens['files'])
        self.assertFalse(self.loaded)
        self.assertEqual(self.routes.body().children[0].text, 'Workspaces')

    def test_parent_query_is_restored_and_failed_parent_remains_navigable(self):
        self.show('Projects')
        self.browser.search.value = 'report'
        self.routes.folders.capture()
        self.show('Projects/Reports')
        self.routes.back()
        self.finish()
        self.assertEqual(self.browser.search.value, 'report')
        async def fail(location):
            return False
        root = self.routes.folders.screens['files', self.routes.screens['files'][0][0]]
        root.navigate = fail
        self.routes.back()
        self.finish()
        self.assertIn('Could not open folder', self.routes.body().children[0].text)
        self.routes.back()
        self.assertFalse(self.routes.screens['files'])

    def test_parent_load_finishes_in_retained_workspace_after_switching_tabs(self):
        self.show('Projects/Reports')
        self.routes.back()
        self.host.activate('home')
        self.finish()
        self.assertEqual(self.host.state.destination, 'home')
        self.assertIs(self.routes.body('files').children[0], self.view)
        self.assertEqual(self.loaded, [('Local files', 'Projects')])

    def test_direct_route_trim_clears_transient_selection_but_repaint_keeps_it(self):
        overview = self.routes.body().children[0]
        clear = overview._clear_return_selection = Mock()
        self.routes.render('files')
        clear.assert_not_called()
        self.show('Projects')
        clear.assert_not_called()
        self.routes.trim('files', 0)
        clear.assert_not_called()
        self.routes.render('files')
        clear.assert_called_once_with()

    def test_back_and_native_pop_clear_selection_on_returned_overview(self):
        # Install the same return hook as a retained Workspaces tree.
        self.routes.show(toga.Box(), destination='files', root=True)
        overview = self.routes.body().children[0]
        clear = overview._clear_return_selection = Mock()
        self.view._folder_entry_location = ('Local files', 'Projects')
        self.show('Projects')
        self.routes.guard = lambda: False
        self.routes.back()
        clear.assert_not_called()
        self.routes.guard = lambda: True
        self.routes.back()
        clear.assert_called_once_with()
        clear.reset_mock()
        self.show('Projects')
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)
        clear.assert_called_once_with()

    def test_reader_back_retains_folder_without_listing_and_guard_refusal_keeps_stack(self):
        self.show('Projects/Reports')
        self.routes.show(toga.Label('Reader'), route='private:file')
        self.routes.back()
        self.assertFalse(self.loaded)
        self.assertIs(self.routes.body().children[0], self.view)
        self.routes.guard = lambda: False
        self.routes.back()
        self.assertEqual(len(self.routes.screens['files']), 3)

    def test_native_reader_return_restores_viewport_after_final_native_reflow(self):
        self.show('Projects/Reports')
        scroll = self.browser._scroll = SimpleNamespace(vertical_position=120, max_vertical_position=1000)
        self.routes.show(toga.Label('Reader'), route='private:file')
        scroll.vertical_position = 164
        def shifted_layout():
            scroll.vertical_position += 44
        self.app.adaptive.render.side_effect = shifted_layout
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)
        self.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(scroll.vertical_position, 120)
        self.assertFalse(self.loaded)
        self.assertIs(self.routes.body().children[0], self.view)

    def test_loading_replacement_preserves_original_viewport_through_explicit_back(self):
        self.show('Projects/Reports')
        scroll = self.browser._scroll = SimpleNamespace(vertical_position=120, max_vertical_position=1000)
        self.routes.show(toga.Label('Opening'), route='file-loading:fixture')
        scroll.vertical_position = 76
        self.routes.show(toga.Label('Reader'), route='private:file')
        nav = self.navigation[self.host.destinations.index('files')]
        original = nav.popToViewController
        def pop(controller, animated):
            original(controller, animated=animated)
            self.routes.native_popped(nav)
        nav.popToViewController = pop
        def shifted_layout():
            scroll.vertical_position -= 44
        self.app.adaptive.render.side_effect = shifted_layout
        self.routes.back()
        self.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(scroll.vertical_position, 120)
        self.assertFalse(self.loaded)
        self.assertIs(self.routes.body().children[0], self.view)

    def test_queued_reader_restore_does_not_reset_a_new_folder_viewport(self):
        self.show('Projects/Reports')
        scroll = self.browser._scroll = SimpleNamespace(vertical_position=120, max_vertical_position=1000)
        self.routes.show(toga.Label('Reader'), route='private:file')
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)
        self.show('Other')
        scroll.vertical_position = 300
        self.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(scroll.vertical_position, 300)

    def test_multi_level_native_pop_and_other_tab_reader_are_independent(self):
        reader = toga.Label('Home reader')
        self.host.activate('home')
        self.routes.show(reader, destination='home', route='reader:file')
        self.show('A/B/C')
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers = nav.viewControllers[:2]
        self.routes.native_popped(nav)
        self.finish()
        self.assertEqual(self.loaded, [('Local files', '')])
        self.assertIs(self.routes.body('home').children[0], reader)
        self.assertFalse(self.routes.origins)


class ShowInFolderTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        self.app.show_cloud(present=False)
        self.folder = self.app.private_root / 'LocalFiles' / 'Projects' / 'Reports'
        self.folder.mkdir(parents=True)
        self.path = self.folder / 'note.txt'
        self.path.write_text('Keep my draft')

    def test_parent_preview_uses_current_mode_before_pop_while_refresh_is_blocked(self):
        from mobile.files.browser_view import LocalFileBrowser
        from services.documents.collection_drive import CollectionFiles
        app = self.app
        host = NativeNavigationHost(DESTINATION_ITEMS)
        owner = SimpleNamespace(loop=app.loop, native_host=host, active_host=True,
            folder_path_visible=app.folder_path_visible, adaptive=SimpleNamespace(wide=False),
            select_destination=Mock(return_value=True), visible_reader=Mock(return_value=None),
            reader_tool_back=Mock(return_value=None))
        routes = owner.routes = MobileRoutes(owner, host, guard=lambda: True, changed=Mock())
        navigation = [Navigation() for _ in host.destinations]
        def push(destination, panel, title):
            controller = SimpleNamespace(title=title, view=SimpleNamespace(), transitionCoordinator=None)
            navigation[host.destinations.index(destination)].viewControllers.append(controller)
            return SimpleNamespace(controller=controller)
        host.adapter = SimpleNamespace(navigation=navigation, push=push,
            navigation_for=lambda destination: navigation[host.destinations.index(destination)],
            destination_for_navigation=lambda nav: host.destinations[navigation.index(nav)],
            route_depth=lambda nav: len(nav.viewControllers) - 1,
            containers=[(None, nav.viewControllers[0]) for nav in navigation], release_pane=Mock())
        provider = CollectionFiles(app.private_root)
        browser = LocalFileBrowser()
        view = toga.Box(children=[browser.scroll_container()])
        view._folder_entry_location = ('Local files', 'Projects')
        release = asyncio.Event()
        async def navigate(location):
            await release.wait()
            browser.set_entries(provider, location[1], provider.list(location[1]))
            return True
        async def exercise():
            routes.show(toga.Label('Workspaces'), destination='files', root=True)
            browser.set_entries(provider, 'Projects', provider.list('Projects'))
            record(owner, view, browser, 'browser', 'Local files', 'Projects', navigate)
            routes.show(view, destination='files', route='browser')
            routes.folders.capture()
            parent_route, parent, pane = routes.screens['files'][0]
            entry = routes.folders.screens['files', parent_route]
            preview = entry.preview
            self.assertIsNone(preview.task)
            browser.set_entries(provider, 'Projects/Reports', provider.list('Projects/Reports'))
            record(owner, view, browser, 'browser', 'Local files', 'Projects/Reports', navigate)
            self.assertIs(parent.children[0], preview.view)
            self.assertIs(preview.browser.mounted_listing(), preview.browser.native_list)
            self.assertEqual([item.label for item in preview.browser.entries], ['Reports'])
            entry.snapshot = snapshot = Mock()
            nav = host.adapter.navigation_for('files')
            nav.transitionCoordinator = None
            with patch('mobile.ui.appearance.surfaces.apple_color', return_value='window'):
                for mode, listing in (('Tiles', preview.browser._tile_scroll),
                                      ('List', preview.browser.native_list),
                                      ('Tiles', preview.browser._tile_scroll)):
                    browser.switch_view()
                    routes.folders.prepare_transition(nav, pane.controller, animated=True)
                    self.assertEqual(preview.browser.mode, mode)
                    self.assertIs(preview.browser.mounted_listing(), listing)
            snapshot.removeFromSuperview.assert_called_once_with()
            routes.back()
            await asyncio.sleep(0)
            self.assertFalse(routes.folders.task.done())
            self.assertIs(routes.body().children[0], preview.view)
            self.assertEqual([item.label for item in preview.browser.entries], ['Reports'])
            release.set()
            await routes.folders.task
            self.assertIs(routes.body().children[0], view)
            self.assertIs(browser.mounted_listing(), browser._tile_scroll)
            routes.trim('files', 0)
            await browser.close()
            await asyncio.sleep(0)
        app.loop.run_until_complete(exercise())

    def test_home_file_action_opens_local_browser_while_cloud_restore_is_blocked(self):
        app = self.app
        async def exercise():
            app.show_home()
            release = asyncio.Event()
            async def restore():
                await release.wait()
            app.cloud_restore_task = app.loop.create_task(restore())
            try:
                self.assertTrue(await asyncio.wait_for(app.open_hub_file(), 1))
                self.assertFalse(app.cloud_restore_task.done())
                self.assertEqual(app.native_host.state.destination, 'home')
                self.assertEqual(app.adaptive.browser('home').storage.value, 'Local files')
            finally:
                release.set()
                await app.cloud_restore_task
        app.loop.run_until_complete(exercise())

    def test_home_picker_cancel_returns_to_its_origin_and_reopening_has_separate_controls(self):
        app = self.app
        async def exercise():
            app.show_home()
            origin = app.body
            await app.open_hub_file()
            first = app.adaptive.browser('home')
            self.assertIn(first.cancel_button, first.browser.location_bar.children)
            self.assertNotIn(first.workspaces_button, first.browser_widget.children)
            await first.open_folder({'path': 'Projects'})
            await first.open_file({'path': 'Projects/Reports/note.txt'})
            reader = app.body
            await app.open_hub_file()
            second = app.adaptive.browser('home')
            self.assertIsNot(first, second)
            second.cancel_browser()
            self.assertIs(app.body, reader)
            app.routes.back()
            self.assertIs(app.body.children[0], first.page)
            first.cancel_browser()
            self.assertIs(app.body, origin)
            await first.browser.close()
            await second.browser.close()
        app.loop.run_until_complete(exercise())

    def test_notebook_close_restores_the_nested_workspace_browser(self):
        from features.notebooks.documents.notebook import Notebook
        app = self.app

        async def exercise():
            app.set_feature_enabled('notebooks', True, refresh=False)
            (self.path.parent / 'Sketch.rmdoc').write_bytes(Notebook.new('Sketch').to_bytes())
            await app.show_files(location=('Local files', 'Projects/Reports'))
            browser = app.file_browser
            entry = next(item for item in browser.entries if item.payload['name'] == 'Sketch.rmdoc')
            await browser.select(entry)
            await app.browser_file_open(entry.payload)
            panel = app.notebook_panel
            panel.view._reader_close_button.on_press()
            if getattr(panel, '_native_close_task', None) is not None:
                await panel._native_close_task
            self.assertTrue(panel.closed)
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertEqual(app.file_path, 'Projects/Reports')
            self.assertIs(app.file_browser, browser)

        app.loop.run_until_complete(exercise())

    def test_closing_document_clears_retained_browser_selection(self):
        app = self.app
        async def exercise():
            await app.show_files(location=('Local files', 'Projects/Reports'))
            browser = app.file_browser
            entry = next(item for item in browser.entries if item.payload['name'] == 'note.txt')
            await browser.select(entry)
            self.assertIsNotNone(browser.selected)
            await app.browser_file_open(entry.payload)
            key = app.workspace.active
            app.request_reader_close(key)
            tasks = list(getattr(app, '_document_close_tasks', {}).values())
            if tasks:
                await asyncio.gather(*tasks)
            self.assertIsNone(browser.selected)
            self.assertEqual(app.file_selection.value, 'Select an item…')
            self.assertEqual(app.file_path, 'Projects/Reports')
        app.loop.run_until_complete(exercise())

    def test_home_import_reveals_file_in_workspaces_and_closes_reader(self):
        from mobile.documents.sources import folder_action, show_in_folder
        app = self.app
        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_download(path=self.path))
            reader = app.body
            session = app.workspace.sessions[app.workspace.active]
            self.assertEqual(folder_action(app, session)[0][0], 'Show in folder')
            self.assertTrue(await show_in_folder(app, session))
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertEqual(app.file_path, 'Projects/Reports')
            selected = next(item for item in app.file_browser.entries if item.identity == app.file_browser.selected)
            self.assertEqual(selected.payload['name'], 'note.txt')
            self.assertIsNot(app.routes.body('home'), reader)
            self.assertNotIn(session.id, app.workspace.sessions)
            self.assertFalse(app.routes.origins)
        app.loop.run_until_complete(exercise())

    def test_recent_and_favourite_item_menus_reveal_their_own_file(self):
        from mobile.hubs.favourites import catalog
        from mobile_build.tests.mobile_host.workspace.test_hub_documents import widgets
        app = self.app
        async def exercise():
            for name in ('note.txt', 'sibling.txt'):
                path = self.folder / name
                path.write_text(name)
                self.assertTrue(await app.open_download(path=path))
                self.assertTrue(app.close_session(app.workspace.active))
                catalog(app).remember(dict(type='local', path=str(path)), name, dict(kind='text'), favourite=True)

            for section in ('Recent', 'Favourites'):
                with self.subTest(section=section):
                    app.show_documents_hub(collection=section)
                    container = app.document_recent_list if section == 'Recent' else app.document_favourites_list
                    button = next(w for w in widgets(container)
                                  if getattr(w, 'accessible_name', '') == 'File actions for note.txt')
                    commands = dict(button.document_actions.load_actions())
                    self.assertTrue(await commands['Show in folder']())
                    self.assertEqual(app.native_host.state.destination, 'files')
                    self.assertIn(app.files_view, app.routes.body('files').children)
                    self.assertEqual(app.selected_file()[1], 'Projects/Reports/note.txt')
                    self.assertIn('Rename…', dict(app.file_item_commands()))
                    self.assertEqual(len(app.workspace.sessions), 0)
        app.loop.run_until_complete(exercise())

    def test_android_back_reopens_revealed_document_and_folder_button_goes_up(self):
        from mobile.documents.sources import show_in_folder
        app = self.app

        async def back():
            self.assertTrue(app.routes.system_back())
            task = app.routes.back_task
            if task is not None:
                await task
            await asyncio.sleep(0)

        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_download(path=self.path))
            key = app.workspace.active
            self.assertTrue(await show_in_folder(app, app.workspace.sessions[key]))
            self.assertNotIn(key, app.workspace.sessions)
            await app.parent_file_folder()
            self.assertEqual(app.file_path, 'Projects')
            self.assertNotIn(key, app.workspace.sessions)
            await back()
            self.assertEqual(app.file_path, 'Projects/Reports')
            await back()
            self.assertEqual(app.native_host.state.destination, 'home')
            self.assertIsNotNone(app.visible_reader())
            self.assertEqual(app.private_sessions.active.crypt_reader.key, 'Projects/Reports/note.txt')
        app.loop.run_until_complete(exercise())

    def test_native_folder_header_has_one_title_and_keeps_storage_identity_and_actions(self):
        from mobile.files.browser_location import FolderLocationHeader
        app = self.app
        async def exercise():
            await app.show_files()
            header = app.file_browser.location_bar
            self.assertIsInstance(header, FolderLocationHeader)
            header.use_native_title()
            header.update('Projects/Reports')
            self.assertNotIn(header.folder_name, header.caption.children)
            self.assertEqual(header.folder_name.value, 'Reports')
            self.assertIn(header.storage_identity, header.caption.children)
            self.assertIn(app.file_browser.search_button, header.title_actions)
            self.assertIn(app.file_actions_button, header.title_actions)
            self.assertNotIn(header.native_actions, header.children)
        app.loop.run_until_complete(exercise())

    def test_direct_ancestor_preview_lists_parent_before_back(self):
        from mobile.files.folder_navigation import FolderPreview, FolderScreen
        app = self.app
        async def exercise():
            await app.show_files()
            await app.browser_file_location(('Local files', 'Projects/Reports'))
            entry = FolderScreen(app.files_view, app.file_browser, app.browser_file_location,
                                 'Local files', 'Projects', 'browser')
            preview = FolderPreview(app, entry)
            try:
                self.assertTrue(preview.view.children)
                await preview.task
                self.assertEqual([item.label for item in preview.browser.entries], ['Reports'])
                self.assertEqual(app.file_path, 'Projects/Reports')
            finally:
                preview.close()
                await preview.browser.close()
        app.loop.run_until_complete(exercise())

    def test_retired_ancestor_preview_holds_its_lease_until_listing_exits(self):
        from threading import Event
        from commonUtils.runtime.resources.lifetime import ResourceLeases
        from commonUtils.runtime.resources.local import LocalFiles
        from mobile.files.browser.file_browser import FileBrowser
        from mobile.files.folder_navigation import FolderPreview, FolderScreen

        app = self.app

        async def exercise():
            provider = LocalFiles(self.folder.parent.parent)
            closed = Mock()
            provider.acquire = ResourceLeases(validate=lambda: None, close=closed).acquire
            first, second = FileBrowser(), FileBrowser()
            for browser in (first, second):
                browser.set_entries(provider, '', [])
            view = toga.Box()
            entry = FolderScreen(view, first, None, 'Local files', '', 'browser')
            entered, done = asyncio.Event(), asyncio.Event()
            release = Event()
            seen = []
            list_rows = provider.list
            loop = asyncio.get_running_loop()

            def blocked_list(path, *, cancelled=lambda: False):
                loop.call_soon_threadsafe(entered.set)
                try:
                    if not release.wait(5):
                        raise TimeoutError('Listing was not released')
                    seen.append(cancelled())
                    return list_rows(path)
                finally:
                    loop.call_soon_threadsafe(done.set)

            with patch.object(provider, 'list', side_effect=blocked_list):
                preview = FolderPreview(app, entry)
                task = preview.task
                await asyncio.wait_for(entered.wait(), 3)
                with patch.object(preview.browser, 'set_entries', wraps=preview.browser.set_entries) as publish:
                    try:
                        preview.close()
                        first.stop()
                        await asyncio.sleep(0)
                        self.assertFalse(task.done())
                        closed.assert_not_called()
                        second.stop()
                        closed.assert_not_called()
                    finally:
                        release.set()
                        first.stop()
                        second.stop()
                        await asyncio.wait_for(done.wait(), 3)
                        await asyncio.gather(task, return_exceptions=True)
                    self.assertEqual(seen, [True])
                    publish.assert_not_called()
            closed.assert_called_once_with()

        app.loop.run_until_complete(exercise())

    def test_shared_root_preview_uses_its_own_location_inside_local_files(self):
        from mobile.files.folder_navigation import FolderPreview, FolderScreen
        app = self.app

        async def exercise():
            await app.show_files()
            await app.browser_file_location(('Local files', 'Projects/Reports'))
            entry = FolderScreen(app.files_view, app.file_browser, app.browser_file_location,
                                 'Shared files', '', 'browser')
            preview = FolderPreview(app, entry)
            try:
                await preview.task
                shared = app.file_provider_for('Shared files')
                self.assertEqual(preview.browser.location_bar.folder_location, str(shared.root))
                self.assertEqual(preview.browser.search_provider.root, shared.root)
                self.assertEqual(app.file_path, 'Projects/Reports')
            finally:
                preview.close()
                await preview.browser.close()
        app.loop.run_until_complete(exercise())

    def test_unloaded_ancestor_cannot_reveal_an_unverified_path(self):
        from mobile.files.folder_navigation import FolderPreview, FolderScreen
        app = self.app

        async def exercise():
            await app.show_files()
            entry = FolderScreen(app.files_view, app.file_browser, app.browser_file_location,
                                 'Local files', 'Folder that was removed', 'browser')
            preview = FolderPreview(app, entry)
            try:
                with patch('mobile.documents.document_title_bar.show_location') as show:
                    preview.browser.location_bar.show_location()
                    await preview.task
                    preview.browser.location_bar.show_location()
                    show.assert_not_called()
                self.assertEqual(preview.status.value, 'Return to this folder to refresh.')
            finally:
                preview.close()
                await preview.browser.close()
        app.loop.run_until_complete(exercise())

    def test_markdown_preview_offers_the_same_folder_action(self):
        app = self.app
        path = self.folder / 'note.md'
        path.write_text('# Source document')
        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_download(path=path))
            owner = app.private_sessions.active
            self.assertIn('Show in folder', [label for label, _ in owner.crypt_actions_menu.actions])
        app.loop.run_until_complete(exercise())

    def test_encrypted_reader_closes_and_leaves_the_folder_scope_available(self):
        from features.rclone.localcrypt.mobile.resources import CryptFiles, ManagedCopies
        from mobile_build.tests.support.localcrypt import ReaderClient
        from mobile.documents.sources import show_in_folder
        app = self.app
        app.cloud_client = client = ReaderClient()
        provider = CryptFiles(app.private_root / 'LocalCryptFolders', client, 'Secret')
        provider._physical('note.txt').write_bytes(b'encrypted draft'[::-1])
        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_crypt(copies=ManagedCopies(provider), key='note.txt'))
            owner = app.private_sessions.active
            self.assertIn('Show in folder', [label for label, _ in owner.crypt_actions_menu.actions])
            self.assertTrue(await show_in_folder(app, owner.session))
            self.assertIs(app.file_provider, provider)
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertIn(app.files_view, app.routes.body('files').children)
            self.assertEqual(app.selected_file(), (provider, 'note.txt'))
            self.assertIn('Rename…', dict(app.file_item_commands()))
            self.assertIn('Delete…', dict(app.file_item_commands()))
            self.assertNotIn(owner.session.id, app.workspace.sessions)
            await app.file_browser.close()
        app.loop.run_until_complete(exercise())

    def test_remote_reader_reveals_original_remote_and_selects_file(self):
        from features.rclone.remote.mobile.readers import RemoteReaders
        from mobile_build.tests.support.readers import RemoteClient
        from mobile.documents.sources import show_in_folder, folder_action
        app = self.app
        app.cloud_client = client = RemoteClient()
        app.set_loaded_remote_names(['Files'])
        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_crypt(copies=RemoteReaders(client, 'Files'), key='note.txt'))
            owner = app.private_sessions.active
            reader = app.body
            self.assertTrue(await show_in_folder(app, owner.session))
            self.assertEqual(app.cloud_open_remote, 'Files')
            self.assertEqual(app.native_host.state.destination, 'files')
            selected = next(item for item in app.remote_browser.entries if item.identity == app.remote_browser.selected)
            self.assertEqual(selected.payload['path'], 'note.txt')
            self.assertIsNot(app.routes.body('home'), reader)
            self.assertNotIn(owner.session.id, app.workspace.sessions)
            client.generation += 1
            self.assertFalse(folder_action(app, owner.session))
        app.loop.run_until_complete(exercise())

    def test_provider_text_reveals_original_and_unbacked_document_has_no_action(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.text_editor.documents.text_sessions import LocalTextCopies
        from mobile.documents.sources import folder_action, show_in_folder
        app = self.app
        async def exercise():
            app.show_home()
            self.assertTrue(await app.open_crypt(copies=LocalTextCopies(LocalFiles(self.folder)), key='note.txt'))
            owner = app.private_sessions.active
            owner.crypt_text.value = 'Unsaved provider draft'
            self.assertIn('Show in folder', [label for label, _ in owner.crypt_actions_menu.actions])
            with patch('mobile.documents.session_workflows.transitions.prompt_choose', AsyncMock(return_value='cancel')) as prompt:
                self.assertFalse(await show_in_folder(app, owner.session))
                prompt.assert_awaited_once()
            self.assertEqual(app.native_host.state.destination, 'home')
            self.assertIn(owner.session.id, app.workspace.sessions)
            self.assertEqual(owner.crypt_text.value, 'Unsaved provider draft')
            with patch('mobile.documents.session_workflows.transitions.prompt_choose', AsyncMock(return_value='save')) as prompt:
                self.assertTrue(await show_in_folder(app, owner.session))
                prompt.assert_awaited_once()
            self.assertEqual(app.file_path, 'Projects/Reports')
            self.assertEqual(self.path.read_text(), 'Unsaved provider draft')
            self.assertNotIn(owner.session.id, app.workspace.sessions)
            app.create_chosen_document('txt')
            self.assertFalse(folder_action(app, app.editor_view.session))
        app.loop.run_until_complete(exercise())


class SecondarySelectionTests(TestCase):
    def test_secondary_explicit_and_native_pop_clear_only_transient_selection(self):
        from mobile.documents.layout.adaptive_workspace import AdaptiveWorkspace
        for native in (False, True):
            with self.subTest(native=native):
                transient, persistent = toga.Box(), toga.Button('Current chapter')
                cleared = transient._clear_return_selection = Mock()
                panel = toga.Box(children=[transient, persistent])
                parent, child = SimpleNamespace(controller=object()), SimpleNamespace(controller=object())
                app = SimpleNamespace(
                    routes=SimpleNamespace(clear_view_selection=MobileRoutes.clear_view_selection,
                                           retire_notes_routes=Mock()),
                    native_host=SimpleNamespace(adapter=Mock(), state=SimpleNamespace(
                        routes={}, destination='documents')),
                    mark_navigation=Mock(), route_changed=Mock())
                workspace = AdaptiveWorkspace(app)
                workspace.split, workspace.secondary = Mock(), Mock()
                workspace.detail_routes = [('browser', panel, parent), ('form', toga.Box(), child)]
                if native:
                    workspace.native_shown(parent.controller, animated=True)
                else:
                    workspace.trim_details(1)
                cleared.assert_called_once_with()
                self.assertEqual(workspace.detail_routes[0][0], 'browser')
                self.assertEqual(persistent.text, 'Current chapter')
