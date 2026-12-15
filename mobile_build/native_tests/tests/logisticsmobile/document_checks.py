"""Native Back, persisted preferences, document drafts and Markdown ownership."""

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
import gc
from commonUtils.runtime.platform import get_os, OS
from mobile.app.preferences import Preferences
from .web_checks import wait_for_text


async def exercise_loading_layout(app):
    """Long filenames must not enlarge or displace the loading presentation."""
    if get_os() is not OS.IOS:
        return
    from mobile.documents.sources import opening_status
    app.show_home()
    for name in ('Book.epub', 'A very long book filename ' * 12 + '.epub'):
        with opening_status(app, dict(key=name), destination='home'):
            await asyncio.sleep(.3)
            panel = app.routes.body().children[0]
            content = panel.children[1]
            # Native rails and split panes reduce the loading viewport;
            # compare both positions and width in that panel's coordinates.
            viewport = panel._impl.native
            width = float(viewport.bounds.size.width)
            for widget in content.children:
                native = widget._impl.native
                rect = native.convertRect(native.bounds, toView=viewport)
                left, size = float(rect.origin.x), float(rect.size.width)
                assert left >= 31 and left + size <= width - 31
                assert abs(left + size / 2 - width / 2) < 2
            label = content.children[1]
            assert label.text == name
            assert label._impl.native.textAlignment == 1  # Center
            assert label._impl.native.lineBreakMode == 5  # Middle ellipsis


async def exercise_documents(app, passed):
    await exercise_loading_layout(app)
    await exercise_loading_progress(app)
    # Earlier native notebook checks intentionally leave a restorable session.
    # Preserve every existing persistent identity as well as both text drafts.
    expected_sessions = {key: session.identity for key, session in app.workspace.sessions.items()
                         if not session.transient}
    app.show_documents_hub()
    app.document_view_buttons['Recent'].on_press()
    overview = app.routes.body('documents')
    assert app.document_search.parent is None
    search = app.open_document_search()
    assert app.document_search.parent is not None
    assert search.view in app.routes.body('documents').children
    assert app.hub_controller().search.view.scroll.content is app.document_search_results
    if get_os() is OS.ANDROID:
        app._impl.native.getOnBackPressedDispatcher().onBackPressed()
    else:
        app.close_document_search()
    assert not app.documents_search_open and app.document_search.parent is None
    assert app.routes.body('documents') is overview
    assert list(app.document_results.children) == [app.document_recent_list]
    app.show_documents(destination='documents')
    app.editor.value = 'Draft survives actual Back'
    import toga
    app.show_view(toga.Label('Route detail'), route='route-check', title='Route detail')
    assert app.native_host.state.routes['documents'] == ['editor', 'route-check']
    if get_os() is OS.IOS:
        navigation = app.adaptive.secondary if app.adaptive.split is not None else app.native_host.adapter.navigation[app.native_host.destinations.index('documents')]
        # UIKit can ignore a pop requested during the preceding push.
        await asyncio.sleep(.05)
        for _ in range(60):
            if navigation.transitionCoordinator is None:
                break
            await asyncio.sleep(.05)
        navigation.popViewControllerAnimated(False)
    else:
        app._impl.native.getOnBackPressedDispatcher().onBackPressed()
    for _ in range(60):
        if app.native_host.state.routes['documents'] == ['editor']:
            break
        await asyncio.sleep(.05)
    assert app.native_host.state.routes['documents'] == ['editor'], app.native_host.state.routes['documents']
    assert app.body.children[0] is app.document_view
    assert app.editor.value == 'Draft survives actual Back'
    passed.append('native_route_back')
    app.show_settings()
    app.settings_navigation.choose('Appearance')
    app.text_font_size_choice.value = '18'
    app.save_preferences()
    assert Preferences(app.private_root).values['text_font_size'] == '18'
    passed.append('native_preferences')
    app.show_documents()
    app.name.value = 'Native.md'
    app.editor.value = '# Native preview\n'
    app.save_document()
    assert app.store.open(app.current.id).text == '# Native preview\n'
    passed.append('native_documents')
    a, a_editor, a_session = app.current.id, app.editor, app.editor_view.session
    app.editor.value = '# Native preview\nA draft\n'
    app.new_document()
    b, b_session = app.current.id, app.editor_view.session.id
    expected_sessions.update({session.id: session.identity for session in
                              (a_session, app.editor_view.session)})
    app.name.value = 'Other.md'
    # This case edits the native source control, not the formatted DOM. Keep
    # that surface active so an inactive close cannot replace its draft with
    # the WebView's earlier contents. Formatted-input flushing is tested below.
    app.editor_view.edit_mode.value = 'Source'
    app.editor.value = 'B draft\n'
    assert app.editor is not a_editor
    app.show_workspaces()
    app.show_settings()
    app.open_document(a)
    app.show_documents()
    assert app.editor is a_editor
    assert app.editor.value == '# Native preview\nA draft\n'
    from mobile.documents.workspace import Workspace
    restored = Workspace(app.private_root)
    assert not restored.error, restored.error
    identities = {key: session.identity for key, session in restored.sessions.items()}
    assert identities == expected_sessions, (identities, expected_sessions)
    assert app.store.open(b).text == 'B draft\n'
    from unittest.mock import AsyncMock, patch
    # Exercise the session decision and await it before continuing native UI
    # work; the old route-based prompt needed no asynchronous dismissal.
    decision_ready, release_decision = asyncio.Event(), asyncio.Event()
    async def cancel_dialog(dialog):
        decision_ready.set()
        await release_decision.wait()
        return 'cancel'
    with patch.object(app.main_window, 'dialog', new=AsyncMock(side_effect=cancel_dialog)) as decision:
        app.request_close_session(b_session)
        await asyncio.wait_for(decision_ready.wait(), timeout=30)
        pending = app._document_close_tasks[b_session]
        release_decision.set()
        await pending
        decision.assert_awaited_once()
    assert app.close_session(b_session, choice='cancel') is False
    assert b_session in app.workspace.sessions
    app.cancel_close_session(b_session)
    assert app.current.id == b
    app.open_document(a)
    assert app.close_session(b_session, choice='keep')
    assert app.current.id == a
    assert app.store.open(b).text == 'B draft\n'
    app.open_document(b)
    b_session = app.editor_view.session.id
    app.store.path(b, '.data').write_bytes(b'External saved bytes\n')
    assert app.close_session(b_session, choice='save') is False
    assert app.editor.value == 'B draft\n'
    assert app.close_session(b_session, choice='discard')
    # Closing must remain safe after Python releases the editor while native
    # preview replacement callbacks are still queued.
    gc.collect()
    await asyncio.sleep(.1)
    assert app.store.open(b).text == 'External saved bytes\n'
    app.open_document(a)
    app.show_documents()
    app.editor.value = '# Native preview\n'
    missing = app.workspace.open('managed-text', 'f' * 32, 'text')
    app.session_opener(missing.id)()
    assert app.body.children[0].children[0].text == 'Document unavailable'
    assert app.current.id == a
    assert app.close_session(missing.id)
    assert missing.id not in app.workspace.sessions
    app.show_documents()
    passed.append('native_text_workspace')
    with patch.object(app.preview, 'set_content', wraps=app.preview.set_content) as reload:
        app.show_preview()
        reload.assert_not_called()
    try:
        await wait_for_text(app.preview, 'Native preview')
    except RuntimeError:
        # Preserve the original failure. Fresh synthetic sibling views tell us
        # whether this instance or the host's WebKit process startup is stuck.
        from .preview_diagnostics import diagnose_preview
        try:
            await diagnose_preview(app, app.preview)
        except Exception as diagnostic_error:
            print('LOGISTICS_PREVIEW_DIAGNOSTIC_ERROR=' + str(diagnostic_error), flush=True)
        raise
    original_preview = app.preview
    a_session = app.editor_view.session.id
    app.new_document()
    app.editor.value = '# Different preview owner\n'
    app.show_documents()
    app.session_opener(a_session)()
    assert app.current.id == a
    assert app.editor_view.session.view['markdown_mode'] == 'preview'
    await wait_for_text(app.preview, 'Native preview', absent='Different preview owner')
    app.show_documents()
    app.show_preview()
    assert app.preview is original_preview
    await wait_for_text(app.preview, 'Native preview')
    assert not hasattr(app.preview_box, '_workspace_menu_button')
    passed.append('native_markdown_preview')
    from .file_mutation_checks import exercise_file_mutations, exercise_destination_edges
    await exercise_file_mutations(app)
    await exercise_destination_edges(app)


async def exercise_loading_progress(app):
    """Real worker reads must drive percentages, then return to preparation."""
    from pathlib import Path
    from threading import Event
    from mobile.documents.sources import opening_status
    from mobile.ui.loading_progress import reading_stream
    path = Path(app.paths.cache) / 'opening-progress-fixture.bin'
    path.write_bytes(b'x' * (256 * 1024))
    started, released = [Event() for _ in range(4)], [Event() for _ in range(4)]
    def read():
        with path.open('rb') as source, reading_stream(source) as stream:
            for index in range(4):
                assert len(stream.read(64 * 1024)) == 64 * 1024
                started[index].set()
                if not released[index].wait(5):
                    raise RuntimeError('Progress fixture timed out')
    try:
        app.show_home()
        with opening_status(app, dict(key=path.name), destination='home'):
            content = app.routes.body().children[0].children[1]
            bar, status = content.children[2:]
            task = asyncio.create_task(asyncio.to_thread(read))
            try:
                for index in range(4):
                    assert await asyncio.to_thread(started[index].wait, 4)
                    await asyncio.sleep(.15)
                    assert bar.max == 256 * 1024
                    assert abs(bar.value - (index + 1) * 64 * 1024) < 1
                    assert status.text == f'Reading {(index + 1) * 25}%'
                    released[index].set()
                await task
                await asyncio.sleep(.15)
                assert bar.max is None and status.text == 'Preparing document…'
            finally:
                for event in released:
                    event.set()
                await task
    finally:
        path.unlink(missing_ok=True)
