"""Document titles in headers and bars, with storage identity rows using the file browser's icon and caption roles."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass

from services.mobile_prompts import message as prompt_message

import toga
from toga.style import Pack
from toga.style.pack import ROW
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT
from ..ui.appearance.surfaces import surface, template_icon
from commonUtils.ui.native.appearance import accessible_name
from ..ui.bundled_icons import icon
from ..files.browser_location import BrowserStatusLabel


def storage_identity(copies=None, reader=None):
    from services.documents.storage import document_sources, document_writable
    # A downloaded-copy catalog can serve many files. The open reader's
    # source identifies the actual provider for this document.
    content = getattr(reader, 'source', None)
    resource = getattr(copies, 'resource', None)
    sources = tuple(document_sources(copies, resource, content))
    remote = any(getattr(source, 'remote_storage', False) for source in sources)
    private = any(getattr(source, 'private', False) for source in sources)
    encrypted = any(getattr(source, 'encrypted', False) for source in sources) or (private and not remote)
    label = next((getattr(source, 'storage_label') for source in sources
                  if getattr(source, 'storage_label', None)), 'Cloud' if remote else 'On-device')
    parts = [label]
    if encrypted:
        parts.append('Unlocked')
        if not remote:
            parts.append('Encrypted Copy')
    if any(getattr(source, 'session_only', False) for source in sources) or private and not remote:
        parts.append('🕵️ Session-Only')
    if not document_writable(copies, resource, content, reader):
        parts.append('(Read-Only)')
    return ' · '.join(parts), remote, encrypted


def install_document_location(view, *, copies=None, reader=None):
    existing = getattr(view, '_document_location_row', None)
    if existing is not None and existing in view.children:
        view.remove(existing)
    from services.documents.storage import document_sources
    text, remote, encrypted = storage_identity(copies, reader)
    external = any(getattr(source, 'external_storage', False) for source in
                   document_sources(copies, getattr(copies, 'resource', None), getattr(reader, 'source', None)))
    row = toga.Box(style=Pack(direction=ROW, align_items='center', margin_left=6, margin_right=6, margin_bottom=4))
    kinds = [('storage_remote' if remote else 'storage_local', 'Online folder' if remote else 'On-device folder')]
    if external:
        kinds = [('storage_drive', 'External folder')]
    if encrypted:
        kinds.append(('folder_unlocked', 'Encrypted folder, unlocked'))
    row.add(toga.Box(style=Pack(flex=1)))
    for name, label in kinds:
        indicator = template_icon(toga.ImageView(icon(name), style=Pack(width=12, height=12, margin_right=4)))
        accessible_name(indicator, label)
        surface(indicator, radius=0, background='transparent', foreground=name if name.startswith('folder_') else 'file_icon',
                outlined=False, eink_outlined=False)
        row.add(indicator)
    caption = BrowserStatusLabel(text, style=Pack(font_size=17 * .75, margin=0))
    accessible_name(caption, text)
    surface(caption, radius=0, background='transparent', foreground='muted', outlined=False, eink_outlined=False)
    row.add(caption)
    row.add(toga.Box(style=Pack(flex=1)))
    view.insert(0, row)
    frame = getattr(view, '_reading_frame_owner', None)
    if frame is not None:
        if existing in frame.controls:
            frame.controls.remove(existing)
            frame.top_controls -= 1
        frame.controls.insert(0, row)
        frame.top_controls += 1
    view._document_location_row = row
    view._document_storage_status = text
    view._document_storage_kinds = kinds


def remove_location_row(view):
    """The native subtitle replaces the content row, including after fullscreen."""
    row = getattr(view, '_document_location_row', None)
    if row is None:
        return
    if row.parent is not None:
        row.parent.remove(row)
    frame = getattr(view, '_reading_frame_owner', None)
    if frame is not None and row in frame.controls:
        frame.controls.remove(row)
        frame.top_controls -= 1


def side_title_header(view):
    header = getattr(view, '_document_title_header', None)
    parent = view if getattr(view, '_reader_top_band_state', None) else getattr(view, '_document_title_parent', view)
    return header if header is not None and header.parent is parent else None


def side_title_reader(view):
    if side_title_header(view) is not None or getattr(view, '_canvas_document_title', False):
        return view
    for child in getattr(view, 'children', ()):
        reader = side_title_reader(child)
        if reader is not None:
            return reader
    return None


def empty_bar_title():
    from rubicon.objc import ObjCClass
    placeholder = ObjCClass('UIView').alloc().init()
    placeholder.accessibilityElementsHidden = True
    return placeholder


def place_title_in_header(header, title, subtitle, *, center_label=False):
    from commonUtils.ui.native.keyboard import native_value
    from ..files.folder_title import storage_title_height
    # UIKit may have compressed this view in a previous navigation bar.
    # Reserve its designed height before attaching or reusing it in the reader.
    content = getattr(header, '_title_content', header)
    height = storage_title_height(subtitle)
    if content is not header:
        height = max(height, content.style.height or 0)
    if header.style.height != height:
        header.style.height = height
    host = content._impl.native
    if native_value(title.superview) == host:
        return
    previous = getattr(header, '_mounted_title', None)
    if previous is not None and previous != title:
        # UIKit can reparent a retained title during adaptive bar changes.
        # Retire the previous title even when its current superview has moved.
        previous.removeFromSuperview()
    host.addSubview(title)
    if center_label and not subtitle:
        # Move a fitting filename with the middle of the pane. Resizing a
        # full-width label can redraw its glyphs at the destination width first.
        title.translatesAutoresizingMaskIntoConstraints = False
        title.centerXAnchor.constraintEqualToAnchor(host.centerXAnchor).active = True
        title.centerYAnchor.constraintEqualToAnchor(host.centerYAnchor).active = True
        title.heightAnchor.constraintEqualToAnchor(host.heightAnchor).active = True
        title.widthAnchor.constraintLessThanOrEqualToAnchor(host.widthAnchor).active = True
    else:
        title.translatesAutoresizingMaskIntoConstraints = True
        title.frame = host.bounds
        title.autoresizingMask = 2 | 16  # Flexible width and height.
    header._mounted_title = title


def show_location(view, title, location):
    window = view.window
    if window is None:
        return
    if location:
        view.app.loop.create_task(prompt_message(window, title, str(location)))


def show_document_path(view):
    if view.window is not None:
        show_location(view, 'Document location', view._document_path())


_apple_hold_target = None


def bind_apple_hold(view, native, callback=show_document_path):
    from rubicon.objc import ObjCClass, SEL, objc_method
    from weakref import ref
    global _apple_hold_target
    if _apple_hold_target is None:
        class LogisticsDocumentTitleHold(ObjCClass('NSObject')):
            @objc_method
            def hold_(self, gesture) -> None:
                owner = self.owner()
                if owner is not None and int(gesture.state) == 1:
                    self.callback(owner)
        _apple_hold_target = LogisticsDocumentTitleHold
    target = _apple_hold_target.alloc().init()
    target.owner = ref(view)
    target.callback = callback
    gesture = ObjCClass('UILongPressGestureRecognizer').alloc().initWithTarget(target, action=SEL('hold:'))
    native.userInteractionEnabled = True
    native.addGestureRecognizer(gesture)
    view._title_hold_target = target


def bind_android_hold(view, label, callback=show_document_path):
    from android.view import View
    from java import dynamic_proxy
    from weakref import ref
    owner = ref(view)
    class Hold(dynamic_proxy(View.OnLongClickListener)):
        def onLongClick(self, widget):
            current = owner()
            if current is not None:
                callback(current)
            return True
    label.setOnLongClickListener(Hold())


def notebook_title_layout(controller):
    """Keep the canvas title on the two Duo displays with side actions."""
    from ..ui.fold_layout import is_iphone_duo
    from ..platform.ios.toolbar import vertical_edge
    if not is_iphone_duo() or not vertical_edge(controller):
        return 'native'
    native = controller.view
    window = getattr(native, 'window', None)
    window = window() if callable(window) else window
    size = (window if window is not None else native).bounds.size
    if size.width > size.height >= 560:
        return 'inline'
    if 0 < size.width < 540 and size.height > size.width:
        return 'stacked'
    return 'native'


@dataclass(frozen=True)
class _AppleTitlePlacement:
    owner: str
    edge: int
    controls: tuple
    notes_close: object
    tools: object
    compact_tools: bool
    stacked_notebook: bool
    wide_notebook: bool


def _apple_title_placement(view, controller, band, *, notebook):
    from ..platform.ios.toolbar import vertical_edge
    edge = vertical_edge(controller)
    notes_controls = getattr(view, '_notes_title_controls', ())
    if notes_controls:
        controls = notes_controls[1:] if edge else notes_controls
    else:
        controls = getattr(view, '_document_title_controls', ())
    tools = getattr(view, '_native_drawing_tools', None)
    can_place_drawing_tools = tools is not None and not controls and band is None
    compact_tools = can_place_drawing_tools and tools.fits(controller)
    stacked_notebook = can_place_drawing_tools and tools.stacked_portrait(controller)
    wide_notebook = (can_place_drawing_tools and not getattr(view, '_reader_fullscreen', False)
                     and tools.wide_landscape(controller))
    frame = getattr(view, '_reading_frame_owner', None)
    route_title = getattr(view, '_ios_toolbar_document_title', False)
    content_title = (controls or compact_tools or wide_notebook or stacked_notebook
                     or (not notebook and edge and (frame is not None or route_title or hasattr(view, '_document_path'))))
    owner = 'top-band' if band is not None else 'content' if content_title else 'native'
    return _AppleTitlePlacement(owner, edge, controls, notes_controls[0] if notes_controls else None,
                                tools, compact_tools, stacked_notebook, wide_notebook)


def _apple_title_width(available, placement):
    if placement.controls:
        widths = (button.style.width for button in placement.controls)
        gutters = (32 if placement.edge else 16) + sum(
            (width if isinstance(width, (int, float)) else 48) + 8 for width in widths)
    else:
        gutters = 32 if placement.edge or placement.stacked_notebook else 216
    return max(44, available - gutters)


def _mount_canvas_title(view, navigation_item):
    # The filename and live drawing buttons share the canvas header.
    remove_location_row(view)
    header = getattr(view, '_document_title_header', None)
    if header is not None and header.parent is not None:
        header.parent.remove(header)
    placeholder = getattr(view, '_canvas_empty_title', None)
    if placeholder is None:
        placeholder = view._canvas_empty_title = empty_bar_title()
    navigation_item.titleView = placeholder


def _build_apple_title(view):
    from ..files.folder_title import storage_title
    title, status, kinds, width, leading, bold, size = view._document_title_build
    view._document_title_view = storage_title(title, status, kinds, width, leading=leading, bold=bold, title_size=size)
    if hasattr(view, '_document_path'):
        bind_apple_hold(view, view._document_title_view)


def _refresh_apple_title(view, title, width, placement):
    leading = placement.compact_tools != placement.wide_notebook
    state = (title, getattr(view, '_document_storage_status', ''), tuple(getattr(view, '_document_storage_kinds', ())), width, leading)
    if getattr(view, '_document_title_state', None) != state:
        view._document_title_build = (*state, placement.notes_close is not None,
                                      getattr(view, '_native_reader_title_size', 17))
        _build_apple_title(view)
        view._document_title_state = state
    return state[1]


def release_bar_title(view, navigation_item):
    """Take the title out of UIKit's bar without moving the view the bar held.

    UIKit retires a replaced titleView on its next bar layout by removing it
    from whatever superview it has by then. Moved into the reader's own header,
    it would show for one frame and vanish, so that header gets a fresh copy.
    """
    current = getattr(navigation_item, 'titleView', None)
    if current is None:
        return
    navigation_item.titleView = None
    if current == getattr(view, '_document_title_view', None) and hasattr(view, '_document_title_build'):
        _build_apple_title(view)


def _register_title_header(frame, header):
    if frame is not None and header not in frame.controls:
        frame.controls.insert(0, header)
        frame.top_controls += 1


def _mount_band_title(view, navigation_item, frame, band, subtitle):
    # An independent title refresh keeps the active content owner until project() retires it.
    header = band['header']
    row = header.children[0]
    view._document_title_header = header
    release_bar_title(view, navigation_item)
    _register_title_header(frame, header)
    if not getattr(view, '_reader_fullscreen', False):
        if header.parent is not view:
            if header.parent is not None:
                header.parent.remove(header)
            view.insert(0, header)
        place_title_in_header(row, view._document_title_view, subtitle)


def _mount_content_title(view, controller, frame, placement, subtitle, was_mounted):
    from ..files.folder_title import storage_title_height
    # UIKit can reposition its titleView after content layout. Keep this title above the page.
    header = getattr(view, '_document_title_header', None)
    controls = placement.controls
    close = placement.notes_close
    title_height = max(COMPACT_BUTTON_HEIGHT if close is not None else 48, storage_title_height(subtitle))
    if header is None:
        top = 0 if close is not None or placement.stacked_notebook else 6
        # The Notes Library's navigation row follows its title row directly: both
        # are full touch-height rows, so a gap between them only wastes space.
        bottom = 0 if getattr(view, '_epub_reader', False) or close is not None else 6
        header = view._document_title_header = toga.Box(style=Pack(margin_top=top, margin_bottom=bottom))
        if close is not None:
            surface(header, radius=0, background='alternate', outlined=False)
        header._empty_bar_title = empty_bar_title()
        if controls:
            header.style.direction = ROW
            header.style.align_items = 'center'
            if close is None:
                header.style.margin_left = header.style.margin_right = 8
            header._title_content = toga.Box(style=Pack(flex=1, height=title_height,
                                                        margin_left=8, margin_right=8))
            for button in controls:
                if button.parent is not None:
                    button.parent.remove(button)
            header.add(*controls[:-1], header._title_content, controls[-1])
    if close is not None:
        inset = 4 if view._notes_compact_title else 8
        header._title_content.style.margin_left = header._title_content.style.margin_right = inset
        _, files, links = view._notes_title_controls
        close.style.margin_left = 0 if placement.edge else inset
        files.style.margin_left = inset if placement.edge else 0
        links.style.margin_right = inset
        if placement.edge and close.parent is header:
            header.remove(close)
        elif not placement.edge and close.parent is not header:
            if close.parent is not None:
                close.parent.remove(close)
            header.insert(0, close)
    if controls:
        header._title_content.style.height = title_height
    if controller.navigationItem.titleView != header._empty_bar_title:
        release_bar_title(view, controller.navigationItem)
        controller.navigationItem.titleView = header._empty_bar_title
    _register_title_header(frame, header)
    if getattr(view, '_reader_fullscreen', False):
        if was_mounted:
            header.parent.remove(header)
        return
    if not was_mounted:
        getattr(view, '_document_title_parent', view).insert(0, header)
    if placement.compact_tools:
        placement.tools.mount(header, controller)
    elif placement.wide_notebook:
        from features.notebooks.ink.mobile.native_tools import LANDSCAPE_INSET
        header.style.margin_left = header.style.margin_right = LANDSCAPE_INSET
    elif not controls:
        header.style.margin_left = header.style.margin_right = 0
    place_title_in_header(header, view._document_title_view, subtitle, center_label=close is not None)


def _mount_native_title(view, navigation_item, frame, was_mounted):
    header = getattr(view, '_document_title_header', None)
    if frame is not None and header in frame.controls:
        frame.controls.remove(header)
        frame.top_controls -= 1
    if was_mounted:
        header.parent.remove(header)
    if getattr(navigation_item, 'titleView', None) != view._document_title_view:
        navigation_item.titleView = view._document_title_view


def mount_apple_title(view, controller, title):
    notebook = getattr(view, '_canvas_document_title', False)
    has_identity = hasattr(view, '_document_storage_status') or hasattr(view, '_document_path')
    if notebook:
        layout = notebook_title_layout(controller) if has_identity else 'auto'
        view._notebook_title_layout = layout
        if layout != 'native':
            _mount_canvas_title(view, controller.navigationItem)
            return
    if not has_identity:
        controller.navigationItem.titleView = None
        return
    band = getattr(view, '_reader_top_band_state', None)
    if band is not None and band['controller'] != controller:
        from ..reading.reader_top_band import restore
        restore(view)
        band = None

    placement = _apple_title_placement(view, controller, band, notebook=notebook)
    if placement.notes_close is not None:
        view._document_title_controls = placement.controls
    tools = placement.tools
    if tools is not None and not placement.compact_tools and tools.header is not None:
        tools.close()
    available = float(controller.view.bounds.size.width) or float(view.window._impl.native.bounds.size.width)
    width = _apple_title_width(available, placement)
    if placement.notes_close is not None:
        view._notes_compact_title = not placement.edge and available < 600
    frame = getattr(view, '_reading_frame_owner', None)
    subtitle = _refresh_apple_title(view, title, width, placement)
    remove_location_row(view)
    if placement.owner == 'top-band':
        _mount_band_title(view, controller.navigationItem, frame, band, subtitle)
        return
    was_mounted = side_title_header(view) is not None
    if placement.owner == 'content':
        _mount_content_title(view, controller, frame, placement, subtitle, was_mounted)
    else:
        _mount_native_title(view, controller.navigationItem, frame, was_mounted)
    if was_mounted != (side_title_header(view) is not None):
        container = getattr(view._impl, 'container', None)
        if container is not None:
            view.app.native_host.adapter.layout_content(container)


def mount_android_subtitle(view, status, *, dark):
    """Place storage icons and caption together below Android's centered title."""
    if not hasattr(view, '_document_storage_status'):
        return
    from android.view import Gravity, View
    from android.widget import LinearLayout, ImageView, TextView
    from android.graphics import Color
    from ..ui.palette import android_palette
    parent = status.getParent()
    previous = getattr(view, '_android_storage_subtitle', None)
    state = (status, view._document_storage_status, tuple(view._document_storage_kinds), dark)
    if getattr(view, '_android_storage_state', None) != state:
        if previous is not None and previous.getParent() is not None:
            previous.getParent().removeView(previous)
        context = status.getContext()
        row = LinearLayout(context)
        row.setGravity(Gravity.CENTER)
        density = row.getResources().getDisplayMetrics().density
        colors = android_palette(dark)
        for name, label in view._document_storage_kinds:
            image = ImageView(context)
            image.setImageBitmap(icon(name)._impl.native)
            image.setColorFilter(Color.parseColor(colors['accent']))
            image.setContentDescription(label)
            params = LinearLayout.LayoutParams(round(12 * density), round(12 * density))
            params.rightMargin = round(4 * density)
            row.addView(image, params)
        caption = TextView(context)
        caption.setSingleLine(True)
        from commonUtils.ui.readers.layout import READER_LAYOUT
        caption.setTextSize(READER_LAYOUT.caption_size)
        caption.setTextColor(Color.parseColor(colors['muted']))
        caption.setText(view._document_storage_status)
        row.addView(caption, LinearLayout.LayoutParams(-2, -2))
        parent.addView(row, LinearLayout.LayoutParams(-1, -2))
        view._android_storage_subtitle = row
        view._android_storage_state = state
    view._android_storage_subtitle.setVisibility(View.GONE if status.getVisibility() == View.VISIBLE else View.VISIBLE)
    remove_location_row(view)
