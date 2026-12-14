"""Search routes retain populated results beneath files and folder visits."""

import asyncio
import os
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import AsyncMock, patch

import toga
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.testing.waiting import wait_until
from mobile_build.tests.support.app import create_app
from travertino.layout import Viewport

TEST_STAGE = TestStage.REGRESSION


def layout_search_viewport(view, height):
    # The dummy route host supplies no viewport. Lay out the nested scroll
    # content directly, as Toga does for a mounted native scroll container.
    view.scroll.layout.content_height = height
    view.results.style.layout(Viewport(width=375, height=height))


class SearchPanelTests(TestCase):
    def setUp(self):
        self.app = create_app(self)
        from services.documents.collection_drive import collection_path
        self.root = collection_path(self.app.private_root) / 'search-panel-fixture'
        (self.root / 'Needle folder/Child').mkdir(parents=True)
        (self.root / 'Needle.txt').write_text('Search file')
        (self.root / 'Needle folder/Child/Inner.txt').write_text('Inner file')

    def test_documents_library_loads_local_comic_tile_thumbnails(self):
        from base64 import b64encode
        from unittest.mock import Mock
        from zipfile import ZipFile
        from mobile_build.native_tests.tests.logisticsmobile.browser_thumbnail_checks import png

        app = self.app
        cover = png(30, (20, 70, 110))
        encoded = b64encode(cover).decode()
        with ZipFile(self.root / 'Volume.cbz', 'w') as archive:
            archive.writestr('01.png', cover)
        bridge = Mock()
        bridge.request.return_value = {'data': encoded}

        async def exercise():
            app.show_documents_hub()
            self.assertTrue(await app.hub_controller().browse_document_library(
                'Local files', provider=LocalFiles(self.root), folder='', title='Comics'))
            browser = app.adaptive.browsers['documents'].browser
            browser.show_tiles()
            self.assertTrue(browser._previews_visible)
            entry = next(entry for entry in browser.entries if entry.suffix == '.cbz')
            box, fallback = browser._tile_previews[entry.identity]
            async with asyncio.timeout(5):
                while box.children[0] is fallback:
                    await asyncio.sleep(.01)
            bridge.request.assert_called_once_with(
                'image_thumbnail', data=encoded, width=browser._tile_thumbnail_size()[0],
                height=browser._tile_thumbnail_size()[1])

            app.show_view(toga.Box(), destination='documents', route='test-reader', title='Volume')
            self.assertFalse(browser._previews_visible)
            self.assertTrue(app.routes.back())
            self.assertTrue(browser._previews_visible)

        with patch('mobile.files.browser_preview.local_image_bridge', return_value=bridge):
            app.loop.run_until_complete(exercise())

    def test_file_search_retains_results_under_files_and_nested_folders(self):
        app = self.app
        app.show_documents_hub()
        app.loop.run_until_complete(app.hub_controller().browse_document_library(
            'Local files', provider=LocalFiles(self.root), folder='', title='Fixture'))
        browser = app.adaptive.browsers['documents'].browser
        parent = browser.widget.parent
        opener = AsyncMock(side_effect=lambda row: app.show_view(toga.Box(),
            destination='documents', route='test-reader', title=row['name']))
        browser.on_open_file = opener
        panel = browser.open_search()
        browser.search.value = 'Needle'
        app.loop.run_until_complete(asyncio.sleep(.5))
        tree = browser.tree
        result_rows = list(browser.native_list.data)
        self.assertEqual({row.title for row in result_rows}, {'Needle.txt', 'Needle folder'})
        self.assertIsNone(browser.native_list.menu_provider)
        self.assertIsNotNone(getattr(browser.native_list.on_primary_action, '_raw', None))
        self.assertIsNone(browser.close_search_button.parent)
        self.assertEqual(panel.view._ios_toolbar_buttons, [])
        self.assertEqual(panel.view._ios_toolbar_leading, [panel.close_button])

        file = next(entry for entry in browser.entries if not entry.container)
        app.loop.run_until_complete(browser.activate_entry(file))
        opener.assert_awaited_once()
        app.routes.back()
        self.assertIs(app.routes.body().children[0], panel.view)
        self.assertIs(browser.tree, tree)
        self.assertEqual(list(browser.native_list.data), result_rows)
        self.assertEqual(browser.search.value, 'Needle')

        folder = next(entry for entry in browser.entries if entry.container)
        app.loop.run_until_complete(browser.activate_entry(folder))
        folder_browser = app.routes.body().children[0]._search_folder
        self.assertTrue(callable(folder_browser.on_item_actions))
        self.assertTrue(folder_browser.thumbnails.enabled)
        app.loop.run_until_complete(folder_browser.activate_entry(folder_browser.entries[0]))
        self.assertEqual(app.routes.body().children[0]._search_folder.entries[0].label, 'Inner.txt')
        app.routes.back()
        app.routes.back()
        self.assertIs(app.routes.body().children[0], panel.view)
        self.assertIs(browser.tree, tree)
        self.assertEqual(browser.search.value, 'Needle')
        panel.close()
        self.assertIs(browser.widget.parent, parent)
        self.assertEqual(browser.search.value, '')
        self.assertFalse(browser.search_open)

    def test_library_subfolder_reflows_with_the_retained_libraries_list(self):
        from mobile.hubs.documents_hub import library_folder_button, library_folder_row
        app = self.app
        with patch.object(app.adaptive, 'content_width', return_value=640) as width, \
                patch('mobile.ui.fold_layout.division', return_value=None):
            app.show_documents_hub()
            hub = app.hub_controller()
            app.loop.run_until_complete(hub.browse_document_library(
                'Local files', provider=LocalFiles(self.root), folder='', title='Fixture'))
            drawer = app.adaptive.browsers['documents']
            page, nav, body = drawer.page, hub._document_collection_navigation, hub._document_collection_body
            record = dict(name='Fixture', source='Local files', folder='')
            row = library_folder_row(library_folder_button(record, None), record)
            hub.document_books_list.add(row)
            app.loop.run_until_complete(drawer.open_folder({'path': 'Needle folder/Child'}))
            listing = drawer.browser.tree
            sidebar = drawer.library_sidebar
            for available, host in ((640, body), (900, sidebar), (640, body), (900, sidebar)):
                width.return_value = available
                app.adaptive.render()
                wide = host is sidebar
                self.assertIs(hub.visible_library_drawer(), drawer)
                self.assertIs(nav.parent, host)
                self.assertEqual(page.style.direction, 'row' if wide else 'column')
                if wide:
                    self.assertEqual(sidebar.children[0].text, 'Documents')
                    self.assertIs(sidebar.children[1], nav)
                self.assertEqual(getattr(row, '_document_library_selected', False), wide)
                self.assertEqual(nav in page._bottom_scrolls, wide)
                self.assertIs(drawer.browser.tree, listing)
                self.assertEqual(drawer.breadcrumb.value, 'Child')
                self.assertEqual(drawer.folder, 'Needle folder/Child')
                self.assertEqual(len(app.routes.screens['documents']), 1)
            app.loop.run_until_complete(drawer.up())
            self.assertEqual(drawer.breadcrumb.value, 'Needle folder')
            app.loop.run_until_complete(drawer.up())
            self.assertEqual(drawer.breadcrumb.value, 'Fixture')
            self.assertTrue(app.loop.run_until_complete(drawer.up()))
            self.assertIsNone(hub.visible_library_drawer())
            self.assertIs(nav.parent, body)
            self.assertFalse(row._document_library_selected)

    def test_collection_tabs_close_a_library_in_the_secondary_stack(self):
        app = self.app
        app.show_documents_hub()
        hub, adaptive = app.hub_controller(), app.adaptive
        drawer = adaptive.browser('documents')
        primary = app.routes.roots['documents']

        # Model the route placement of the native iOS split controller.
        def present(view, *, destination, route, **kwargs):
            adaptive.detail_routes.append((route, toga.Box(children=[view]), None))
            adaptive.in_detail = True
            app.body = adaptive.detail_routes[-1][1]
            return True

        def trim(count):
            del adaptive.detail_routes[count:]

        def show_list():
            adaptive.in_detail = False
            app.body = primary

        with patch.object(app, 'show_view', side_effect=present):
            app.loop.run_until_complete(hub.browse_document_library(
                'Local files', provider=LocalFiles(self.root), folder='', title='Fixture'))
        self.assertIs(hub.visible_library_drawer(), drawer)
        with patch.object(adaptive, 'trim_details', side_effect=trim) as trim_details, \
                patch.object(adaptive, 'show_list', side_effect=show_list):
            app.document_view_buttons['Favourites'].on_press()
        trim_details.assert_called_once_with(0)
        self.assertIsNone(drawer.provider)
        self.assertIs(app.body, primary)
        self.assertEqual(list(app.document_results.children), [app.document_favourites_list])

    def test_documents_search_retains_results_and_folder_return_boundary(self):
        from mobile_build.tests.mobile_host.workspace.test_hub_documents import widgets
        app = self.app
        app.show_documents_hub()
        panel = app.open_document_search()
        app.document_search.value = 'Needle'
        hub = app.hub_controller()

        async def complete():
            task = await wait_until(lambda: hub.search.task)
            await task

        app.loop.run_until_complete(complete())
        results = list(hub.document_search_results.children)
        # A reader refresh must not clear/restart a completed query.
        task = hub.search.task
        hub.refresh_document_list()
        self.assertIs(hub.search.task, task)
        buttons = [w for w in widgets(hub.document_search_results) if isinstance(w, toga.Button)]
        self.assertEqual({b.text for b in buttons if not hasattr(b, 'document_actions')},
                         {'Needle.txt', 'Needle folder'})
        self.assertEqual(sum(hasattr(b, 'document_actions') for b in buttons), 2)
        folder = next(b for b in buttons if b.text == 'Needle folder')
        app.loop.run_until_complete(folder.on_press())
        view = app.routes.body().children[0]
        menu = next(w.document_actions for w in widgets(view)
                    if getattr(w, 'accessible_name', '') == 'Folder actions')
        commands = dict(menu.load_actions())
        self.assertIn('Tiles', commands)
        commands['Tiles']()
        self.assertEqual(view._search_folder.mode, 'Tiles')
        commands['New folder…']()
        form = app.routes.body().children[0]
        form.children[0].value = 'A new folder'
        app.loop.run_until_complete(form.children[1].on_press())
        self.assertTrue((self.root / 'Needle folder/A new folder').is_dir())
        self.assertIs(app.routes.body().children[0], view)
        app.routes.back()
        self.assertIs(app.routes.body().children[0], panel.view)
        self.assertEqual(list(hub.document_search_results.children), results)
        self.assertEqual(app.document_search.value, 'Needle')
        panel.close()
        self.assertFalse(app.documents_search_open)

    def test_documents_search_loads_comic_cover_in_retained_result_row(self):
        from base64 import b64encode
        from unittest.mock import Mock
        from zipfile import ZipFile
        from mobile_build.native_tests.tests.logisticsmobile.browser_thumbnail_checks import png

        app = self.app
        path = self.root / 'Volume.cbz'
        cover = png(30, (20, 70, 110))
        with ZipFile(path, 'w') as archive:
            archive.writestr('01.png', cover)
        bridge = Mock()
        bridge.request.return_value = {'data': b64encode(cover).decode()}

        async def exercise():
            panel = app.open_document_search()
            search = app.hub_controller().search
            app.document_search.value = path.name
            task = await wait_until(lambda: search.task)
            await task
            artwork = search.view.group.children[0].children[0]
            await wait_until(lambda: not hasattr(artwork.children[0], 'browser_entry_kind'))
            bridge.request.assert_called_once()
            panel.close()

        with patch('mobile.files.browser_preview.local_image_bridge', return_value=bridge):
            app.loop.run_until_complete(exercise())

    def test_documents_search_reprioritizes_artwork_after_scrolling(self):
        from mobile.files.browser_preview import LocalThumbnails

        app = self.app
        names = [f'Cover {index:02}.cbz' for index in range(24)]
        filenames = names[:5] + ['Cover notes.txt'] + names[5:]
        hits = []
        for name in filenames:
            path = self.root / name
            path.touch()
            hits.append(dict(name=name, source=dict(type='local', path=str(path))))
        attempts = []

        async def exercise():
            app.show_documents_hub()
            panel = app.open_document_search()
            view = app.hub_controller().search.view
            view.clear()
            view.progress()
            view.publish(hits, [])
            layout_search_viewport(view, 160)
            rows = dict(zip(filenames, view.group.children[::2]))

            def scroll_to(name):
                view.scroll.vertical_position = rows[name].layout.absolute_content_top

            def load(loader, row, size, cancelled):
                attempts.append(Path(row['path']).name)
                if len(attempts) == 1:
                    app.loop.call_soon_threadsafe(scroll_to, names[18])
                return b''

            scroll_to(names[10])
            with patch.object(LocalThumbnails, 'load', load):
                await view._media.task
            panel.close()

        app.loop.run_until_complete(exercise())
        self.assertEqual(attempts[:8], [names[i] for i in (10, 18, 19, 20, 17, 16, 21, 0)])
        self.assertCountEqual(attempts, names)

    def test_documents_search_discards_outdated_private_artwork(self):
        from types import SimpleNamespace
        from mobile.files.browser_preview import LocalThumbnails
        from mobile_build.native_tests.tests.logisticsmobile.browser_thumbnail_checks import png

        app = self.app
        hit = dict(name='Cover.png', source=dict(type='crypt', key='Cover.png'))
        client = SimpleNamespace(generation=0)
        item = SimpleNamespace(provider=object(), validate=lambda: dict(path='Cover.png'))
        cover = png(30, (20, 70, 110))

        async def exercise():
            app.show_documents_hub()
            panel = app.open_document_search()
            view = app.hub_controller().search.view

            def change_generation():
                client.generation += 1

            for invalidate in (change_generation, view.clear):
                with self.subTest(invalidate=invalidate.__name__):
                    view.clear()
                    view.publish([hit], [])
                    artwork = view.group.children[0].children[0]
                    fallback = artwork.children[0]

                    def load(loader, row, size, cancelled):
                        app.loop.call_soon_threadsafe(invalidate)
                        return cover

                    with patch.object(app, 'cloud_client', client), patch.object(LocalThumbnails, 'load', load), \
                            patch('mobile.files.item_commands._resolve_reference', return_value=(item, lambda: None)) as resolve:
                        await view._media.task
                        resolve.assert_called_once()
                    self.assertIs(artwork.children[0], fallback)
            panel.close()

        app.loop.run_until_complete(exercise())

    @skipUnless(os.environ.get('LOGISTICS_MOBILE_BRIDGE'), 'Host native bridge required')
    def test_documents_search_loads_session_only_cbz_before_and_after_unlock(self):
        import json
        from io import BytesIO
        from zipfile import ZipFile

        from features.rclone.localcrypt.mobile.resources import encrypted_storage
        from features.rclone.remote.mobile.cloud_bridge import CloudClient
        from mobile.files.browser_preview import LocalThumbnails
        from mobile.files.document_search import scan_local_documents
        from mobile_build.native_tests.tests.logisticsmobile.browser_thumbnail_checks import png

        app = self.app
        app.show_cloud(present=False)
        fixture = Path(__file__).resolve().parents[6] / 'mobile_build/native_tests/tests/logisticsmobile/localcrypt_fixture.json'
        password = 'synthetic-resume-password'
        query = 'Session-only cover'
        names = [f'{query} {index:02}.cbz' for index in range(12)]
        name = names[-3]

        async def exercise():
            restore = getattr(app, 'cloud_restore_task', None)
            if restore is not None:
                await restore
            client = app.cloud_client = CloudClient(library=os.environ['LOGISTICS_MOBILE_BRIDGE'])
            client.request('import', package=json.loads(fixture.read_text())['package'],
                           password=password, package_name='Synthetic.zip', session_only=True)
            self.addCleanup(client.clear)
            provider = encrypted_storage(app.private_root, client, 'Secret')
            archive = BytesIO()
            with ZipFile(archive, 'w') as comic:
                comic.writestr('01.png', png(30, (20, 70, 110)))
            try:
                self.assertTrue(provider.session_only)
                provider.mkdir('Nested')
                for filename in names:
                    archive.seek(0)
                    provider.create_file('Nested/' + filename, archive)
            finally:
                provider.close()
            app.cloud_crypt_remotes = {'Secret'}
            app.set_loaded_remote_names(['Secret'])
            app.show_documents_hub(collection='Recent')
            panel = app.open_document_search()
            app.document_search.value = query
            search = app.hub_controller().search
            view = search.view

            def result_row():
                group = view.group
                if group is not None:
                    return next((row for row in group.children[::2] if row.children[1].text == name), None)

            async def find_preview():
                def find():
                    row = result_row()
                    if row is not None:
                        image = row.children[0].children[0]
                        if not hasattr(image, 'browser_entry_kind'):
                            return image

                return await wait_until(find, timeout=8, message='The encrypted CBZ cover did not load in Documents Search')

            task = await wait_until(lambda: search.task)
            await task
            before = await find_preview()
            if view._media.task is not None:
                await view._media.task
            privacy = app.screen_privacy
            privacy.conceal()
            privacy.reveal()
            self.assertTrue(privacy.resume_locked)
            self.assertIsNone(before.image)
            privacy.lock_password.value = password

            attempts = []
            load, publish = LocalThumbnails.load, view.publish

            def record_load(loader, row, size, cancelled):
                attempts.append(Path(row['path']).name)
                return load(loader, row, size, cancelled)

            def scan_batch(app, query, *, progress, **options):
                return scan_local_documents(app, query, **options)

            def publish_scrolled(*args, **kwargs):
                publish(*args, **kwargs)
                layout_search_viewport(view, 64)
                row = result_row()
                rows = view.group.children[::2]
                self.assertEqual(len(rows), len(names))
                self.assertEqual(rows.index(row), 9)
                view.scroll.vertical_position = row.layout.absolute_content_top

            # Publish the real scan as one batch so the host can position the
            # viewport before the first restored artwork decode starts.
            with patch('mobile.files.document_search.scan_local_documents', scan_batch), \
                    patch.object(view, 'publish', publish_scrolled), patch.object(LocalThumbnails, 'load', record_load):
                await privacy.unlock()
                self.assertFalse(privacy.resume_locked)
                self.assertEqual(app.document_search.value, query)
                self.assertIsNot(await find_preview(), before)
                self.assertEqual(attempts[0], name)
                worker = view._media.task
                panel.close()
                if worker is not None:
                    await worker

        app.loop.run_until_complete(exercise())

    def test_unlocked_comics_library_decodes_cover_from_scoped_archive(self):
        from base64 import b64encode
        from types import SimpleNamespace
        from unittest.mock import Mock
        from zipfile import ZipFile
        from services.documents.mobile_reading import DocumentReadCapabilities
        from mobile_build.native_tests.tests.logisticsmobile.browser_thumbnail_checks import png

        class PrivateLibrary(LocalFiles):
            private = True
            document_capabilities = DocumentReadCapabilities(True, True, True, True)

            def check(self):
                pass

            def thumbnail(self, *args, **kwargs):
                raise AssertionError('The cover should use the already-open archive.')

        app = self.app
        cover = png(30, (20, 70, 110))
        encoded = b64encode(cover).decode()
        with ZipFile(self.root / 'Needle folder/Volume.cbz', 'w') as archive:
            archive.writestr('01.png', cover)
        request = Mock(return_value={'data': encoded})

        async def exercise():
            app.show_documents_hub()
            self.assertTrue(await app.hub_controller().browse_document_library(
                'Unlocked', provider=PrivateLibrary(self.root), folder='Needle folder', title='Comics',
                category='Comics'))
            browser = app.adaptive.browsers['documents'].browser
            browser.show_tiles()
            entry = next(entry for entry in browser.entries if entry.suffix == '.cbz')
            box, fallback = browser._tile_previews[entry.identity]
            async with asyncio.timeout(5):
                while box.children[0] is fallback:
                    await asyncio.sleep(.01)
            self.assertIn('image_thumbnail', {call.args[0] for call in request.call_args_list})
            self.assertFalse(browser.icons)
            self.assertFalse(browser.work.decoded)

        with patch.object(app, 'cloud_client', SimpleNamespace(supports_streaming=True, generation=1,
                                                              request=request)):
            app.loop.run_until_complete(exercise())

    def test_workspaces_search_uses_the_selected_local_subtab_without_a_folder(self):
        app = self.app
        app.show_workspaces()
        owner = app.folder_controller()
        owner.folder_source = 'Local'
        for group, scope in [('Others', 'device'), ('Rclone', 'copies')]:
            owner.folder_local_group = group
            panel = owner.open_workspace_search()
            self.assertEqual(panel.destination, 'files')
            self.assertEqual(app.hub_controller().search.scope, scope)
            self.assertIs(app.routes.body().children[0], panel.view)
            scroll = app.hub_controller().search.view.scroll
            panel.close()
            self.assertIsNone(scroll.content)
        owner.folder_source = 'rclone'
        self.assertFalse(owner.open_workspace_search())

    def test_documents_overview_back_leaves_the_retained_workspaces_search_open(self):
        app = self.app
        app.show_workspaces()
        owner = app.folder_controller()
        owner.folder_source = 'Local'
        owner.folder_local_group = 'Others'
        panel = owner.open_workspace_search()
        app.document_search.value = 'retained query'

        app.show_documents_hub()
        self.assertTrue(app.routes.system_back())
        self.assertEqual(app.native_host.state.destination, 'home')
        self.assertTrue(panel.active)
        self.assertEqual(app.document_search.value, 'retained query')
        app.routes.return_to('files')
        self.assertIs(app.routes.body().children[0], panel.view)
        panel.close()

    def test_workspace_search_scopes_separate_device_files_and_copies(self):
        from mobile.files.document_search import scan_local_documents
        app = self.app
        copies, device = self.root / 'copies', self.root / 'device'
        copies.mkdir()
        device.mkdir()
        (copies / 'Needle copy.txt').write_text('copy')
        (device / 'Needle device.txt').write_text('device')
        roots = {'Local files': LocalFiles(copies), 'Shared files': LocalFiles(device)}
        with (patch.object(app, 'ordinary_file_roots', return_value=roots),
              patch.object(app, 'existing_crypt_locations', return_value={}),
              patch.object(app, 'linked_crypt_locations', return_value={})):
            for scope, name in [('copies', 'Needle copy.txt'), ('device', 'Needle device.txt')]:
                hits, failures = scan_local_documents(app, 'Needle', scope=scope)
                self.assertFalse(failures)
                self.assertEqual([hit['name'] for hit in hits], [name])

    def test_library_folder_toolbar_switches_view_and_selects_items(self):
        app = self.app
        app.show_documents_hub()

        async def exercise():
            for category in ('books', 'comics'):
                with self.subTest(category=category):
                    await app.hub_controller().browse_document_library(
                        'Local files', provider=LocalFiles(self.root), folder='', title='Fixture', category=category)
                    drawer = app.adaptive.browsers['documents']
                    browser = drawer.browser
                    back, search, switch, select, *_ = drawer.folder_toolbar_actions()
                    self.assertTrue(back.enabled)
                    self.assertEqual([button.control_icon for button in (search, switch, select)],
                                     ['find', 'file_tiles', 'selected_item'])
                    self.assertTrue(select.enabled)

                    await drawer.open_folder({'path': 'Needle folder'})
                    browser.switch_view()
                    self.assertTrue(await drawer.up())
                    self.assertEqual(browser.mode, 'Tiles')
                    self.assertIs(browser.mounted_listing(), browser._tile_scroll)
                    self.assertEqual(switch.control_icon, 'contents')

                    drawer.begin_file_selection()
                    entry = next(entry for entry in browser.entries if not entry.container)
                    await browser.activate_entry(entry)
                    self.assertEqual(browser.checked_entries, {entry.identity})
                    self.assertEqual(drawer.file_selection_count.text, '1 selected')
                    self.assertEqual(back.accessible_name, 'Exit selection')
                    drawer.back_action()()
                    self.assertFalse(browser.checked_entries)
                    self.assertEqual(back.accessible_name, 'Back to Libraries')
                    self.assertTrue(await drawer.up())

        app.loop.run_until_complete(exercise())

    def test_books_and_comics_library_menus_match_regular_files_and_folders(self):
        from zipfile import ZipFile

        app = self.app
        app.set_feature_enabled('archives', True, refresh=False)
        provider = LocalFiles(self.root)
        for name in ('Volume.cbz', 'Novel.epub'):
            with ZipFile(self.root / name, 'w') as archive:
                archive.writestr('01.png', b'test page')

        async def exercise():
            app.show_documents_hub()
            for category, filename in (('books', 'Novel.epub'), ('comics', 'Volume.cbz')):
                with self.subTest(category=category):
                    self.assertTrue(await app.hub_controller().browse_document_library(
                        'Local files', provider=provider, folder='', title=category, category=category))
                    drawer = app.adaptive.browsers['documents']
                    browser = drawer.browser
                    row = next(row for row in browser.native_list.data if row.title == filename)
                    await browser._select_row(row)
                    menu = browser._item_menu
                    self.assertEqual(menu.filename, filename)
                    selected = row.entry.payload
                    expected = [label for label, _ in app.file_item_commands(context=(provider, '', selected))]
                    expected.extend(label for label, _ in app.file_item_actions(provider, selected))
                    self.assertCountEqual([label for label, _ in menu.actions], expected)
                    self.assertIs(app.routes.body().children[0], drawer.page)
                    self.assertNotIn('Archive password…', dict(menu.actions))

                    browser.show_tiles()
                    folder = next(entry for entry in browser.entries if entry.container)
                    await browser._tile_actions(folder)
                    menu = browser._item_menu
                    self.assertEqual(menu.filename, 'Needle folder')
                    expected = app.file_item_commands(context=(provider, '', folder.payload))
                    self.assertEqual([label for label, _ in menu.actions], [label for label, _ in expected])
                    await dict(menu.actions)['Open']()
                    self.assertEqual(drawer.folder, 'Needle folder')
                    self.assertEqual(browser.mode, 'Tiles')

                    entry = next(entry for entry in browser.entries if entry.label == 'Child')
                    await browser._tile_actions(entry)
                    rename = dict(browser._item_menu.actions)['Rename…']
                    rename()
                    form = app.routes.body().children[0]
                    form.children[0].value = 'Renamed'
                    await form.children[1].on_press()
                    self.assertTrue((self.root / 'Needle folder/Renamed').is_dir())
                    self.assertIs(app.routes.body().children[0], drawer.page)
                    self.assertEqual(drawer.folder, 'Needle folder')
                    (self.root / 'Needle folder/Renamed').rename(self.root / 'Needle folder/Child')
                    await drawer.up()
                    await drawer.up()

        app.loop.run_until_complete(exercise())

    def test_library_bulk_actions_return_to_the_current_folder(self):
        app = self.app
        app.set_feature_enabled('archives', True, refresh=False)
        app.show_documents_hub()

        async def exercise():
            await app.hub_controller().browse_document_library(
                'Local files', provider=LocalFiles(self.root), folder='', title='Fixture', category='books')
            drawer = app.adaptive.browsers['documents']
            browser = drawer.browser
            picker = app.editor_picker()

            async def select_file():
                drawer.begin_file_selection()
                entry = next(entry for entry in browser.entries if entry.label == 'Needle.txt')
                await browser.activate_entry(entry)

            await select_file()
            await drawer.create_file_archive()
            await picker.confirm_editor_file()
            self.assertTrue((self.root / 'Archive.zip').is_file())
            self.assertIs(app.routes.body().children[0], drawer.page)

            await select_file()
            await drawer.move_checked_files()
            picker.cancel_text_destination()
            self.assertIs(app.routes.body().children[0], drawer.page)

            await select_file()
            await drawer.move_checked_files()
            # The picker opens in the listed location holding the source.
            self.assertEqual(picker.editor_picker_location, ('Local', self.root.name))
            await picker.browser_editor_location(('Local', self.root.name + '/Needle folder'))
            await picker.confirm_editor_file()
            self.assertIs(app.routes.body().children[0], drawer.page)
            self.assertEqual(drawer.status.value, 'Move finished.')
            self.assertFalse((self.root / 'Needle.txt').exists())

            await drawer.open_folder({'path': 'Needle folder'})
            await select_file()
            with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                await drawer.delete_checked_files()
            self.assertFalse((self.root / 'Needle folder/Needle.txt').exists())
            self.assertIs(app.routes.body().children[0], drawer.page)
            self.assertEqual(drawer.folder, 'Needle folder')

        app.loop.run_until_complete(exercise())

    def test_cancelled_checkpoint_keeps_the_existing_search_scope_and_results(self):
        app = self.app
        app.show_documents_hub()
        panel = app.open_document_search()
        hub = app.hub_controller()
        with patch.object(app, 'checkpoint', return_value=False):
            self.assertFalse(hub.open_document_search(destination='files', scope='copies'))
        self.assertIs(hub.search.route, panel)
        self.assertTrue(panel.active)
        self.assertIsNone(hub.search.scope)
        with patch.object(app, 'checkpoint', return_value=False):
            self.assertFalse(app.open_document_search())
        self.assertTrue(panel.active)
        panel.close()
