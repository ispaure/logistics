"""Read platform edge geometry; shared reader policy owns the calculations."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.readers.layout import READER_LAYOUT, rounded_clearance, remaining_clearance


def page_footer(view):
    """Find reader progress controls regardless of their current layout axis."""
    footer = getattr(view, '_reader_page_footer', None)
    if footer is not None:
        return footer
    for child in getattr(view, 'children', ()):
        footer = page_footer(child)
        if footer is not None:
            return footer
    return None


def passive_caption_tail(view):
    """Measure the noninteractive space below the reader's touch row."""
    footer = page_footer(view)
    if footer is None or footer.vertical:
        return 0
    return max(0, footer.widget.layout.content_height - footer.row.layout.content_height)


def _caption_margins(footer, home):
    height = footer.spacer.layout.content_height
    original = max(-10, min(2, home - 4 - height)) if home > 4 else -10
    return original, 2


def footer_bottom_extension(view, home):
    footer = page_footer(view)
    if footer is None or footer.vertical:
        return 0
    tail, limit = passive_caption_tail(view), max(0, home - 4)
    offset = getattr(getattr(footer, 'slider', None), '_reader_track_offset', 0)
    if not offset:
        return min(tail, limit)
    # User-selected midpoint between the original low footer and the raised
    # version. Average both caption tails as well as their bottom extensions.
    original, raised = _caption_margins(footer, home)
    current = footer.badge.style.margin_top
    original_tail = max(0, tail + original - current)
    raised_tail = max(0, tail + raised - current)
    return (min(original_tail + offset, limit) + min(raised_tail, limit)) / 2


def footer_touch_extension(view, home):
    """The intentional lower hit padding of the selected midpoint footer."""
    return max(0, footer_bottom_extension(view, home) - passive_caption_tail(view))


def clear_notebook_rail(web):
    binding = getattr(web, '_notebook_rail_binding', None)
    if binding is not None:
        blur, _, _ = binding
        blur.removeFromSuperview()
        web._notebook_rail_binding = None


def notebook_canvas_edges(view, container, edge, window):
    """Extend live paper behind the side rail and blur only the rail area."""
    web = getattr(view, '_notebook_canvas', None)
    if web is None or web.parent is not view:
        return False
    left = float(container.left_inset) if edge == 1 else 0
    right = float(container.right_inset) if edge == 2 else 0
    if left or right:
        from ..platform.ios.content_background import reduce_transparency
        if reduce_transparency():
            left = right = 0
    if left or right:
        layout_notebook_rail(web, container, left, right)
    else:
        clear_notebook_rail(web)
    changed = (web.style.margin_left, web.style.margin_right) != (-left, -right)
    if changed:
        web.style.margin_left, web.style.margin_right = -left, -right
    canvas = web._impl.native
    frame = canvas.convertRect(canvas.bounds, toView=window)
    safe_bottom = float(window.bounds.size.height - window.safeAreaInsets.bottom)
    canvas_bottom = float(frame.origin.y + frame.size.height)
    home_clearance = remaining_clearance(canvas_bottom, safe_bottom)
    view._notebook_viewport_insets = (left, right, home_clearance)
    return changed


def clear_material_tint(blur):
    """Keep the system blur but drop the material's gray tint over it.

    UIKit draws a material as a blurred backdrop under tint overlays
    (``_UIVisualEffectSubview``); the overlays turn paper and card colors gray.
    With them cleared, the strip shows the blurred page behind it. UIKit can
    rebuild the overlays (appearance changes), so every layout clears them
    again; if its structure differs, the material keeps its usual look.
    """
    from ..privacy.screen_privacy import native_value
    # Rubicon can return ``subviews`` as a bound method on a UIVisualEffectView.
    for subview in list(native_value(blur, 'subviews')):
        try:
            name = str(subview.objc_class.name)
        except AttributeError:
            continue
        if 'VisualEffectSubview' in name and float(subview.alpha) != 0:
            subview.alpha = 0


def layout_notebook_rail(web, container, left, right, *, material_weight=1, cover_header=True):
    from rubicon.objc import ObjCClass, ObjCInstance, CGRect, CGPoint
    from ..privacy.screen_privacy import native_value
    native = web._impl.native
    parent = native_value(native, 'superview')
    if parent is None:
        return
    binding = getattr(web, '_notebook_rail_binding', None)
    if binding is None:
        # WebKit owns its scroll-edge effect. A material sibling lets UIKit
        # blur the live canvas, including DOM scrolling and fresh ink.
        effect = ObjCClass('UIBlurEffect').effectWithStyle(6)  # System ultra-thin material.
        blur = ObjCClass('UIVisualEffectView').alloc().initWithEffect(effect)
        blur.userInteractionEnabled = False
        blur.accessibilityElementsHidden = True
        mask_view = ObjCClass('UIView').alloc().init()
        mask = ObjCClass('CAGradientLayer').layer()
        mask_view.layer.addSublayer(mask)
        binding = web._notebook_rail_binding = (blur, mask_view, mask)
    blur, mask_view, mask = binding
    if native_value(blur, 'superview') != parent:
        parent.insertSubview(blur, aboveSubview=native)
    clear_material_tint(blur)
    area = container.native.convertRect(container.native.bounds, toView=parent)
    width = left or right
    x = area.origin.x if left else area.origin.x + area.size.width - width
    # Match the host edge above the canvas too. Starting at the WKWebView's
    # top would cut a horizontal line across the material beside the toolbar.
    vertical = area if cover_header else native.convertRect(native.bounds, toView=parent)
    blur.frame = CGRect((x, vertical.origin.y), (width, vertical.size.height))
    mask_view.frame = mask.frame = blur.bounds
    colors = ObjCClass('UIColor')
    mask.colors = [ObjCInstance(colors.blackColor.colorWithAlphaComponent(alpha * material_weight).CGColor)
                   for alpha in (0, .12, .5, .88, 1)]
    mask.locations = [0, .2, .45, .7, 1]
    mask.startPoint, mask.endPoint = (CGPoint(1, .5), CGPoint(0, .5)) if left else (CGPoint(0, .5), CGPoint(1, .5))
    # UIKit copies the mask for its internal effect views. Give it the mask
    # after setting its geometry so first open and rotation use the same bounds.
    blur.maskView = mask_view


def embedded_edge_surface(view, depth=0, *, include_side_only=True):
    """Find the Notes surface that owns its system edge insets."""
    if include_side_only and getattr(view, '_side_rail_insets', None) is not None:
        return view
    if (getattr(view, '_neural_view_canvas', False) and getattr(view, '_neural_view_embedded', False)) or getattr(
            view, '_edge_canvas_embedded', False):
        return view if view.children else None
    if depth > 12:
        return None
    for child in getattr(view, 'children', ()):
        found = embedded_edge_surface(child, depth + 1, include_side_only=include_side_only)
        if found is not None:
            return found
    return None


def rail_control_insets(native, edge):
    """Side-rail extent, including the compact floating rail on the Duo cover."""
    if edge not in (1, 2):
        return 0, 0
    from ..platform.ios.reader_chrome import occlusion_geometry

    width = float(native.bounds.size.width)
    regions = occlusion_geometry(native)
    if edge == 1:
        return max(80, *(x + w for x, _, w, _ in regions if x < width / 4), 0), 0
    return 0, max(80, *(width - x for x, _, _, _ in regions if x >= width * .75), 0)


def notes_header_rail_frame(rows, *, edge, width, inset):
    """Only rows beside the rail can continue into the reserved strip."""
    if inset <= 0 or edge not in (1, 2):
        return None
    spans = [(x, y, w, h) for x, y, w, h in rows if w > 0 and h > 0 and
             (x <= inset + 1 if edge == 1 else x + w >= width - inset - 1)]
    if not spans:
        return None
    top = min(y for _, y, _, _ in spans)
    bottom = max(y + h for _, y, _, h in spans)
    return (0 if edge == 1 else width - inset, top, inset, bottom - top)


def sync_notes_header_rail(container, edge):
    """Continue the Notes header tint behind UIKit's rail with a passive background."""
    background = getattr(container, '_notes_header_rail_background', None)
    frame = None
    if edge in (1, 2) and container.content is not None:
        from ..documents.document_title_bar import side_title_header, side_title_reader
        reader = side_title_reader(container.content.interface)
        rows = getattr(reader, '_notes_header_rows', ())
        if rows:
            root = container.native
            frames = []
            for row in (side_title_header(reader), *rows):
                if row is not None and row.parent is not None:
                    native = row._impl.native
                    rect = native.convertRect(native.bounds, toView=root)
                    frames.append((rect.origin.x, rect.origin.y, rect.size.width, rect.size.height))
            inset = container.left_inset if edge == 1 else container.right_inset
            frame = notes_header_rail_frame(frames, edge=edge, width=root.bounds.size.width, inset=inset)
    if frame is None:
        if background is not None:
            background.removeFromSuperview()
            container._notes_header_rail_background = None
            container._notes_header_rail_fade = None
        return
    from rubicon.objc import CGPoint, CGRect, ObjCClass, ObjCInstance
    if background is None:
        from ..ui.appearance.surfaces import apple_color
        view_class = ObjCClass('UIView')
        background = view_class.alloc().init()
        background.backgroundColor = apple_color('alternate')
        background.userInteractionEnabled = False
        background.accessibilityElementsHidden = True
        fade = view_class.alloc().init()
        fade.backgroundColor = apple_color('window')
        mask = ObjCClass('CAGradientLayer').layer()
        colors = ObjCClass('UIColor')
        mask.colors = [ObjCInstance(colors.blackColor.CGColor), ObjCInstance(colors.clearColor.CGColor)]
        fade.layer.mask = mask
        background.addSubview(fade)
        container.native.insertSubview(background, atIndex=0)
        container._notes_header_rail_background = background
        container._notes_header_rail_fade = fade, mask
    x, y, width, height = frame
    background.frame = CGRect((x, y), (width, height))
    # UIKit resolves the two view colors when appearance changes. The layer
    # only masks their blend and never stores a resolved theme color.
    fade, mask = container._notes_header_rail_fade
    fade.frame = background.bounds
    mask.frame = fade.bounds
    mask.startPoint = CGPoint(0 if edge == 1 else 1, .5)
    mask.endPoint = CGPoint(1 if edge == 1 else 0, .5)


def layout_embedded_edges(view, container, edge, window):
    """Extend an opted-in Notes document surface beside the rail.

    Only the side touching the rail extends; a visible Files pane keeps its
    place. Boards fade to the page palette. Neural view and opted-in structured
    pages use a progressive native blur. Each surface receives control insets.
    """
    from math import ceil
    from ..platform.ios.content_background import reduce_transparency
    side_insets = getattr(view, '_side_rail_insets', None)
    web = view if side_insets is not None else view.children[0]
    native = container.native
    frame = web._impl.native.convertRect(web._impl.native.bounds, toView=native)
    width = float(native.bounds.size.width)
    # Measure the resting frame, before this function's own negative margins.
    x = float(frame.origin.x) - web.style.margin_left
    right_edge = x + float(frame.size.width) + web.style.margin_left + web.style.margin_right
    opaque = reduce_transparency()
    board = getattr(view, '_edge_canvas_embedded', False)
    left = ceil(max(0, x)) if edge == 1 and x <= float(container.left_inset) + 1 else 0
    right = ceil(max(0, width - right_edge)) if edge == 2 and width - right_edge <= float(container.right_inset) + 1 else 0
    if opaque and not board:
        left = right = 0
    changed = (web.style.margin_left, web.style.margin_right) != (-left, -right)
    if changed:
        web.style.margin_left, web.style.margin_right = -left, -right
    if (left or right) and not board:
        # Leave more of the canvas paper and card colors visible under the
        # system material. A fully opaque mask can make that strip look gray.
        layout_notebook_rail(web, container, left, right, material_weight=.72, cover_header=side_insets is None)
    else:
        clear_notebook_rail(web)
    # The WebView can already fill the container under the floating rail, so
    # even zero extension can need clearance for the interactive controls.
    rail_left, rail_right = rail_control_insets(native, edge)
    controls_left = ceil(max(left, rail_left - (x - left))) if edge == 1 else 0
    controls_right = ceil(max(right, right_edge + right - (width - rail_right))) if edge == 2 else 0
    if side_insets is not None:
        side_insets(controls_left, controls_right)
        return changed
    canvas = web._impl.native
    canvas_frame = canvas.convertRect(canvas.bounds, toView=window)
    safe_bottom = float(window.bounds.size.height - window.safeAreaInsets.bottom)
    bottom = remaining_clearance(float(canvas_frame.origin.y + canvas_frame.size.height), safe_bottom)
    insets = (controls_left, controls_right, 0, ceil(bottom), 0, 0, opaque)
    if insets != getattr(view, '_edge_canvas_insets', None):
        view._edge_canvas_insets = insets
        apply = getattr(view, '_edge_insets', None)
        if apply is not None:
            apply(insets)
    return changed


def extend_neural_view_canvas(container):
    """Give Neural view pixels the entire leaf while keeping controls inside the safe area."""
    if container.content is None:
        return False
    root = container.content.interface
    view = next((child for child in getattr(root, 'children', ()) if getattr(child, '_neural_view_canvas', False)), None)
    if view is None:
        return False
    from math import ceil
    from ..platform.ios.toolbar import vertical_edge
    from ..platform.ios.content_background import reduce_transparency
    from ..privacy.screen_privacy import native_value
    edge = vertical_edge(getattr(container, 'controller', None))
    left, right, top, bottom = (ceil(max(0, margin)) for margin in (
        container.left_inset, container.right_inset, container.top_inset, container.bottom_inset))
    native = container.native
    rail_left, rail_right = rail_control_insets(native, edge)
    left, right = ceil(max(left, rail_left)), ceil(max(right, rail_right))
    window = native_value(native, 'window')
    if window is not None:
        frame = native.convertRect(native.bounds, toView=window)
        safe_bottom = float(window.bounds.size.height - window.safeAreaInsets.bottom)
        bottom = max(bottom, ceil(float(frame.origin.y + frame.size.height) - safe_bottom))
    view._edge_canvas_insets = (left, right, top, bottom, left if edge == 1 else 0,
                                  right if edge == 2 else 0, reduce_transparency())
    container.left_inset = container.right_inset = container.top_inset = container.bottom_inset = 0
    return bool(left or right or top or bottom)


def compact_apple_reader(container, *, notebook=None):
    """The reader owns the title row; keep only the hardware inset above it."""
    if container.content is None:
        return False
    app = container.content.interface.app
    if app is None:
        return False
    from ..documents.document_title_bar import side_title_reader
    # Title mounting can precede route_changed, while app.body still points at
    # the previous page. Measure this container's content, never that stale route.
    root = container.content.interface
    reader = notebook or side_title_reader(root)
    if reader is not None:
        view = reader
    else:
        body = getattr(app, 'body', None)
        if body is None or not body.children:
            return False
        view = body.children[0]
        from ..documents.area import bottom_area
        if (view._impl.container is not container
                or (getattr(view, '_notebook_canvas', None) is None and page_footer(view) is None
                    and bottom_area(view) is None)):
            return False
    from ..privacy.screen_privacy import native_value
    window = native_value(container.native, 'window')
    if window is None:
        return False
    changed = False
    from ..platform.ios.toolbar import vertical_edge
    from ..platform.ios.system_occlusions import content_column_top
    edge = vertical_edge(getattr(container, 'controller', None))
    if reader is not None and getattr(reader, '_reader_top_band_state', None) is not None:
        # The native header owns actual system-region clearance inside content.
        origin = container.native.convertRect(container.native.bounds, toView=window).origin
        top = max(0, -float(origin.y))
        if abs(container.top_inset - top) > .5:
            container.top_inset = top
            changed = True
    elif reader is not None and edge:
        # Notes has interactive rows across the full content width. UIKit can
        # extend that width beneath the floating rail during a layout pass.
        if getattr(reader, '_notes_title_controls', ()) and edge in (1, 2):
            left, right = rail_control_insets(container.native, edge)
            for attribute, inset in (('left_inset', left), ('right_inset', right)):
                if getattr(container, attribute) < inset:
                    setattr(container, attribute, inset)
                    changed = True
        # Calculate top clearance after excluding the rail so its status
        # cluster does not push down the Files tabs and document together.
        top = content_column_top(container, window)
        if abs(container.top_inset - top) > .5:
            container.top_inset = top
            changed = True
    home = float(window.safeAreaInsets.bottom)
    extension = footer_bottom_extension(view, home)
    original_bottom = float(container.native.safeAreaInsets.bottom)
    notebook = getattr(view, '_notebook_canvas', None) is not None
    if notebook:
        extension = home
        changed = notebook_canvas_edges(view, container, edge, window) or changed
    embedded = embedded_edge_surface(root)
    if embedded is not None:
        if getattr(embedded, '_side_rail_insets', None) is None:
            extension = home
        changed = layout_embedded_edges(embedded, container, edge, window) or changed
    from ..documents.area import edge_document
    if edge_document(view):
        # Every document area at the bottom of its route reaches the display
        # edge; document_area.reserve gives its content the covered height.
        extension = home
    bottom = max(0, original_bottom - extension) if 0 < original_bottom <= home else original_bottom
    if container.bottom_inset != bottom:
        container.bottom_inset = bottom
        changed = True
    from ..ui.appearance.navigation_clearance import reserve_navigation
    reserve_navigation(app, view=view)
    extend_bottom = getattr(view, '_reader_bottom_extension', None)
    if extend_bottom is not None:
        extension = clearance = 0
        if edge in (1, 2):
            frame = container.native.convertRect(container.native.bounds, toView=window)
            bottom_gap = (float(window.bounds.size.height - frame.origin.y - frame.size.height)
                          + container.bottom_inset + view.style.margin_bottom)
            extension = max(0, round(bottom_gap))
        elif container.bottom_inset < original_bottom:
            # The route already reaches the display edge for its document;
            # side panes keep their last row and footer clear of the indicator.
            clearance = round(original_bottom - container.bottom_inset)
        changed = extend_bottom(extension, clearance) or changed
    return changed


def progress_width(widget, available=None):
    """Measure the host allocation so an old caption cannot prevent shrinking."""
    container = getattr(widget._impl, 'container', None)
    width = available or getattr(container, 'width', 0) or widget.layout.content_width
    backend = type(widget._impl).__module__
    if container is not None:
        if backend.startswith('toga_iOS.'):
            native = container.native
            measured = float(native.bounds.size.width - container.left_inset - container.right_inset)
            if measured > 0:
                width = min(width, measured)
        elif backend.startswith('toga_android.'):
            parent = getattr(container, 'native_parent', None)
            if parent is not None and parent.getWidth() > 0:
                width = min(width, container.scale_out(parent.getWidth()))
    return max(1, int(width - widget.style.margin_left - widget.style.margin_right))


def style_progress_caption(label):
    """Match the native storage subtitle, retaining Pack's measured font size."""
    backend = type(label._impl).__module__
    size = READER_LAYOUT.caption_size
    if backend.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass
        label._impl.native.font = ObjCClass('UIFont').systemFontOfSize(size)
    elif backend.startswith('toga_android.'):
        label._impl.native.setTextSize(size)


def progress_caption_fits(label, text, width):
    """Use a single line only when the full caption fits at its current font size."""
    if not isinstance(width, (int, float)) or width <= 1:
        return False
    impl = label._impl
    backend = type(impl).__module__
    if backend.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass, CGSize
        ruler = getattr(label, '_progress_ruler', None)
        if ruler is None:
            ruler = label._progress_ruler = ObjCClass('UILabel').new()
        ruler.font = impl.native.font
        ruler.text = text
        measured = float(ruler.sizeThatFits(CGSize(100000, 100000)).width)
    elif backend.startswith('toga_android.'):
        measured = impl.scale_out(impl.native.getPaint().measureText(text))
    else:
        measured = len(text) * READER_LAYOUT.caption_size * .65
    return measured + 2 <= width


def refresh_progress_edges(footer):
    widget = footer.widget
    base = READER_LAYOUT.progress_margin
    if type(widget._impl).__module__.startswith('toga_iOS.'):
        if not footer.vertical:
            from ..privacy.screen_privacy import native_value
            window = native_value(widget._impl.native, 'window')
            home = float(window.safeAreaInsets.bottom) if window is not None else 0
            original, raised = _caption_margins(footer, home)
            margin = (original + raised) / 2
            if footer.badge.style.margin_top != margin:
                footer.badge.style.margin_top = margin
        return
    # UIKit safe areas already include display curvature. Never infer a radius
    # from a model name or a private screen property. Older Android releases
    # likewise retain the system cutout/bar insets without a guessed radius.
    if not type(widget._impl).__module__.startswith('toga_android.'):
        return
    from java import jclass, jarray, jint
    if jclass('android.os.Build$VERSION').SDK_INT < 31:
        return
    native = widget._impl.native
    insets = native.getRootWindowInsets()
    if insets is None or native.getWidth() <= 0 or native.getHeight() <= 0:
        return
    activity = widget.app._impl.native
    decor = activity.getWindow().getDecorView()
    density = native.getResources().getDisplayMetrics().density
    point, origin = jarray(jint)(2), jarray(jint)(2)
    native.getLocationOnScreen(point)
    decor.getLocationOnScreen(origin)
    x, y = (point[0] - origin[0]) / density, (point[1] - origin[1]) / density
    width, height = native.getWidth() / density, native.getHeight() / density
    corners = []
    for position, right, bottom in ((0, False, False), (1, True, False), (2, True, True), (3, False, True)):
        corner = insets.getRoundedCorner(position)
        if corner is None:
            continue
        center = corner.getCenter()
        corners.append((bottom if footer.vertical else right, right if footer.vertical else bottom,
                        center.x / density, center.y / density, corner.getRadius() / density))
    leading, trailing = rounded_clearance(x if footer.vertical else y,
        x + width if footer.vertical else y + height, corners, vertical=footer.vertical)
    style = widget.style
    before = style.margin_top if footer.vertical else style.margin_left
    after = style.margin_bottom if footer.vertical else style.margin_right
    start, stop = (y, y + height) if footer.vertical else (x, x + width)
    default = 0 if footer.vertical else base
    first = max(default, remaining_clearance(start - before, leading, trailing=False)) if leading is not None else default
    last = max(default, remaining_clearance(stop + after, trailing)) if trailing is not None else default
    # Pack uses integer logical units. Round outward to preserve the full hit box.
    from math import ceil
    changes = (dict(margin_top=ceil(first), margin_bottom=ceil(last)) if footer.vertical else
               dict(margin_left=ceil(first), margin_right=ceil(last)))
    for name, value in changes.items():
        if getattr(style, name) != value:
            setattr(style, name, value)
