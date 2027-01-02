"""The workspace menu button and reader toolbar items mounted in the native navigation bar."""

import toga
from toga.style import Pack

from ..files.drawer import detach
from ..ui.metrics import TOUCH_TARGET


def menu_button(callback, label='Browse files'):
    from ..ui.control_icons import apply_icon
    button = toga.Button(on_press=callback, style=Pack(width=TOUCH_TARGET, height=TOUCH_TARGET))
    button._workspace_menu_label = label
    if type(button._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import SEL
        native = button._impl.native
        # A scroll starting on this control must not open a drawer on touch-down.
        native.removeTarget(native, action=SEL('onPress:'), forControlEvents=1)
        native.addTarget(native, action=SEL('onPress:'), forControlEvents=1 << 6)
        from ..ui.appearance.surfaces import surface
        button._impl._native_glass_control = True
        surface(button, radius=0, background='transparent', foreground='text', outlined=False)
    return apply_icon(button, 'menu', label)


def mount_native_menu(app, menu, destination):
    """All workspace menus occupy the Documents navigation-bar slot."""
    from ..platform.ios.toolbar import action_state, bar_item, bar_traits
    adapter = app.native_host.adapter
    controller = adapter.content_controller(destination)
    detach(menu)
    menu.app, menu.window = app, app.main_window
    traits = bar_traits(controller)
    state = action_state([menu], traits=traits)
    if getattr(menu, '_native_workspace_state', None) != state:
        menu._native_workspace_item = bar_item(menu, symbol='line.3.horizontal', traits=traits)
        menu._native_workspace_item.accessibilityLabel = getattr(menu, '_workspace_menu_label', 'Browse files')
        menu._native_workspace_item.title = menu._native_workspace_item.accessibilityLabel
        menu._native_workspace_state = state
    item = controller.navigationItem
    item.leftItemsSupplementBackButton = True
    current = item.leftBarButtonItem
    if current is None or current.ptr.value != menu._native_workspace_item.ptr.value:
        item.leftBarButtonItem = menu._native_workspace_item
    return menu._native_workspace_item


def sync_reader_toolbar(app, view, destination=None):
    """Share UIKit's title bar rather than spending a second row on reading."""
    app.refresh_reader_exit(view)
    if not app.routes.apple:
        if type(app._impl).__module__.startswith('toga_android.'):
            from ..platform.android.reader_chrome import sync
            sync(app, view, destination or app.native_host.state.destination)
        return
    adapter = app.native_host.adapter
    destination = destination or app.native_host.state.destination
    controller = adapter.content_controller(destination)
    owned = getattr(app, '_reader_toolbar_controllers', None)
    if owned is None:
        owned = app._reader_toolbar_controllers = set()
    key = controller.ptr.value
    projections = getattr(app, '_reader_toolbar_projections', None)
    if projections is None:
        projections = app._reader_toolbar_projections = {}
    from ..reading.reader_top_band import project, release_other
    release_other(app, view)
    if getattr(view, '_native_reader_buttons', None) is None:
        if key in owned:
            _clear_reader_toolbar(app, controller, key, owned, projections)
        return
    prompt, inline_notice = _reader_toolbar_notice(view, controller)
    if getattr(view, '_notebook_inline_notice', None) is not None and inline_notice is None:
        detach(view._notebook_inline_notice)
        view._notebook_inline_notice = None
    if project(app, view, destination, controller):
        band = view._reader_top_band_state
        view._reader_close_button._native_reader_close_item = None
        title = getattr(view, '_native_reader_title', '')
        title = str(title() if callable(title) else title or '').replace('\n', ' ')
        if str(controller.navigationItem.title or '') != title:
            controller.navigationItem.title = title
        _forget_reader_toolbar_projection(projections, key)
        owned.add(key)
        app._reader_toolbar_controller = controller
        app._reader_toolbar_state = band['signature']
        app._reader_toolbar_prompt = (key, None)
        app._reader_title_controller = controller
        return
    geometry = _mount_reader_trailing(app, view, controller, key, projections)
    if getattr(app, '_reader_toolbar_prompt', None) != (controller.ptr.value, prompt):
        controller.navigationItem.prompt = prompt
        app._reader_toolbar_prompt = (controller.ptr.value, prompt)
    owned.add(key)
    app._reader_toolbar_controller = controller
    _mount_reader_title(view, controller, inline_notice)
    app._reader_title_controller = controller
    # Mounting the title can move Close between the title row and the bar.
    _mount_reader_leading(app, view, controller, key, projections, geometry)


def _forget_reader_toolbar_projection(projections, key):
    projections.pop(key, None)
    projections.pop((key, 'leading'), None)


def _clear_reader_toolbar(app, controller, key, owned, projections):
    """Release this retained tab's reader actions, prompt and title."""
    from ..platform.ios.toolbar import clear_actions
    clear_actions(controller.navigationItem)
    controller.navigationItem.prompt = None
    controller.navigationItem.titleView = None
    owned.discard(key)
    _forget_reader_toolbar_projection(projections, key)
    if getattr(app, '_reader_toolbar_controller', None) == controller:
        app._reader_toolbar_controller = None
        app._reader_toolbar_state = None
        app._reader_toolbar_prompt = None
    if getattr(app, '_reader_title_controller', None) == controller:
        app._reader_title_controller = None
        app._reader_title_state = None


def _reader_toolbar_notice(view, controller):
    """Choose between a navigation prompt and the notebook's inline label."""
    from ..reading.reader_chrome import reader_notice
    notice = reader_notice(view)
    prompt = notice.prompt
    drawing_tools = getattr(view, '_native_drawing_tools', None)
    if (drawing_tools is not None and getattr(view, '_notebook_canvas', None) is not None
            and prompt is not None and not getattr(view, '_reader_fullscreen', False)
            and drawing_tools.wide_landscape(controller)):
        return None, notice.label
    return prompt, None


def _bind_reader_toolbar_buttons(app, buttons):
    for button in buttons:
        detach(button)
        button.app, button.window = app, app.main_window


def _mount_reader_trailing(app, view, controller, key, projections):
    from ..platform.ios.toolbar import action_state, bar_traits, layout_geometry, mount_actions
    detach(view._native_reader_toolbar)
    for control in getattr(view, '_native_reader_hidden', ()):
        detach(control)
    from ..reading.reader_chrome import reader_buttons
    buttons = [] if getattr(view, '_reader_fullscreen', False) else reader_buttons(app, view)
    geometry = layout_geometry(controller)
    state = (action_state(buttons, traits=bar_traits(controller)), geometry)
    _bind_reader_toolbar_buttons(app, buttons)
    # Replacing identical native groups during keyboard/layout notifications
    # cancels UIKit's in-progress menu presentation. Refresh only changed data.
    if projections.get(key) != state:
        # Let UIKit place each action, including More, in the visible bar.
        # Its overflow remains available when system UI takes the space.
        mount_actions(controller, view, buttons, overflow=False)
        projections[key] = state
    app._reader_toolbar_state = state
    return geometry


def _mount_reader_title(view, controller, inline_notice):
    title = getattr(view, '_native_reader_title', None)
    text = str(title() if callable(title) else title or controller.navigationItem.title or '').replace('\n', ' ')
    # UIKit sizes the title inside the actual container, including vertical bars
    # and split panes; don't reserve horizontal gutters for now-vertical actions.
    controller.navigationItem.title = text
    from .document_title_bar import mount_apple_title
    mount_apple_title(view, controller, text)
    if inline_notice is not None and inline_notice.parent is not view:
        from features.notebooks.ink.mobile.native_tools import LANDSCAPE_INSET
        header = view._document_title_header
        inline_notice.style.update(font_size=13, text_align='center', margin=(0, LANDSCAPE_INSET, 6, LANDSCAPE_INSET))
        view.insert(list(view.children).index(header) + 1, inline_notice)
        view._notebook_inline_notice = inline_notice


def _mount_reader_leading(app, view, controller, key, projections, geometry):
    close = getattr(view, '_reader_close_button', None)
    if close is None:
        return
    from ..platform.ios.toolbar import action_state, bar_traits, mount_leading
    frame = getattr(view, '_workspace_frame', None)
    menu = frame.menu if frame is not None else getattr(view, '_workspace_menu_button', None)
    title_controls = getattr(view, '_document_title_controls', ())
    leading = [button for button in (close, menu) if button is not None and button not in title_controls]
    _bind_reader_toolbar_buttons(app, leading)
    state = (action_state(leading, traits=bar_traits(controller)), geometry)
    leading_key = (key, 'leading')
    if projections.get(leading_key) != state:
        mount_leading(controller, leading, replaces_back=True)
        projections[leading_key] = state
    close._native_reader_close_item = close._ios_action_item if close in leading else None
