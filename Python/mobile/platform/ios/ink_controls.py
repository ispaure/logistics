"""Flat UIKit symbols for selected destinations and primary actions."""

from ...ui.appearance.surfaces import apple_color


def selected_symbol(image, traits, *, outlined=False):
    from rubicon.objc import Block, CGRect, CGSize, ObjCClass, objc_id

    if image is None:
        return None
    size = 28
    renderer = ObjCClass('UIGraphicsImageRenderer').alloc().initWithSize(CGSize(size, size))
    fill = apple_color('surface' if outlined else 'selection').resolvedColorWithTraitCollection(traits)
    ink = apple_color('text' if outlined else 'on_selection').resolvedColorWithTraitCollection(traits)
    stroke = apple_color('control_border').resolvedColorWithTraitCollection(traits)
    symbol = image.imageWithTintColor(ink, renderingMode=1)
    if min(symbol.size.width, symbol.size.height) <= 0:
        return image
    scale = min(20 / symbol.size.width, 20 / symbol.size.height)
    width, height = symbol.size.width * scale, symbol.size.height * scale

    def draw(_):
        fill.setFill()
        boundary = ObjCClass('UIBezierPath').bezierPathWithRoundedRect(
            CGRect((.5, .5), (size - 1, size - 1)), cornerRadius=(size - 1) / 2)
        boundary.fill()
        if outlined:
            stroke.setStroke()
            boundary.lineWidth = 1
            boundary.stroke()
        symbol.drawInRect(CGRect(((size - width) / 2, (size - height) / 2), (width, height)))

    return renderer.imageWithActions(Block(draw, None, objc_id)).imageWithRenderingMode(1)


def paint_tabs(host, active):
    saved = getattr(host.adapter, '_ink_tab_images', {})
    updated = {}
    if active:
        bar = host.adapter.controller.tabBar
        for item in bar.items or ():
            original = saved.get(item.ptr.value, (item, item.selectedImage))[1]
            updated[item.ptr.value] = item, original
            item.selectedImage = selected_symbol(item.image, bar.traitCollection)
    else:
        for item, original in saved.values():
            item.selectedImage = original
    host.adapter._ink_tab_images = updated


def status_frame(regions, width, height, edge):
    """Expand the upper edge cluster without enclosing the navigation actions."""
    if edge not in (1, 2) or min(width, height) <= 0:
        return None
    relevant = [(x, y, w, h) for x, y, w, h in regions if
                0 < w <= width * .38 and 0 < h < height * .5 and y < height * .28
                and (x < width * .25 if edge == 1 else x + w > width * .75)]
    if not relevant:
        return None
    first = min(y for _, y, _, _ in relevant)
    cluster = [box for box in relevant if box[1] <= first + 50]
    margin = 5
    left = max(3, min(x for x, _, _, _ in cluster) - margin)
    top = max(3, first - margin)
    right = min(width - 3, max(x + w for x, _, w, _ in cluster) + margin)
    bottom = min(height, max(y + h for _, y, _, h in cluster) + margin)
    if min(right - left, bottom - top) <= 0:
        return None
    return left, top, right - left, bottom - top


def window_status_frame(window, edge):
    from .reader_chrome import occlusion_geometry
    size = window.bounds.size
    return status_frame(occlusion_geometry(window), size.width, size.height, edge)


def paint_status(host):
    from services.skins import media

    adapter = host.adapter
    backing = getattr(adapter, '_ink_status_backing', None)
    if not media.current().profile.high_contrast:
        if backing is not None:
            backing.setHidden(True)
        return
    from rubicon.objc import CGRect, ObjCClass
    from ...ui.fold_layout import is_iphone_duo
    from .toolbar import vertical_edge

    parent = adapter.controller.view
    window = host.window._impl.native
    frame = None
    if is_iphone_duo():
        frame = window_status_frame(window, vertical_edge(adapter.controller))
    if frame is None:
        if backing is not None:
            backing.setHidden(True)
        return
    if backing is None:
        backing = adapter._ink_status_backing = ObjCClass('UIView').alloc().init()
        backing.userInteractionEnabled = False
        backing.isAccessibilityElement = False
        backing.accessibilityElementsHidden = True
        backing.layer.borderWidth = 1
        parent.addSubview(backing)
    x, y, width, height = frame
    backing.layer.cornerRadius = min(width, height) / 2
    backing.frame = window.convertRect(CGRect((x, y), (width, height)), toView=parent)
    # UIKit supplies the status glyphs above this app surface.
    backing.backgroundColor = apple_color('surface')
    backing.layer.borderColor = apple_color('control_border').resolvedColorWithTraitCollection(
        parent.traitCollection).CGColor
    backing.setHidden(False)
