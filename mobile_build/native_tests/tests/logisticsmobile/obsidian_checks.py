"""Actual Local/LocalCrypt vault controls, nested notes and adaptive presentation."""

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
from io import BytesIO
import toga
from commonUtils.runtime.platform import OS, get_os
from services.documents.collection_drive import collection_path, CollectionFiles
from services.documents.phone_storage_paths import COPIES, enabled as mobile_locations_enabled
from .fixtures import capture_window
from .notes_tree_helpers import row_paths


async def wait_for_tree(owner, expected):
    """Native rows are committed in batches to keep the main loop responsive."""
    for _ in range(600):
        actual = row_paths(owner)
        task = getattr(owner, 'tree_task', None)
        if actual == expected and (task is None or task.done()):
            return
        await asyncio.sleep(.05)
    raise AssertionError(('Native Notes rows did not settle', actual, expected, owner.notice.text))


async def exercise_obsidian(app, encrypted):
    collection_path(app.private_root).mkdir(parents=True, exist_ok=True)
    ordinary = CollectionFiles(app.private_root)
    output = app.private_root / 'obsidian-review'
    output.mkdir(exist_ok=True)
    for label, provider in [('local', ordinary), ('localcrypt', encrypted)]:
        for folder in ('Native Obsidian Vault', 'Native Obsidian Vault/.obsidian', 'Native Obsidian Vault/Projects'):
            provider.mkdir(folder)
        for path, data in [('Home.md', b'# Native vault\n\n[Plan](Projects/Plan.md)'),
                           ('Projects/Plan.md', b'# Native plan\n\n**Nested Markdown note**'),
                           ('.obsidian/hidden.md', b'# Not a note'), ('attachment.txt', b'Not Markdown')]:
            provider.create_file('Native Obsidian Vault/' + path, BytesIO(data))
        from unittest.mock import patch
        from contextlib import nullcontext
        # The synthetic encrypted root lives outside normal collections. Expose
        # its real location through the linked-root registry, then exercise the
        # same automatic Documents discovery and button as production.
        scope = (patch.object(app, 'linked_crypt_locations',
                    side_effect=lambda: {'LocalCrypt: Native check': encrypted.reopen()})
                 if label == 'localcrypt' else nullcontext())
        with scope:
            app.show_documents_hub()
            app.document_view_buttons['Libraries'].on_press()
            while True:
                discovery = app._notes_discovery_task
                await discovery
                if discovery is app._notes_discovery_task:
                    break
            # Same-named libraries display the same title. The accessible label
            # retains the full source so the native test can select the right row.
            title = 'Native Obsidian Vault'
            source = 'LocalCrypt: Native check'
            if label == 'local':
                source = COPIES if mobile_locations_enabled(app.private_root) else 'Local files'
            from .documents_hub_probe import walk
            rows = [row for row in walk(app.document_notes_list) if isinstance(row, toga.Button)]
            buttons = [row for row in rows if row.text == title
                       and getattr(row, 'accessible_name', None) == f'{title} · {source}']
            assert len(buttons) == 1, dict(location=label,
                labels=[(row.text, getattr(row, 'accessible_name', None)) for row in rows],
                status=app.document_notes_list.children[2].text)
            button = buttons[0]
            assert button.parent is not None
            await capture_window(app, output / (label + '-button.png'))
            await button.on_press()
        owner = app.notes_library_browser
        assert app.native_host.state.destination == 'documents'
        assert owner.destination == 'documents'
        assert owner.session.provider == 'notes-library'
        assert owner is not None and owner.provider.root == provider.root
        if label == 'localcrypt':
            # Each Notes Library now owns an independently closable grant.
            assert owner.provider is not provider
            assert owner.provider.client is provider.client
            assert owner.provider.identity == provider.identity
            assert owner.provider.storage_namespace == provider.storage_namespace
            assert not owner.provider.closed and not provider.closed
        expected = {
            'Native Obsidian Vault/Projects', 'Native Obsidian Vault/Home.md',
            'Native Obsidian Vault/attachment.txt'}
        await wait_for_tree(owner, expected)
        await owner.toggle_folder('Native Obsidian Vault/Projects')
        await wait_for_tree(owner, expected | {'Native Obsidian Vault/Projects/Plan.md'})
        files_rows, files_scroll = owner.rows, owner.rows_scroll
        assert owner.search_mode.value == 'Search in File Names'
        owner.select_panel_tab('Search')
        assert owner.rows is not files_rows and owner.rows_scroll is not files_scroll
        owner.search.value = 'Plan'
        await owner.search_task
        await wait_for_tree(owner, {'Native Obsidian Vault/Projects/Plan.md'})
        owner.select_panel_tab('Files')
        assert owner.rows is files_rows and owner.rows_scroll is files_scroll
        await wait_for_tree(owner, expected | {'Native Obsidian Vault/Projects/Plan.md'})
        assert await owner.open_note('Native Obsidian Vault/Projects/Plan.md')
        recent = next(session for session, _ in app.recent_items()
                      if session.title == 'Plan.md' and getattr(session, 'history_opener', None))
        assert await owner.open_note('Native Obsidian Vault/Home.md')
        await app.recent_opener(recent)()
        assert app.notes_library_browser is owner and owner.path == 'Native Obsidian Vault/Projects/Plan.md'

        for _ in range(150):
            text = await owner.web.evaluate_javascript('document.body ? document.body.textContent : ""')
            if 'Nested Markdown note' in str(text):
                break
            await asyncio.sleep(.1)
        else:
            raise AssertionError('Native vault Markdown did not render')
        owner.reflow(app.adaptive.content_width(owner.destination, margin=0))
        if owner.sidebar.expanded:
            owner.menu.on_press()
            assert not owner.sidebar.expanded
        owner.menu.on_press()
        if owner.sidebar.expanded:
            assert owner.sidebar.side is None
            assert list(owner.sidebar.view.children) == [owner.tree, owner.article]
        else:
            assert owner.sidebar.side == 'files'
            assert list(owner.sidebar.view.children) == [owner.article]
        await capture_window(app, output / (label + '-tree.png'))
        if get_os() is OS.IOS:
            if owner.sidebar.side == 'files':
                scroll = getattr(owner.rows, 'native_list', owner.rows_scroll)
                # The graph button left the drawer footer; check any footer that remains.
                footer = getattr(owner.tree, '_bottom_footer', None)
                assert_drawer_bottom(app, owner.sidebar.overlay, scroll,
                                     footer=footer[0] if footer else None)
            owner.sidebar.show_links()
            await asyncio.sleep(.35)
            assert_drawer_bottom(app, owner.sidebar.overlay, owner.links_scroll)
        owner.sidebar.show_detail()
        await asyncio.sleep(.3)
        await capture_window(app, output / (label + '-note.png'))
        assert await owner.open_editor()
        editor = owner.embedded
        assert editor.library is owner
        from .web_checks import wait_for_text
        await wait_for_text(editor.formatted.view, 'Nested Markdown note')
        await editor.flush()
        assert 'Nested Markdown note' in editor.text
        assert await owner.open_editor(), owner.notice.text  # Return to reading.
        assert editor.closed
        # WKWebView may defer an offscreen replacement document. Close the
        # visible Notes Library so the rendered cleanup proof can complete.
        owner.present()
        await asyncio.sleep(.2)
        # Compact navigation retires a hidden article too. Its live DOM must
        # clear even when WKWebView defers an offscreen replacement load.
        owner.sidebar.show_sidebar()
        owner.dispose()
        assert owner.path is None and not owner.rows.children
        if label == 'localcrypt':
            assert owner.provider.closed and not provider.closed
        if getattr(owner.web, '_document_retired', False):
            assert get_os() is OS.ANDROID
            assert owner.web.parent is None
        elif hasattr(owner.web, 'private_closed'):
            # Android deliberately destroys a private WebView; evaluating JS on
            # a destroyed view cannot produce a callback.
            assert owner.web.private_closed
            if owner.web.factory.WebView.__module__.startswith('toga_iOS.'):
                from .web_checks import wait_for_text
                await wait_for_text(owner.web, '', absent='Nested Markdown note')
        else:
            from .web_checks import wait_for_text
            await wait_for_text(owner.web, 'Document closed.', absent='Nested Markdown note')
    assert (ordinary.root / 'Native Obsidian Vault/Projects/Plan.md').read_bytes().startswith(b'# Native plan')
    for path in encrypted.root.rglob('*'):
        if path.is_file():
            assert b'Nested Markdown note' not in path.read_bytes()


def assert_drawer_bottom(app, overlay, scroll, *, footer=None):
    window = app.main_window._impl.native
    height = float(window.bounds.size.height)
    scroll_edge = height
    safe_bottom = float(window.safeAreaInsets.bottom)
    if footer is not None:
        native_footer = footer._impl.native
        frame = native_footer.convertRect(native_footer.bounds, toView=window)
        scroll_edge = float(frame.origin.y)
        assert abs(scroll_edge + float(frame.size.height) + footer.style.margin_bottom - height) <= 2
        button = footer.children[0]._impl.native
        frame = button.convertRect(button.bounds, toView=window)
        assert float(frame.origin.y + frame.size.height) <= height - safe_bottom + 2
        safe_bottom = 0
    for label, native in (('drawer', overlay.container.native), ('scroll viewport', scroll._impl.native)):
        frame = native.convertRect(native.bounds, toView=window)
        bottom = float(frame.origin.y + frame.size.height)
        expected = height if label == 'drawer' else scroll_edge
        assert abs(bottom - expected) <= 2, (label, bottom, expected)
    padding = float(scroll._impl.native.contentInset.bottom)
    assert padding >= safe_bottom + 12, padding
