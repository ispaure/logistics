"""Keep the UIKit drag session on the browser while folder contents change."""

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from ctypes import CDLL, c_bool
from weakref import ref

from rubicon.objc import CGPoint, CGRect, CGSize, ObjCClass, ObjCProtocol, SEL, objc_method, objc_property

from commonUtils.ui.native.keyboard import native_value

from ...ui.appearance.surfaces import apple_color
from ...ui.metrics import CONTROL_TEXT, DESTINATION_GAP, DESTINATION_PADDING

TILE_MENU_DELAY = .28
_reduce_motion = CDLL(None).UIAccessibilityIsReduceMotionEnabled
_reduce_motion.restype = c_bool


def contains(view, gesture):
    if view is None or native_value(view.window) is None:
        return False
    return bool(view.pointInside(gesture.locationInView(view), withEvent=None))


def browser_item(drag, gesture, *, lifting=False):
    browser = drag.browser()
    if browser is None or browser.closed:
        return None, None
    if not lifting:
        for target in drag.copy_targets:
            view = target.widget._impl.native
            if contains(view, gesture):
                return target, view
    if browser.mode == 'List':
        table = browser.native_list._impl.native
        if browser.native_list.updating or not contains(table, gesture):
            return None, None
        index_path = table.indexPathForRowAtPoint(gesture.locationInView(table))
        if index_path is None:
            return None, None
        rows = browser.native_list.data
        index = int(native_value(index_path.row))
        if not 0 <= index < len(rows) or rows[index].epoch != browser.epoch:
            return None, None
        cell = table.cellForRowAtIndexPath(index_path)
        if cell is None or lifting and contains(native_value(cell.accessoryView), gesture):
            return None, None
        return rows[index].entry, native_value(cell.contentView)

    if contains(browser._tile_scroll._impl.native, gesture):
        for entry, card, *_ in browser._tile_cards.values():
            view = card._impl.native
            if contains(view, gesture):
                return entry, view
    return None, None


def passive_view(frame):
    view = ObjCClass('UIView').alloc().initWithFrame(frame)
    view.userInteractionEnabled = False
    view.isAccessibilityElement = False
    view.accessibilityElementsHidden = True
    return view


def stroke(view, role, width):
    color = apple_color(role).resolvedColorWithTraitCollection(view.traitCollection)
    view.layer.borderColor = color.CGColor
    view.layer.borderWidth = width


def usable_window(window):
    safe, bounds = window.safeAreaInsets, window.bounds
    gap = DESTINATION_GAP
    return (bounds.origin.x + safe.left + gap, bounds.origin.y + safe.top + gap,
            bounds.origin.x + bounds.size.width - safe.right - gap,
            bounds.origin.y + bounds.size.height - safe.bottom - gap)


def move_preview(preview, gesture):
    window = native_value(preview.superview)
    point = gesture.locationInView(window)
    left, top, right, bottom = usable_window(window)
    w, h = preview.bounds.size.width / 2, preview.bounds.size.height / 2
    above = point.y - h - DESTINATION_PADDING
    y = above if above - h >= top else point.y + h + DESTINATION_PADDING
    preview.center = CGPoint(max(left + w, min(point.x, right - w)),
                             max(top + h, min(y, bottom - h)))


def target_outline(delegate, window, view):
    overlay = passive_view(CGRect((0, 0), (0, 0)))
    overlay.layer.cornerRadius = 8
    stroke(overlay, 'text', 2)
    check = ObjCClass('UIImageView').alloc().initWithImage(
        ObjCClass('UIImage').systemImageNamed('checkmark.circle.fill'))
    check.tintColor = apple_color('text')
    check.backgroundColor = apple_color('window')
    check.layer.cornerRadius = 10
    overlay.addSubview(check)
    window.insertSubview(overlay, belowSubview=delegate.preview)
    delegate.target_view, delegate.target_outline = view, overlay
    delegate.target_check = check

    def flash(active):
        if delegate.target_outline is overlay:
            if _reduce_motion():
                overlay.layer.borderWidth = 3 if active else 2
            else:
                overlay.backgroundColor = apple_color('hover') if active else None
    return flash


def clear_target(delegate):
    if delegate.target_outline is not None:
        delegate.target_outline.removeFromSuperview()
        delegate.target_view = delegate.target_outline = delegate.target_check = None


def clear_feedback(delegate):
    if delegate.feedback_timer is not None:
        delegate.feedback_timer.cancel()
        delegate.feedback_timer = None
    clear_target(delegate)
    if delegate.preview is not None:
        delegate.preview.removeFromSuperview()
        delegate.preview = None


def refresh_feedback(delegate, gesture):
    delegate.feedback_timer = None
    drag = delegate.owner()
    browser = drag.browser() if drag is not None else None
    window = native_value(gesture.view)
    owner = drag.owner() if drag is not None else None
    privacy = getattr(owner, 'screen_privacy', None)
    context = drag.context() if drag is not None and not drag.opening else None
    if (browser is None or owner is None or not owner.active_host or window is None or drag.source is None
            or getattr(privacy, 'resume_locked', False) or delegate.token != drag.source.token
            or native_value(browser.widget._impl.native.window) is None
            or not drag.opening and (context is None or drag.source.stamp != context[-1])):
        if drag is not None:
            drag.end(delegate.token)
        delegate.token = None
        clear_feedback(delegate)
        return
    move_preview(delegate.preview, gesture)
    if delegate.target_outline is not None:
        entry, view = browser_item(drag, gesture)
        if (drag.opening or view != delegate.target_view or entry is not drag.hover_entry
                or drag.request(delegate.token, entry) is None):
            clear_target(delegate)
        else:
            target = delegate.target_outline
            rect = view.convertRect(view.bounds, toView=window)
            scrolling = browser.native_list if browser.mode == 'List' else browser._tile_scroll
            viewport = scrolling._impl.native
            shown = viewport.convertRect(viewport.bounds, toView=window)
            left = max(rect.origin.x, shown.origin.x)
            top = max(rect.origin.y, shown.origin.y)
            right = min(rect.origin.x + rect.size.width, shown.origin.x + shown.size.width)
            bottom = min(rect.origin.y + rect.size.height, shown.origin.y + shown.size.height)
            target.frame = CGRect((left + 2, top + 2), (max(0, right - left - 4), max(0, bottom - top - 4)))
            delegate.target_check.frame = CGRect((max(8, right - left - 30), max(0, (bottom - top - 24) / 2)), (20, 20))
    delegate.feedback_timer = browser._loop.call_later(.08, refresh_feedback, delegate, gesture)


def cancel_menu_timer(delegate):
    if delegate.menu_timer is not None:
        delegate.menu_timer.cancel()
        delegate.menu_timer = None


def open_tile_menu(delegate):
    cancel_menu_timer(delegate)
    press, delegate.tile_press = delegate.tile_press, None
    drag = delegate.owner()
    if press is None or drag is None:
        return
    drag.end(delegate.token)
    delegate.token = None
    entry, epoch, _, _ = press
    browser = drag.browser()
    if browser is not None and browser.can_show_tile_actions and browser.epoch == epoch:
        browser._loop.create_task(browser._tile_actions(entry))


class BrowserFileDrag(ObjCClass('NSObject'), protocols=(ObjCProtocol('UIGestureRecognizerDelegate'),)):
    owner = objc_property(object)
    token = objc_property(object)
    preview = objc_property(object)
    tile_press = objc_property(object)
    menu_timer = objc_property(object)
    feedback_timer = objc_property(object)
    target_view = objc_property(object)
    target_outline = objc_property(object)
    target_check = objc_property(object)

    @objc_method
    def tapTile_(self, gesture) -> None:
        drag = self.owner()
        browser = drag.browser() if drag is not None else None
        if browser is not None and browser.mode == 'Tiles':
            entry, _ = browser_item(drag, gesture)
            if entry is not None:
                browser.buttons[entry.identity].on_press()

    @objc_method
    def gestureRecognizer_shouldReceiveTouch_(self, gesture, touch) -> bool:
        drag = self.owner()
        if drag is None:
            return False
        browser = drag.browser()
        if browser is None or browser.closed:
            return False
        view = native_value(touch.view)
        if gesture.isKindOfClass(ObjCClass('UITapGestureRecognizer')):
            return (browser.mode == 'Tiles' and view is not None
                    and view.isDescendantOfView(browser._tile_scroll._impl.native)
                    and not view.isKindOfClass(ObjCClass('UIControl')))
        if not (browser.can_show_tile_actions or drag.context() is not None):
            return False
        listing = browser.native_list if browser.mode == 'List' else browser._tile_scroll
        return view is not None and bool(view.isDescendantOfView(listing._impl.native))

    @objc_method
    def gestureRecognizerShouldBegin_(self, gesture) -> bool:
        drag = self.owner()
        browser = drag.browser() if drag is not None else None
        if browser is None or browser.closed:
            return False
        lifting = not gesture.isKindOfClass(ObjCClass('UITapGestureRecognizer'))
        if lifting and not (browser.can_show_tile_actions or drag.context() is not None):
            return False
        entry, _ = browser_item(drag, gesture, lifting=lifting)
        return entry is not None

    @objc_method
    def gestureRecognizer_shouldRecognizeSimultaneouslyWithGestureRecognizer_(self, gesture, other) -> bool:
        # The listing also recognizes taps to focus its keyboard shortcuts.
        tap_class = ObjCClass('UITapGestureRecognizer')
        return gesture.isKindOfClass(tap_class) and other.isKindOfClass(tap_class)

    @objc_method
    def holdFile_(self, gesture) -> None:
        drag = self.owner()
        if drag is None:
            return
        state = int(native_value(gesture.state))
        window = native_value(gesture.view)
        if state == 1 and window is not None:  # Began
            entry, _ = browser_item(drag, gesture, lifting=True)
            browser = drag.browser()
            self.token = drag.begin(entry)
            self.tile_press = None
            if browser is not None and browser.can_show_tile_actions and entry is not None:
                point = gesture.locationInView(window)
                self.tile_press = (entry, browser.epoch, float(point.x), float(point.y))
                delay = TILE_MENU_DELAY if self.token is not None else 0
                self.menu_timer = browser._loop.call_later(delay, open_tile_menu, self)
            elif self.token is not None:
                lift_preview(self, drag.source, window, gesture)
        elif state == 2 and window is not None:  # Changed
            if self.tile_press is not None:
                _, _, x, y = self.tile_press
                point = gesture.locationInView(window)
                if (float(point.x) - x) ** 2 + (float(point.y) - y) ** 2 < 10 ** 2:
                    return
                cancel_menu_timer(self)
                self.tile_press = None
                if self.token is not None:
                    lift_preview(self, drag.source, window, gesture)
            if self.token is None:
                return
            if self.preview is not None:
                move_preview(self.preview, gesture)
            point = gesture.locationInView(window)
            coordinates = float(point.x), float(point.y)
            entry, view = browser_item(drag, gesture)
            target = drag.target_entry(entry, coordinates)
            if target is not drag.hover_entry:
                clear_target(self)
                flash = (target_outline(self, window, view)
                         if self.preview is not None and target is not None and target.container
                         and drag.request(self.token, target) is not None else lambda active: None)
                drag.hover(self.token, target, flash, coordinates)
                if self.feedback_timer is not None:
                    self.feedback_timer.cancel()
                    refresh_feedback(self, gesture)
            else:
                drag.hover_point = coordinates
        elif state in (3, 4, 5):  # Ended, cancelled, or failed
            cancel_menu_timer(self)
            if state == 3 and self.tile_press is not None:
                open_tile_menu(self)
                return
            token = self.token
            self.token = self.tile_press = None
            clear_feedback(self)
            browser = drag.browser()
            if token is None:
                return
            if state == 3 and window is not None and browser is not None and contains(browser.widget._impl.native, gesture):
                point = gesture.locationInView(window)
                entry, _ = browser_item(drag, gesture)
                target = drag.target_entry(entry, (float(point.x), float(point.y)))
                drag.finish(token, target)
            else:
                drag.end(token)



def lift_preview(delegate, source, window, gesture):
    if source is None:
        return
    font_class = ObjCClass('UIFont')
    font = ObjCClass('UIFontMetrics').metricsForTextStyle('UICTFontTextStyleCallout').scaledFontForFont(
        font_class.systemFontOfSize(CONTROL_TEXT))
    padding, gap = DESTINATION_PADDING, DESTINATION_GAP
    label = ObjCClass('UILabel').alloc().initWithFrame(CGRect((0, 0), (0, 0)))
    label.font = font
    label.text = source.name
    label.textColor = apple_color('text')
    label.lineBreakMode = 5  # NSLineBreakByTruncatingMiddle
    icon_size = max(18, float(native_value(font.pointSize)))
    left, _, right, _ = usable_window(window)
    width = min(280, max(1, right - left), label.intrinsicContentSize.width + icon_size + gap + 2 * padding)
    height = max(42, label.intrinsicContentSize.height + gap * 2)
    preview = passive_view(CGRect((0, 0), (width, height)))
    preview.backgroundColor = apple_color('window')
    preview.layer.cornerRadius = 10
    preview.layer.shadowOpacity = .22
    preview.layer.shadowRadius = 6
    preview.layer.shadowOffset = CGSize(0, 2)
    stroke(preview, 'text', 1)
    icon = ObjCClass('UIImageView').alloc().initWithImage(
        ObjCClass('UIImage').systemImageNamed('folder.fill' if source.folder else 'doc'))
    icon.tintColor = apple_color('text')
    icon.contentMode = 1  # UIViewContentModeScaleAspectFit
    icon.frame = CGRect((padding, (height - icon_size) / 2), (icon_size, icon_size))
    inset = padding + icon_size + gap
    label.frame = CGRect((inset, 0), (max(0, width - inset - padding), height))
    preview.addSubview(icon)
    preview.addSubview(label)
    window.addSubview(preview)
    delegate.preview = preview
    move_preview(preview, gesture)
    refresh_feedback(delegate, gesture)


class TileAccessibilityAction(ObjCClass('NSObject')):
    browser = objc_property(object)
    entry = objc_property(object)

    @objc_method
    def openTileActions_(self, action) -> bool:
        browser = self.browser()
        if browser is None or not browser.can_show_tile_actions:
            return False
        browser._loop.create_task(browser._tile_actions(self.entry))
        return True


def attach_accessibility_action(browser, view, entry):
    target = TileAccessibilityAction.alloc().init()
    target.browser, target.entry = ref(browser), entry
    action = ObjCClass('UIAccessibilityCustomAction').alloc().initWithName(
        'File actions', target=target, selector=SEL('openTileActions:'))
    view.accessibilityCustomActions = [action]
    return target


def install(owner, browser, *, allow_moves=True):
    from ...files.drag import FileDrag
    browser.file_drag = model = FileDrag(owner, browser, allow_moves=allow_moves)
    delegate = BrowserFileDrag.alloc().init()
    delegate.owner = ref(model)
    delegate.token = delegate.preview = delegate.tile_press = delegate.menu_timer = None
    delegate.feedback_timer = delegate.target_view = delegate.target_outline = delegate.target_check = None
    gesture = ObjCClass('UILongPressGestureRecognizer').alloc().initWithTarget(delegate, action=SEL('holdFile:'))
    gesture.delegate = delegate
    gesture.minimumPressDuration = .45
    tap = ObjCClass('UITapGestureRecognizer').alloc().initWithTarget(delegate, action=SEL('tapTile:'))
    tap.delegate = delegate
    tap.cancelsTouchesInView = False
    tap.requireGestureRecognizerToFail(gesture)
    # Drag moves span the list and tiles, whose common ancestor is the window.
    # Library item menus only need the currently mounted tile viewport.
    tiles = browser._tile_scroll._impl.native
    native = owner.main_window._impl.native if allow_moves else tiles
    native.addGestureRecognizer(gesture)
    tiles.addGestureRecognizer(tap)
    if allow_moves:
        browser.native_list._impl.native.dragInteractionEnabled = False
    browser._file_drag_delegate = native, delegate, tap, gesture


def uninstall(browser):
    native, delegate, tap, gesture = browser._file_drag_delegate
    browser._tile_scroll._impl.native.removeGestureRecognizer(tap)
    tap.delegate = None
    gesture.enabled = False
    native.removeGestureRecognizer(gesture)
    gesture.delegate = None
    cancel_menu_timer(delegate)
    clear_feedback(delegate)
    browser.file_drag.end(delegate.token)
    delegate.token = delegate.tile_press = None
    browser._file_drag_delegate = None
