"""Hub commands and search must retain the correct draft/session owner."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import asyncio
from unittest.mock import AsyncMock, Mock, patch
from mobile.app.application import LogisticsMobile


def widgets(root):
    yield root
    for child in root.children:
        yield from widgets(child)
    if getattr(root, 'content', None) is not None:
        yield from widgets(root.content)


def labels(root):
    import toga
    return [widget.text for widget in widgets(root) if isinstance(widget, toga.Label)]


def open_documents(content):
    return next(widget for widget in widgets(content) if getattr(widget, '_open_documents', False))


class HubDocumentTests(unittest.TestCase):
    def test_video_close_updates_retained_recent_and_favourite_percentages(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.video.playback.mobile.player import MobileVideo
        from features.video.playback.content import VideoContent
        from mobile.documents.completion import file_target, percentage
        from mobile.hubs.favourites import catalog
        from mobile.documents.workspace import Session

        app = self.app
        hub = app.hub_controller()
        path = app.private_root / 'Episode.mp4'
        path.write_bytes(b'Synthetic video data' * 512)
        provider = LocalFiles(path.parent)
        file_progress = file_target(app, provider, provider.entry(path.name))
        source = dict(type='local', path=str(path))
        app.recent_documents.remember_file(
            Session('', 'file-reference', 'episode', 'video', title=path.name), source)
        catalog(app).remember(source, path.name, dict(kind='video'), favourite=True)

        def badges(section):
            return list(dict.fromkeys(menu.parent.children[0] for menu in widgets(section)
                        if getattr(menu, 'accessible_name', None) == 'File actions for Episode.mp4'))

        async def wait_for_percentage(controls, text):
            async with asyncio.timeout(3):
                while any(control.text != text for control in controls):
                    await asyncio.sleep(.01)

        async def play_and_return():
            with patch('features.video.playback.mobile.player.VideoTransport'):
                player = MobileVideo(app, VideoContent(provider, path.name))
            app.video_player = player
            try:
                await asyncio.to_thread(player.progress.load)
                player.progress.duration = 10000
                await player.flush_progress(player.accept_sample(500))
                home = app.build_home()
                app.show_documents_hub(collection='Recent')
                recent = hub.document_recent_list
                recent_badge, = badges(recent)
                await wait_for_percentage([recent_badge], '5%')
                hub.documents_view = 'Favourites'
                hub.show_document_collection()
                favourites = hub.document_favourites_list
                retained = [*badges(home), recent_badge, *badges(favourites)]
                self.assertEqual(len(retained), 4)
                await wait_for_percentage(retained, '5%')

                player.accept_sample(9800)
                await player.close()
                self.assertEqual(await asyncio.to_thread(percentage, file_progress), 98)
                await wait_for_percentage(retained, '98%')
                self.assertEqual(retained, [*badges(home), *badges(recent), *badges(favourites)])
            finally:
                await player.close()

        app.loop.run_until_complete(play_and_return())

    def test_recent_and_favourite_percentages_are_centered_over_their_menus(self):
        import toga
        from mobile.hubs.favourites import catalog
        from mobile.documents.workspace import Session

        app = self.app
        hub = app.hub_controller()
        path = app.private_root / 'Progress.mp4'
        path.touch()
        source = dict(type='local', path=str(path))
        app.recent_documents.remember_file(
            Session('recent-video', 'provider-session', 'video', 'video', title=path.name, transient=True), source)
        catalog(app).remember(source, path.name, dict(kind='video'), favourite=True)

        with patch('mobile.documents.completion.load_percentage', new=AsyncMock(return_value=35)):
            home = app.build_home()
            app.show_documents_hub(collection='Recent')
            recent = hub.document_recent_list
            app.loop.run_until_complete(asyncio.sleep(0))
            app.show_documents_hub(collection='Favourites')
            favourites = hub.document_favourites_list
            app.loop.run_until_complete(asyncio.sleep(0))

        for section, count in ((home, 2), (recent, 1), (favourites, 1)):
            menus = {widget for widget in widgets(section)
                     if getattr(widget, 'accessible_name', None) == 'File actions for Progress.mp4'}
            self.assertEqual(len(menus), count)
            for menu in menus:
                badge, overflow = menu.parent.children
                self.assertIs(overflow, menu)
                self.assertIsInstance(badge, toga.Label)
                self.assertEqual(badge.text, '35%')
                self.assertEqual(badge.style.width, menu.style.width)
                self.assertEqual(badge.style.text_align, 'center')
                self.assertEqual(badge.style.display, 'pack')
                self.assertLess(badge.style.margin_bottom, 0)

    def test_recent_and_favourite_cards_open_directly_in_split_documents(self):
        from mobile.hubs.favourites import catalog
        from mobile.documents.workspace import Session
        from toga.style.pack import ROW

        app = self.app
        hub = app.hub_controller()
        path = app.private_root / 'Example.txt'
        path.touch()
        source = dict(type='local', path=str(path))
        app.recent_documents.remember_file(
            Session('example', 'provider-session', 'example', 'text', title=path.name, transient=True), source)
        catalog(app).remember(source, path.name, dict(kind='text'), favourite=True)

        with (patch.object(app.adaptive, 'content_width', return_value=900),
              patch.object(hub, 'recent_opener', return_value=AsyncMock()) as recent_opener,
              patch('mobile.hubs.favourites.reopen', new_callable=AsyncMock) as reopen):
            for collection, section in (('Recent', 'document_recent_list'),
                                        ('Favourites', 'document_favourites_list')):
                with self.subTest(collection=collection):
                    app.show_documents_hub(collection=collection)
                    hub.reflow_documents_hub()
                    self.assertEqual(hub._document_collection_body.style.direction, ROW)
                    row = list(widgets(getattr(hub, section)))
                    title = next(widget for widget in row if getattr(widget, 'text', '') == path.name)
                    more = next(widget for widget in row
                                if getattr(widget, 'accessible_name', '') == 'File actions for ' + path.name)
                    self.assertIsNot(title, more)
                    self.assertIsNotNone(more.document_actions)
                    title.on_press()
                    app.loop.run_until_complete(asyncio.sleep(0))
                    self.assertFalse(hub._document_companion.children)
            recent_opener.return_value.assert_awaited_once()
            reopen.assert_awaited_once()
            self.assertEqual(reopen.await_args.args[1]['source'], source)

    def test_replacing_a_hub_section_disposes_its_row_menus(self):
        import toga
        hub = self.app.hub_controller()

        def row_menu(session, **kwargs):
            button = toga.Button('Document actions')
            button.document_actions = Mock()
            return [button]

        def menus(section):
            return [widget.document_actions for widget in widgets(section)
                    if hasattr(widget, 'document_actions')]

        with patch.object(hub, 'document_row_menu', side_effect=row_menu):
            home = hub.build_home()
            hub.build_documents_hub()
            old_home, old_documents = menus(hub._home_recents), menus(hub.document_recent_list)
            self.assertTrue(old_home and old_documents)

            hub.refresh_home_documents()
            hub.refresh_document_list()
            for menu in old_home + old_documents:
                menu.dispose.assert_called_once()
            old_home, old_documents = menus(hub._home_recents), menus(hub.document_recent_list)
            self.assertTrue(old_home and old_documents)

            new_home = hub.build_home()
            hub.build_documents_hub()
            for menu in old_home + old_documents:
                menu.dispose.assert_called_once()
            for menu in menus(new_home) + menus(hub.document_recent_list):
                menu.dispose.assert_not_called()

    def test_document_sections_and_row_actions_stay_flat_in_eink(self):
        import toga
        from mobile.ui import palette
        self.addCleanup(palette.set_eink_enabled, False)
        self.app.editor.value = 'Retain draft status'
        for contrast in (False, True):
            palette.set_eink_enabled(contrast)
            self.app.build_documents_hub()
            for section in (self.app.document_recent_list, self.app.document_saved_list):
                groups = [widget for widget in widgets(section) if getattr(widget, '_document_group', False)]
                self.assertEqual(len(groups), 1 if section is self.app.document_recent_list else 0)
                if not groups:
                    continue
                self.assertFalse(groups[0]._impl._surface_eink_outlined)
                for child in widgets(groups[0]):
                    if child is not groups[0]:
                        self.assertFalse(getattr(child._impl, '_surface_eink_outlined', False))
                        if (isinstance(child, toga.Box) and child.style.height != 1
                                and not getattr(child, '_document_artwork', False)):
                            self.assertEqual(child._impl._surface_roles[0], 'transparent')
            home = self.app.build_home()
            # The featured recent item stays in the leading pane.
            overview = self.app.hub_controller()._home_recents
            self.assertIs(overview.parent, home.content)
            groups = [widget for widget in widgets(overview) if getattr(widget, '_document_group', False)]
            self.assertEqual(len(groups), 1)
            self.assertFalse(groups[0]._impl._surface_eink_outlined)
            self.assertTrue(any(text.partition(' · ')[0] == 'Open' for text in labels(groups[0])))

    def test_empty_document_messages_stay_outside_action_groups(self):
        import toga
        from unittest.mock import patch
        from mobile.ui import palette
        self.addCleanup(palette.set_eink_enabled, False)
        app = self.app
        app.workspace.sessions.clear()
        with patch.object(app, 'recent_items', return_value=[]), \
                patch.object(app.store, 'cached_summaries', return_value=[]), \
                patch.object(app, 'show_library') as show_library:
            for contrast in (False, True):
                palette.set_eink_enabled(contrast)
                for query in ('',):
                    hub = app.build_documents_hub()
                    app.document_search.value = query
                    app.loop.run_until_complete(asyncio.sleep(.35))
                    for section in (app.document_recent_list,):
                        self.assertFalse(any(getattr(widget, '_document_group', False) for widget in widgets(section)))
                        message = section.children[-1]
                        self.assertIsInstance(message, toga.Label)
                        self.assertEqual(message._impl._surface_roles[:2], ('transparent', 'muted'))
                        self.assertFalse(message._impl._surface_eink_outlined)
                        self.assertIn('No matching' if query else 'No ', message.text)
                    self.assertEqual(list(app.document_saved_list.children), [])
                    self.assertFalse(any(getattr(widget, 'text', '') == 'Open Books & Comics library'
                                         for widget in widgets(hub)))
            show_library.assert_not_called()
            home = app.build_home()
            overview = app.hub_controller()._home_recents
            message = next(widget for widget in widgets(overview) if isinstance(widget, toga.Label)
                           and widget.text == 'No recent items.')
            self.assertIs(message.parent, overview)
            groups = [widget for widget in widgets(overview) if getattr(widget, '_document_group', False)]
            self.assertEqual(groups, [])
            self.assertNotIn('Open now', labels(home))

    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.app.documents_view = 'Recent'
        self.app.show_documents(destination='documents')

    def tearDown(self):
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def test_close_updates_retained_home_badge_without_switching_tabs(self):
        app = self.app
        owner = app.editor_view
        app.save_workspace()
        app.show_home()
        self.assertIn('Open', labels(app.routes.roots['home']))
        app.show_documents_hub()
        app.session_closer(owner.session.id)()
        self.assertNotIn(owner.session.id, app.workspace.sessions)
        self.assertFalse(any(text.partition(' · ')[0] == 'Open' for text in labels(app.routes.roots['home'])))
        self.assertFalse(any(getattr(widget, 'session_id', None) == owner.session.id
                             for widget in widgets(app.document_recent_list)))
        self.assertEqual(app.store.open(owner.document.id).text, owner.document.text)

    def test_close_reader_returning_home_removes_open_badge_immediately(self):
        app = self.app
        owner = app.editor_view
        app.save_workspace()
        app.show_home()
        app.session_opener(owner.session.id)()
        app.request_reader_close(owner.session.id)
        self.assertEqual(app.native_host.state.destination, 'home')
        self.assertFalse(app.routes.screens['home'])
        self.assertFalse(any(text.partition(' · ')[0] == 'Open' for text in labels(app.body)))
        self.assertNotIn(owner.session.id, app.workspace.sessions)

    def test_clear_recent_button_preserves_open_and_saved_documents(self):
        import toga
        from mobile.documents.workspace import Session
        app = self.app
        saved = app.store.create('Keep.txt', b'Saved content')
        app.recent_documents.remember(Session('closed', 'managed-text', saved.id, 'text'))
        sessions = dict(app.workspace.sessions)
        app.build_documents_hub()
        button = next(widget for widget in widgets(app.document_recent_list)
                      if isinstance(widget, toga.Button) and widget.text == 'Clear')
        self.assertEqual(button._impl._surface_roles[1], 'accent')
        app.loop.run_until_complete(button.on_press())
        self.assertEqual(app.recent_documents.sessions(), [])
        self.assertEqual(app.workspace.sessions, sessions)
        self.assertEqual(app.store.open(saved.id).text, 'Saved content')
        self.assertIn('Open', labels(app.document_recent_list))
        from mobile.hubs.recent_documents import RecentDocuments
        self.assertEqual(RecentDocuments(app.recent_documents.path.parent).sessions(), [])

        from features.notebooks.documents.mobile.workspace import repository
        from features.notebooks.documents.notebook import Notebook
        repository(app).create(Notebook.new('Saved notebook'))
        app.show_documents_hub(collection='Saved')
        self.assertEqual(app.documents_view, 'Libraries')
        self.assertNotIn('Saved', app.document_view_buttons)
        self.assertIs(app.document_saved_list.parent, app.document_libraries_list)
        self.assertIn('Saved files', labels(app.document_saved_list))
        buttons = {widget.text: widget for widget in widgets(app.document_saved_list)
                   if isinstance(widget, toga.Button)}
        self.assertIn('Saved notebook', buttons)
        app.loop.run_until_complete(buttons[saved.name].on_press())
        self.assertEqual(app.current.id, saved.id)
        self.assertEqual(app.editor.value, 'Saved content')

    def test_locked_cloud_recent_renders_source_and_requests_credentials(self):
        from mobile.documents.workspace import Session
        from unittest.mock import AsyncMock, patch
        app = self.app
        session = Session('live', 'provider-session', 'memory-only', 'markdown', title='Cloud note.md', transient=True)
        app.recent_documents.remember_file(session,
            dict(type='remote', remote='Drive', identity='a' * 64, key='Cloud note.md'))
        recent, summary = app.recent_items()[0]
        row = app.recent_row(recent, summary)
        menu = row.children[0].children[1].document_actions
        show_folder = dict(menu.load_actions())['Show in folder']
        self.assertEqual([glyph for glyph, _ in row.children[0].children[0].leading_icons],
                         ['storage_remote', 'storage_crypt'])
        app.build_documents_hub()
        with patch.object(app, 'require_remote_credentials_async', new_callable=AsyncMock, return_value=False) as unlock:
            app.loop.run_until_complete(app.recent_opener(recent)())
            self.assertNotIn('identity', unlock.await_args.kwargs)
            unlock.reset_mock()
            self.assertFalse(app.loop.run_until_complete(show_folder()))
            self.assertEqual(unlock.await_args.args, ('Drive',))
            self.assertNotIn('identity', unlock.await_args.kwargs)

    def test_recent_hides_deleted_local_reference_but_preserves_history(self):
        from mobile.documents.workspace import Session
        app = self.app
        path = app.private_root / 'Recent.txt'
        path.write_text('original')
        source = dict(type='local', path=str(path))
        app.recent_documents.remember_file(Session('old', 'provider-session', 'old', 'text',
                                                 title=path.name, transient=True), source)
        history = list(app.recent_documents.items)
        self.assertTrue(any(session.provider == 'file-reference' for session, _ in app.recent_items()))
        path.unlink()
        self.assertFalse(any(session.provider == 'file-reference' for session, _ in app.recent_items()))
        # Missing removable storage must not erase history or create an empty file.
        self.assertEqual(app.recent_documents.items, history)
        self.assertFalse(path.exists())
        path.write_text('returned')
        self.assertTrue(any(session.provider == 'file-reference' for session, _ in app.recent_items()))

    def test_recent_deletion_after_render_explains_missing_file(self):
        from mobile.documents.workspace import Session
        from unittest.mock import AsyncMock, patch
        app = self.app
        path = app.private_root / 'Gone.txt'
        path.write_text('original')
        app.recent_documents.remember_file(Session('old', 'provider-session', 'old', 'text',
                                                 title=path.name, transient=True),
                                           dict(type='local', path=str(path)))
        recent = next(session for session, _ in app.recent_items() if session.provider == 'file-reference')
        opener = app.recent_opener(recent)
        path.unlink()
        import toga
        with (patch.object(app.main_window, 'dialog', new_callable=AsyncMock),
              patch('mobile.hubs.screens.toga.InfoDialog', wraps=toga.InfoDialog) as info):
            app.loop.run_until_complete(opener())
        self.assertIn('moved or deleted', info.call_args.args[1])
        self.assertFalse(path.exists())
        self.assertFalse(any(session.provider == 'file-reference' for session, _ in app.recent_items()))

    def test_recent_library_copy_survives_original_deletion_with_icon_only(self):
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        from commonUtils.runtime.resources.documents import LocalDocuments
        from mobile.documents.workspace import Session
        app = self.app
        fixtures = app.private_root / 'fixtures'
        fixtures.mkdir()
        book, _ = make_books(fixtures)
        store = app.reader_manager().catalog.library_store
        record = store.import_book(LocalDocuments(), book)
        session = Session('', 'library', record['id'], record['kind'])
        app.recent_documents.remember(session)
        book.unlink()
        recent, summary = next(item for item in app.recent_items() if item[0].resource == record['id'])
        row = app.recent_row(recent, summary)
        self.assertNotIn('Saved copy on device', labels(row))
        self.assertIn('storage_local', [glyph for glyph, _ in row.document_button.leading_icons])
        self.assertEqual(store.read_record(record['id'])[0]['name'], record['name'])

    def test_recent_cloud_open_shows_activity_until_finished_and_cleans_up_on_failure(self):
        import asyncio
        import toga
        from unittest.mock import AsyncMock, patch
        from mobile.documents.workspace import Session
        app = self.app
        session = Session('live', 'provider-session', 'memory-only', 'markdown', title='Cloud note.md', transient=True)
        app.recent_documents.remember_file(session,
            dict(type='remote', remote='Drive', identity='a' * 64, key='Cloud note.md'))
        recent, _ = app.recent_items()[0]

        async def check():
            for destination in ('home', 'documents'):
                for outcome in ('success', 'failure', 'cancel'):
                    if destination == 'home':
                        app.show_home()
                    else:
                        app.show_documents_hub()
                    original = app.body
                    started, finish = asyncio.Event(), asyncio.Event()
                    async def delayed_open(*args):
                        started.set()
                        await finish.wait()
                        if outcome == 'failure':
                            raise OSError('Offline')
                        return True
                    with (patch('mobile.documents.sources._reopen_file', side_effect=delayed_open),
                          patch.object(app.main_window, 'dialog', new_callable=AsyncMock)):
                        task = asyncio.create_task(app.recent_opener(recent)())
                        await started.wait()
                        self.assertIsNot(app.body, original)
                        self.assertTrue(app.routes.screens[destination][-1][0].startswith('file-loading:'))
                        panel = app.body.children[0]
                        self.assertEqual(labels(panel), ['Cloud note.md', 'Preparing document…'])
                        progress = next(child for child in widgets(panel) if isinstance(child, toga.ProgressBar))
                        self.assertTrue(progress.is_running)
                        # Completion returns to the retained origin unless the
                        # user has already navigated to a replacement screen.
                        if outcome == 'failure':
                            app.show_documents_hub()
                        replacement = app.body if outcome == 'failure' else original
                        if outcome == 'cancel':
                            task.cancel()
                            with self.assertRaises(asyncio.CancelledError):
                                await task
                        else:
                            finish.set()
                            await task
                        self.assertFalse(progress.is_running)
                        self.assertIsNone(app._file_loading)
                        self.assertFalse(any(route.startswith('file-loading:')
                                             for route, *_ in app.routes.screens[destination]))
                        self.assertIs(app.body, replacement)
        app.loop.run_until_complete(check())

    def test_new_from_home_displays_new_editor_and_keeps_previous_draft(self):
        app = self.app
        first = app.current.id
        app.editor.value = 'Retain my draft'
        app.show_home()
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='txt')):
            app.loop.run_until_complete(app.new_hub_document())
        form = app.editor_picker()
        form.save_as_name.value = 'My notes'
        app.loop.run_until_complete(form.choose_creation_location())
        app.loop.run_until_complete(form.browser_editor_location(('Local', '')))
        app.loop.run_until_complete(app.editor_picker().confirm_editor_file())
        owner = app.private_sessions.active
        self.assertEqual(owner.crypt_reader.name, 'My notes.txt')
        self.assertEqual(app.current.id, first)
        self.assertEqual(app.native_host.state.destination, 'home')
        self.assertIn(owner.crypt_view, app.body.children)
        self.assertEqual(app.store.open(first).text, 'Retain my draft')

    def test_hubs_split_whole_sections_and_restore_compact_order(self):
        from unittest.mock import patch
        app = self.app
        for build, destination in ((app.build_home, 'home'),):
            with self.subTest(destination=destination):
                with patch.object(app.adaptive, 'content_width', return_value=390):
                    hub = build()
                    original = list(hub.content.children)
                    trailing = hub.trailing
                    self.assertFalse(hub.paired)
                with patch.object(app.adaptive, 'content_width', return_value=960):
                    hub.reflow(app, destination)
                    self.assertTrue(hub.paired)
                    self.assertEqual(len(hub.children), 2)
                    self.assertIs(trailing.parent, hub.trailing_content)
                    self.assertNotIn(trailing, hub.content.children)
                    self.assertEqual(hub.leading_scroll.style.width, 480)
                    self.assertEqual(hub.trailing_scroll.style.width, 480)
                    self.assertEqual(hub.leading_scroll.style.flex, 0)
                    # Relayout must reuse the controls and their callbacks.
                    hub.reflow(app, destination)
                    self.assertIs(hub.trailing, trailing)
                with patch.object(app.adaptive, 'content_width', return_value=390):
                    hub.reflow(app, destination)
                    self.assertFalse(hub.paired)
                    self.assertEqual(list(hub.content.children), original)
                    self.assertEqual(len(hub.children), 1)

    def test_retained_native_hub_uses_current_safe_width_in_both_rotation_directions(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from toga.style.pack import NONE
        app = self.app
        hub = app.build_home()
        bounds = SimpleNamespace(size=SimpleNamespace(width=750))
        with patch.object(type(hub._impl), '__module__', 'toga_iOS.widgets.box'), \
                patch.object(hub._impl, 'native', SimpleNamespace(bounds=bounds), create=True):
            with patch.object(app.adaptive, 'content_width', return_value=900):
                hub.reflow(app, 'home')
                self.assertTrue(hub.paired)
                self.assertEqual(hub.leading_scroll.style.width, 450)
            with patch.object(app.adaptive, 'content_width', return_value=402):
                hub.reflow(app, 'home')
                self.assertFalse(hub.paired)
                self.assertEqual(hub.leading_scroll.style.width, NONE)
                self.assertIs(hub.trailing.parent, hub.content)
            bounds.size.width = 350
            with patch.object(app.adaptive, 'content_width', return_value=900):
                hub.reflow(app, 'home')
                self.assertTrue(hub.paired)
                self.assertEqual(hub.leading_scroll.style.width, 450)

    def test_partial_fold_forces_sections_and_accounts_for_asymmetric_safe_area(self):
        from unittest.mock import patch
        app = self.app
        for build, destination in ((app.build_home, 'home'),):
            with self.subTest(destination=destination), patch.object(app.adaptive, 'content_width', return_value=560):
                hub = build()
                from mobile.ui.fold_layout import Division
                with patch('mobile.ui.fold_layout.division', return_value=Division(560 * .46, 0, 0, 700)) as seam:
                    hub.reflow(app, destination)
                    seam.assert_called_once_with(app, hub)
                    self.assertTrue(hub.paired)
                    self.assertAlmostEqual(hub.leading_scroll.style.width, 560 * .46, delta=1)
                    self.assertAlmostEqual(hub.trailing_scroll.style.width, 560 * .54, delta=1)
                    self.assertIs(hub.trailing.parent, hub.trailing_content)
                hub.reflow(app, destination)
                self.assertFalse(hub.paired)

    def test_hub_resize_reflows_both_retained_tabs(self):
        from unittest.mock import patch
        app = self.app
        app.show_home()
        app.show_documents_hub()
        home, documents = app.home_sections, app.documents_sections
        self.assertFalse(hasattr(documents, '_workspace_frame'))
        self.assertIs(app.document_recent_list.parent, app.document_results)
        self.assertFalse(hasattr(app.routes.roots['documents'].children[0], '_workspace_frame'))
        with patch.object(app.adaptive, 'content_width', return_value=900):
            app.adaptive.render()
        self.assertTrue(home.paired)
        self.assertEqual(documents._duo_heading_pane.parent.style.direction, 'row')
        title = documents._destination_title
        self.assertIs(title.parent, documents._destination_actions[0])
        self.assertIs(app.document_recent_list.parent, app.document_results)
        with patch.object(app.adaptive, 'content_width', return_value=390):
            app.adaptive.render()
        self.assertFalse(home.paired)
        self.assertEqual(documents._duo_heading_pane.parent.style.direction, 'column')
        self.assertIs(title, documents._destination_title)
        self.assertIs(app.document_recent_list.parent, app.document_results)

    def test_home_keeps_page_heading_and_navigation_label(self):
        import toga
        app = self.app
        app.workspace.active = None
        app.show_home()
        view = app.routes.roots['home'].children[0]
        labels = [child.text for child in widgets(view) if isinstance(child, toga.Label)]
        self.assertEqual(labels.count('Home'), 1)
        self.assertIs(view._destination_title.parent, view._destination_actions[0])
        self.assertNotIn('Read. Write. Organize.', labels)
        self.assertEqual(app.native_host.labels[0], 'Home')

    def test_home_recent_includes_live_items_and_opens_the_full_collection(self):
        from mobile.documents.workspace import Session
        app = self.app
        active = app.store.create('Active draft.txt')
        app.workspace.open('managed-text', active.id, 'text', active.name)
        closed = [app.store.create(f'Recent item {index}.txt') for index in range(4)]
        for doc in closed:
            app.recent_documents.remember(Session(doc.id, 'managed-text', doc.id, 'text', doc.name))
        app.recent_documents.remember(app.workspace.sessions[app.workspace.active])
        app.show_home()
        overview = app.hub_controller()._home_recents
        self.assertEqual([widget.style.height for widget in widgets(overview)
                          if getattr(widget, '_document_artwork', False)], [96, 72, 72])
        recent = app.hub_controller()._home_recent_buttons
        self.assertEqual([button.text for button in recent], [active.name, closed[-1].name, closed[-2].name])
        self.assertNotIn('Open now', labels(overview))
        button = next(widget for widget in widgets(overview)
                      if getattr(widget, 'accessible_name', '') == 'See all recent documents')
        button.on_press()
        self.assertEqual(app.documents_view, 'Recent')
        self.assertEqual(list(app.document_view_buttons), ['Libraries', 'Favourites', 'Recent'])
        self.assertEqual(list(app.document_results.children), [app.document_recent_list])
        rows = [widget for widget in widgets(app.document_recent_list) if hasattr(widget, 'document_button')]
        self.assertEqual(sum(row.document_button.text == active.name for row in rows), 1)
        live = next(row for row in rows if row.document_button.text == active.name)
        self.assertEqual(live.children[0].style.height, 96)
        self.assertTrue(hasattr(live, 'close_button'))
        live.close_button.on_press()
        self.assertNotIn(active.id, app.workspace.sessions)

    def test_home_library_shortcut_and_source_icons(self):
        app = self.app
        app.show_home()
        hub = app.hub_controller()
        recent, = hub._home_recent_buttons
        self.assertFalse(getattr(recent, 'leading_icons', None))
        self.assertEqual(recent._source_caption.children[-1].text, 'Local file')
        self.assertEqual(recent._source_caption.children[-1].style.font_style, 'italic')
        with patch('mobile.hubs.controls.SHOW_SOURCE_TEXT', False):
            hub.refresh_home_documents()
            self.assertEqual(len(hub._home_recent_buttons[0]._source_caption.children), 1)
        notes = next(widget for widget in widgets(hub.home_sections.trailing)
                     if getattr(widget, 'text', '') == 'Notes')
        self.assertEqual(notes._impl._surface_roles[1], 'text')
        notes.on_press()
        self.assertEqual(app.native_host.state.destination, 'documents')
        self.assertEqual(app.documents_view, 'Libraries')
        self.assertEqual(app.document_notes_list.style.display, 'pack')
        self.assertEqual(app.document_books_list.style.display, 'none')
        self.assertEqual(app.document_books_list.style.visibility, 'hidden')
        app.document_view_buttons['Libraries'].on_press()
        self.assertEqual(app.document_books_list.style.display, 'pack')
        self.assertEqual(app.document_books_list.style.visibility, 'visible')

    def test_refused_documents_navigation_preserves_the_mounted_collection_tabs(self):
        app = self.app
        app.show_documents_hub(collection='Recent')
        overview = app.documents_sections
        with patch.object(app, 'checkpoint', return_value=False):
            self.assertFalse(app.show_documents_hub())
        self.assertIs(app.documents_sections, overview)
        for name, section in (('Libraries', app.document_libraries_list),
                              ('Favourites', app.document_favourites_list),
                              ('Recent', app.document_recent_list)):
            app.document_view_buttons[name].on_press()
            self.assertEqual(list(app.document_results.children), [section])

    def test_documents_search_retains_input_and_finds_local_files_beyond_recent(self):
        import toga
        from mobile.documents.workspace import Session
        app = self.app
        hidden = app.store.create('Old saved draft.md', b'# Old content')
        for index in range(12):
            doc = app.store.create(f'Recent {index}.txt')
            app.recent_documents.remember(Session('', 'managed-text', doc.id, 'text', title=doc.name))
        app.refresh_documents()
        app.show_documents_hub()
        app.open_document_search()
        search = app.document_search
        search.value = 'OLD SAVED'
        app.loop.run_until_complete(asyncio.sleep(.35))
        self.assertIs(app.document_search, search)
        task = app.hub_controller().search.task
        app.loop.run_until_complete(task)
        found = [widget for widget in widgets(app.document_search_results)
                 if isinstance(widget, toga.Button) and widget.text == 'Old saved draft.md']
        self.assertEqual(len(found), 1)
        self.assertIsNotNone(app.document_views.parent)
        self.assertTrue(app.routes.screens['documents'][-1][0].startswith('search:'))
        app.loop.run_until_complete(found[0].on_press())
        self.assertEqual(app.current.id, hidden.id)
        self.assertEqual(app.editor.value, '# Old content')

    def test_recent_keeps_each_live_session_once_and_marks_it_open(self):
        app = self.app
        first = app.editor_view.session
        app.new_document()
        active = app.editor_view.session
        app.recent_documents.remember(first)
        app.recent_documents.remember(active)
        app.show_documents_hub()
        rows = [widget for widget in widgets(app.document_recent_list) if hasattr(widget, 'session_id')]
        self.assertEqual([row.session_id for row in rows], [active.id, first.id])
        self.assertTrue(all(hasattr(row, 'close_button') for row in rows))
        self.assertIn('Open', labels(app.document_recent_list))

    def test_folder_hub_sync_shortcut_precedes_credential_without_transfer_headers(self):
        app = self.app
        app.transfer_busy = True
        app.show_workspaces()
        app.change_folder_source('rclone')
        view = app.body.children[0]
        frame = view._workspace_frame
        self.assertIsNone(view.transfer_banner)
        self.assertIs(frame.main.children[0], app._files_status_row)
        self.assertEqual(list(app._files_status_row.children), [app.folder_source_tabs])
        self.assertIs(app.folder_transfers_button.parent, view._destination_actions[0])
        credential_row = app.folder_credential.parent
        self.assertIs(app._files_status_row.children[0], app.folder_source_tabs)
        self.assertEqual(list(app.folder_subtab_header.children), [app.folder_cloud_tabs])
        self.assertIn(app.folder_picker_header, frame.main.children)
        self.assertEqual(list(app.folder_picker_header.children), [credential_row])
        self.assertIsNotNone(app.folder_transfers_button.parent)
        app.transfer_busy = False
        app.transfer_notification = True
        app.transfer_complete = True
        app.refresh_transfer_status()
        self.assertNotIn(view.transfer_banner, view.children)
        app.dismiss_transfer_status()
        self.assertNotIn(view.transfer_banner, view.children)

    def test_home_open_file_lists_all_formats_and_dispatches_archives_to_reader(self):
        from unittest.mock import AsyncMock, patch
        app = self.app
        folder = app.private_root / 'LocalFiles' / 'Library'
        folder.mkdir(parents=True, exist_ok=True)
        names = ('comic.cbz', 'comic.zip', 'book.epub', 'notes.md', 'log.txt')
        for name in names:
            (folder / name).write_bytes(b'Fixture; dispatch is mocked below')
        app.show_home()
        self.assertTrue(app.loop.run_until_complete(app.open_hub_file()))
        drawer = app.adaptive.browser(app.native_host.state.destination)
        self.assertIsNone(drawer.extensions)
        self.assertTrue(app.loop.run_until_complete(drawer.open_folder({'path': 'Library'})))
        self.assertEqual({entry.label for entry in drawer.browser.entries}, set(names))
        with patch.object(app, 'open_crypt', new_callable=AsyncMock) as reader:
            for name in names[:3]:
                self.assertTrue(app.loop.run_until_complete(drawer.open_file({'path': 'Library/' + name})))
                self.assertEqual(reader.await_args.kwargs['copies'].provider.root, folder.parent)
                self.assertEqual(reader.await_args.kwargs['key'], 'Library/' + name)
                self.assertEqual(reader.await_args.kwargs['destination'], 'home')

    def test_home_browse_refreshes_local_root_after_other_views_and_search(self):
        import toga
        app = self.app
        from services.documents.collection_drive import use_shared_local, _shared_local_roots
        shared_directory = TemporaryDirectory()
        self.addCleanup(shared_directory.cleanup)
        shared = Path(shared_directory.name)
        use_shared_local(app.private_root, shared)
        self.addCleanup(_shared_local_roots.pop, app.private_root, None)
        def button(widget):
            if isinstance(widget, toga.Button) and widget.text == 'Workspaces':
                return widget
            children = list(widget.children)
            if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
                children.append(widget.content)
            return next((found for child in children if (found := button(child)) is not None), None)
        async def press_home():
            app.show_home()
            # Workspaces remains a destination command; Home no longer repeats
            # its tab as a large shortcut card.
            await app.show_home_files()
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertIn('All files', app.folder_picker_choices)
            app.change_folder_source('Local')
            await app.folder_buttons['All files'].on_press()
            self.assertIn(app.files_view, app.body.children)
            self.assertEqual(app.file_storage.value, 'Shared files')
            self.assertEqual(app.file_path, '')
            self.assertEqual(app.file_browser.search.value, '')
        async def exercise():
            await press_home()
            root = shared
            (root / 'Notes').mkdir()
            (root / 'Notes' / 'Draft.md').write_text('# Draft')
            await app.browser_file_location(('Shared files', 'Notes'))
            app.file_browser.search.value = 'Missing filename'
            for view in (app.show_documents, app.show_settings, app.show_documents_hub):
                view()
                await press_home()
                self.assertIn('Notes', [entry.label for entry in app.file_browser.entries])
            (root / 'New while away.txt').write_text('Fresh item')
            app.show_settings()
            await press_home()
            self.assertIn('New while away.txt', [entry.label for entry in app.file_browser.entries])
            # A pending cloud probe/credential restore must not block local entry.
            app.set_cloud_busy(True)
            try:
                await press_home()
                self.assertTrue(app.cloud_busy)
            finally:
                app.set_cloud_busy(False)
        app.loop.run_until_complete(exercise())

    def test_home_recent_resumes_selected_document_and_preview(self):
        app = self.app
        app.name.value = 'Notes.md'
        app.editor.value = '# Retained'
        first = app.editor_view.session.id
        app.show_preview()
        app.show_home()
        recent = next(widget for widget in widgets(app.body)
                      if getattr(widget, 'text', '') == 'Notes.md')
        app.loop.run_until_complete(recent.on_press())
        self.assertEqual(app.workspace.active, first)
        self.assertEqual(app.editor.value, '# Retained')
        self.assertEqual(app.editor_view.session.view['markdown_mode'], 'preview')

    def test_search_wraps_unicode_literal_replacement_and_draft_recovery(self):
        app = self.app
        app.editor.value = '😀 One one ONE'
        search = app.editor_view.search
        search.query.value = 'one'
        search.next()
        self.assertEqual(search.span, (2, 5))
        search.previous()
        self.assertEqual(search.span, (10, 13))
        search.next()
        self.assertEqual(search.span, (2, 5))
        search.replacement.value = r'\1$'
        search.replace()
        self.assertEqual(app.current.text, '😀 \\1$ one ONE')
        search.case.value = True
        search.replace_all()
        self.assertEqual(app.current.text, '😀 \\1$ \\1$ ONE')
        self.assertEqual(app.store.open(app.current.id).text, app.current.text)
        self.assertTrue(app.current.modified)

    def test_search_is_owned_by_each_document_and_does_not_change_other_drafts(self):
        app = self.app
        app.editor.value = 'first first'
        first = app.editor_view
        first.search.query.value = 'first'
        app.create_chosen_document('txt', name='Second.txt')
        app.editor.value = 'second'
        second = app.editor_view
        second.search.query.value = 'second'
        second.search.replacement.value = 'changed'
        second.search.replace_all()
        self.assertEqual(first.document.text, 'first first')
        self.assertEqual(first.search.query.value, 'first')
        self.assertEqual(second.document.text, 'changed')

    def test_home_prioritizes_actual_active_session_and_keeps_primary_actions(self):
        import toga
        app = self.app
        app.name.value = 'Focus.md'
        app.editor.value = '# A retained draft'
        app.show_home()
        content = app.body.children[0].content
        self.assertIsNone(app._home_status_row.parent)
        self.assertIsNone(app.home_continue)
        self.assertIn('Focus.md', [getattr(widget, 'text', '') for widget in widgets(content)])
        self.assertFalse(any(getattr(widget, 'accessible_name', '') == 'See all open documents'
                             for widget in widgets(app.home_sections.trailing)))
        self.assertNotIn('Markdown', labels(content))
        self.assertNotIn('Markdown', labels(app.recent_row(app.editor_view.session, app.session_summary(app.editor_view.session))))
        self.assertNotIn('Markdown', labels(app.session_panel(app.editor_view.session)))
        header, _ = app.body.children[0]._destination_actions
        creator, = (button for button in header.children if isinstance(button, toga.Button))
        self.assertEqual(creator.accessible_name, 'New document')
        self.assertEqual(creator.control_icon, 'compose')
        self.assertEqual((creator.style.width, creator.style.height), (48, 48))
        self.assertNotIn(creator, list(widgets(content)))
        recent = next(widget for widget in widgets(content) if getattr(widget, 'text', '') == 'Focus.md')
        app.loop.run_until_complete(recent.on_press())
        self.assertIs(app.body.children[0], app.document_view)
        self.assertEqual(app.editor.value, '# A retained draft')

    def test_home_launch_actions_share_the_unoutlined_accent_style(self):
        with patch('features.images.mobile.burst_camera.available', return_value=True):
            home = self.app.build_home()
        creator, = home._home_primary_buttons
        camera = next(widget for widget in widgets(home.trailing) if getattr(widget, 'text', '') == 'Burst camera')
        self.assertEqual(creator._impl._surface_roles, ('surface', 'accent', False))
        self.assertEqual(camera._impl._surface_roles, ('transparent', 'accent', False))

    def test_open_document_links_have_direct_close_controls_in_both_views(self):
        import toga
        app = self.app
        session = app.editor_view.session
        for row in (app.session_panel(session, close=True),):
            actions = next(child for child in row.children if any(isinstance(button, toga.Button) for button in child.children))
            name, close = actions.children
            self.assertEqual([glyph for glyph, _ in name.leading_icons], ['storage_local'])
            self.assertEqual(name.text, app.session_summary(session)[0])
            self.assertFalse(getattr(name._impl, '_row_hint', False))
            self.assertEqual(close.text, '×')
        clean = app.store.create('Close-me.txt')
        session = app.workspace.open('managed-text', clean.id, 'text', clean.name)
        row = app.session_panel(session, close=True)
        row.children[-1].children[-1].on_press()
        self.assertNotIn(session.id, app.workspace.sessions)

    def test_documents_show_all_open_without_expanding(self):
        app = self.app
        app.preferences.save(document_card_overview='false')
        documents = [app.store.create(name) for name in ('Notes.txt', 'Plan.MD', 'Plan.MD')]
        for doc in documents:
            session = app.workspace.open('managed-text', doc.id, 'text', doc.name)
            app.recent_documents.remember(session)
        content = app.build_documents_hub()
        self.assertIn('Recent', [getattr(widget, 'text', '') for widget in widgets(content)])
        self.assertFalse(any(getattr(widget, 'text', '').startswith('Open ·') for widget in widgets(content)))
        section = open_documents(content)
        rows = [widget for widget in widgets(section) if hasattr(widget, 'session_id')]
        self.assertEqual(len(rows), len(app.workspace.sessions))
        names = [row.document_button.text for row in rows]
        self.assertEqual(names.count('Plan.MD'), 2)  # Identity, not name, defines a document.
        rebuilt = open_documents(app.build_documents_hub())
        self.assertEqual(sum(hasattr(widget, 'session_id') for widget in widgets(rebuilt)), len(rows))
        recent = app.recent_items()
        self.assertTrue({doc.id for doc in documents} <= {item.resource for item, _ in recent})
        self.assertEqual(len(recent), len({item.identity for item, _ in recent}))

    def test_recent_keeps_older_live_sessions_beyond_the_history_limit(self):
        app = self.app
        for index in range(22):
            doc = app.store.create(f'File-{index}.txt')
            session = app.workspace.open('managed-text', doc.id, 'text', doc.name)
            app.recent_documents.remember(session)
        recent = app.recent_items()
        self.assertEqual(len(recent), len(app.workspace.sessions))
        self.assertEqual([summary[0] for _, summary in recent[:20]],
                         [f'File-{index}.txt' for index in range(21, 1, -1)])
        app.show_documents_hub(collection='Recent')
        rows = [widget.document_button.text for widget in widgets(app.hub_controller().document_recent_list)
                if hasattr(widget, 'document_button')]
        self.assertEqual(len(rows), 20)
        self.assertIn('File-2.txt', rows)
        self.assertNotIn('File-1.txt', rows)
        content = app.build_documents_hub()
        section = open_documents(content)
        self.assertEqual(sum(hasattr(widget, 'session_id') for widget in widgets(section)),
                         20)

    def test_recent_live_draft_uses_current_owner_and_closed_draft_recovers(self):
        app = self.app
        app.name.value = 'Live.md'
        app.editor.value = '# Keep these edits'
        owner = app.editor_view
        app.save_workspace()
        session, summary = next(item for item in app.recent_items() if item[0].resource == owner.document.id)
        self.assertIs(session, owner.session)
        self.assertTrue({'Unsaved changes', 'Draft'} <= set(summary[2]))
        row = app.recent_row(session, summary)
        self.assertEqual(labels(row), ['Open · Unsaved · Draft'])
        status = row.children[-1]
        self.assertEqual(status.style.font_size, 12)
        self.assertEqual(status._impl._surface_roles[:2], ('transparent', 'muted'))
        app.loop.run_until_complete(app.recent_opener(session)())
        self.assertIs(app.editor_view, owner)
        self.assertEqual(owner.document.text, '# Keep these edits')
        app.close_session(session.id, choice='keep')
        closed, summary = next(item for item in app.recent_items() if item[0].resource == owner.document.id)
        self.assertTrue({'Unsaved changes', 'Recovered draft'} <= set(summary[2]))
        self.assertEqual(labels(app.recent_row(closed, summary)), ['Unsaved · Recovered'])
        app.loop.run_until_complete(app.recent_opener(closed)())
        self.assertEqual(app.current.text, '# Keep these edits')
        app.save_document()
        saved, summary = next(item for item in app.recent_items() if item[0].resource == app.current.id)
        self.assertEqual(summary[2], [])
        self.assertEqual(labels(app.recent_row(saved, summary)), ['Open'])

    def test_recent_keeps_last_use_order_across_open_and_closed_documents(self):
        app = self.app
        app.editor.value = 'First'
        app.save_document()
        first = app.editor_view.session
        app.new_document()
        app.editor.value = 'Second'
        app.save_document()
        second = app.editor_view.session
        app.save_workspace()
        app.request_close_session(first.id)
        recent = app.recent_items()
        self.assertEqual([item.resource for item, _ in recent[:2]], [second.resource, first.resource])
        app.loop.run_until_complete(app.recent_opener(first)())
        self.assertEqual(app.recent_items()[0][0].resource, first.resource)

    def test_documents_stay_compact_with_legacy_card_preference(self):
        from mobile.app.preferences import Preferences
        app = self.app
        app.name.value = 'Draft.md'
        app.editor.value = '# Current draft\nStill unsaved'
        owner = app.editor_view
        app.preferences.path.write_text('[Mobile]\ndocument_card_overview = true\nfont_size = 20\n')
        app.preferences.reload()
        self.assertEqual(app.preferences.values['document_card_overview'], 'false')
        self.assertEqual(app.preferences.values['font_size'], '20')
        self.assertEqual(app.preferences.error, '')
        app.show_documents_hub()
        self.assertEqual(app.document_grids, [])
        self.assertFalse(any('Current draft' in value for value in labels(app.body)))
        recent = app.recent_row(owner.session, app.session_summary(owner.session))
        app.loop.run_until_complete(recent.children[0].children[0].on_press())
        self.assertIs(app.editor_view, owner)
        self.assertEqual(app.editor.value, '# Current draft\nStill unsaved')
        responses = app.main_window._impl.dialog_responses
        responses['QuestionDialog'] = ['cancel']
        app.session_closer(owner.session.id)()
        app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(responses['QuestionDialog'], [], 'Expected unsaved-draft prompt was not presented')
        self.assertIn(owner.session.id, app.workspace.sessions)
        self.assertEqual(app.editor.value, '# Current draft\nStill unsaved')
        app.preferences.save(document_card_overview='true')
        self.assertEqual(Preferences(app.private_root).values['document_card_overview'], 'false')

    def test_settings_have_no_card_overview_and_keep_feature_groups(self):
        app = self.app
        app.show_settings()
        categories = app.settings_navigation.sections
        sections = ['App', 'Appearance', 'Workspaces', 'Features', 'Connections']
        self.assertEqual([title for title in categories if title in sections], sections)
        self.assertFalse(any(getattr(widget, 'text', '') == 'Document card overview'
                             for section in categories.values() for widget in widgets(section)))
        self.assertFalse(hasattr(app, 'document_cards_choice'))
        app.save_preferences()
        self.assertEqual(app.preferences.error, '')
        app.show_documents_hub()
        self.assertEqual(app.document_grids, [])
        section = open_documents(app.routes.roots['documents'])
        self.assertTrue(any(hasattr(widget, 'session_id') for widget in widgets(section)))

    def test_restored_sessions_resolve_filenames_without_opening_readers(self):
        from commonUtils.runtime.resources.documents import LocalDocuments
        from mobile.documents.workspace import Workspace
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        app = self.app
        fixtures = app.private_root / 'fixtures'
        fixtures.mkdir()
        book, comic = make_books(fixtures)
        store = app.reader_manager().catalog.library_store
        records = [store.import_book(LocalDocuments(), path) for path in (book, comic)]
        text = app.store.create('Restored.md')
        app.workspace.open('managed-text', text.id, 'text', 'Old name')
        for record in records:
            app.workspace.open('library', record['id'], record['kind'], record['name'])
        app.workspace.save()
        app.workspace = Workspace(app.private_root)
        app.text_views.clear()
        self.assertTrue(all(not session.title for session in app.workspace.sessions.values()))
        summaries = {session.resource: app.session_summary(session)
                     for session in app.workspace.sessions.values()}
        self.assertEqual(summaries[text.id][:2], ('Restored.md', 'markdown'))
        for record in records:
            self.assertEqual(summaries[record['id']][:2], (record['name'], record['kind']))
            self.assertEqual(summaries[record['id']][2], [])
        self.assertFalse(app.readers.controllers)
        # Names stay out of the workspace manifest.
        self.assertNotIn('Restored.md', app.workspace.path.read_text())
        store.path(records[0]['id'], '.json').unlink()
        missing = next(session for session in app.workspace.sessions.values()
                       if session.resource == records[0]['id'])
        self.assertIn('Unavailable; retry to reopen', app.session_summary(missing)[2])

    def test_grouped_rows_retain_recovery_and_unavailable_status(self):
        app = self.app
        app.name.value = 'Current name.md'
        app.editor_view.session.title = 'Stale name.txt'
        self.assertEqual(app.session_summary(app.editor_view.session)[:2], ('Current name.md', 'markdown'))
        doc = app.store.create('Recovered.md')
        doc.text = 'Unsaved draft'
        app.store.checkpoint(doc)
        session = app.workspace.open('managed-text', doc.id, 'text')
        self.assertEqual(app.session_summary(session), ('Recovered.md', 'markdown', ['Unsaved changes', 'Recovered draft']))
        app.store.path(doc.id, '.json').unlink()
        row = app.session_panel(session, close=True, show_kind=False)
        self.assertTrue(any('Unavailable' in text for text in labels(row)))
        self.assertEqual(row.close_button.text, '×')

    def test_restart_clears_clean_sessions_keeps_drafts_conflicts_and_stored_bytes(self):
        app = self.app
        clean = app.current.id
        app.editor.value = 'Saved writing'
        app.save_document()
        app.new_document()
        app.editor.value = 'Pending draft'
        draft = app.current.id
        app.new_document()
        conflict = app.current.id
        app.current.snapshot.path.write_bytes(b'Changed elsewhere')
        app.workspace.open('managed-text', 'f' * 32, 'text')
        app.workspace.open('library', 'e' * 32, 'epub')
        app.preferences.save(document_restart='home')
        app.save_workspace()
        restored = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        try:
            resources = {session.resource for session in restored.workspace.sessions.values()}
            self.assertEqual(resources, {draft, conflict, 'f' * 32})
            self.assertEqual(restored.store.open(clean).text, 'Saved writing')
            self.assertEqual(restored.store.open(draft).text, 'Pending draft')
            self.assertIsNone(restored.current)
            self.assertEqual(restored.native_host.state.destination, 'home')
            recent = {session.resource: summary for session, summary in restored.hub_controller().recent_items()}
            self.assertIn('Recovered draft', recent[draft][2])
        finally:
            restored.main_window.close()

    def test_keep_open_keeps_saved_document_in_recent_without_resuming_it(self):
        app = self.app
        app.show_settings()
        app.settings_navigation.choose('App')
        app.settings_navigation.sections['App'].restart_choice.value = 'Start at Home, keep documents open'
        key = app.current.id
        app.save_workspace()
        restored = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        try:
            self.assertIsNone(restored.current)
            self.assertEqual(restored.native_host.state.destination, 'home')
            self.assertEqual(restored.preferences.values['document_restart'], 'keep_open')
            session, _ = next(item for item in restored.hub_controller().recent_items() if item[0].resource == key)
            self.assertIn(session.id, restored.workspace.sessions)
            restored.loop.run_until_complete(restored.hub_controller().recent_opener(session)())
            self.assertEqual(restored.current.id, key)
        finally:
            restored.main_window.close()

    def test_first_chat_tab_selection_mounts_without_reentrant_navigation(self):
        from unittest.mock import patch
        app = self.app
        app.show_home()
        self.assertFalse(hasattr(app, 'chat_view'))
        with patch.object(app.native_host, 'activate', side_effect=AssertionError('Nested tab selection')):
            self.assertTrue(app.select_destination('chat'))
        self.assertIn(app.chat_view, app.routes.roots['chat'].children)
        self.assertIn(app.chat_messages, app.chat_workspace.children)
        self.assertIs(app.body, app.routes.roots['chat'])
        self.assertEqual(app.native_host.state.destination, 'home')

    def test_new_document_validation_cancel_and_plain_text(self):
        app = self.app
        app.show_home()
        creator, = app.home_sections._home_primary_buttons
        previous = app.current
        count = len(app.store.documents()[0])
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='txt')):
            app.loop.run_until_complete(creator.on_press())
        form = app.editor_picker()
        for invalid in ('', '../bad'):
            form.save_as_name.value = invalid
            app.loop.run_until_complete(form.choose_creation_location())
            self.assertIs(form.panel, form.name_panel)
            self.assertFalse(form.next_button.enabled)
            self.assertIs(app.current, previous)
            self.assertTrue(form.effective_name.text)
            self.assertEqual(len(app.store.documents()[0]), count)
        form.cancel_text_destination()
        self.assertIs(app.current, previous)
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='txt')):
            app.loop.run_until_complete(app.new_hub_document())
        form = app.editor_picker()
        form.save_as_name.value = 'Notes.txt'
        form.creation_type.value = 'Markdown (.md)'
        form.creation_type.value = 'Plain text (.txt)'
        app.loop.run_until_complete(form.choose_creation_location())
        app.loop.run_until_complete(form.browser_editor_location(('Local', '')))
        app.loop.run_until_complete(app.editor_picker().confirm_editor_file())
        self.assertEqual(app.private_sessions.active.crypt_reader.name, 'Notes.txt')
        self.assertEqual(app.private_sessions.active.crypt_text.value, '')

    def test_markdown_choice_and_independent_chat_destination(self):
        app = self.app
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='md')):
            app.loop.run_until_complete(app.new_hub_document())
        form = app.editor_picker()
        self.assertIn(form.creation_formats.cards, form.name_view.children)
        form.save_as_name.value = 'Trip'
        form.creation_formats.buttons['Markdown (.md)'].on_press()
        app.loop.run_until_complete(form.choose_creation_location())
        app.loop.run_until_complete(form.browser_editor_location(('Local', '')))
        app.loop.run_until_complete(app.editor_picker().confirm_editor_file())
        self.assertEqual(app.private_sessions.active.crypt_reader.name, 'Trip.md')
        self.assertEqual(app.private_sessions.active.crypt_text.value, '')
        self.assertEqual(app.private_sessions.active.session.kind, 'markdown')
        document_routes = list(app.routes.screens['documents'])
        app.native_host.root.current_tab = 'Chat'
        app.native_host._selected(app.native_host.root)
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertIn(app.chat_view, app.body.children)
        app.show_chat_configuration()
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertEqual(app.routes.screens['documents'], document_routes)


if __name__ == '__main__':
    unittest.main()
