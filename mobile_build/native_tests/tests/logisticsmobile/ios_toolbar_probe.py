"""Synthetic iOS toolbar ownership, native dispatch and resize evidence.

Launch with a separate QA bundle ID; never install over the normal app. Results
and screenshots are written to that QA app's cache. No remote service is used.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import json
from pathlib import Path
import traceback
from uuid import uuid4

from mobile.app.application import LogisticsMobile
from mobile.platform.ios.toolbar import vertical_edge

BUNDLE = 'io.github.ispaure.logisticsduotoolbarqa'


class ToolbarProbe(LogisticsMobile):
    def startup(self):
        import mobile.system.incoming_files
        mobile.system.incoming_files.native_queues = lambda app: []
        self.storage_root = Path(self.paths.cache) / ('synthetic-toolbar-' + uuid4().hex)
        super().startup()

    def on_running(self):
        self.loop.create_task(self.check())

    async def record(self, name):
        await asyncio.sleep(.5)
        adapter = self.native_host.adapter
        navigation = adapter.navigation_for(self.native_host.state.destination)
        # Root-level actions can live on the outer navigation owner. Measure
        # the same visible owner as the native frame/occlusion audit.
        if not adapter.outer_navigation.isNavigationBarHidden():
            navigation = adapter.outer_navigation
        controller = navigation.topViewController
        nav = controller.navigationItem
        leading = [item for group in nav.leadingItemGroups for item in group.barButtonItems]
        trailing = [item for group in nav.trailingItemGroups for item in group.barButtonItems]
        pinned = list(nav.pinnedTrailingGroup.barButtonItems) if nav.pinnedTrailingGroup is not None else []
        from mobile.platform.ios.toolbar import INK_ACTION_GROUP_TAG, action_edge
        from commonUtils.ui.native.keyboard import native_value
        from services.skins import media

        def labels(items):
            result = []
            for item in items:
                if item.customView is None:
                    result.append(str(item.title or item.accessibilityLabel))
                else:
                    result.extend(str(button.accessibilityLabel) for button in item.customView.arrangedSubviews)
            return result

        for item in (*leading, *trailing, *pinned):
            if item.customView is not None:
                group = item.customView
                assert media.current().profile.high_contrast and group.tag == INK_ACTION_GROUP_TAG, name
                assert group.axis == int(bool(action_edge(controller))), (name, group.axis)
                assert len(group.arrangedSubviews) > 1 and all(button.accessibilityLabel
                                                              for button in group.arrangedSubviews), name
            assert item.accessibilityLabel, (name, 'missing accessible title')
            # UIKit's system Close item can have a nil title even when its
            # accessible name is "Hide Find" or another contextual dismissal.
        sample = dict(name=name, edge=action_edge(controller),
                      bar_hidden=bool(navigation.isNavigationBarHidden()),
                      leading=labels(leading), trailing=labels(trailing), pinned=labels(pinned),
                      overflow=nav.additionalOverflowItems is not None,
                      width=float(self.main_window.size.width), height=float(self.main_window.size.height))
        window = self.main_window._impl.native
        sample['visible_control_groups'] = []
        for item in trailing:
            group = item.customView
            if group is None or native_value(group.window) is None or group.isHidden():
                continue
            frame = group.convertRect(group.bounds, toView=window)
            if (frame.size.width > 0 and frame.size.height > 0
                    and 0 <= frame.origin.x < window.bounds.size.width
                    and 0 <= frame.origin.y < window.bounds.size.height):
                sample['visible_control_groups'].append(dict(
                    labels=labels([item]), frame=[frame.origin.x, frame.origin.y, frame.size.width, frame.size.height]))
        self.report['screens'].append(sample)
        (self.output / 'progress.json').write_text(json.dumps(self.report, indent=2))
        from rubicon.objc import Block, objc_id
        from toga_iOS.libs import UIGraphicsImageRenderer
        from toga_iOS.images import nsdata_to_bytes
        renderer = UIGraphicsImageRenderer.alloc().initWithSize(window.bounds.size)
        def draw(context):
            window.drawViewHierarchyInRect(window.bounds, afterScreenUpdates=True)
        (self.output / (name + '.png')).write_bytes(nsdata_to_bytes(
            renderer.PNGDataWithActions(Block(draw, None, objc_id))))
        return sample

    async def press(self, button):
        """Dispatch the actual bar item's target/action, not the Python callback."""
        item = button._ios_action_item
        assert item.isEnabled()
        item.target.performSelector(item.action, withObject=item)
        await asyncio.sleep(.5)

    async def additional_checks(self):
        """Focused audit subclasses can add panels before success is published."""

    async def check(self):
        self.output = Path(self.paths.cache) / 'toolbar-qa'
        self.output.mkdir(exist_ok=True)
        (self.output / 'result.json').unlink(missing_ok=True)
        self.report = dict(success=False, screens=[], checks=[])
        try:
            from commonUtils.runtime.resources.documents import LocalDocuments
            from commonUtils.runtime.resources.local import LocalFiles
            from features.text_editor.documents.text_sessions import LocalTextCopies
            from services.documents.collection_drive import collection_path
            from tests.logisticsmobile.fixtures import make_books, png_page
            from types import SimpleNamespace
            from services.documents.readers import PrivateReader
            from pypdf import PdfWriter
            import io
            import toga
            await asyncio.sleep(1)
            for name, show, hidden in (
                    ('home', self.show_home, True),
                    ('workspaces', self.show_workspaces, True),
                    ('documents', self.show_documents_hub, False),  # Keep Browse.
                    ('chat-root', self.show_chat, False),  # Keep conversation controls.
                    ('settings', self.show_settings, True)):
                show()
                sample = await self.record(name)
                assert sample['bar_hidden'] == hidden, sample
                self.show_view(toga.Label('Synthetic navigation check'),
                               route='root-bar-audit', title='Navigation check')
                sample = await self.record(name + '-nested')
                assert not sample['bar_hidden'], sample
                assert self.routes.back()
                sample = await self.record(name + '-returned')
                assert sample['bar_hidden'] == hidden, sample
            self.show_home()
            root = collection_path(self.private_root) / 'Comics'
            root.mkdir(exist_ok=True, parents=True)
            (root / 'Example.txt').write_text('Synthetic toolbar fixture')
            (root / 'Note.md').write_text('# Synthetic note\n\nToolbar fixture.')
            await self.show_files(location=('Local files', 'Comics'))
            sample = await self.record('folder')
            assert not sample['bar_hidden'], sample  # Back and folder actions restore the bar.
            if sample['edge']:
                assert sample['leading'][0] == 'Search this folder', sample
                assert 'Search this folder' not in sample['trailing'] and sample['overflow'], sample
            else:
                assert 'Search this folder' in sample['trailing'], sample
            await self.press(self.file_browser.search_button)
            assert self.file_browser.search_open
            await self.record('folder-search')
            await self.press(self.file_browser.search_button)
            assert not self.file_browser.search_open
            self.report['checks'].append('native-search-target-action')
            self.show_chat(); self.adaptive.render()
            await self.record('chat')
            await self.press(self.chat_header_new)
            assert self.chat_current is not None
            self.show_chat_configuration()
            sample = await self.record('chat-settings')
            assert not sample['pinned'], sample
            chat = self.chat_controller()
            assert chat.chat_config_save.parent is chat.chat_config_content
            self.show_home()
            from .fixtures import choose_creation_type
            await choose_creation_type(self, 'txt')
            sample = await self.record('new-document')
            picker = self.editor_picker()
            paired = picker.creation_layout.paired
            assert sample['pinned'] == ([] if paired else ['Choose location']), sample
            picker.save_as_name.value = 'Toolbar'
            await picker.choose_creation_location()
            sample = await self.record('new-document-location')
            assert sample['pinned'] == ([] if paired else ['Create document']), sample
            assert sample['leading'] == (['Cancel'] if paired else ['Back to name']), sample
            if not paired:
                await self.press(picker.edit_name)
                assert picker.panel is picker.name_panel
            self.routes.back()
            assert self.create_chosen_document('md', name='Toolbar.md', content='# Toolbar')
            await self.record('markdown-editor')
            self.editor_view.editor.value = '# Toolbar changed'
            self.adaptive.render()
            sample = await self.record('editor-dirty')
            assert sample['pinned'] == ['Save'], sample
            assert sample['leading'][0] == 'Close document', sample
            await self.press(self.editor_view.save_button)
            assert not self.editor_view.document.modified
            self.report['checks'].append('native-save-target-action')
            self.show_home()
            epub, comic = make_books(root)
            if getattr(self, 'page_turns', False):
                from .page_motion_checks import expand_epub, expand_comic
                expand_epub(epub)
                expand_comic(comic)
            for path, kind in ((epub, 'epub'), (comic, 'comic')):
                book = self.reader_manager().catalog.library_store.import_book(LocalDocuments(), path)
                assert await self.open_book(book['id'])
                owner = self.readers.active
                owner.set_reading_mode(False)
                await self.record(kind)
                owner.show_reader_appearance()
                sample = await self.record(kind + '-appearance')
                if kind == 'comic':
                    assert sample['pinned'] == ['Apply and return'], sample
                else:
                    destination = owner.presentation_destination
                    assert self.native_host.state.destination == destination
                    assert self.routes.screens[destination][-1][0] == f'reader:{owner.session.id}:appearance'
                    assert self._document_tabs_hidden
                    assert self.routes.back()
                    assert self.visible_reader() == owner.session.id
                    assert self._document_tabs_hidden
                self.show_home()
            from features.notes_library.mobile.sessions import open_library_session
            vault = await open_library_session(self, LocalFiles(root), '', destination='home')
            await self.record('notes-library')
            await vault.open_note('Note.md')
            await self.record('notes-article')
            self.show_home()
            for key in ('Example.txt', 'Note.md'):
                assert await asyncio.wait_for(self.open_crypt(copies=LocalTextCopies(LocalFiles(root)), key=key), 20)
                await self.record('provider-' + key.replace('.', '-'))
                self.show_home()
            writer = PdfWriter(); writer.add_blank_page(width=300, height=400)
            writer.add_blank_page(width=300, height=400)
            data = io.BytesIO(); writer.write(data)
            (root / 'Page.pdf').write_bytes(data.getvalue())
            (root / 'Image.png').write_bytes(png_page())
            def opened(key, **kwargs):
                if key.endswith('.png'):
                    from features.rclone.remote.mobile.readers import RemoteImageReader
                    reader = RemoteImageReader(key, (root / key).read_bytes(), SimpleNamespace(check=lambda: None))
                else:
                    reader = PrivateReader(key, (root / key).read_bytes())
                reader.key = key
                return reader
            copies = SimpleNamespace(root=root, provider=LocalFiles(root), encrypted=False, offline=True, open=opened)
            extra_readers = (epub.name, comic.name) if getattr(self, 'page_turns', False) else ()
            for key in ('Page.pdf', 'Image.png') + extra_readers:
                assert await asyncio.wait_for(self.open_crypt(copies=copies, key=key), 20)
                await self.record(key.replace('.', '-'))
                if getattr(self, 'page_turns', False):
                    self.private_sessions.active.close_crypt()
                self.show_home()
            self.show_home()
            self.show_library()
            await self.record('library')
            self.show_transfers()
            await self.record('transfers')
            self.show_transfer_options()
            sample = await self.record('transfer-settings')
            assert sample['pinned'] == ['Save settings'], sample
            self.show_settings()
            await self.record('settings')
            from mobile.settings.documentation import show_documentation
            show_documentation(self)
            await self.record('documentation')
            # Real scene geometry requests exercise axis changes on both standard
            # iPhone and Duo without overriding traits or fabricating device IDs.
            from rubicon.objc import ObjCClass
            for name, mask in (('landscape', 8), ('portrait-return', 2)):
                preferences = ObjCClass('UIWindowSceneGeometryPreferencesIOS').alloc().initWithInterfaceOrientations(mask)
                self.main_window._impl.native.windowScene.requestGeometryUpdateWithPreferences(preferences, errorHandler=None)
                await asyncio.sleep(1.2)
                self.adaptive.render()
                await self.record('documentation-' + name)
            await self.additional_checks()
            self.report['success'] = True
        except BaseException:
            self.report['error'] = traceback.format_exc()
        (self.output / 'result.json').write_text(json.dumps(self.report, indent=2))


def main():
    return ToolbarProbe('Toolbar QA', BUNDLE)
