"""Flat UIKit symbols for selected destinations and primary actions."""

from ...ui.appearance.surfaces import apple_color


def flat_symbol(image, traits, *, filled=False, size=28):
    """Paint a solid selection or an outlined command with the window palette."""
    from rubicon.objc import Block, CGRect, CGSize, ObjCClass, objc_id

    if image is None:
        return None
    renderer = ObjCClass('UIGraphicsImageRenderer').alloc().initWithSize(CGSize(size, size))
    fill = apple_color('selection' if filled else 'button_paper').resolvedColorWithTraitCollection(traits)
    ink = apple_color('on_selection' if filled else 'button_ink').resolvedColorWithTraitCollection(traits)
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
        if not filled:
            stroke.setStroke()
            boundary.lineWidth = 1
            boundary.stroke()
        symbol.drawInRect(CGRect(((size - width) / 2, (size - height) / 2), (width, height)))

    return renderer.imageWithActions(Block(draw, None, objc_id)).imageWithRenderingMode(1)


def paint_back(navigation):
    """Skin the system Back item without replacing its action or gestures."""
    from rubicon.objc import ObjCClass, SEL
    from services.skins import media
    from .toolbar import bar_traits

    active = media.current().profile.high_contrast
    traits = bar_traits(navigation)
    controllers = list(navigation.viewControllers or ())
    for controller in controllers:
        item = controller.navigationItem
        saved = getattr(controller, '_ink_back_item', None)
        if not active or traits is None:
            if saved is not None:
                item.backBarButtonItem = saved[0]
                controller._ink_back_item = None
            continue
        state = (media.current().profile.simulate, media.current().profile.tone, traits.userInterfaceStyle)
        if saved is not None and saved[1] == state:
            continue
        original = item.backBarButtonItem if saved is None else saved[0]
        symbol = ObjCClass('UIImage').systemImageNamed('chevron.backward')
        back = ObjCClass('UIBarButtonItem').alloc().initWithImage(
            flat_symbol(symbol, traits, size=44), style=0, target=None, action=None)
        if back.respondsToSelector(SEL('setHidesSharedBackground:')):
            back.hidesSharedBackground = True
        back.accessibilityLabel = 'Back'
        item.backBarButtonItem = back
        controller._ink_back_item = original, state


def paint_tabs(host, active):
    saved = getattr(host.adapter, '_ink_tab_images', {})
    updated = {}
    if active:
        bar = host.adapter.controller.tabBar
        for item in bar.items or ():
            original = saved.get(item.ptr.value, (item, item.selectedImage))[1]
            updated[item.ptr.value] = item, original
            item.selectedImage = flat_symbol(item.image, host.window._impl.native.traitCollection, filled=True)
    else:
        for item, original in saved.values():
            item.selectedImage = original
    host.adapter._ink_tab_images = updated


def _status_visual(frame, insets, edge):
    x, y, width, height = frame
    top, left, bottom, right = insets
    if any(insets):
        return x + left, y + top, width - left - right, height - top - bottom
    # When UIKit supplies the idle layout slot instead of visual margins,
    # fit the status blur from the Duo design resources. Wider or taller
    # Live Activity regions retain their reported bounds.
    if edge in (1, 2) and abs(width - 84) < 1 and 110 <= height <= 175:
        return x + (width - 54) / 2, y + height - 98, 54, 86
    if not edge and abs(width - 144) < 1 and abs(height - 82) < 1:
        return x + (width - 96) / 2, y + (height - 55) / 2, 96, 55
    return frame


def status_frames(regions, width, height, edge):
    """Fit the status capsule and any separate upper-edge activity regions."""
    if min(width, height) <= 0:
        return ()
    candidates = []
    for frame, insets in regions:
        x, y, w, h = frame
        if w <= 0 or h <= 0 or x >= width or x + w <= 0 or y >= height or y + h <= 0:
            continue
        if (edge == 1 and x < width / 4) or (edge == 2 and x + w > width * .75):
            candidates.append((frame, insets))
        elif not edge and y < min(height * .12, 84) and (x + w > width * .75 or x < width / 4):
            if w >= h or any(insets):
                candidates.append((frame, insets))
    candidates.sort(key=lambda region: region[0][1])
    if not candidates or candidates[0][0][1] >= height * .28:
        return ()
    if not edge and not any(frame[2] >= frame[3] for frame, _ in candidates):
        return ()
    bottom = 0
    visible = []
    for frame, insets in candidates:
        _, y, _, h = frame
        if visible and y > bottom:
            break
        bottom = max(bottom, y + h)
        x, y, w, h = _status_visual(frame, insets, edge)
        rect = (max(0, x), max(0, y), min(width, x + w), min(height, y + h))
        if rect[2] <= rect[0] or rect[3] <= rect[1]:
            continue
        detached = []
        for other in visible:
            if (rect[0] < other[2] and other[0] < rect[2]
                    and rect[1] < other[3] and other[1] < rect[3]):
                rect = (min(rect[0], other[0]), min(rect[1], other[1]),
                        max(rect[2], other[2]), max(rect[3], other[3]))
            else:
                detached.append(other)
        visible = [*detached, rect]
    return tuple((x, y, right - x, bottom - y) for x, y, right, bottom in sorted(visible))


def status_regions(window):
    """Read the bounds and explicit insets of each active UIKit occlusion."""
    from .reader_chrome import reserved_occlusions

    boxes = []
    for region in reserved_occlusions(window):
        frame, margins = region.frame, region.margins
        boxes.append(((float(frame.origin.x), float(frame.origin.y),
                       float(frame.size.width), float(frame.size.height)),
                      tuple(float(getattr(margins, side)) for side in ('top', 'left', 'bottom', 'right'))))
    return tuple(sorted(boxes))


def paint_status(host):
    from services.skins import media

    adapter = host.adapter
    backings = getattr(adapter, '_ink_status_backings', [])
    if not media.current().profile.high_contrast:
        for backing in backings:
            backing.setHidden(True)
        return
    from rubicon.objc import CGRect, ObjCClass
    from ...ui.fold_layout import is_iphone_duo
    from .reader_chrome import fullscreen
    from .toolbar import vertical_edge

    parent = adapter.controller.view
    window = host.window._impl.native
    frames = ()
    if is_iphone_duo() and not fullscreen(window):
        size = window.bounds.size
        frames = status_frames(status_regions(window), size.width, size.height, vertical_edge(adapter.controller))
    color = apple_color('control_border').resolvedColorWithTraitCollection(window.traitCollection).CGColor
    while len(backings) < len(frames):
        backing = ObjCClass('UIView').alloc().init()
        backing.userInteractionEnabled = False
        backing.isAccessibilityElement = False
        backing.accessibilityElementsHidden = True
        backing.layer.borderWidth = 1
        parent.addSubview(backing)
        backings.append(backing)
    adapter._ink_status_backings = backings
    for backing, (x, y, width, height) in zip(backings, frames):
        backing.layer.cornerRadius = min(width, height) / 2
        backing.frame = window.convertRect(CGRect((x, y), (width, height)), toView=parent)
        backing.backgroundColor = apple_color('surface')
        backing.layer.borderColor = color
        backing.setHidden(False)
    for backing in backings[len(frames):]:
        backing.setHidden(True)
