"""Actual workflow screenshots in a disposable synthetic native test workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

import asyncio
from commonUtils.runtime.platform import get_os, OS
from .fixtures import assert_home_creator

TEST_STAGE = TestStage.REGRESSION


async def wait_for_file_entry(app, path):
    """Native navigation presents its page before its asynchronous listing."""
    for _ in range(600):
        entry = next((entry for entry in app.file_browser.entries
                      if entry.payload['path'] == path), None)
        if entry is not None:
            return entry
        await asyncio.sleep(.05)
    raise AssertionError(('Native file listing did not contain', path,
                          [entry.payload['path'] for entry in app.file_browser.entries],
                          app.file_status.value))


async def open_review_folder_from_shared_files(app):
    """Keep managed collections out of Shared Files and use their own route."""
    assert app.file_storage.value == app.local_browser_root() and app.file_path == ''
    assert await app.browse_files()
    assert not {'Local', 'Received Files'} & {entry.label for entry in app.file_browser.entries}
    await app.parent_file_folder()
    assert not app.routes.screens['files']
    assert await app.browse_hub_folder('UI Review')
    assert app.file_storage.value == 'Local files' and app.file_path == 'UI Review'
    await wait_for_file_entry(app, 'UI Review/Meeting notes.md')


def assert_android_browser_controls(app, controls, *, icons):
    from java import jarray, jint
    viewport = app.main_window._impl.container.native_content
    origin = jarray(jint)(2)
    viewport.getLocationOnScreen(origin)
    density = viewport.getResources().getDisplayMetrics().density
    for control in controls:
        native = control._impl.native
        position = jarray(jint)(2)
        native.getLocationOnScreen(position)
        x, width = position[0] - origin[0], native.getWidth()
        label = getattr(control, 'accessible_name', type(control).__name__)
        assert native.isAttachedToWindow() and native.isShown(), (label, 'Control is not mounted')
        assert x >= -1 and x + width <= viewport.getWidth() + 1, (label, x, width, viewport.getWidth())
        if control in icons:
            assert width >= round(44 * density), (label, width, density)


async def exercise_ui_review(app):
    import base64
    import toga
    if get_os() is OS.IOS:
        from toga_iOS.libs import UIControlEventTouchUpInside
    webp = base64.b64decode('UklGRhwAAABXRUJQVlA4TA8AAAAvAYAAEAcQ/Y8CBiKi/wEA')
    variants = [webp,
        base64.b64decode('UklGRjwAAABXRUJQVlA4IDAAAADQAQCdASoCAAMAAUAmJaACdLoB+AADsAD+8ut//NgVzXPv9//S4P0uD9Lg/9KQAAA='),
        base64.b64decode('UklGRl4AAABXRUJQVlA4WAoAAAAQAAAAAQAAAgAAQUxQSAcAAAAAgICAgICAAFZQOCAwAAAA0AEAnQEqAgADAAFAJiWgAnS6AfgAA7AA/vLrf/zYFc1z7/f/0uD9Lg/S4P/SkAAA')]
    from services.documents.raster.validation import image_dimensions
    from services.documents.readers import PrivateReader
    from commonUtils.runtime.resources.documents import LocalDocuments
    from zipfile import ZipFile
    from .reader_checks import wait_for_reader, assert_comic_centered
    comic = app.storage_root / 'WebP review.cbz'
    with ZipFile(comic, 'w') as archive:
        for index, data in enumerate(variants):
            assert image_dimensions(data) == (2, 3)
            image = toga.Image(src=data)
            assert (image.width, image.height) == (2, 3), 'Native WebP decoding failed'
            thumbnail = await asyncio.to_thread(app.cloud_client.request, 'image_thumbnail',
                data=base64.b64encode(data).decode(), width=20, height=30)
            cover = toga.Image(src=base64.b64decode(thumbnail['data']))
            assert (cover.width, cover.height) == (20, 30)
            archive.writestr(f'page{index + 1}.webp', data)
    original = comic.read_bytes()
    private = PrivateReader(comic.name, original)
    for index, data in enumerate(variants):
        assert private.page(index) == ('image', data)
    record = await asyncio.to_thread(app.reader_manager().catalog.library_store.import_book, LocalDocuments(), comic)
    from unittest.mock import patch
    # Decoder dimensions refer to individual pages; automatic tablet spreads
    # are exercised separately by reader/layout checks.
    with patch.dict(app.preferences.values, comic_layout='single'):
        await app.open_book(record['id'])
        assert app.reader_manager().active.book_reader is not None, app.reader_manager().active.book_status.text
        for index in range(len(variants)):
            await app.readers.active.display_book_page(index)
            image = app.reader_manager().active.book_content.children[0].image
            assert (image.width, image.height) == (2, 3)
    assert comic.read_bytes() == original
    app.readers.close(app.readers.active.session.id)
    print('LOGISTICS_UI_REVIEW=started', flush=True)
    screenshots = []
    toolbar_checks = []
    async def capture(name):
        from .timings import measure
        return await measure(app, 'ui-review-capture', capture_impl(name), screenshot=name)

    async def capture_impl(name):
        print('LOGISTICS_UI_REVIEW=begin:' + name, flush=True)
        from .timings import measure
        await measure(app, 'screenshot-settle', asyncio.sleep(.4))
        if get_os() is OS.IOS:
            destination = app.native_host.state.destination
            body = app.routes.body(destination)
            view = body.children[0] if body.children else None
            if getattr(view, '_native_reader_buttons', None) is not None:
                from .fixtures import ios_toolbar_items
                controller = app.native_host.adapter.content_controller(destination)
                items = ios_toolbar_items(controller)
                for item in items:
                    # An icon-only completion item, such as the Save checkmark,
                    # must retain a spoken label and a native image.
                    assert (item.customView is None and item.accessibilityLabel
                            and (item.title or item.image is not None)), (name, item.accessibilityLabel)
                if items or controller.navigationItem.additionalOverflowItems is not None:
                    toolbar_checks.append(name)
        path = app.storage_root / ('ui-review-' + name + '.png')
        from .fixtures import capture_window
        await capture_window(app, path)
        screenshots.append(str(path))
        print('LOGISTICS_UI_REVIEW=done:' + name, flush=True)

    # Earlier preference regressions deliberately use very large fonts.
    # Review representative screens at the shipped default instead.
    from mobile.app.preferences import DEFAULTS
    app.preferences.save(font_size=DEFAULTS['font_size'])
    await app.open_book(record['id'])
    def current_canvas():
        displayed = app.reader_manager().active.book_content.children[0]
        return displayed.canvases[0] if hasattr(displayed, 'canvases') else displayed
    owner = app.reader_manager().active
    await wait_for_reader(owner)
    await assert_comic_centered(current_canvas, fullscreen=True)
    await capture('comic-page')
    def canvas_height():
        native = current_canvas()._impl.native
        return native.bounds.size.height if get_os() is OS.IOS else native.getHeight()
    full_height = canvas_height()
    if get_os() is OS.IOS:
        assert app.native_host.adapter.controller.isTabBarHidden(), f'Fullscreen lost: {app._comic_chrome_hidden}, detail={app.adaptive.in_detail}, owner={app.readers.active.reader_immersive}'
    await wait_for_reader(owner)
    current_canvas().toggle_controls()
    assert not owner.reader_immersive, 'Comic controls did not open'
    deadline = asyncio.get_running_loop().time() + 15
    while canvas_height() >= full_height:
        assert asyncio.get_running_loop().time() < deadline, ('Comic mode did not reclaim reading space', full_height, canvas_height())
        await asyncio.sleep(.1)
    await wait_for_reader(owner)
    await capture('comic-controls')
    if get_os() is OS.IOS:
        assert app.native_host.adapter.tabs_hidden(), 'Reader revealed destination tabs'
        controller = app._reader_toolbar_controller
        assert not controller.navigationController.isNavigationBarHidden(), 'Reader title bar remained hidden'
        from .fixtures import ios_toolbar_items
        assert ios_toolbar_items(controller) or controller.navigationItem.additionalOverflowItems is not None
    assert canvas_height() < full_height, 'Comic mode did not reclaim reading space'
    await wait_for_reader(owner)
    current_canvas().toggle_controls()
    app.show_home()
    assert not app._comic_chrome_hidden, 'Navigation stayed hidden outside the reader'
    app.readers.close(app.readers.active.session.id)
    app.create_chosen_document('md')
    app.name.value = 'Weekend notes.md'
    app.editor.value = '# Weekend\n\nA draft to continue later.\n'
    app.create_chosen_document('md')
    app.name.value = 'Reading list.md'
    app.editor.value = '# Reading list\n\n- Finish chapter three\n- Start the next comic\n'
    app.show_home()
    await capture('home')
    app.show_documents_hub()
    await capture('documents')
    app.show_documents()
    if get_os() is OS.IOS:
        screens = app.adaptive.detail_routes if app.adaptive.split is not None else app.routes.screens['documents']
        assert str(screens[-1][2].controller.title) == app.name.value
    await capture('editor')
    app.editor.focus()
    await capture('editor-focus')
    if get_os() is OS.IOS:
        from rubicon.objc import SEL
        native = app.editor._impl.native
        assert native.contentInsetAdjustmentBehavior == 2, 'Editor applied automatic insets twice'
        for edge in ('topEdgeEffect', 'bottomEdgeEffect'):
            if native.respondsToSelector(SEL(edge)):
                assert getattr(native, edge).isHidden(), 'Scroll-edge effect can cover typed text'
        native.insertText('\nKeyboard visibility check')
        await capture('editor-typing')
        assert app.store.open(app.current.id).text == app.editor.value
    app.show_preview()
    await capture('markdown')
    app.show_library()
    await capture('library')
    labels = app.readers.catalog.book_labels
    if labels:
        await app.open_book(next(iter(labels.values())))
        await capture('reader')
    app.show_cloud(present=False)
    restore = getattr(app, 'cloud_restore_task', None)
    if restore is not None and not restore.done():
        await restore
    await app.show_files()
    from services.documents.collection_drive import collection_path
    root = collection_path(app.private_root)
    folder = root / 'UI Review'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'Meeting notes.md').write_text('# Meeting notes\n\nA local Markdown file.\n', encoding='utf-8')
    (folder / 'Project brief.txt').write_text('A local text file.', encoding='utf-8')
    (folder / 'Research').mkdir(exist_ok=True)
    (folder / 'WebP comic.cbz').write_bytes(original)
    (folder / 'Cover.webp').write_bytes(webp)
    for leave in (app.show_settings, app.show_documents_hub, app.show_cloud):
        await app.browser_file_location(('Local files', 'UI Review'))
        app.file_browser.search.value = 'Old filter with no matches'
        leave()
        app.show_home()
        assert_home_creator(app)
        app.show_workspaces()
        assert app.native_host.state.destination == 'files'
        assert await app.refresh_folder_hub()
        assert 'All files' in app.folder_picker_choices
        if leave == app.show_settings:
            await capture('folder-picker')
        assert not hasattr(app, 'folder_refresh_button')
        for source, action in (('rclone', app.folder_add_remote_button),
                               ('Network shares', app.folder_add_share_button),
                               ('Local', app.folder_external_button)):
            app.folder_source_buttons[source].on_press()
            if source == 'Local':
                app.folder_local_buttons['External' if get_os() is OS.IOS else 'Others'].on_press()
                if get_os() is OS.IOS:
                    assert action.text == 'Choose folder in Files…'
                assert action.leading_icons == (('storage_drive', ''),)
                native = action._impl.native
                image = native.imageForState(0) if get_os() is OS.IOS else native.getCompoundDrawablesRelative()[0]
                assert image is not None, 'External storage must have a visible drive icon'
            assert list(app.folder_source_actions.children) == [action], source
            assert list(app.folder_picker_header.children) == ([app.folder_credential_row] if source == 'rclone' else [])
            workspaces = app.routes.body('files').children[0]
            if source == 'Local' and get_os() is OS.IOS:
                from mobile.app.destination_header import actions_for
                actions = actions_for(app, workspaces)
                assert workspaces._workspace_search not in actions and app.folder_view_toggle not in actions
                app.folder_local_buttons['Others'].on_press()
                assert not app.folder_source_actions.children
            heading = getattr(workspaces, '_destination_heading_state', None)
            if heading is not None and heading['native_actions']:
                from .fixtures import ios_toolbar_items
                controller = app.native_host.adapter.content_controller('files')
                assert app.folder_view_toggle._ios_action_item in ios_toolbar_items(controller)
            else:
                assert app.folder_view_toggle in workspaces._destination_inline_actions
            assert all(button.enabled for button in app.folder_source_buttons.values())
            assert not app.folder_loading_box.children
        folder = app.folder_buttons['All files']
        assert folder.text == 'Shared Files'
        # Shared Files is a text action below the hierarchy. Folder glyphs
        # belong to actual folder rows; verify one before tapping the root action.
        assert 'UI Review' not in app.folder_buttons
        folder_row = app.folder_buttons['Received Files']
        indicator = next(child for child in folder_row.parent.children
                         if getattr(child, 'control_icon', '') == 'folder')
        if get_os() is OS.IOS:
            assert indicator._impl.native.imageForState(0) is not None
            folder._impl.native.sendActionsForControlEvents(UIControlEventTouchUpInside)
        else:
            assert indicator._impl.native.getCompoundDrawables()[0] is not None
            assert folder._impl.native.performClick()
        for _ in range(100):
            if getattr(app, 'files_view', None) in app.body.children:
                break
            await asyncio.sleep(.05)
        assert app.files_view in app.body.children
        assert app.file_storage.value == app.local_browser_root() and app.file_path == ''
        assert app.file_browser.search.value == ''
        await open_review_folder_from_shared_files(app)
    dialog = toga.ConfirmDialog('Pull folder?', 'From: Example remote:/Comics\nTo: Local/Comics\n\nLocal files may be replaced or removed. Continue?')
    pending = asyncio.create_task(app.main_window.dialog(dialog))
    await asyncio.sleep(.2)
    if get_os() is OS.IOS:
        from .dialog_driver import presented_ios_dialog
        native = await presented_ios_dialog(dialog)
        assert [str(action.title) for action in native.actions] == ['OK', 'Cancel']
        await capture('transfer-confirmation')
        from .dialog_driver import respond_ios_dialog
        await respond_ios_dialog(dialog, False)
    else:
        native = dialog._impl.native
        assert str(native.getButton(-1).getText()) == 'OK'
        assert str(native.getButton(-2).getText()) == 'Cancel'
        assert native.isShowing()
        from android.view import WindowManager
        attributes = native.getWindow().getAttributes()
        assert attributes.flags & WindowManager.LayoutParams.FLAG_DIM_BEHIND
        assert abs(attributes.dimAmount - .5) < .01
        await capture('transfer-confirmation')
        native.getButton(-2).performClick()
    assert not await pending
    from commonUtils.runtime.resources.local import LocalFiles
    from mobile.files.browser_preview import callbacks
    provider = LocalFiles(root)
    thumbnail, _ = callbacks(provider, app.cloud_client)
    for filename in ('WebP comic.cbz', 'Cover.webp'):
        data = await asyncio.to_thread(thumbnail, provider.entry('UI Review/' + filename), (20, 30), lambda: False)
        image = toga.Image(src=data)
        assert (image.width, image.height) == (20, 30)
    await app.browser_file_location(('Local files', 'UI Review'))
    browser = app.file_browser
    browser.open_search()
    await asyncio.sleep(.2)
    header_controls = (browser.location_bar.parent_button, browser.search_button)
    if get_os() is OS.IOS:
        # iPad may mount the browser header in the primary pane while its
        # content container is in the detail pane. Audit mounted controls in
        # their window (and UIKit bar items in their own bar), not that unrelated
        # detail viewport or the unmounted Toga proxy for a native bar item.
        from .rotation_checks import settled_visible_controls
        await settled_visible_controls(app, minimum=2)
    else:
        from commonUtils.testing.waiting import wait_for_assertion
        search = browser._search_navigation
        assert search is not None and search.active and browser.widget.parent is search.view
        await wait_for_assertion(lambda: assert_android_browser_controls(app,
            (browser.search, search.close_button), icons=(search.close_button,)), timeout=5)
    icons = [control.control_icon for control in (*header_controls, app.file_actions_button)]
    assert icons == ['back', 'find', 'overflow'], icons
    if get_os() is OS.IOS:
        browser.close_search()
    else:
        search.close_button.on_press()
        assert not search.active
        await wait_for_assertion(lambda: assert_android_browser_controls(app,
            header_controls, icons=header_controls), timeout=5)
    while browser.tasks:
        await asyncio.gather(*tuple(browser.tasks))
    assert all(not button.text.startswith('✓') for button in browser.buttons.values())
    for row in browser.items.children:
        if isinstance(row, toga.Box):
            assert len(row.children) == 1, 'Browser added a redundant detail row'
            assert not any(isinstance(child, toga.Label) and child.text == 'Folder' for child in row.children[0].children)
    await capture('files')
    browser = app.file_browser
    entry = next(item for item in browser.entries if item.label == 'Meeting notes.md')
    await browser.activate_entry(entry)
    owner = app.private_sessions.active
    assert owner.crypt_reader.name == 'Meeting notes.md'
    owner.crypt_text.value = '# Meeting notes\n\nEdited while testing.\n'
    await capture('local-editor')
    owner.toggle_private_preview()
    await capture('local-markdown')
    app.show_settings()
    assert owner.crypt_text.value == '# Meeting notes\n\nEdited while testing.\n'
    assert owner.crypt_preview not in owner.crypt_content.children
    app.private_sessions.activate(owner.session.id)
    assert app.provider_sessions().active.crypt_text.value == '# Meeting notes\n\nEdited while testing.\n'
    app.private_sessions.close(owner.session.id, discard=True)
    app.show_transfers()
    from .web_checks import wait_for_transfer_surface
    assert app.transfer_view.model['mode'] == 'overview'
    transfer_renderer = await wait_for_transfer_surface(app.transfer_view)
    assert app.cloud_remote not in app.cloud_view.children
    await capture('transfers')
    async def appearance_mode(dark):
        mode = 'dark' if dark else 'light'
        print('LOGISTICS_UI_REVIEW=appearance:' + mode + ':begin', flush=True)
        if get_os() is OS.IOS:
            app.main_window._impl.native.overrideUserInterfaceStyle = 2 if dark else 1
        else:
            from android.content import Context
            from android.app import UiModeManager
            native = app._impl.native
            before = native.hashCode()
            manager = native.getSystemService(Context.UI_MODE_SERVICE)
            manager.setApplicationNightMode(UiModeManager.MODE_NIGHT_YES if dark else UiModeManager.MODE_NIGHT_NO)
            for _ in range(80):
                if bool(native.getResources().getConfiguration().uiMode & 0x30 == 0x20) == dark:
                    break
                await asyncio.sleep(.05)
            assert bool(native.getResources().getConfiguration().uiMode & 0x30 == 0x20) == dark
            assert app._impl.native.hashCode() == before, 'Theme change replaced the live activity'
            print('LOGISTICS_UI_REVIEW=appearance:' + mode + ':native-ready', flush=True)
            app.refresh_native_theme()
        print('LOGISTICS_UI_REVIEW=appearance:' + mode + ':refreshed', flush=True)
        await asyncio.sleep(.3)

    def editor_contrast(widget):
        native = widget._impl.native
        if get_os() is OS.IOS:
            traits = native.traitCollection
            actual = native.textColor.resolvedColorWithTraitCollection(traits)
            from mobile.ui.appearance.surfaces import apple_color
            expected = apple_color('text').resolvedColorWithTraitCollection(traits)
            background = apple_color('surface').resolvedColorWithTraitCollection(traits)
            assert actual.isEqual(expected), 'Editor uses a fixed foreground colour'
            assert not actual.isEqual(background), 'Editor foreground matches its background'
        else:
            from android import R
            from com.google.android.material import R as MaterialR
            foreground = native.getCurrentTextColor()
            background = widget._impl.get_theme_color(MaterialR.attr.colorSurface)
            def luminance(value):
                values = [((value >> shift) & 255) / 255 for shift in (16, 8, 0)]
                values = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4 for channel in values]
                return sum(a * b for a, b in zip(values, (.2126, .7152, .0722)))
            pair = sorted([luminance(foreground), luminance(background)])
            assert (pair[1] + .05) / (pair[0] + .05) >= 4.5, 'Low editor text contrast'
            assert foreground == widget._impl.get_theme_color(R.attr.textColorPrimary)
            bar = app.native_host.adapter.bottom
            selected = bar.getItemTextColor().getColorForState([R.attr.state_checked], foreground)
            assert selected == widget._impl.get_theme_color(R.attr.colorAccent), 'Selected navigation changes the chosen accent'

    for dark in (True, False):
        await appearance_mode(dark)
        mode = 'dark' if dark else 'light'
        app.show_documents()
        draft = app.editor.value
        editor_contrast(app.editor)
        app.editor.focus()
        await capture('editor-' + mode)
        assert app.editor.value == draft
        await app.show_files()
        await app.browser_file_location(('Local files', 'UI Review'))
        browser = app.file_browser
        entry = next(item for item in browser.entries if item.label == 'Meeting notes.md')
        await browser.activate_entry(entry)
        owner = app.private_sessions.active
        editor_contrast(owner.crypt_text)
        await capture('local-editor-' + mode)
        owner.toggle_private_preview()
        await capture('local-markdown-' + mode)
        app.private_sessions.close(owner.session.id, discard=True)
        app.show_home()
        assert app.home_continue is None
        assert_home_creator(app)
        await capture('home-' + mode)
        app.show_workspaces()
        await capture('folder-picker-' + mode)
        await app.show_files()
        await app.browser_file_location(('Local files', 'UI Review'))
        await capture('files-' + mode)
        app.show_settings()
        await capture('settings-' + mode)
        app.settings_navigation.choose('Workspaces')
        await capture('settings-folder-hub-' + mode)
    if get_os() is OS.IOS:
        app.main_window._impl.native.overrideUserInterfaceStyle = 0
    else:
        from android.app import UiModeManager
        from android.content import Context
        app._impl.native.getSystemService(Context.UI_MODE_SERVICE).setApplicationNightMode(UiModeManager.MODE_NIGHT_AUTO)
    from .workspace_checks import exercise_workspace
    workspace = await exercise_workspace(app)
    return {**workspace, 'screenshots': screenshots, 'transfer_renderer': transfer_renderer,
            'reader_toolbar_checks': toolbar_checks, 'tap_to_open_tested': True,
            'provider_preview_cleanup_tested': True, 'light_dark_contrast_tested': True, 'theme_change_retains_drafts': True, 'synthetic_workspace': True}
