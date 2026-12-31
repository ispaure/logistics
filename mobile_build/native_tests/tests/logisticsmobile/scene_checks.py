"""System scene identity, screen geometry and document ownership on Apple devices."""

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
import os
from types import SimpleNamespace


def side_by_side(first, second):
    windows = [owner.main_window._impl.native for owner in (first, second)]
    screen = windows[0].windowScene.screen
    same_screen = screen == windows[1].windowScene.screen
    frames = []
    visible = same_screen
    for window in windows:
        scene = window.windowScene
        rect = window.convertRect(window.bounds, toCoordinateSpace=scene.screen.coordinateSpace)
        x, y = float(rect.origin.x), float(rect.origin.y)
        w, h = float(rect.size.width), float(rect.size.height)
        bounds = scene.screen.coordinateSpace.bounds
        left, top = float(bounds.origin.x), float(bounds.origin.y)
        right, bottom = left + float(bounds.size.width), top + float(bounds.size.height)
        frames.append((max(x, left), max(y, top), min(x + w, right), min(y + h, bottom)))
        visible &= int(scene.activationState) in (0, 1) and not window.isHidden() and float(window.alpha) > 0
    a, b = sorted(frames)
    adjacent = (visible and a[2] > a[0] and b[2] > b[0] and a[2] <= b[0] + 1
                and min(a[3], b[3]) > max(a[1], b[1]))
    return dict(same_screen=same_screen, visible=visible, visible_frames=frames, side_by_side=adjacent)


async def exercise_scenes(app):
    manager = app.scene_manager
    if type(app._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass
        if ObjCClass('UIDevice').currentDevice.userInterfaceIdiom == 1:
            assert manager.supported, 'iPad scene configuration is missing.'
        if os.environ.get('LOGISTICS_SIDE_BY_SIDE_PROBE') == '1':
            assert manager.supported, 'Side-by-side qualification requires a multi-window display.'
    if not manager.supported:
        assert len(manager.owners.hosts) == 1
        return
    for session in list(app.workspace.sessions.values()):
        if session.transient:
            assert app.close_session(session.id)
    assert manager.new_window()
    for _ in range(100):
        candidates = [host for host in manager.owners.hosts.values() if host is not app]
        if candidates and getattr(candidates[0], 'scene_active', False):
            break
        await asyncio.sleep(.1)
    assert len(manager.owners.hosts) == 2, manager.error
    child = next(host for host in manager.owners.hosts.values() if host is not app)
    child.show_documents()
    assert child.main_window._impl.native.windowScene != app.main_window._impl.native.windowScene
    assert child.main_window._impl.native.windowScene is not None
    if type(app._impl).__module__.startswith('toga_iOS.'):
        from mobile.ui.fold_layout import is_iphone_duo
        required = is_iphone_duo() or os.environ.get('LOGISTICS_SIDE_BY_SIDE_PROBE') == '1'
        for _ in range(100 if required else 1):
            app.scene_geometry = side_by_side(app, child)
            if app.scene_geometry['side_by_side'] or not required:
                break
            await asyncio.sleep(.1)
        if required:
            assert app.scene_geometry['side_by_side'], app.scene_geometry
    assert child.routes is not app.routes and child.editor is not app.editor
    from services.documents.collection_drive import collection_path
    local = collection_path(app.private_root)
    local.mkdir(parents=True, exist_ok=True)
    path = local / 'Duo shared recent.txt'
    path.write_text('Ordinary file shared between windows.')
    source = dict(type='local', path=str(path))
    try:
        app.recent_documents.remember_file(SimpleNamespace(kind='text', title=path.name), source)
        child.show_documents_hub(collection='Recent')
        assert any(item.title == path.name for item, _ in child.hub_controller().recent_items())
        child.show_workspaces()
        folder = child.folder_controller()
        assert folder.folder_picker_view is not None and folder.folder_picker_view.window == child.main_window
        assert set(folder.folder_source_buttons) == {'Local'}
        assert set(folder.folder_local_buttons) == {'Rclone', 'Others', 'External'}
        folder.folder_local_buttons['External'].on_press()
        assert folder.external_tab.selected()
        folder.folder_local_buttons['Others'].on_press()
    finally:
        app.recent_documents.forget('file-reference', app.recent_documents.reference_id(
            app.recent_documents.normalize_source(source)))
        path.unlink()
    before_font = app.preferences.values['text_font_size']
    after_font = '20' if before_font == '18' else '18'
    child.show_settings()
    child.settings_navigation.choose('Appearance')
    try:
        app.preferences.save(text_font_size=after_font)
        await asyncio.sleep(0)
        assert child.text_font_size_choice.value == after_font
    finally:
        app.preferences.save(text_font_size=before_font)
    child.show_documents(resume=True)
    original = app.current.id
    original_text = app.editor.value
    app.editor.value = 'Original window draft\n'
    child.editor.value = 'Independent window draft\n'
    child_key = child.current.id
    from unittest.mock import patch
    from commonUtils.ui.native.keyboard import native_value
    from .dialog_driver import presented_ios_dialog, respond_ios_dialog
    seen = asyncio.get_running_loop().create_future()
    dismissed = asyncio.Event()
    show = child.main_window.dialog
    async def observe(dialog):
        seen.set_result(dialog)
        try:
            return await show(dialog)
        finally:
            dismissed.set()
    with patch.object(child.main_window, 'dialog', new=observe):
        assert not child.open_document(original)
        dialog = await asyncio.wait_for(seen, 5)
        native = await presented_ios_dialog(dialog)
        assert str(native.message) == 'This document is already open in another Logistics window.'
        assert native_value(native.view.window).windowScene == child.native_scene
        await respond_ios_dialog(dialog, 'ok')
        await asyncio.wait_for(dismissed.wait(), 5)
    assert child.current.id == child_key
    child.show_settings()
    app.show_documents()
    assert app.editor.value == 'Original window draft\n'
    assert child.editor.value == 'Independent window draft\n'
    # Keep the launch-scene diagnostic opt-in: this beta simulator can
    # terminate the process instead of delivering an in-process close callback.
    app.original_scene_close_tested = False
    app.scene_environment_limit = 'Physical original-window closure and process restoration remain unverified; the beta simulator may terminate the launch scene process.'
    if os.environ.get('LOGISTICS_PRIMARY_SCENE_PROBE') == '1':
        # A system close of the original scene preserves its warm owner and lets
        # that same window move to a replacement scene without another writer.
        from rubicon.objc import ObjCClass, ObjCInstance, Block, objc_id
        previous_scene = app.native_scene
        previous_identifier = str(previous_scene.session.persistentIdentifier)
        disconnects = manager.primary_disconnects
        errors = []
        error_handler = Block(lambda error: errors.append(str(ObjCInstance(error).localizedDescription)), None, objc_id)
        ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
            child.native_scene.session, userActivity=None, options=None, errorHandler=error_handler)
        for _ in range(100):
            if child.scene_active and not app.scene_active:
                break
            await asyncio.sleep(.1)
        await asyncio.sleep(.5)
        options = ObjCClass('UIWindowSceneDestructionRequestOptions').alloc().init()
        ObjCClass('UIApplication').sharedApplication.requestSceneSessionDestruction(
            previous_scene.session, options=options, errorHandler=error_handler)
        for _ in range(100):
            opened = {str(session.persistentIdentifier) for session in ObjCClass('UIApplication').sharedApplication.openSessions.allObjects()}
            if previous_identifier not in opened or errors:
                break
            await asyncio.sleep(.1)
        app.original_scene_close_tested = previous_identifier not in opened
        if app.original_scene_close_tested:
            manager.reconcile_scenes()
            assert manager.primary_disconnects > disconnects, (errors, list(manager.owners.hosts), list(manager.scenes))
            for _ in range(100):
                if not manager.primary_disconnected:
                    break
                await asyncio.sleep(.1)
            if manager.primary_disconnected:
                assert manager.new_window()
            for _ in range(100):
                if not manager.primary_disconnected and app.native_scene != previous_scene and app.scene_active:
                    break
                await asyncio.sleep(.1)
            assert not manager.primary_disconnected
            assert app.native_scene != previous_scene
            assert app.current.id == original and app.editor.value == 'Original window draft\n'
            if not child.active_host:
                saved_workspace = child.window_id
                assert manager.deferred_workspace == saved_workspace
                assert app.store.open(child_key).text == 'Independent window draft\n'
                assert manager.new_window()
                for _ in range(100):
                    child = manager.owners.hosts.get(saved_workspace)
                    if child is not None and getattr(child, 'scene_active', False):
                        break
                    await asyncio.sleep(.1)
                assert child is not None and child.scene_active
            assert child.editor.value == 'Independent window draft\n'
            assert len(manager.owners.hosts) == 2
        else:
            # The retained beta simulator can veto destruction of its launch scene
            # without reporting an error. Preserve that limit in the evidence; the
            # mandatory second-scene close/restore checks still run below.
            app.scene_environment_limit = 'Launch-scene destruction was vetoed by the simulator; physical original-window closure remains unverified.'
    child.checkpoint()
    assert manager.close_window(child)
    for _ in range(100):
        if len(manager.owners.hosts) == 1:
            break
        await asyncio.sleep(.1)
    assert len(manager.owners.hosts) == 1
    assert not child.active_host
    assert app.store.open(child_key).text == 'Independent window draft\n'
    assert manager.new_window(workspace_id=child.window_id)
    for _ in range(100):
        hosts = [host for host in manager.owners.hosts.values() if host is not app]
        if hosts and getattr(hosts[0], 'scene_active', False):
            break
        await asyncio.sleep(.1)
    restored = hosts[0]
    assert restored.window_id == child.window_id
    assert restored.current.id == child_key
    assert restored.editor.value == 'Independent window draft\n'
    assert restored.native_host.state.destination == 'settings'
    assert manager.close_window(restored)
    for _ in range(100):
        if len(manager.owners.hosts) == 1:
            break
        await asyncio.sleep(.1)
    assert len(manager.owners.hosts) == 1
    app.editor.value = original_text
