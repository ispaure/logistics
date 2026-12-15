"""Offline help entry, nested folder selection, inline search and adaptive layout."""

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
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mobile.app.application import LogisticsMobile
from commonUtils.ui.native.markdown import MarkdownWikiView
from mobile.ui.markdown_preview import markdown_preview


def widgets(root):
    yield root
    for child in root.children:
        yield from widgets(child)


class DocumentationTests(unittest.TestCase):
    def test_mobile_browser_handoff_uses_the_system_url_openers(self):
        from mobile.settings.documentation import open_external_source

        url = 'https://github.com/ispaure/logistics/blob/public/mobile_build/README.md#guide'
        activity = Mock()
        app = SimpleNamespace(main_window=object(), _impl=SimpleNamespace(native=activity))
        intent, uri = Mock(ACTION_VIEW='android.intent.action.VIEW'), Mock()
        java = SimpleNamespace(jclass={'android.content.Intent': intent, 'android.net.Uri': uri}.__getitem__)
        with patch('mobile.settings.documentation.native_backend', return_value='toga_android.window'), \
                patch.dict(sys.modules, {'java': java}):
            self.assertTrue(open_external_source(app, url))
        uri.parse.assert_called_once_with(url)
        intent.assert_called_once_with(intent.ACTION_VIEW, uri.parse.return_value)
        activity.startActivity.assert_called_once_with(intent.return_value)

        application, address = Mock(), Mock()
        objc = SimpleNamespace(ObjCClass={'UIApplication': SimpleNamespace(sharedApplication=application),
                                         'NSURL': address}.__getitem__)
        with patch('mobile.settings.documentation.native_backend', return_value='toga_iOS.window'), \
                patch.dict(sys.modules, {'rubicon.objc': objc}):
            application.canOpenURL.return_value = False
            self.assertFalse(open_external_source(app, url))
            application.openURL.assert_not_called()
            application.canOpenURL.return_value = True
            self.assertTrue(open_external_source(app, url))
        address.URLWithString.assert_called_with(url)
        application.openURL.assert_called_once_with(address.URLWithString.return_value,
                                                    options={}, completionHandler=None)

    def test_background_page_feedback_history_and_failed_read(self):
        import asyncio
        from threading import Event
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            first, second = root / 'first.md', root / 'second.md'
            first.write_text('# First')
            second.write_text('# Second')
            owner = MarkdownWikiView(root, first)
            owner.background_loading = True
            async def exercise():
                entered, released = Event(), Event()
                original = owner._read_page
                def slow(path):
                    entered.set()
                    if not released.wait(5):
                        raise RuntimeError('Slow page timed out')
                    return original(path)
                with patch.object(owner, '_read_page', side_effect=slow):
                    owner.open_page(second)
                    try:
                        for _ in range(100):
                            if entered.is_set():
                                break
                            await asyncio.sleep(.01)
                        self.assertTrue(entered.is_set())
                        self.assertTrue(owner.page_loading.active)
                        self.assertEqual(owner.path, first)
                    finally:
                        released.set()
                        await owner.load_task
                self.assertEqual(owner.path, second)
                self.assertFalse(owner.page_loading.active)
                owner.back()
                self.assertTrue(owner.page_loading.active)
                await owner.load_task
                self.assertEqual(owner.path, first)
                self.assertEqual(owner.history_index, 0)
                with patch.object(owner, '_read_page', side_effect=OSError('Unavailable')):
                    owner.forward()
                    await owner.load_task
                self.assertEqual(owner.path, first)
                self.assertEqual(owner.history_index, 0)
                self.assertFalse(owner.page_loading.active)
                self.assertIn('Unavailable', owner.notice.text)
            self.app.loop.run_until_complete(exercise())

    def test_bundled_settings_guide_renders_real_tables(self):
        root = Path(__file__).resolve().parents[6] / 'docs/user_mobile'
        html = markdown_preview((root / 'settings/settings.md').read_text(), local_links=True)
        self.assertIn('<table>', html)
        self.assertIn('<th>Action</th>', html)
        for guide in root.rglob('*.md'):
            with self.subTest(guide=guide.name):
                self.assertIn('</html>', markdown_preview(guide.read_text(), local_links=True))

    def test_feature_links_and_history_restore_scoped_tree(self):
        root = Path(__file__).resolve().parents[6]
        app_scope = root / 'docs'
        feature_scope = root / 'docs/features/lm'
        first = app_scope / 'user_mobile/user_mobile.md'
        second = feature_scope / 'user_mobile/user_mobile.md'
        owner = MarkdownWikiView(app_scope, first)
        owner.follow_link(owner.web, '../features/lm/user_mobile/user_mobile.md')
        self.assertEqual(owner.path, second)
        self.assertEqual(owner.catalog.root, app_scope)
        self.assertTrue(any(row.children[-1].text.startswith('✓ ') and
                            row.children[-1].text.endswith('on mobile') for row in owner.rows.children))
        self.assertTrue(owner.back())
        self.assertEqual(owner.path, first)
        self.assertEqual(owner.catalog.root, app_scope)
        self.assertTrue(owner.forward())
        self.assertEqual(owner.catalog.root, app_scope)

    def test_same_named_root_indents_and_reveals_child(self):
        root = Path(self.temporary.name).resolve() / 'docs'
        root.mkdir()
        (root / 'docs.md').write_text('# Home')
        child = root / 'child.md'
        child.write_text('# Child')
        owner = MarkdownWikiView(root)
        self.assertEqual(len(owner.rows.children), 2)
        self.assertEqual([row.children[0].style.width for row in owner.rows.children], [0, 20])
        owner.rows.children[1].children[-1].on_press()
        self.assertEqual(owner.path, child)
        self.assertIn(root, owner.expanded)
        self.assertTrue(owner.up())
        self.assertEqual(owner.path, root / 'docs.md')

    def test_expansion_indents_pages_and_folders_in_same_columns(self):
        root = Path(self.temporary.name).resolve() / 'docs'
        nested = root / 'folder' / 'nested'
        nested.mkdir(parents=True)
        (root / 'README.md').write_text('# Home')
        (root / 'folder' / 'folder.md').write_text('# Folder')
        (nested / 'nested.md').write_text('# Nested')
        (nested / 'leaf.md').write_text('# Leaf')
        owner = MarkdownWikiView(root)
        def row(title):
            return next(row for row in owner.rows.children if row.children[-1].text.endswith(title))
        row('Folder').children[1].on_press()
        row('Nested').children[1].on_press()
        parent, child, leaf = row('Folder'), row('Nested'), row('Leaf')
        self.assertEqual([r.children[0].style.width for r in (parent, child, leaf)], [0, 20, 40])
        self.assertEqual([r.children[1].style.width for r in (parent, child, leaf)], [48, 48, 48])
        row('Nested').children[1].on_press()
        self.assertFalse(any(r.children[-1].text.endswith('Leaf') for r in owner.rows.children))

    def test_heading_links_scroll_locally_and_after_page_load(self):
        root = Path(self.temporary.name).resolve()
        (root / 'README.md').write_text('# Home\n\n[Section](#home)')
        (root / 'other.md').write_text('# Other\n\n## Detail')
        owner = MarkdownWikiView(root)
        with patch.object(owner.web, 'evaluate_javascript') as evaluate:
            history = list(owner.history)
            self.assertFalse(owner.follow_link(owner.web, '#home'))
            self.assertIn('getElementById("home")', evaluate.call_args.args[0])
            self.assertEqual(owner.history, history)
            owner.follow_link(owner.web, 'other.md#detail')
            self.assertEqual(owner.pending_fragment, 'detail')
            owner.page_loaded()
            self.assertIn('getElementById("detail")', evaluate.call_args.args[0])
            self.assertEqual(owner.pending_fragment, '')

    def setUp(self):
        self.temporary = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.temporary.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')

    def tearDown(self):
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.temporary.cleanup()

    def test_settings_entry_opens_bundled_guide(self):
        self.app.show_settings()
        navigation = self.app.settings_navigation
        navigation.choose('Help')
        box = navigation.sections['Help']
        button = next(child for child in widgets(box) if getattr(child, 'text', '') == 'Mobile documentation')
        button.on_press()
        owner = self.app.documentation
        self.assertEqual(owner.title.text, 'Logistics on mobile')
        self.assertGreaterEqual(len(owner.catalog.pages), 5)
        self.assertEqual(self.app.native_host.state.destination, 'settings')
        self.assertTrue(self.app.routes.back())
        self.assertEqual(navigation.selected, 'Help')
        self.assertIs(navigation.options['Help'].content, box)
        self.assertIn(navigation.options['Help'],
                      navigation.detail.children if navigation.wide else self.app.body.children)

    def test_settings_guide_navigation_and_search_work_with_all_features_off(self):
        from services.mobile_features import BY_NAME
        import json
        self.app.preferences.save(disabled_features=json.dumps(sorted(BY_NAME)))
        with patch.object(self.app, 'require_feature', side_effect=AssertionError('Help must not require an optional feature')):
            self.app.show_settings()
            self.app.settings_navigation.choose('Help')
            box = self.app.settings_navigation.sections['Help']
            button = next(child for child in widgets(box) if getattr(child, 'text', '') == 'Mobile documentation')
            button.on_press()
            owner = self.app.documentation
            first = owner.path
            self.assertEqual(owner.title.text, 'Logistics on mobile')
            owner.follow_link(owner.web, 'settings/settings.md')
            self.assertEqual(owner.title.text, 'Mobile settings')
            self.assertNotEqual(owner.path, first)
            owner.show_page_search()
            self.assertTrue(owner.reading)
            owner.search.value = 'Features'
            owner.mode.value = 'Page text'
            owner.filter()
            self.assertTrue(owner.rows.children)
            self.assertTrue(owner.back())
            self.assertEqual(owner.path, first)
            self.assertTrue(self.app.routes.back())
            self.assertEqual(self.app.settings_navigation.selected, 'Help')
        self.assertFalse(any(self.app.feature_enabled(name) for name in BY_NAME))

    def test_filter_layout_work_does_not_grow_with_result_count(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'layout-docs'
        root.mkdir()
        home = root / 'layout-docs.md'
        home.write_text('# Home')
        for group, count in (('Small', 5), ('Large', 40)):
            for index in range(count):
                (root / f'{group}-{index}.md').write_text(f'# {group} page {index}')
        owner = show_documentation(self.app, root, home)
        rows = owner.rows
        scroll = next(child for child in owner.browse.children if getattr(child, 'content', None) is rows)
        samples = []
        for query in ('Small', 'Large'):
            owner.search.value = query
            with patch.object(rows, 'refresh', wraps=rows.refresh) as refresh:
                owner.filter()
            samples.append((len(rows.children), refresh.call_count))
            self.assertIs(owner.rows, rows)
            self.assertIs(scroll.content, rows)
        self.assertGreater(samples[1][0], samples[0][0])
        self.assertLessEqual(samples[1][1], samples[0][1] + 2)

    def test_filter_queries_catalog_once_per_refresh(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'docs'
        folder = root / 'guide'
        folder.mkdir(parents=True)
        home, landing = root / 'docs.md', folder / 'guide.md'
        first, second = folder / 'needle.md', folder / 'second.md'
        home.write_text('# Home')
        landing.write_text('# Guide')
        first.write_text('# First')
        second.write_text('# Second\n\nA needle in the page text.')
        owner = show_documentation(self.app, root, landing)
        catalog = owner.catalog
        cases = (
            ('', 'File names & titles', 'filename', (home, landing, first, second)),
            ('needle', 'File names & titles', 'filename', (home, landing, first)),
            ('needle', 'Page text', 'content', (home, landing, second)),
        )
        for query, mode_label, search_mode, expected in cases:
            with self.subTest(query=query, mode=mode_label):
                owner.search.value = query
                owner.mode.value = mode_label
                with patch.object(catalog, 'search', wraps=catalog.search) as search:
                    owner.filter()
                search.assert_called_once_with(query, search_mode)
                self.assertIs(owner.catalog, catalog)
                rows = owner.rows.children
                self.assertEqual(tuple(row.children[-1].wiki_path for row in rows), expected)
                self.assertEqual(rows[1]._impl._surface_roles[0], 'hover')
        owner.rows.children[-1].children[-1].on_press()
        self.assertEqual(owner.path, second)

    def test_close_and_page_history_are_separate_controls(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'docs'
        root.mkdir()
        first, second, third = (root / name for name in ('docs.md', 'next.md', 'last.md'))
        first.write_text('# Home\n\n[Next](next.md)')
        second.write_text('# Next\n\n[Last](last.md)')
        third.write_text('# Last')
        for width in (390, 900):
            with self.subTest(width=width):
                self.app.show_settings()
                origin = self.app.body
                owner = show_documentation(self.app, root, first)
                owner.reflow(width)
                panel = self.app.body
                self.assertFalse(owner.back_button.enabled)
                self.assertFalse(owner.forward_button.enabled)
                self.assertTrue(owner.close_button.enabled)
                self.assertIs(owner.view._reader_close_button, owner.close_button)
                self.assertEqual(owner.close_button.control_icon, 'close')
                self.assertEqual(owner.view._native_reader_buttons(), [])
                self.assertEqual(owner.commands.children[:2], [owner.back_button, owner.forward_button])
                owner.follow_link(owner.web, 'next.md')
                owner.follow_link(owner.web, 'last.md')
                self.assertTrue(owner.back_button.enabled)
                self.assertFalse(owner.forward_button.enabled)
                owner.show_browse()
                for expected in (second, first):
                    owner.back_button.on_press()
                    self.assertEqual(owner.path, expected)
                    self.assertIs(self.app.body, panel)
                self.assertFalse(owner.back_button.enabled)
                self.assertTrue(owner.forward_button.enabled)
                owner.forward_button.on_press()
                self.assertEqual(owner.path, second)
                owner.open_page(third)
                with patch.object(self.app.routes, 'guard', return_value=False):
                    owner.close_button.on_press()
                self.assertIs(self.app.body, panel)
                owner.show_browse()
                owner.close_button.on_press()
                self.assertIs(self.app.body, origin)
                self.assertEqual(owner.path, third)

    def test_help_commands_follow_responsive_article_and_keep_title_space(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'header-docs'
        root.mkdir()
        (root / 'header-docs.md').write_text('# A documentation title that needs room')
        owner = show_documentation(self.app, root)
        for width in (320, 390, 600, 740, 834, 1024, 1400, 390):
            with self.subTest(width=width):
                owner.reflow(width)
                parent = owner.article if owner.wide else owner.view
                self.assertIs(owner.commands.parent, parent)
                self.assertIs(owner.view._document_title_parent, parent)
                self.assertEqual(owner.view._native_reader_buttons(), [])
                self.assertEqual(owner.commands.children[:2], [owner.back_button, owner.forward_button])
                self.assertIs(owner.speech.button.parent, owner.commands)
                self.assertIs(owner.reader_actions_button.parent, owner.commands)
                owner.show_browse()
                owner.toggle_browse()
                self.assertIs(owner.commands.parent, parent)

    def test_documentation_speaker_opens_current_page_and_stops_on_navigation(self):
        import json
        from unittest.mock import AsyncMock
        from features.reading.tests.mobile.speech.test_markdown_speech import Engine
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'help'
        root.mkdir()
        first, second = root / 'README.md', root / 'next.md'
        first.write_text('# Home\n\nRead this page.')
        second.write_text('# Next\n\nAnother page.')
        owner = show_documentation(self.app, root, first)
        self.assertEqual(owner.commands.children[:2], [owner.back_button, owner.forward_button])
        self.assertIs(owner.speech.button.parent, owner.commands)
        self.assertEqual(owner.speech.button.control_icon, 'speaker')

        async def exercise():
            with patch('features.reading.speech.mobile.view.NativeSpeech', Engine):
                owner.show_browse()
                owner.speech.button.on_press()
                self.assertTrue(owner.reading)
                panel = owner.speech.panel
                await panel.ready_task
                with patch.object(owner.web, 'evaluate_javascript', AsyncMock(return_value=json.dumps('Home selected passage'))):
                    await panel.play()
                self.assertEqual(panel.engine.calls[0][0], 'Home selected passage')
                owner.open_page(second)
                self.assertTrue(panel.closed and panel.engine.closed)
                self.assertEqual(panel.session.ranges, [])
                owner.speech.button.on_press()
                panel = owner.speech.panel
                await panel.ready_task
                owner.back_button.on_press()
                self.assertEqual(owner.path, first)
                self.assertTrue(panel.closed)
                owner.speech.button.on_press()
                panel = owner.speech.panel
                await panel.ready_task
                self.app.show_settings()
                self.assertTrue(panel.closed)
        self.app.loop.run_until_complete(exercise())

    def test_host_wiki_icons_selection_and_toolbar_follow_article_pane(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'docs'
        nested = root / 'folder'
        nested.mkdir(parents=True)
        home, child = root / 'README.md', nested / 'child.md'
        home.write_text('# Home')
        child.write_text('# Child')
        owner = show_documentation(self.app, root, child)
        for width in (900, 390, 900):
            owner.reflow(width)
            parent = owner.article if owner.wide else owner.view
            self.assertIs(owner.navigation.parent, parent)
            self.assertIs(parent.children[0], owner.navigation)
            selected = next(row for row in owner.rows.children if row.children[-1].wiki_path == child)
            self.assertEqual(selected._impl._surface_roles[0], 'hover')
            self.assertEqual(selected.children[2].browser_entry_kind, 'file')
            folder = next(row for row in owner.rows.children if row.children[-1].text == 'folder')
            self.assertEqual(folder.children[2].browser_entry_kind, 'folder')
            self.assertFalse(any(row.children[-1].text.startswith('✓') for row in owner.rows.children))
        owner.back()
        owner.open_page(home)
        self.assertTrue(all(row.children[-1].wiki_path != child or row._impl._surface_roles[0] == 'surface'
                            for row in owner.rows.children))

    def test_folder_landing_icon_opens_page_and_keeps_disclosure_separate(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'docs'
        folder = root / 'guide'
        folder.mkdir(parents=True)
        (root / 'README.md').write_text('# Home')
        landing = folder / 'guide.md'
        landing.write_text('# Guide')
        (folder / 'child.md').write_text('# Child')
        owner = show_documentation(self.app, root, root / 'README.md')

        def folder_row():
            return next(row for row in owner.rows.children if row.children[-1].wiki_path == landing)

        row = folder_row()
        self.assertEqual(row.children[2].browser_entry_kind, 'folder_document')
        self.assertIn('Open folder page', row.children[-1].accessible_name)
        row.children[1].on_press()
        self.assertIn(folder, owner.expanded)
        self.assertEqual(owner.path, root / 'README.md')
        folder_row().children[-1].on_press()
        self.assertEqual(owner.path, landing)
        self.assertTrue(owner.reading)
        folder_row().children[1].on_press()
        self.assertNotIn(folder, owner.expanded)
        self.assertEqual(owner.path, landing)

    def test_phone_tablet_search_and_contained_links(self):
        root = Path(self.temporary.name).resolve() / 'docs'
        root.mkdir()
        (root / 'README.md').write_text('# Home\n\n[Next](test/test.md)')
        folder = root / 'test'
        folder.mkdir()
        (folder / 'test.md').write_text('# Apple\n\nLanding')
        child = folder / 'child.md'
        child.write_text('# Child\n\nneedle in source')
        owner = MarkdownWikiView(root)
        owner.reflow(390)
        self.assertEqual(owner.rows.style.width, 366)
        self.assertEqual(list(owner.content.children), [owner.article])
        owner.show_browse()
        self.assertEqual(list(owner.content.children), [owner.browse])
        owner.search.value = 'needle'
        owner.mode.value = 'Page text'
        owner.filter()
        self.assertEqual(len(owner.rows.children), 2)
        owner.rows.children[-1].children[-1].on_press()
        self.assertEqual(owner.path, child)
        self.assertTrue(owner.reading)
        self.assertEqual(owner.search.value, 'needle')
        owner.reflow(900)
        self.assertEqual(owner.rows.style.width, 260)
        self.assertEqual(list(owner.content.children), [owner.browse, owner.article])
        owner.reflow(390)
        self.assertEqual(owner.rows.style.width, 366)
        self.assertEqual(list(owner.content.children), [owner.article])
        self.assertFalse(owner.follow_link(owner.web, 'https://outside.invalid/guide.md'))
        self.assertEqual(owner.path, child)
        owner.follow_link(owner.web, 'test.md')
        self.assertEqual(owner.title.text, 'Apple')
        owner.follow_link(owner.web, '../../outside.md')
        self.assertEqual(owner.path, folder / 'test.md')
        owner.search.value = 'unfindable'
        owner.filter()
        self.assertEqual(owner.notice.text, 'No matching pages.')

    def test_wiki_links_are_opt_in_and_inert(self):
        text = '[Next](test/test.md) [Web](https://example.com/a.md) [Unsafe](javascript:alert)'
        html = markdown_preview(text, local_links=True)
        self.assertIn('href="test/test.md"', html)
        self.assertNotIn('href="https:', html)
        self.assertNotIn('href="javascript:', html)
        self.assertNotIn('<a href=', markdown_preview(text))

    def test_linked_code_opens_separate_text_session(self):
        import asyncio
        from mobile.settings.documentation import show_documentation
        root = Path(self.temporary.name).resolve() / 'docs'
        root.mkdir()
        (root / 'README.md').write_text('# Home')
        script = root / 'sample.py'
        script.write_text('print("hello")')
        owner = show_documentation(self.app, root)
        history = list(owner.history)
        destination = self.app.native_host.state.destination
        origin = self.app.body
        owner.follow_link(owner.web, 'sample.py')
        async def wait_for_editor():
            for _ in range(100):
                if (self.app.native_host.state.destination == destination and any(
                        session.title == 'sample.py' for session in self.app.workspace.sessions.values())):
                    return
                await asyncio.sleep(.01)
            self.fail('Linked code did not open in the text editor')
        self.app.loop.run_until_complete(wait_for_editor())
        self.assertEqual(owner.history, history)
        self.assertEqual(owner.path, root / 'README.md')
        self.assertEqual(self.app.native_host.state.destination, destination)
        self.assertTrue(self.app.routes.back())
        self.assertIs(self.app.body, origin)
        self.assertFalse(any(session.title == 'sample.py' for session in self.app.workspace.sessions.values()))
        self.assertFalse(self.app._document_tabs_hidden)


class DocumentationImageTests(unittest.TestCase):
    def test_native_wiki_renders_sized_gif_and_keeps_custom_renderer_compatible(self):
        from commonUtils.tests.formats.test_gif_headers import GIF
        from commonUtils.formats.markdown.image_sources import local_image_source
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'docs.md').write_text('# GIF\n\n![[colors #1.GIF|70]]\n')
            (root / 'colors #1.GIF').write_bytes(GIF)
            captured = []
            def render(text, size, **kwargs):
                html = markdown_preview(text, size, **kwargs)
                captured.append(html)
                return html
            owner = MarkdownWikiView(root, render=render, image_source_factory=local_image_source)
            self.assertIn('data:image/gif;base64,', captured[-1])
            self.assertIn('width="70"', captured[-1])
            # Existing custom callbacks need not adopt the new image-source keyword.
            legacy = MarkdownWikiView(root, render=lambda text, size, *, local_links: '<p>Legacy renderer</p>')
            self.assertEqual(legacy.path, owner.path)
            default = MarkdownWikiView(root)
            with patch.object(default.web, 'set_content') as load:
                self.assertTrue(default.open_page(default.path))
            self.assertIn('data:image/gif;base64,', load.call_args.args[1])
