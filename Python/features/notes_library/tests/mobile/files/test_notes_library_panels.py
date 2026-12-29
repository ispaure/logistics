"""Daily-note discovery, rooted file actions and abandoned opening behavior."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage
import asyncio
from datetime import date
from itertools import count
from threading import Event
import unittest
from unittest.mock import AsyncMock, patch
from mobile_build.tests.support import notes as fixtures
from features.notes_library.mobile.sessions import open_library_session
from features.notes_library.files import operations as file_operations

TEST_STAGE = TestStage.REGRESSION


class NotesLibraryPanelTests(unittest.TestCase):
    def test_library_image_picker_uses_native_rows_and_requires_confirmation(self):
        from features.notes_library.file_commands.mobile.destination import choose_library_file

        (self.vault / 'Also.png').touch()
        (self.vault / 'Projects' / 'Picture.png').touch()

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.sidebar.wide = True
            owner.sidebar.policy.sidebar_width = 380
            pending = self.app.loop.create_task(choose_library_file(owner, title='Library images', primary='Use image',
                eligible=lambda path: path.endswith('.png'), start='', current=owner.valid))
            try:
                await asyncio.sleep(0)
                overlay = owner.sidebar.action_overlay
                panel = overlay.panel
                browser = panel.children[-1]._file_browser_owner
                self.assertTrue(overlay.leading and overlay.edge_panel)
                self.assertEqual(overlay.width_limit, 380)
                self.assertEqual(panel._bottom_scrolls, (browser.native_list,))
                self.assertEqual(panel.style.margin_bottom, 0)
                self.assertIn(panel.primary, panel.actions.children)
                self.assertFalse(panel.primary.enabled)
                for _ in range(100):
                    if any(row.label == 'Projects' for row in browser.entries):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual({entry.label for entry in browser.entries}, {'Projects', 'Also.png'})
                folder = next(entry for entry in browser.entries if entry.label == 'Projects')
                await browser.activate_entry(folder)
                file = next(entry for entry in browser.entries if entry.label == 'Picture.png')
                await browser.activate_entry(file)
                self.assertTrue(panel.primary.enabled)
                self.assertFalse(pending.done())
                await panel.primary.on_press()
                self.assertEqual(await pending, 'Vault/Projects/Picture.png')
                self.assertIsNone(owner.sidebar.action_overlay)
            finally:
                if not pending.done():
                    owner.sidebar.cancel_action()
                    await pending
                owner.dispose()

        self.run_async(exercise())

    def test_new_document_location_recycles_rows_and_back_restores_the_naming_step(self):
        import toga
        from dataclasses import replace
        from mobile.app.routes import contains

        async def exercise():
            for index in range(180):
                (self.vault / f'Folder {index:03}').mkdir()
            (self.root / 'Outside').mkdir()
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.host = replace(owner.host, choose_type=AsyncMock(return_value='md'))
            owner.sidebar.show('files')
            owner.selected_path = 'Vault/Projects/Plan.MD'
            await owner.new_card.on_press()
            naming = owner.file_action_view
            name = next(child for child in naming.children if isinstance(child, toga.TextInput))
            choose = next(child for child in naming.children if isinstance(child, toga.Button) and child.text == 'Change folder…')
            name.value = 'Retained title.md'
            await choose.on_press()
            chooser = owner.folder_chooser
            view, browser = chooser.view, chooser.browser
            self.assertEqual(view.location.text, 'Projects')
            self.assertEqual(browser.empty_label.text, 'This folder is empty.')
            await view.parent_button.on_press()
            self.assertIs(owner.folder_chooser.browser, browser)
            self.assertEqual(len(browser.entries), 181)
            self.assertTrue(browser.native_list.parent is not None)
            self.assertFalse(browser.buttons)
            self.assertNotIn('Outside', {entry.label for entry in browser.entries})
            await browser.on_open_folder({'path': 'Folder 179'})
            self.assertTrue(view.primary.enabled)
            self.assertEqual(view.location.text, 'Folder 179')

            title = view.heading
            browser_parent, action_parent = browser.widget.parent, view.primary.parent
            view.fit(510, 245)
            self.assertEqual(view.style.direction, 'row')
            self.assertIs(browser.widget.parent, browser_parent)
            self.assertIs(view.primary.parent, action_parent)
            view.fit(140)
            self.assertEqual(view.style.direction, 'column')
            title.style.font_size = 36
            view.fit(140)
            self.assertIn('\n', title.text)
            location_text = view.location.text
            with patch('mobile.ui.appearance.theme.refresh_appearance') as refresh:
                self.app.refresh_native_theme()
                refresh.assert_called_once_with(self.app)
            self.assertIs(owner.folder_chooser.view, view)
            self.assertEqual((chooser.folder, view.location.text), ('Folder 179', location_text))

            browser.open_search()
            self.assertTrue(browser.search_open)
            self.assertTrue(self.app.routes.system_back())
            self.assertFalse(browser.search_open)
            self.assertIs(owner.folder_chooser.view, view)
            self.assertTrue(self.app.routes.system_back())
            self.assertIs(owner.file_action_view, naming)
            self.assertTrue(contains(self.app.body, naming))
            self.assertTrue(browser.closed)
            self.assertEqual(name.value, 'Retained title.md')
            await choose.on_press()
            owner.folder_chooser.view.cancel.on_press()
            self.assertTrue(contains(self.app.body, owner.view))
            self.assertEqual(owner.sidebar.side, 'files')
            self.assertFalse(list(self.vault.rglob('Retained title.md')))

            owner.selected_path = 'Vault/Projects/Plan.MD'
            await owner.new_card.on_press()
            naming = owner.file_action_view
            next(child for child in naming.children if isinstance(child, toga.TextInput)).value = 'Direct note'
            create = next(child for child in naming.children if isinstance(child, toga.Button) and child.text == 'Create document')
            await create.on_press()
            self.assertTrue((self.vault / 'Projects/Direct note.md').is_file())
            self.assertEqual(owner.path, 'Vault/Projects/Direct note.md')
            self.assertIsNone(owner.folder_chooser)

        self.run_async(exercise())

    def test_late_folder_reads_cannot_replace_a_newer_location_or_retired_move(self):
        from services.documents.authoring.document_dialogs import DocumentTypeDialog

        async def exercise():
            (self.vault / 'Later' / 'Child').mkdir(parents=True)
            (self.vault / 'Empty').mkdir()
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.sidebar.show('files')
            original = file_operations.LibraryFolderProvider.list
            entered, release = Event(), Event()

            def slow(projection, path, *, cancelled):
                if path == 'Later':
                    entered.set()
                    release.wait(5)
                # Simulate a backend that has already produced a result as it is cancelled.
                return original(projection, path)

            with patch.object(owner.sidebar, 'choose_action', AsyncMock(return_value='move')) as action:
                await owner.file_actions('Vault/Projects')
                self.assertIsInstance(action.await_args.args[0], DocumentTypeDialog)
            chooser = owner.folder_chooser
            view, browser = chooser.view, chooser.browser
            self.assertFalse(view.primary.enabled)
            self.assertNotIn('Projects', {entry.label for entry in browser.entries})
            for retire in (False, True):
                entered.clear()
                release.clear()
                with patch.object(file_operations.LibraryFolderProvider, 'list', slow):
                    pending = asyncio.create_task(browser.on_open_folder({'path': 'Later'}))
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                        await browser.on_open_folder({'path': 'Empty'})
                        self.assertTrue(view.primary.enabled)
                        self.assertIn('Links are not rewritten.', view.status.value)
                        if retire:
                            view.cancel.on_press()
                    finally:
                        release.set()
                        await pending
                if not retire:
                    self.assertEqual(view.location.text, 'Empty')
                    self.assertFalse(browser.entries)
            self.assertIsNone(owner.folder_chooser)
            self.assertTrue(browser.closed)
            self.assertEqual(owner.sidebar.side, 'files')
            self.assertTrue((self.vault / 'Projects' / 'Plan.MD').exists())

        self.run_async(exercise())

    async def search_library(self, *, provider=None):
        for index in range(12):
            (self.vault / f'Match {index:02}.md').write_text(f'# Original {index}\n\nMatch fixture\n')
        owner = await open_library_session(self.app, provider or self.provider, 'Vault', 'files')
        owner.reflow(390)
        owner.sidebar.show_sidebar()
        owner.select_panel_tab('Search')
        owner.search_mode.value = 'Search within Documents'
        owner.search.value = 'Match'
        await owner.search_task
        return owner

    async def activate_search_note(self, owner, index):
        path = f'Vault/Match {index:02}.md'
        button = next(button for row in owner.rows.children for button in getattr(row, 'children', ())
                      if getattr(button, 'tree_path', None) == path)
        await button.on_press()
        return path

    async def search_back(self):
        self.assertTrue(self.app.routes.system_back())
        task = self.app.routes.back_task
        self.assertIsNotNone(task)
        return await task

    def test_search_save_and_return_keeps_live_results_selection_and_scroll(self):
        from dataclasses import replace
        async def exercise():
            owner = await self.search_library()
            query, rows = owner.search, owner.rows
            paths = [row['path'] for row in owner.search_rows]
            position = 240
            def read_position():
                return position
            def set_position(value):
                nonlocal position
                position = value
            clear = rows.clear
            def reset_scroll():
                set_position(0)  # Native recycler resets its offset on replacement.
                clear()
            with patch.object(owner, 'host', replace(owner.host, confirm=AsyncMock(return_value='save'))), \
                    patch.object(owner, 'search_position', side_effect=read_position), \
                    patch.object(owner, 'restore_search_position', side_effect=set_position), \
                    patch.object(rows, 'clear', side_effect=reset_scroll):
                path = await self.activate_search_note(owner, 8)
                self.assertEqual(owner.path, path)
                self.assertTrue(await owner.open_editor())
                editor = owner.embedded
                self.assertTrue(await editor.choose_mode(False))
                editor.source.value = '# Saved from search\n\nMatch fixture\n'
                position = 0  # Drawer detachment can reset the old viewport.
                (self.vault / 'Match 12.md').write_text('# Added after opening\n\nMatch fixture\n')
                self.assertTrue(await self.search_back())
                await owner.search_task
            self.assertTrue(editor.closed)
            self.assertTrue(editor.resource.closed)
            self.assertIsNone(owner.path)
            self.assertFalse(owner.session.dirty)
            self.assertEqual((self.root / path).read_text(), '# Saved from search\n\nMatch fixture\n')
            self.assertIs(owner.search, query)
            self.assertIs(owner.rows, rows)
            self.assertEqual([row['path'] for row in owner.search_rows], paths + ['Vault/Match 12.md'])
            self.assertEqual((owner.sidebar.side, owner.panel_tab, owner.selected_path, position),
                             ('files', 'Search', path, 240))
        self.run_async(exercise())

    def test_search_return_cancel_failed_save_and_failed_open_retain_draft(self):
        from dataclasses import replace
        async def exercise():
            owner = await self.search_library()
            path = await self.activate_search_note(owner, 8)
            self.assertTrue(await owner.open_editor())
            editor = owner.embedded
            editor.changed('# Unsaved draft')
            with patch.object(owner, 'host', replace(owner.host, confirm=AsyncMock(return_value='cancel'))):
                self.assertFalse(await self.search_back())
            with patch.object(owner, 'host', replace(owner.host, confirm=AsyncMock(return_value='save'))), \
                    patch.object(editor.resource, 'save', side_effect=OSError('Save failed')):
                self.assertFalse(await self.search_back())
                self.assertEqual(owner.notice.text, 'Save failed')
            with patch.object(owner, 'host', replace(owner.host, confirm=AsyncMock(return_value='discard'))):
                self.assertFalse(await owner.open_note('Vault/Missing.md'))
                self.assertIs(owner.embedded, editor)
                self.assertEqual((owner.path, owner.sidebar.side, editor.text), (path, None, '# Unsaved draft'))
                self.assertTrue(editor.dirty)
                self.assertTrue(await self.search_back())
            self.assertTrue(editor.closed)
            self.assertEqual((self.root / path).read_text(), '# Original 8\n\nMatch fixture\n')
            self.assertEqual(owner.sidebar.side, 'files')
        self.run_async(exercise())

    def test_read_only_search_return_and_late_load_are_scoped_to_the_note(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from commonUtils.runtime.resources.provider import ResourceCapabilities
        class ReadOnly(LocalFiles):
            capabilities = ResourceCapabilities()

        async def exercise():
            owner = await self.search_library(provider=ReadOnly(self.root))
            first = await self.activate_search_note(owner, 3)
            base, marker = owner.base, owner.document._load_marker
            self.assertFalse(await owner.open_editor())
            self.assertTrue(await self.search_back())
            self.assertIsNone(owner.path)
            self.assertEqual(owner.selected_path, first)
            second = await self.activate_search_note(owner, 4)
            with patch.object(owner.web, 'evaluate_javascript', new=AsyncMock(return_value='logistics-note:' + marker)), \
                    patch.object(owner.page_search, 'loaded') as loaded:
                owner.page_loaded(url=base)
                await owner.document.verify_page_load(base, marker)
                loaded.assert_not_called()
            self.assertEqual(owner.path, second)
            self.assertTrue(await self.search_back())
            self.assertEqual((owner.selected_path, owner.search.value), (second, 'Match'))
        self.run_async(exercise())

    def test_new_open_invalidates_an_older_confirmation_before_it_can_save_or_publish(self):
        from dataclasses import replace
        async def exercise():
            owner = await self.search_library()
            await self.activate_search_note(owner, 3)
            self.assertTrue(await owner.open_editor())
            editor = owner.embedded
            editor.changed('# Unsaved draft')
            entered, release = asyncio.Event(), asyncio.Event()
            async def confirm():
                if entered.is_set():
                    return 'cancel'
                entered.set()
                await release.wait()
                return 'save'
            owner.host = replace(owner.host, confirm=confirm)
            pending = asyncio.create_task(owner.open_note('Vault/Match 04.md'))
            await asyncio.wait_for(entered.wait(), 2)
            try:
                self.assertFalse(await owner.open_note('Vault/Match 05.md'))
            finally:
                release.set()
            self.assertFalse(await pending)
            self.assertIs(owner.embedded, editor)
            self.assertEqual(owner.path, 'Vault/Match 03.md')
            self.assertTrue(editor.dirty)
            self.assertIn('Original 3', (self.vault / 'Match 03.md').read_text())
        self.run_async(exercise())

    def test_outgoing_tab_is_ready_while_backlinks_are_loading(self):
        from features.notes_library.links.connections import connections
        started, release = Event(), Event()
        def slow(*args, **kwargs):
            started.set()
            release.wait(5)
            return connections(*args, **kwargs)
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'documents')
            await owner.open_note('Vault/Home.md')
            try:
                with patch('features.notes_library.links.connections.connections', side_effect=slow):
                    task = self.app.loop.create_task(owner.show_links())
                    self.assertTrue(await asyncio.to_thread(started.wait, 2), 'Backlink worker did not start')
                    self.assertEqual(owner.links_tab, 'outgoing')
                    self.assertIs(owner.links_scroll.content, owner.link_rows)
                    self.assertTrue(owner.link_rows.children[0].text.startswith('Outgoing links ('))
                    owner.select_links_tab('incoming')
                    self.assertIs(owner.links_scroll.content, owner.backlink_rows)
                    self.assertEqual(owner.backlink_rows.children[0].text, 'Finding backlinks…')
                    release.set()
                    await asyncio.wait_for(task, 3)
                    self.assertTrue(owner.backlink_rows.children[0].text.startswith('Backlinks ('))
            finally:
                release.set()
                owner.dispose()
        self.run_async(exercise())

    def test_filename_search_default_and_tabs_retain_independent_rows(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertEqual(owner.search_mode.value, 'Search in File Names')
            files, files_scroll = owner.rows, owner.rows_scroll
            original = tuple(files.children)
            with patch.object(owner.library, 'read_text', side_effect=AssertionError('Filename search read content')):
                owner.search.value = 'Plan'
                await owner.search_task
            search, search_scroll = owner.rows, owner.rows_scroll
            self.assertIsNot(search, files)
            self.assertIsNot(search_scroll, files_scroll)
            results = tuple(search.children)
            self.assertTrue(results)
            self.assertEqual(tuple(files.children), original)
            owner.select_panel_tab('Files')
            self.assertIs(owner.rows, files)
            self.assertEqual(tuple(owner.rows.children), original)
            owner.select_panel_tab('Search')
            self.assertIs(owner.rows, search)
            self.assertEqual(tuple(owner.rows.children), results)
            owner.dispose()
            self.assertFalse(files.children)
            self.assertFalse(search.children)
        self.run_async(exercise())

    def test_cooperative_search_render_does_not_expose_partial_row_replacement(self):
        (self.vault / 'First.md').write_text('First')
        (self.vault / 'Second.md').write_text('Second')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            files = tuple(owner.rows.children)
            owner.search.value = 'Plan'
            await owner.search_task
            before = tuple(owner.rows.children)
            owner.search_rows = [row for row in owner.folders[owner.root]
                                 if row['name'] in ('First.md', 'Second.md')]
            observed = [before]
            for _ in owner.tree_updates():
                observed.append(tuple(owner.rows.children))
            after = tuple(owner.rows.children)
            self.assertNotEqual(before, after)
            self.assertTrue(all(rows == before or rows == after for rows in observed))
            self.assertEqual(tuple(owner._row_panels['Files']['rows'].children), files)
            owner.dispose()
        self.run_async(exercise())

    def test_panel_container_surfaces_do_not_request_native_text_color(self):
        from dataclasses import replace
        import toga
        presentation = self.app.presentation
        containers = []
        def paint(widget, **options):
            if isinstance(widget, toga.Box):
                self.assertIsNone(options.get('foreground'))
                containers.append(widget)
            return presentation.surface(widget, **options)
        self.app._presentation = replace(presentation, surface=paint)
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'documents')
            await owner.open_note('Vault/Home.md')
            await owner.open_note('Vault/Projects/Plan.MD')
            owner.update_tree_selection()
            self.assertGreater(len(containers), 1)
            owner.dispose()
        self.run_async(exercise())

    def test_command_group_is_centered_in_the_allocated_panel_width(self):
        from travertino.layout import Viewport
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            commands = [child for child in owner.panel_actions.children if isinstance(child, toga.Button)]
            for width in (264, 320, 600):
                owner.tree.style.layout(Viewport(width=width, height=700))
                left = commands[0].layout.absolute_content_left
                right = commands[-1].layout.absolute_content_right
                center = owner.tree.layout.absolute_content_left + owner.tree.layout.content_width / 2
                self.assertAlmostEqual((left + right) / 2, center, delta=1)
            owner.dispose()
        self.run_async(exercise())

    def test_centered_commands_collapse_without_changing_document(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Projects/Plan.MD')
            owner.sidebar.show_sidebar()
            self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
            self.assertEqual(owner.panel_tab, 'Files')
            await owner.toggle_folder('Vault/Projects')
            collapse = next(button for button in owner.panel_actions.children
                            if getattr(button, 'accessible_name', '') == 'Collapse all folders')
            collapse.on_press()
            self.assertEqual(owner.expanded, {owner.root})
            self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
            self.assertFalse(hasattr(owner, 'panel_menu'))
            self.assertFalse(hasattr(owner, 'panel_footer'))
            self.assertEqual(owner.files_content.children, [owner.panel_actions, owner.rows_scroll])
            self.assertEqual(owner.panel_actions.style.justify_content, 'center')
            self.assertEqual(sum(hasattr(child, 'on_press') for child in owner.panel_actions.children), 4)
            # Once everything is collapsed the same button offers Expand all,
            # with the graph command immediately to its right.
            self.assertEqual(collapse.control_icon, 'expand')
            self.assertEqual(collapse.accessible_name, 'Expand all folders')
            commands = list(owner.panel_actions.children)
            self.assertIs(commands[commands.index(collapse) + 1], owner.neural_view_button)
            collapse.on_press()
            await owner.expand_task
            self.assertIn('Vault/Projects', owner.expanded)
            self.assertEqual(collapse.control_icon, 'collapse')
            self.assertEqual(collapse.accessible_name, 'Collapse all folders')
            collapse.on_press()
            self.assertEqual(collapse.control_icon, 'expand')
            owner.dispose()
            collapse.on_press()
            self.assertEqual(owner.expanded, set())
        self.run_async(exercise())

    def test_menu_result_from_removed_library_visit_cannot_reopen_a_form(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.sidebar.show_sidebar()
            entered, answer = asyncio.Event(), self.app.loop.create_future()
            async def dialog(choice):
                entered.set()
                return await answer
            with patch.object(self.app.main_window, 'dialog', new=dialog):
                pending = asyncio.create_task(owner.file_actions('Vault/Home.md'))
                await entered.wait()
                replacement = toga.Label('Another Files screen')
                self.app.routes.show(replacement, destination='files', root=True)
                answer.set_result('move')
                await pending
            self.assertIsNone(owner.file_action_view)
            self.assertIs(self.app.routes.body().children[0], replacement)
        self.run_async(exercise())

    def test_late_delete_confirmation_after_navigation_or_new_menu_cannot_delete(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for change in ('leave-library', 'new-form', 'different-document'):
                owner.present()
                entered, answer = asyncio.Event(), self.app.loop.create_future()
                async def dialog(choice):
                    entered.set()
                    return await answer
                with self.subTest(change=change), patch.object(self.app.main_window, 'dialog', new=dialog):
                    pending = asyncio.create_task(owner.delete_entry('Vault/Projects/Plan.MD'))
                    await entered.wait()
                    if change == 'leave-library':
                        self.app.routes.show(toga.Label('Another Files screen'), destination='files', root=True)
                    elif change == 'new-form':
                        owner.manage_entry(folder=True)
                    else:
                        await owner.open_note('Vault/Home.md')
                    answer.set_result(True)
                    await pending
                    self.assertTrue((self.vault / 'Projects/Plan.MD').exists())
                    self.assertFalse(owner.file_command_busy)
        self.run_async(exercise())

    def test_returning_to_library_retires_form_callbacks_in_same_destination(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.copy_entry_form('Vault/Home.md')
            form = owner.file_action_view
            next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Retired copy.md'
            owner.present()
            self.assertIsNone(owner.file_action_view)
            next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Cancel').on_press()
            await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Copy').on_press()
            self.assertFalse((self.vault / 'Retired copy.md').exists())
            self.assertIsNone(owner.file_action_view)
        self.run_async(exercise())

    def test_file_form_back_respects_route_guard(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.manage_entry(folder=True)
            form = owner.file_action_view
            with patch.object(self.app.routes, 'guard', return_value=False):
                self.assertTrue(self.app.routes.back())
            self.assertIs(owner.file_action_view, form)
            owner.return_from_file_action()
        self.run_async(exercise())

    def test_file_action_callbacks_cannot_change_files_or_destination_after_switching_tabs(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.copy_entry_form('Vault/Home.md')
            form = owner.file_action_view
            next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Hidden copy.md'
            self.app.routes.return_to('home')
            next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Cancel').on_press()
            await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Copy').on_press()
            self.assertEqual(self.app.native_host.state.destination, 'home')
            self.assertFalse((self.vault / 'Hidden copy.md').exists())
        self.run_async(exercise())

    def test_successful_copy_returns_to_files_and_wide_cancel_keeps_files_pinned(self):
        from dataclasses import replace
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            owner.sidebar.show_sidebar()
            owner.copy_entry_form('Vault/Home.md')
            form = owner.file_action_view
            next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Copy.md'
            await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Copy').on_press()
            self.assertEqual(owner.sidebar.side, 'files')
            self.assertEqual(owner.path, 'Vault/Home.md')
            self.assertTrue((self.vault / 'Copy.md').exists())
            # Reflow prefers the actual article allocation over the host's
            # fallback width. Simulate the wide allocation as well as its host.
            with patch.object(owner, 'host', replace(owner.host, content_width=lambda destination: 1100)), \
                    patch('features.notes_library.browser.mobile.browser.allocated_width', return_value=1100):
                owner.reflow(1100)
                self.assertTrue(owner.sidebar.expanded)
                owner.manage_entry(folder=True)
                self.assertTrue(self.app.routes.system_back())
                self.assertTrue(owner.sidebar.expanded)
                self.assertIsNone(owner.sidebar.side)
                self.assertIn(owner.tree, owner.sidebar.view.children)
                self.assertEqual(owner.path, 'Vault/Home.md')
        self.run_async(exercise())

    def test_superseded_file_menu_cannot_replace_or_cancel_newer_form(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for stale_result in ('move', 'cancel'):
                owner.sidebar.show_sidebar()
                answers = []
                shown = asyncio.Event()
                async def dialog(choice):
                    answer = self.app.loop.create_future()
                    answers.append(answer)
                    shown.set()
                    return await answer
                with patch.object(self.app.main_window, 'dialog', new=dialog):
                    first = asyncio.create_task(owner.file_actions('Vault/Home.md'))
                    await asyncio.wait_for(shown.wait(), 5)
                    shown.clear()
                    request = owner.file_action_request
                    second = asyncio.create_task(owner.file_actions('Vault/Projects/Plan.MD'))
                    async with asyncio.timeout(5):
                        while owner.file_action_request == request:
                            await asyncio.sleep(.01)
                    self.assertFalse(shown.is_set())
                    answers[0].set_result(stale_result)
                    await first
                    self.assertIsNone(getattr(owner, 'file_action_view', None))
                    await asyncio.wait_for(shown.wait(), 5)
                    answers[1].set_result('rename')
                    await second
                    form = owner.file_action_view
                self.assertEqual(owner.selected_path, 'Vault/Projects/Plan.MD')
                self.assertEqual(form.content.children[2].value, 'Plan.MD')
                owner.return_from_file_action()
        self.run_async(exercise())

    def test_old_file_form_cancel_and_submit_cannot_affect_replacement(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for action in ('move', 'copy'):
                owner.selected_path = 'Vault/Home.md'
                if action == 'move':
                    owner.manage_entry(move=True)
                else:
                    owner.copy_entry_form('Vault/Home.md')
                old_view = owner.file_action_view
                form = old_view.content if isinstance(old_view, toga.ScrollContainer) else old_view
                next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Stale.md'
                submit = next(child for child in form.children if isinstance(child, toga.Button)
                              and child.text in ('Rename', 'Copy'))
                cancel = next(child for child in form.children if isinstance(child, toga.Button)
                              and child.text == 'Cancel')
                owner.manage_entry(folder=True)
                current = owner.file_action_view
                cancel.on_press()
                await submit.on_press()
                self.assertIs(owner.file_action_view, current)
                self.assertTrue((self.vault / 'Home.md').exists())
                self.assertFalse((self.vault / 'Stale.md').exists())
                owner.return_from_file_action()
        self.run_async(exercise())

    def test_file_action_menu_cancel_keeps_the_original_drawer(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            owner.sidebar.show_sidebar()
            history = list(owner.history)
            drawer = owner.sidebar.overlay
            async def dismiss(dialog):
                self.assertIs(owner.sidebar.overlay, drawer)
                self.assertEqual(owner.sidebar.retiring, [])
                return 'cancel'
            with patch.object(self.app.main_window, 'dialog', new=dismiss):
                await owner.file_actions('Vault/Projects/Plan.MD')
            self.assertEqual(owner.sidebar.side, 'files')
            self.assertIs(owner.sidebar.overlay, drawer)
            self.assertEqual(owner.path, 'Vault/Home.md')
            self.assertEqual(owner.history, history)
        self.run_async(exercise())

    def test_file_action_form_cancel_and_android_back_restore_files_without_retracing_document(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for loaded in (False, True):
                if loaded:
                    await owner.open_note('Vault/Home.md')
                for action in ('move', 'copy'):
                    for dismiss in ('cancel', 'system-back', 'toolbar-back'):
                        with self.subTest(loaded=loaded, action=action, dismiss=dismiss):
                            owner.sidebar.show_sidebar()
                            history = list(owner.history)
                            async def choose(dialog):
                                return action
                            with patch.object(self.app.main_window, 'dialog', new=choose):
                                await owner.file_actions('Vault/Projects/Plan.MD')
                            self.assertIsNone(owner.sidebar.side)
                            view = owner.file_action_view
                            if dismiss == 'cancel':
                                if action == 'move':
                                    view.cancel.on_press()
                                else:
                                    next(child for child in view.children if isinstance(child, toga.Button)
                                         and child.text == 'Cancel').on_press()
                            elif dismiss == 'system-back':
                                self.assertTrue(self.app.routes.system_back())
                            else:
                                self.assertTrue(self.app.routes.back())
                            self.assertIsNone(owner.file_action_view)
                            self.assertEqual(owner.sidebar.side, 'files')
                            self.assertEqual(owner.history, history)
                            self.assertEqual(owner.path, 'Vault/Home.md' if loaded else None)
        self.run_async(exercise())

    def test_file_form_back_keeps_document_origin_and_waits_for_running_mutation(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            owner.sidebar.show_detail()
            owner.selected_path = owner.path
            owner.manage_entry(move=True)
            form = owner.file_action_view
            owner.file_command_busy = True
            self.assertTrue(self.app.routes.system_back())
            self.assertIs(owner.file_action_view, form)
            owner.file_command_busy = False
            self.assertTrue(self.app.routes.system_back())
            self.assertIsNone(owner.file_action_view)
            self.assertIsNone(owner.sidebar.side)
            self.assertEqual(owner.path, 'Vault/Home.md')
        self.run_async(exercise())

    def test_copy_and_delete_refresh_an_active_search(self):
        import toga
        from dataclasses import replace
        from unittest.mock import Mock
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.search_mode.value = 'Search in File Names'
            owner.search.value = 'Plan'
            await owner.search_task
            show = Mock()
            with patch.object(owner, 'host', replace(owner.host, show_view=show)):
                owner.copy_entry_form('Vault/Projects/Plan.MD')
                form = show.call_args.args[0]
                next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Projects/Plan copy.MD'
                await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Copy').on_press()
            await owner.search_task
            self.assertEqual({row['path'] for row in owner.search_rows},
                             {'Vault/Projects/Plan.MD', 'Vault/Projects/Plan copy.MD'})
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                await owner.delete_entry('Vault/Projects/Plan.MD')
            self.assertNotIn('Vault/Projects/Plan.MD', [row['path'] for row in owner.search_rows])
            await owner.search_task
            self.assertEqual([row['path'] for row in owner.search_rows], ['Vault/Projects/Plan copy.MD'])
        self.run_async(exercise())

    def test_deleting_other_note_preserves_current_duplicate_history_entry(self):
        (self.vault / 'Remove.md').write_text('# Remove')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for path in ('Vault/Home.md', 'Vault/Remove.md', 'Vault/Home.md', 'Vault/Projects/Plan.MD'):
                await owner.open_note(path)
            await owner.navigate_history(-1)
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                await owner.delete_entry('Vault/Remove.md')
            self.assertEqual(owner.history, ['Vault/Home.md', 'Vault/Home.md', 'Vault/Projects/Plan.MD'])
            self.assertEqual(owner.history_index, 1)
            await owner.navigate_history(1)
            self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
        self.run_async(exercise())

    def test_selected_unopened_folders_are_creation_parents_in_tree_and_search(self):
        import toga
        from dataclasses import replace
        from unittest.mock import Mock
        (self.vault / 'Projects/Deep').mkdir()
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertNotIn('Vault/Projects', owner.folders)
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value='cancel')):
                await owner.file_actions('Vault/Projects')
            self.assertEqual(owner.selected_parent(), 'Vault/Projects')
            owner.search.value = 'Deep'
            await owner.search_task
            self.assertNotIn('Vault/Projects/Deep', owner.folders)
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value='cancel')):
                await owner.file_actions('Vault/Projects/Deep')
            self.assertEqual(owner.selected_parent(), 'Vault/Projects/Deep')
            show = Mock()
            with patch.object(owner, 'host', replace(owner.host, show_view=show)):
                owner.manage_entry(folder=True)
                form = show.call_args.args[0].content
                next(child for child in form.children if isinstance(child, toga.TextInput)).value = 'Child'
                await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Create folder').on_press()
            self.assertTrue((self.vault / 'Projects/Deep/Child').is_dir())
            self.assertFalse((self.vault / 'Projects/Child').exists())
        self.run_async(exercise())

    def test_tabs_mount_only_the_selected_content_and_preserve_search(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            pane_children = tuple(owner.tree.children)
            self.assertEqual(owner.panel_body.children, [owner.files_content])
            self.assertIsNone(owner.calendar_scroll.parent)
            self.assertEqual(owner.panel_tabs['Files'].style.font_weight, 'bold')
            self.assertEqual({button.style.font_size for button in owner.panel_tabs.values()},
                             {13})
            self.assertEqual(owner.panel_tabs['Files']._impl._surface_roles[:2], ('transparent', 'accent'))
            self.assertEqual(owner.panel_tabs['Calendar']._impl._surface_roles[:2], ('transparent', 'muted'))
            owner.search.value = 'Plan'
            await owner.search_task
            self.assertEqual(owner.panel_tab, 'Search')
            self.assertEqual(tuple(owner.tree.children), pane_children)
            self.assertIs(owner.search.parent, owner.search_content)
            self.assertIsNone(owner.search_mode.parent)
            self.assertIs(owner.rows_scroll.parent, owner.search_content)
            self.assertIsNone(owner.files_content.parent)
            owner.select_panel_tab('Calendar')
            self.assertEqual(tuple(owner.tree.children), pane_children)
            self.assertEqual(owner.panel_body.children, [owner.calendar_scroll])
            self.assertIsNone(owner.files_content.parent)
            self.assertEqual(owner.panel_tabs['Calendar'].style.font_weight, 'bold')
            self.assertEqual(owner.panel_tabs['Calendar']._impl._surface_roles[:2], ('transparent', 'accent'))
            self.assertEqual(owner.panel_tabs['Files']._impl._surface_roles[:2], ('transparent', 'muted'))
            await owner.calendar_task
            owner.select_panel_tab('Files')
            self.assertEqual(tuple(owner.tree.children), pane_children)
            self.assertEqual(owner.panel_body.children, [owner.files_content])
            self.assertIsNone(owner.calendar_scroll.parent)
            self.assertEqual(owner.search.value, 'Plan')
            self.assertIs(owner.rows_scroll.parent, owner.files_content)
            self.assertEqual({child.tree_path for row in owner.rows.children for child in row.children
                              if hasattr(child, 'tree_path')},
                             {'Vault/Projects', 'Vault/attachment.txt', 'Vault/Home.md'})
            self.assertIs(owner.panel_actions.parent, owner.files_content)
            owner.select_panel_tab('invalid')
            self.assertEqual(owner.panel_body.children, [owner.files_content])
        self.run_async(exercise())

    def test_calendar_pauses_search_and_search_tab_resumes_the_current_query(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            entered, release = asyncio.Event(), asyncio.Event()
            async def scan(*args):
                entered.set()
                await release.wait()
            with patch.object(owner, 'run_search', side_effect=scan) as run:
                owner.search.value = 'Home'
                pending = owner.search_task
                await entered.wait()
                owner.select_panel_tab('Calendar')
                await asyncio.wait_for(asyncio.gather(pending, return_exceptions=True), .5)
                self.assertTrue(pending.cancelled())
                self.assertIsNone(owner.search_task)
                with patch.object(owner, 'tree_updates', side_effect=AssertionError('Hidden files must not render')):
                    owner.render_tree()
                    owner.search.value = 'Plan'
                    self.assertIsNone(owner.search_task)
                owner.select_panel_tab('Files')
                await asyncio.sleep(0)
                self.assertEqual(run.await_count, 1)
                self.assertIsNone(owner.search_task)
                owner.select_panel_tab('Search')
                await asyncio.sleep(0)
                self.assertEqual(run.await_count, 2)
                self.assertEqual(run.await_args.args[0], 'Plan')
                release.set()
                await owner.search_task
                await owner.calendar_task
        self.run_async(exercise())

    def test_folder_icon_and_wider_disclosure_toggle_without_opening_landing_note(self):
        (self.vault / 'Projects' / 'Projects.md').write_text('# Projects')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            row = next(row for row in owner.rows.children
                       if any(getattr(child, 'tree_path', None) == 'Vault/Projects'
                              for child in row.children))
            icon, disclosure, filename = row.children[1:4]
            self.assertEqual((disclosure.style.width, disclosure.style.height), (44, 48))
            self.assertEqual((icon.style.width, icon.style.height), (32, 48))
            with patch.object(owner, 'toggle_folder', new=AsyncMock()) as toggle, \
                    patch.object(owner, 'open_note', new=AsyncMock()) as opened:
                await icon.on_press()
                toggle.assert_awaited_once_with('Vault/Projects')
                opened.assert_not_awaited()
                toggle.reset_mock()
                await disclosure.on_press()
                toggle.assert_awaited_once_with('Vault/Projects')
                opened.assert_not_awaited()
                await filename.on_press()
                opened.assert_awaited_once_with('Vault/Projects/Projects.md')
            owner.dispose()
        self.run_async(exercise())

    def test_row_menus_reserve_a_full_target_separate_from_filename_and_disclosure(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertIs(owner.sidebar.opening_surface, owner.welcome)
            rows = list(owner.rows.children)
            for row in rows:
                button = next((child for child in row.children if hasattr(child, 'tree_path')), None)
                if button is None:
                    continue
                menu = row.children[-1]
                self.assertIsNot(menu, button)
                self.assertEqual((menu.style.width, menu.style.height), (48, 48))
                with patch.object(owner, 'file_actions', new=AsyncMock()) as actions:
                    await menu.on_press()
                    actions.assert_awaited_once_with(button.tree_path)
            self.assertTrue(rows)
        self.run_async(exercise())

    def test_filename_and_icon_can_start_drags_and_ellipsis_keeps_the_actions(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            row = next(row for row in owner.rows.children
                       if any(getattr(button, 'tree_path', None) == 'Vault/Projects' for button in row.children))
            button = next(button for button in row.children if getattr(button, 'tree_path', None) == 'Vault/Projects')
            with patch.object(owner.file_drag, 'bind') as bind:
                owner.bind_file_hold(button, button.tree_path, directory=True)
                bind.assert_called_once_with(button, button.tree_path, target=True)
            with patch.object(owner, 'file_actions', new=AsyncMock()) as actions:
                await row.children[-1].on_press()
                actions.assert_awaited_once_with(button.tree_path)
            icon = button._notes_drag_icon
            with patch.object(owner.file_drag, 'unbind') as unbind:
                owner.release_file_hold(button)
                self.assertEqual([call.args[0] for call in unbind.call_args_list], [button, icon])
            owner.dispose()
        self.run_async(exercise())

    def test_cancelled_row_cleanup_does_not_reuse_a_row_with_detached_file_actions(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            folders = owner.folders
            old_cache = dict(owner._row_cache)
            owner.folders = {owner.root: []}
            updates = owner.tree_updates()
            try:
                with patch.object(owner, 'release_file_hold', wraps=owner.release_file_hold) as release:
                    for _ in updates:
                        if release.called:
                            break
                    self.assertTrue(release.called)
                    button = release.call_args.args[0]
                    key, row = next((key, row) for key, row in old_cache.items() if button in row.children)
                    self.assertNotIn(key, owner._row_cache)
            finally:
                updates.close()
                owner.folders = folders
            owner.render_tree()
            self.assertIsNot(owner._row_cache[key], row)
            updated = owner._row_cache[key]
            button = next(child for child in updated.children if hasattr(child, 'tree_path'))
            with patch.object(owner, 'file_actions', new=AsyncMock()) as actions:
                await updated.children[-1].on_press()
                actions.assert_awaited_once_with(button.tree_path)
        self.run_async(exercise())

    def test_search_without_early_matches_shows_progress_before_completion(self):
        from commonUtils.search.providers import SearchResult
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            entered, release = Event(), Event()
            def scan(*args, **kwargs):
                entered.set()
                if not release.wait(3):
                    raise RuntimeError('Test did not release search')
                return SearchResult([], 1000, True, [])
            with patch.object(file_operations, 'search', side_effect=scan):
                owner.search.value = 'missing'
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    self.assertIs(owner._rows_message.parent, owner.rows)
                    self.assertEqual(owner._rows_message.text, 'Searching…')
                finally:
                    release.set()
                    await owner.search_task
            self.assertEqual(owner._rows_message.text, 'No matching notes or folders.')
        self.run_async(exercise())

    def test_typing_cancels_unfinished_native_result_rendering(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            with patch('commonUtils.ui.native.text_size.native_backend', return_value='toga_android.widgets.box'), \
                    patch('features.notes_library.panels.mobile.tree_browsing.monotonic', side_effect=count()):
                owner.render_tree()
                pending = owner.tree_task
                # Resume after the renderer reaches its first cooperative yield.
                # A wall-clock delay can let this small fixture finish first.
                await asyncio.sleep(0)
                self.assertFalse(pending.done())
                owner.search.value = 'Home'
                await asyncio.gather(pending, return_exceptions=True)
                self.assertTrue(pending.cancelled())
                await owner.search_task
                await owner.tree_task
                self.assertEqual(len(owner.search_rows), 1)
        self.run_async(exercise())

    def test_hidden_or_retired_calendar_callbacks_cannot_restart_work(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.select_panel_tab('Calendar')
            await owner.calendar_task
            owner.select_panel_tab('Files')
            with patch.object(owner, 'render_calendar') as render:
                previous = owner.calendar_task
                owner.refresh_calendar()
                self.assertIs(owner.calendar_task, previous)
                render.assert_not_called()
            owner.dispose()
            with patch.object(owner, 'refresh_calendar') as refresh:
                owner.select_panel_tab('Calendar')
                refresh.assert_not_called()
                self.assertEqual(owner.panel_tab, 'Files')
        self.run_async(exercise())

    def test_native_tree_batches_yield_cancel_and_reuse_rows(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            with patch('commonUtils.ui.native.text_size.native_backend', return_value='toga_android.widgets.box'), \
                    patch('features.notes_library.panels.mobile.tree_browsing.monotonic', side_effect=count()):
                owner.render_tree()
                first = owner.tree_task
                # Resume after the renderer reaches its first cooperative yield.
                # A wall-clock delay can let this small fixture finish first.
                await asyncio.sleep(0)
                self.assertFalse(first.done())
                owner.render_tree()
                await asyncio.gather(first, return_exceptions=True)
                await owner.tree_task
                rows = list(owner.rows.children)
                owner.render_tree()
                await owner.tree_task
                self.assertEqual(owner.rows.children, rows)
                self.assertEqual(set(owner._row_cache.values()), set(rows))
                owner.render_tree()
                pending = owner.tree_task
                owner.dispose()
                await asyncio.gather(pending, return_exceptions=True)
                self.assertTrue(pending.cancelled())
        self.run_async(exercise())

    def test_equal_sized_new_search_publishes_partial_results_before_scan_finishes(self):
        from commonUtils.search.providers import SearchResult
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.search.value = 'Home'
            await owner.search_task
            self.assertEqual(len(owner.search_rows), 1)
            entered, release = Event(), Event()
            published = asyncio.Event()
            original_render = owner.render_tree
            def render(**kwargs):
                if owner.search_rows and owner.search_rows[0]['path'] == 'Vault/Projects/Plan.MD':
                    published.set()
                original_render(**kwargs)
            owner.render_tree = render
            def scan(*args, progress, **kwargs):
                result = SearchResult([dict(path='Vault/Projects/Plan.MD', name='Plan.MD', directory=False)], 1, False, [])
                progress(result)
                entered.set()
                if not release.wait(3):
                    raise RuntimeError('Test did not release search')
                return SearchResult(result.rows, 1, True, [])
            with patch.object(file_operations, 'search', side_effect=scan):
                owner.search.value = 'Plan'
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    await asyncio.wait_for(published.wait(), 1)
                finally:
                    release.set()
                    await owner.search_task
        self.run_async(exercise())

    def test_cached_notes_show_and_click_safely_while_refresh_is_blocked(self):
        from commonUtils.testing.waiting import wait_until

        async def exercise():
            for name in ('Cached A.md', 'Cached B.md'):
                (self.vault / name).write_text('# Cached note')
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await asyncio.to_thread(file_operations.search, owner.library, 'Cached', include_text=False)
            (self.vault / 'Cached A.md').unlink()
            entered, release = Event(), Event()
            list_names = owner.provider.list_names
            def refresh(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise AssertionError('Test did not release the refresh')
                return list_names(*args, **kwargs)

            owner.select_panel_tab('Search')
            with patch.object(owner.provider, 'list_names', refresh), \
                    patch.object(owner, 'open_note', new_callable=AsyncMock, return_value=True) as open_note:
                owner.search.value = 'Cached'
                try:
                    await wait_until(lambda: entered.is_set() and len(owner.search_rows) == 2,
                                     message=lambda: f'Cached notes waited for refresh. Entered={entered.is_set()}, '
                                     f'status={owner.search_status}, results={owner.search_rows}')
                    self.assertTrue(all(row.get('cached') for row in owner.search_rows))
                    self.assertIn('Checking', owner.search_status)
                    await owner.open_selected_note('Vault/Cached A.md')
                    open_note.assert_not_called()
                    self.assertEqual([row['path'] for row in owner.search_rows], ['Vault/Cached B.md'])
                    self.assertIn('no longer available', owner.search_status)
                    await owner.open_selected_note('Vault/Cached B.md')
                    self.assertEqual(open_note.call_args.args[0], 'Vault/Cached B.md')
                    self.assertFalse(owner.search_task.done())
                finally:
                    release.set()
                    await owner.search_task
            self.assertEqual([row['path'] for row in owner.search_rows], ['Vault/Cached B.md'])
            self.assertFalse(owner.search_rows[0].get('cached'))

        self.run_async(exercise())

    def test_search_keeps_discovery_order_when_cached_matches_are_reconciled(self):
        from commonUtils.search.providers import SearchResult
        from commonUtils.testing.waiting import wait_until

        def snapshot(names, *, cached=True):
            return SearchResult([dict(path=f'Vault/{name}.md', directory=False, cached=cached)
                                 for name in names], len(names), not cached, [], cached=cached)

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            stage_two, finish = Event(), Event()

            def scan(*args, progress, **kwargs):
                progress(snapshot(('Zulu', 'Stale', 'Bravo')))
                if not stage_two.wait(5):
                    raise AssertionError('First search batch did not publish')
                progress(snapshot(('Alpha', 'Bravo', 'Stale', 'Zulu')))
                if not finish.wait(5):
                    raise AssertionError('Second search batch did not publish')
                return snapshot(('Alpha', 'Again', 'Bravo', 'Zulu'), cached=False)

            def paths():
                return [row['path'] for row in owner.search_rows]

            owner.select_panel_tab('Search')
            with patch.object(file_operations, 'search', side_effect=scan):
                owner.search.value = 'fixture'
                try:
                    await wait_until(lambda: len(paths()) == 3)
                    self.assertEqual(paths(), ['Vault/Zulu.md', 'Vault/Stale.md', 'Vault/Bravo.md'])
                    stage_two.set()
                    await wait_until(lambda: len(paths()) == 4)
                    self.assertEqual(paths(), ['Vault/Zulu.md', 'Vault/Stale.md', 'Vault/Bravo.md', 'Vault/Alpha.md'])
                finally:
                    stage_two.set()
                    finish.set()
                    await owner.search_task
            self.assertEqual(paths(), ['Vault/Zulu.md', 'Vault/Bravo.md', 'Vault/Alpha.md', 'Vault/Again.md'])

        self.run_async(exercise())

    def test_background_fences_notes_search_and_calendar_until_visible(self):
        from commonUtils.search.providers import SearchResult

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            privacy = self.app.screen_privacy
            owner.sidebar.show_sidebar()
            for panel in ('Search', 'Calendar'):
                with self.subTest(panel=panel):
                    entered, release, retired = Event(), Event(), Event()
                    cancellations = []

                    def scan(*args, cancelled, **kwargs):
                        cancellations.append(cancelled)
                        stale = len(cancellations) == 1
                        if stale:
                            entered.set()
                            if not release.wait(5):
                                raise AssertionError('Test did not release the retired scan')
                            retired.set()
                        path = 'Vault/Home.md' if stale else 'Vault/Projects/Plan.MD'
                        if panel == 'Calendar':
                            return {'2026-11-13': [path]}
                        row = dict(path=path, name=path.rpartition('/')[2], directory=False)
                        if stale:
                            kwargs['progress'](SearchResult([row], 1, False, []))
                        return SearchResult([row], 1, True, [])

                    with patch.object(file_operations, 'search' if panel == 'Search' else 'daily_notes', scan):
                        if panel == 'Search':
                            owner.search.value = 'Plan'
                        else:
                            owner.select_panel_tab('Calendar')
                        try:
                            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                            privacy.conceal()
                            owner.sidebar.show_detail()
                            privacy.reveal()
                            self.assertIsNone(owner.search_task if panel == 'Search' else owner.calendar_task)
                            self.assertTrue(cancellations[0]())
                            owner.sidebar.show_sidebar()
                            resumed = owner.search_task if panel == 'Search' else owner.calendar_task
                            await asyncio.wait_for(resumed, 5)
                        finally:
                            release.set()
                        self.assertTrue(await asyncio.to_thread(retired.wait, 5))
                        await asyncio.sleep(0)
                        if panel == 'Search':
                            self.assertEqual([row['path'] for row in owner.search_rows], ['Vault/Projects/Plan.MD'])
                        else:
                            self.assertEqual(owner.calendar_entries, {'2026-11-13': ['Vault/Projects/Plan.MD']})

        self.run_async(exercise())

    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def test_modal_drawers_have_no_close_button_or_storage_footer(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.sidebar.show_sidebar()
            self.assertTrue(owner.sidebar.overlay.dim)
            self.assertFalse(owner.sidebar.overlay.passthrough_controls)
            self.assertFalse(hasattr(owner, 'panel_metadata'))
            self.assertFalse(hasattr(owner, 'panel_identity'))
            self.assertEqual(owner.links.children[0].text, 'Links')
            self.assertEqual(list(owner.panel_tabs), ['Files', 'Search', 'Calendar', 'Playlist'])
            self.assertTrue(owner.sidebar.overlay.edge_panel)
            owner.sidebar.reflow(296)  # A 320-unit view minus the host inset.
            self.assertEqual(owner.sidebar.policy.sidebar_width, 264)
            owner.sidebar.show_links()
            self.assertTrue(owner.sidebar.overlay.dim)
            owner.sidebar.show_detail()
            self.assertIsNone(owner.sidebar.overlay)
        self.run_async(exercise())

    def test_playlist_names_add_repair_drag_and_remove_through_library_pane(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            panel = owner.playlist_panel
            owner.select_panel_tab('Playlist')
            await panel.loading
            self.assertIn('Create a playlist', panel.notice.text)
            panel.name()
            field, commands = panel.commands.children
            field.value = 'Morning'
            await commands.children[0].on_press()
            self.assertEqual(panel.header.text, 'Morning')
            self.assertIn('actions', panel.notice.text)
            self.assertIs(panel.widget.children[0], panel.toolbar)
            self.assertIs(panel.play_button.parent, panel.toolbar)
            self.assertFalse(panel.commands.children)
            self.assertFalse(hasattr(panel, 'selected_play_button'))

            for path in ('Vault/Home.md', 'Vault/Projects/Plan.MD'):
                with patch.object(owner.sidebar, 'choose_action', new=AsyncMock(return_value=panel.playlist.id)):
                    await panel.add_note(path)
                await panel.reload()
            self.assertIsNone(owner.path)
            self.assertEqual(owner.panel_tab, 'Playlist')
            first, second = panel.playlist.entries
            self.assertEqual(panel.buttons[second.id].text, 'Plan.MD')
            self.assertEqual(panel.notice.text, '')
            self.assertFalse(hasattr(panel, 'spoken'))

            self.assertTrue(panel.drag.start(second.id))
            self.assertTrue(panel.drag.hover(panel.buttons[first.id], first.id, 1, 44))
            self.assertEqual(panel.drop_slot, 0)
            self.assertFalse(panel.drag.hover(panel.buttons[first.id], first.id, 43, 44))
            self.assertIsNone(panel.drop_slot)
            self.assertTrue(panel.drag.drop(first.id))
            self.assertIsNone(panel.drop_slot)
            await asyncio.sleep(0)
            for _ in range(100):
                if panel.playlist.entries[0] == second:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(panel.playlist.entries[0], second)
            with patch.object(panel.speech, 'play') as play:
                owner.reflow(1200)
                await panel.buttons[second.id].on_press()
                self.assertEqual(panel.selected, second.id)
                self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
                self.assertEqual(owner.panel_tab, 'Playlist')
                play.assert_not_called()
                panel.play_button.on_press()
                play.assert_called_once_with(panel.playlist.id, anchor=panel.play_button)
            with patch.object(owner.sidebar, 'choose_action', new=AsyncMock(return_value='down')) as choose:
                await panel.entry_buttons[second.id].on_press()
            menu, window = choose.await_args.args
            self.assertIs(window, owner.view.window)
            self.assertTrue(choose.await_args.kwargs['apple_native'])
            self.assertEqual(menu.title, 'Plan.MD')
            self.assertEqual(menu.message, 'Vault/Projects/Plan.MD')
            self.assertIn(('Move down', 'down', 0), [(action.label, action.id, action.role) for action in menu.actions])
            await panel.reload()
            self.assertEqual(panel.playlist.entries[1], second)

            panel.repair()
            self.assertEqual(owner.panel_tab, 'Files')
            self.assertIs(panel.pick_prompt.parent, owner.files_content)
            owner.select_panel_tab('Search')
            self.assertIs(panel.pick_prompt.parent, owner.search_content)
            await owner.open_selected_note('Vault/Home.md')
            await panel.reload()
            self.assertEqual(panel.playlist.entries[1].id, second.id)
            self.assertEqual(panel.playlist.entries[1].path, 'Vault/Home.md')
            await panel.remove()
            await panel.reload()
            self.assertEqual(panel.playlist.entries, (first,))
            self.assertTrue((self.vault / 'Projects/Plan.MD').exists())
            speech = panel.speech
            panel.suspend_display()
            self.assertEqual(panel.header.text, '')
            self.assertFalse(panel.rows.children)
            self.assertIs(panel.speech, speech)
            self.assertIsNone(panel.reload())
            panel.resume_display()
            await panel.loading
            self.assertEqual([row.text for row in panel.rows.children], ['Morning'])
            owner.dispose()
            self.assertFalse(panel.rows.children)
            self.assertEqual(panel.header.text, '')
        self.run_async(exercise())

    def test_playlist_speech_opens_note_and_document_action_uses_the_same_controls(self):
        from commonUtils.formats.markdown.speech import RenderedRun, prepare_rendered
        from features.reading.tests.mobile.speech.test_markdown_speech import Engine

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            panel = owner.playlist_panel
            owner.select_panel_tab('Playlist')
            await panel.loading
            record = await panel.change('create', 'Listening')
            await panel.change('add', record.id, 'Vault/Projects/Plan.MD')
            await panel.reload()
            panel.open(record.id)
            speech = panel.speech
            speech.prepare_view = AsyncMock(return_value=prepare_rendered([RenderedRun('Nested note', 0)]))
            with patch('features.reading.speech.mobile.view.NativeSpeech', Engine):
                panel.play_button.on_press()
                await speech.work
                self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
                self.assertEqual(speech.state, 'speaking')
                self.assertIsNotNone(speech.snapshot)
                self.assertEqual(panel.notice.text, '')
                with patch.object(speech, 'play') as show, patch.object(owner.speech, 'show') as standalone:
                    owner.show_read_aloud()
                    show.assert_called_once_with(record.id, anchor=owner.speech.button)
                    standalone.assert_not_called()
                    speech.panel.stop_playback()
                    owner.show_read_aloud()
                    standalone.assert_called_once()
        self.run_async(exercise())

    def test_playlist_waits_for_current_native_document_before_mapping_words(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            document = owner.document
            with patch('commonUtils.ui.native.text_size.native_backend', return_value='toga_android.widgets.webview'):
                document._loaded = False
                ready = asyncio.create_task(document.wait_readable('Vault/Home.md', owner.valid))
                await asyncio.sleep(0)
                self.assertFalse(ready.done())
                document.finish_page_load(owner.base)
                self.assertTrue(await ready)
                document._loaded = False
                stale = asyncio.create_task(document.wait_readable('Vault/Home.md', owner.valid))
                await asyncio.sleep(0)
                await owner.open_note('Vault/Projects/Plan.MD')
                self.assertFalse(await stale)
        self.run_async(exercise())

    def test_folder_note_menu_adds_landing_note_only_and_plain_folder_has_no_playlist_action(self):
        (self.vault / 'Projects/Projects.md').write_text('# Projects')
        (self.vault / 'Plain').mkdir()
        (self.vault / 'Plain/Other.md').write_text('# Other')

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            panel = owner.playlist_panel
            owner.select_panel_tab('Playlist')
            await panel.loading
            record = await panel.change('create', 'Folder notes')
            await panel.reload()
            owner.select_panel_tab('Files')
            with patch.object(owner.sidebar, 'choose_action', new=AsyncMock(side_effect=['playlist', record.id])) as choose:
                await owner.file_actions('Vault/Projects')
                self.assertIn('playlist', [action.id for action in choose.call_args_list[0].args[0].actions])
            await panel.reload()
            self.assertEqual([entry.path for entry in panel.playlist.entries], ['Vault/Projects/Projects.md'])
            owner.select_panel_tab('Files')
            with patch.object(owner.sidebar, 'choose_action', new=AsyncMock(return_value='cancel')) as choose:
                await owner.file_actions('Vault/Plain')
                self.assertNotIn('playlist', [action.id for action in choose.call_args.args[0].actions])
        self.run_async(exercise())

    def test_calendar_indexes_nested_names_without_reading_documents(self):
        (self.vault / 'Projects/2026-12-15.md').write_text('Daily note')
        (self.vault / '2026-02-30.md').write_text('Invalid date')
        (self.vault / '.obsidian/2026-12-14.md').write_text('Hidden')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.calendar_month = date(2027, 1, 1)
            with patch.object(owner.library, 'read', side_effect=AssertionError('Calendar read a body')):
                owner.select_panel_tab('Calendar')
                scan = owner.calendar_task
                await scan
            self.assertEqual(owner.calendar_entries, {'2026-12-15': ['Vault/Projects/2026-12-15.md']})
            previous, _, following = owner.calendar_content.children[0].children
            self.assertEqual([(previous.control_icon, previous.accessible_name),
                              (following.control_icon, following.accessible_name)],
                             [('back', 'Previous month'), ('forward', 'Next month')])
            previous.on_press()
            self.assertEqual(owner.calendar_month, date(2026, 12, 1))
            self.assertIs(owner.calendar_task, scan)
            grid = owner.calendar_content.children[1]
            buttons = [button for row in grid.children for button in row.children if hasattr(button, 'daily_date')]
            self.assertEqual(len(buttons), 31)
            daily_note = next(button for button in buttons if button.daily_date == '2026-12-15')
            self.assertEqual(daily_note.text, '15•')
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                await daily_note.on_press()
                dialog.assert_not_awaited()
            self.assertEqual(owner.path, 'Vault/Projects/2026-12-15.md')
        self.run_async(exercise())

    def test_missing_day_requires_confirmation_and_creates_only_in_root(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.select_panel_tab('Calendar')
            await owner.calendar_task
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=False)):
                self.assertFalse(await owner.open_daily_note('2026-10-16'))
            self.assertFalse((self.vault / '2026-10-16.md').exists())
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                self.assertTrue(await owner.open_daily_note('2026-10-16'))
            self.assertEqual(owner.path, 'Vault/2026-10-16.md')
            self.assertTrue((self.vault / '2026-10-16.md').exists())
        self.run_async(exercise())

    def test_duplicate_daily_notes_require_explicit_selection(self):
        (self.vault / '2026-10-15.md').write_text('Root')
        (self.vault / 'Projects/2026-10-15.md').write_text('Nested')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.select_panel_tab('Calendar')
            await owner.calendar_task
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value='Vault/Projects/2026-10-15.md')):
                self.assertTrue(await owner.open_daily_note('2026-10-15'))
            self.assertEqual(owner.path, 'Vault/Projects/2026-10-15.md')
        self.run_async(exercise())

    def test_default_copy_form_keeps_folder_and_extension_and_numbers_conflicts(self):
        import toga
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            for number in (1, 2):
                owner.copy_entry_form('Vault/Projects/Plan.MD')
                form = owner.file_action_view
                self.assertEqual(next(child for child in form.children if isinstance(child, toga.TextInput)).value,
                                 'Projects/Plan - Copy.MD')
                await next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Copy').on_press()
                name = 'Plan - Copy' + (' (2)' if number == 2 else '') + '.MD'
                self.assertEqual((self.vault / 'Projects' / name).read_bytes(),
                                 (self.vault / 'Projects/Plan.MD').read_bytes())
            self.assertEqual(file_operations.copy(owner.library, 'Vault/Projects'), 'Vault/Projects - Copy')
            self.assertTrue((self.vault / 'Projects - Copy/Plan.MD').exists())
        self.run_async(exercise())

    def test_copy_preserves_source_and_refuses_collision_escape_and_recursion(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            file_operations.copy(owner.library, 'Vault/Projects', 'Vault/Backup')
            self.assertEqual((self.vault / 'Backup/Plan.MD').read_bytes(), (self.vault / 'Projects/Plan.MD').read_bytes())
            with self.assertRaises(FileExistsError):
                file_operations.copy(owner.library, 'Vault/Home.md', 'Vault/Backup/Plan.MD')
            for target in ('Elsewhere.md', 'Vault/Projects/Nested'):
                with self.assertRaises(ValueError):
                    file_operations.copy(owner.library, 'Vault/Projects', target)
            self.assertFalse(list(self.vault.rglob('.notes-copy-*')))
            self.assertTrue((self.vault / 'Home.md').exists())
        self.run_async(exercise())

    def test_edit_request_cannot_take_over_a_subsequent_selection(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            entered, release = asyncio.Event(), asyncio.Event()

            async def position():
                if not entered.is_set():
                    entered.set()
                    await release.wait()

            with patch.object(owner, 'remember_position', side_effect=position):
                edit = asyncio.create_task(owner.open_editor())
                await entered.wait()
                try:
                    self.assertTrue(await owner.open_note('Vault/Projects/Plan.MD'))
                finally:
                    release.set()
                self.assertFalse(await edit)
            self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
            self.assertIsNone(owner.embedded)
        self.run_async(exercise())

    def test_moving_open_note_resolves_draft_before_renaming_it(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            await owner.open_editor()
            owner.embedded.changed('# Edited before rename')
            owner.selected_path = owner.path
            owner.manage_entry(move=True)
            form = self.app.body.children[0].content
            name, submit = form.children[2], form.children[4]
            name.value = 'Moved.md'
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value='cancel')):
                await submit.on_press()
            self.assertTrue((self.vault / 'Home.md').exists())
            self.assertTrue(owner.embedded.dirty)
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value='save')):
                await submit.on_press()
            self.assertEqual((self.vault / 'Moved.md').read_text(), '# Edited before rename')
            self.assertEqual(owner.path, 'Vault/Moved.md')
            self.assertIsNone(owner.embedded)
        self.run_async(exercise())

    def test_folder_rename_reopens_landing_note_and_direct_rename_keeps_folder(self):
        (self.vault / 'Projects/Projects.md').write_text('# Landing')

        async def rename(owner, path, target):
            owner.selected_path = path
            self.assertTrue(owner.manage_entry(move=True))
            form = self.app.body.children[0].content
            form.children[2].value = target
            await form.children[4].on_press()

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Projects/Projects.md')
            await rename(owner, 'Vault/Projects', 'Archive')
            self.assertEqual(owner.path, 'Vault/Archive/Archive.md')
            self.assertEqual(owner.history[owner.history_index], owner.path)
            self.assertEqual((self.vault / 'Archive/Archive.md').read_text(), '# Landing')
            self.assertTrue((self.vault / 'Archive/Plan.MD').is_file())
            self.assertFalse((self.vault / 'Archive/Projects.md').exists())
            await rename(owner, owner.path, 'Landing.md')
            self.assertEqual(owner.path, 'Vault/Archive/Landing.md')
            self.assertIsNone(owner.library.folder_page('Vault/Archive'))
            self.assertTrue((self.vault / 'Archive/Landing.md').is_file())

        self.run_async(exercise())

    def test_deleting_another_note_keeps_the_current_draft(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            await owner.open_editor()
            editor = owner.embedded
            editor.changed('# Keep this draft')
            confirm = AsyncMock(return_value=True)
            with patch.object(self.app.main_window, 'dialog', new=confirm):
                await owner.delete_entry('Vault/Projects/Plan.MD')
            self.assertFalse((self.vault / 'Projects/Plan.MD').exists())
            self.assertIs(owner.embedded, editor)
            self.assertTrue(editor.dirty)
            confirm.assert_awaited_once()
        self.run_async(exercise())

    def test_delete_cancel_preserves_files_and_confirm_retires_open_page(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=False)):
                await owner.delete_entry('Vault/Home.md')
            self.assertTrue((self.vault / 'Home.md').exists())
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                await owner.delete_entry('Vault/Home.md')
            self.assertFalse((self.vault / 'Home.md').exists())
            self.assertIsNone(owner.path)
            self.assertFalse(owner.up_button.enabled)
            self.assertNotIn('Vault/Home.md', owner.history)
        self.run_async(exercise())

    def test_cancelled_slow_open_keeps_current_page_and_rejects_late_result(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            entered, release = Event(), Event()
            original = owner.library.read
            def slow(path, **kw):
                entered.set()
                release.wait(3)
                return original(path, **kw)
            with patch.object(owner.library, 'read', side_effect=slow):
                task = asyncio.create_task(owner.open_note('Vault/Projects/Plan.MD'))
                try:
                    for _ in range(100):
                        if entered.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(owner.page_loading.active)
                    self.assertTrue(self.app.routes.system_back())
                    self.assertIn(owner.web, owner.article.children)
                    self.assertFalse(owner.page_loading.active)
                finally:
                    release.set()
                self.assertFalse(await task)
            self.assertEqual(owner.path, 'Vault/Home.md')
            self.assertEqual(owner.history, ['Vault/Home.md'])
        self.run_async(exercise())

    def test_link_progress_distinguishes_finding_from_opening(self):
        async def exercise():
            from copy import deepcopy
            from dataclasses import replace
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            samples = []
            owner.host = replace(owner.host, open_timing=lambda sample: samples.append(deepcopy(sample)))
            found, read = Event(), Event()
            original_link, original_read = owner.library.link, owner.library.read
            def lookup(*args, **kwargs):
                found.wait(3)
                return original_link(*args, **kwargs)
            def load(*args, **kwargs):
                read.wait(3)
                return original_read(*args, **kwargs)
            with patch.object(owner.library, 'link', side_effect=lookup), patch.object(owner.library, 'read', side_effect=load):
                task = asyncio.create_task(owner.open_note('Projects/Plan.MD', resolve_link=True))
                try:
                    for _ in range(100):
                        if getattr(owner, 'page_loading', None) and owner.page_loading.active:
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(owner.page_loading.status.text, 'Finding file…')
                    found.set()
                    for _ in range(100):
                        if owner.page_loading.status.text == 'Reading Plan.MD…':
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(owner.page_loading.status.text, 'Reading Plan.MD…')
                    self.assertEqual(owner.page_loading.filename.text, 'Plan.MD')
                finally:
                    found.set()
                    read.set()
                self.assertTrue(await task)
                self.assertEqual(owner.page_loading.filename.text, '')
                self.assertEqual(owner.page_loading.status.text, '')
                sample = samples[-1]
                self.assertTrue(sample['link'])
                self.assertEqual(sample['cached_folders_at_start'], 0)
                self.assertTrue({'finding', 'found', 'prepared', 'published'} <= sample['stages_ms'].keys())
                self.assertNotIn('Plan.MD', str(samples))
                self.assertNotIn('Vault', str(samples))
        self.run_async(exercise())

    def test_stalled_position_callback_cannot_hold_up_local_open(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            entered, retired = asyncio.Event(), asyncio.Event()
            async def stalled():
                entered.set()
                try:
                    await asyncio.Future()
                finally:
                    retired.set()
            with patch.object(owner, 'remember_position', side_effect=stalled):
                task = asyncio.create_task(owner.open_note('Vault/Home.md'))
                try:
                    await asyncio.wait_for(entered.wait(), timeout=5)
                    # Observe the hung callback's cancellation independently of
                    # subsequent file I/O and rendering on a loaded host.
                    await asyncio.wait_for(retired.wait(), timeout=5)
                    self.assertTrue(await asyncio.wait_for(task, timeout=30))
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        self.run_async(exercise())

    def test_refresh_and_second_tap_during_create_cannot_lose_success(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.select_panel_tab('Calendar')
            await owner.calendar_task
            entered, release = asyncio.Event(), asyncio.Event()
            async def confirm(dialog):
                entered.set()
                await release.wait()
                return True
            with patch.object(self.app.main_window, 'dialog', side_effect=confirm) as dialog:
                task = asyncio.create_task(owner.open_daily_note('2026-10-17'))
                await entered.wait()
                self.assertFalse(await owner.open_daily_note('2026-10-17'))
                self.assertEqual(dialog.call_count, 1)
                release.set()
                original = owner.library.create
                def create(*args, **kw):
                    # Simulate a refresh while a background write is pending.
                    owner.host.loop.call_soon_threadsafe(setattr, owner, 'calendar_entries', None)
                    return original(*args, **kw)
                with patch.object(owner.library, 'create', side_effect=create):
                    self.assertTrue(await task)
            if owner.calendar_task:
                await owner.calendar_task
            self.assertTrue((self.vault / '2026-10-17.md').exists())
            self.assertEqual(owner.path, 'Vault/2026-10-17.md')
        self.run_async(exercise())

    def test_read_only_calendar_can_open_and_file_actions_only_offer_playlists(self):
        (self.vault / '2026-10-15.md').write_text('Existing')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.select_panel_tab('Calendar')
            await owner.calendar_task
            with patch.object(owner.library, 'supports', return_value=False), \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                self.assertFalse(await owner.open_daily_note('2026-10-16'))
                dialog.assert_not_awaited()
                await owner.file_actions('Vault/Home.md')
                dialog.assert_awaited_once()
                self.assertEqual([action.id for action in dialog.call_args.args[0].actions],
                                 ['playlist', 'cancel'])
                with self.assertRaises(PermissionError):
                    file_operations.copy(owner.library, 'Vault/Home.md', 'Vault/Copy.md')
                with self.assertRaises(PermissionError):
                    file_operations.remove(owner.library, 'Vault/Home.md')
            self.assertFalse((self.vault / '2026-10-16.md').exists())
        self.run_async(exercise())

    def test_open_updates_selection_without_rebuilding_native_tree(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            rows = list(owner.rows.children)
            with patch.object(owner, 'render_tree', side_effect=AssertionError('Rebuilt file list')):
                self.assertTrue(await owner.open_note('Vault/Home.md'))
            self.assertEqual(owner.rows.children, rows)
        self.run_async(exercise())

    def test_document_and_filename_scopes_own_inputs_results_and_pagination(self):
        (self.vault / 'Body.md').write_text('Unique phrase in the body')
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            names_input = owner.search
            names_input.value = 'Plan'
            await owner.search_task
            names_rows, names_scroll = owner.rows, owner.rows_scroll
            names_result = list(owner.search_rows)
            owner.shown = 100
            owner.search_scope_buttons['Search within Documents'].on_press()
            self.assertIsNot(owner.search, names_input)
            self.assertEqual(owner.search.value, '')
            self.assertIsNot(owner.rows, names_rows)
            self.assertIsNot(owner.rows_scroll, names_scroll)
            documents_input = owner.search
            documents_input.value = 'Unique phrase'
            await owner.search_task
            self.assertEqual([row['path'] for row in owner.search_rows], ['Vault/Body.md'])
            documents_rows = owner.rows
            owner.shown = 150
            with patch.object(owner, 'run_search', side_effect=AssertionError('Completed scope was rescanned')):
                owner.search_scope_buttons['Search in File Names'].on_press()
                self.assertIs(owner.search, names_input)
                self.assertEqual(owner.search.value, 'Plan')
                self.assertIs(owner.rows, names_rows)
                self.assertIs(owner.rows_scroll, names_scroll)
                self.assertEqual(owner.search_rows, names_result)
                self.assertEqual(owner.shown, 100)
                owner.search_scope_buttons['Search within Documents'].on_press()
                self.assertIs(owner.search, documents_input)
                self.assertEqual(owner.search.value, 'Unique phrase')
                self.assertIs(owner.rows, documents_rows)
                self.assertEqual(owner.shown, 150)
            owner.dispose()
            self.assertEqual(names_input.value, '')
            self.assertEqual(documents_input.value, '')
            self.assertFalse(names_rows.children)
            self.assertFalse(documents_rows.children)
        self.run_async(exercise())

    def test_search_scope_switch_cancels_late_document_results(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.search_mode.value = 'Search within Documents'
            started, release = Event(), Event()
            original = owner.library.read_text
            def slow(*args, **kwargs):
                started.set()
                release.wait(5)
                return original(*args, **kwargs)
            try:
                with patch.object(owner.library, 'read_text', side_effect=slow):
                    owner.search.value = 'late body result'
                    for _ in range(200):
                        if started.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(started.is_set())
                    owner.search_mode.value = 'Search in File Names'
                    owner.search.value = 'Plan'
                    await owner.search_task
                    expected = list(owner.search_rows)
                    release.set()
                    await asyncio.sleep(.1)
                    self.assertEqual(owner.search_rows, expected)
                    self.assertEqual(owner.search.value, 'Plan')
            finally:
                release.set()
                owner.dispose()
        self.run_async(exercise())

    def test_mutation_invalidates_inactive_scope_without_changing_its_query(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            owner.search.value = 'Plan'
            await owner.search_task
            owner.search_mode.value = 'Search within Documents'
            owner.search.value = 'Plan'
            await owner.search_task
            file_operations.copy(owner.library, 'Vault/Projects/Plan.MD', 'Vault/Plan copy.MD')
            owner.refresh_library_indexes()
            await owner.search_task
            owner.search_mode.value = 'Search in File Names'
            self.assertEqual(owner.search.value, 'Plan')
            await owner.search_task
            self.assertEqual({row['path'] for row in owner.search_rows},
                {'Vault/Projects/Plan.MD', 'Vault/Plan copy.MD'})
        self.run_async(exercise())
