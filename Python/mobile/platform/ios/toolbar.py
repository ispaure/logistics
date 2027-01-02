"""Logistics action semantics over UIKit's adaptive navigation bars.

UIKit owns placement and overflow. High Contrast projects related icon commands
as one outlined item with separately accessible buttons.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import weakref
from services.skins import media
from mobile.ui.metrics import BUTTON_HEIGHT


_inline_glass = weakref.WeakKeyDictionary()
INK_ACTION_GROUP_TAG = 7119


def refresh_inline_appearance():
    active = media.current().profile.high_contrast
    for glass in tuple(_inline_glass.values()):
        glass.setHidden(active)


def vertical_edge(controller):
    """Read the current container's bar preference, never a device model/size."""
    if controller is None or not hasattr(controller, 'traitCollection'):
        return 0
    from rubicon.objc import SEL
    traits = controller.traitCollection
    return int(traits.verticalBarEdge) if traits.respondsToSelector(SEL('verticalBarEdge')) else 0


def navigation_for(controller):
    navigation = getattr(controller, 'navigationController', None)
    return navigation() if callable(navigation) else navigation


def action_edge(controller):
    """The native bar can use the side axis while its content uses a top band."""
    return vertical_edge(controller) or vertical_edge(navigation_for(controller))


def system_occlusions(controller):
    from .reader_chrome import occlusion_geometry
    return occlusion_geometry(getattr(controller, 'view', None))


def layout_geometry(controller):
    from .system_occlusions import native_geometry
    return (vertical_edge(controller), system_occlusions(controller),
            native_geometry(getattr(controller, 'view', None)))


def bar_traits(controller):
    """Use the live window palette for images mounted from detached buttons."""
    view = getattr(controller, 'view', controller)
    window = getattr(view, 'window', None)
    window = window() if callable(window) else window
    return getattr(window if window is not None else view, 'traitCollection', None)


def bar_item(button, *, prominent=False, symbol=None, traits=None, grouped_ink=False):
    """Forward to the retained button's handler/menu without a custom view."""
    from rubicon.objc import ObjCClass, SEL
    native = button._impl.native
    button._ios_ink_control = None
    item = getattr(button, '_ios_action_item', None)
    high_contrast = media.current().profile.high_contrast
    icon = getattr(button, 'control_icon', None)
    system_close = icon == 'close' and not high_contrast
    first_mount = item is None
    if first_mount or system_close != button._ios_system_close:
        if system_close:
            item = ObjCClass('UIBarButtonItem').alloc().initWithBarButtonSystemItem(
                24, target=native, action=SEL('onPress:'))
        else:
            item = ObjCClass('UIBarButtonItem').alloc().initWithImage(
                None, style=0, target=native, action=SEL('onPress:'))
        button._ios_action_item = item
        button._ios_system_close = system_close
    if first_mount:
        # Native items aren't Toga widgets. Keep enabled state live even when a
        # busy operation updates a button without rebuilding the current route.
        original = button._impl.set_enabled
        reference = weakref.ref(button)

        def set_enabled(value):
            original(value)
            control = reference()
            if control is not None:
                control._ios_action_item.enabled = value
                if control._ios_ink_control is not None:
                    control._ios_ink_control.enabled = value
        button._impl.set_enabled = set_enabled
    title = getattr(button, 'accessible_name', None) or native.accessibilityLabel or button.text or ''
    item.accessibilityLabel = str(title)
    from ...ui.appearance.surfaces import apple_color
    accent = prominent or getattr(button, 'action_role', None) == 'primary'
    tint = 'text' if icon in {'more', 'overflow'} else 'accent' if accent else None
    item.tintColor = apple_color(tint) if tint is not None else None
    # Save is a prominent checkmark, as on iOS editing screens; VoiceOver says "Save".
    item.title = (None if icon == 'save' else
                  str(button.text or title) if icon is None else str(title))
    symbol = symbol or getattr(button, '_toolbar_symbol', None)
    if getattr(button, 'control_icon', None) == 'overflow':
        symbol = 'ellipsis'
    if icon == 'save':
        # The download-shaped icon is ambiguous for saving an edited document.
        item.image = ObjCClass('UIImage').systemImageNamed('checkmark')
        item.accessibilityLabel = 'Save'
    elif icon != 'close':
        item.image = (ObjCClass('UIImage').systemImageNamed(symbol) if symbol
                      else native.imageForState(0))
    item.menu = native.menu
    # A target/action would make UIKit reserve the menu for a long press. Match
    # the original UIButton's primary-menu interaction on ordinary iPhones too.
    primary_menu = native.menu is not None and bool(native.showsMenuAsPrimaryAction)
    item.target = None if primary_menu else native
    item.action = None if primary_menu else SEL('onPress:')
    item.enabled = button.enabled
    item.style = 2 if prominent and not high_contrast else 0
    if item.respondsToSelector(SEL('setSharesBackground:')):
        item.sharesBackground = not high_contrast and not prominent and icon != 'close'
    if item.respondsToSelector(SEL('setHidesSharedBackground:')):
        item.hidesSharedBackground = high_contrast or bool(getattr(button, '_toolbar_borderless', False))
    if high_contrast and icon is not None and not grouped_ink:
        from .ink_controls import flat_symbol

        image = ObjCClass('UIImage').systemImageNamed('xmark') if icon == 'close' else item.image
        filled = icon == 'save' or getattr(button, 'action_role', None) == 'primary'
        item.image = flat_symbol(image, traits if traits is not None else native.traitCollection,
                                 filled=filled, size=44)
    if item.respondsToSelector(SEL('setAxisBehavior:')):
        item.axisBehavior = 1 if getattr(button, '_toolbar_horizontal', False) else 0
    if item.respondsToSelector(SEL('setVisibilityPriority:')):
        # Status and primary actions survive ordinary tools in system overflow.
        item.visibilityPriority = 1000 if prominent or getattr(button, '_toolbar_priority', False) else 0
    return item


def action_groups(buttons):
    """Adjacent related actions share glass; navigation/completion stand apart."""
    groups = []
    for button in buttons:
        icon = getattr(button, 'control_icon', None)
        key = getattr(button, '_toolbar_group', None)
        if key is None:
            key = ('comic-navigation' if icon in ('previous_comic', 'next_comic')
                   else 'document-tools')
        if (icon in ('close', 'save') or getattr(button, '_toolbar_prominent', False)
                or getattr(button, '_toolbar_borderless', False)):
            key = id(button)
        if groups and groups[-1][0] == key:
            groups[-1][1].append(button)
        else:
            groups.append((key, [button]))
    return [group for _, group in groups]


def outlined_group(buttons, edge, traits):
    """One accessible UIKit item with independent controls and a shared outline."""
    from rubicon.objc import Block, CGRect, ObjCClass, SEL, UIEdgeInsets, objc_id
    from ...ui.appearance.surfaces import apple_color
    from .ink_controls import flat_symbol

    vertical = bool(edge)
    short, long = BUTTON_HEIGHT + 4, len(buttons) * BUTTON_HEIGHT + 4
    width, height = (short, long) if vertical else (long, short)
    stack = ObjCClass('UIStackView').alloc().initWithFrame(CGRect((0, 0), (width, height)))
    stack.tag = INK_ACTION_GROUP_TAG
    stack.axis, stack.distribution, stack.alignment = int(vertical), 1, 0
    stack.layoutMarginsRelativeArrangement = True
    stack.layoutMargins = UIEdgeInsets(2, 2, 2, 2)
    stack.widthAnchor.constraintEqualToConstant(width).active = True
    stack.heightAnchor.constraintEqualToConstant(height).active = True
    stack.backgroundColor = apple_color('button_paper')
    stack.layer.cornerRadius = short / 2
    stack.layer.borderWidth = 1
    stack.layer.borderColor = apple_color('control_border').resolvedColorWithTraitCollection(traits).CGColor
    entries = []
    for button in buttons:
        original = button._impl.native
        item = bar_item(button, traits=traits, grouped_ink=True)
        command = ObjCClass('UIButton').buttonWithType(0)
        if item.image is not None:
            command.setImage(item.image.imageWithRenderingMode(2), forState=0)
        else:
            command.setTitle(item.accessibilityLabel, forState=0)
        command.tintColor = apple_color('button_ink')
        command.accessibilityLabel = item.accessibilityLabel
        command.enabled = button.enabled
        command.menu = item.menu
        command.showsMenuAsPrimaryAction = item.menu is not None and original.showsMenuAsPrimaryAction
        if not command.showsMenuAsPrimaryAction:
            command.addTarget(original, action=SEL('onPress:'), forControlEvents=1 << 6)
        stack.addArrangedSubview(command)
        button._ios_ink_control = command
        if command.showsMenuAsPrimaryAction:
            entries.append(command.menu)
        else:
            def invoke(_action, target=original):
                target.sendActionsForControlEvents(1 << 6)
            action = ObjCClass('UIAction').actionWithTitle(str(item.accessibilityLabel),
                image=item.image, identifier=None, handler=Block(invoke, None, objc_id))
            if not button.enabled:
                action.attributes = 1
            entries.append(action)
    menu = ObjCClass('UIMenu').menuWithTitle('', children=entries)
    capsule = ObjCClass('UIBarButtonItem').alloc().initWithCustomView(stack)
    capsule.accessibilityLabel = 'Toolbar actions'
    capsule.menuRepresentation = menu
    capsule.hidesSharedBackground = True
    if vertical and capsule.respondsToSelector(SEL('setAxisBehavior:')):
        capsule.axisBehavior = 2  # verticalPreferred for items with custom views
    more = ObjCClass('UIImage').systemImageNamed('ellipsis')
    representative = ObjCClass('UIBarButtonItem').alloc().initWithImage(
        flat_symbol(more, traits, size=44), menu=menu)
    representative.hidesSharedBackground = True
    return ObjCClass('UIBarButtonItemGroup').fixedGroupWithRepresentativeItem(representative, items=[capsule])


def inline_action_group(buttons):
    """Use one UIKit glass capsule for related controls in the Duo top strip."""
    from .reader_chrome import bar_control, content_control
    from ...ui.appearance.surfaces import outline_card, surface

    if len(buttons) == 1:
        content_control(buttons[0], glass=True)
        return buttons[0]
    import toga
    from toga.style import Pack
    from toga.style.pack import CENTER, ROW
    group = toga.Box(children=buttons, style=Pack(direction=ROW, align_items=CENTER, height=BUTTON_HEIGHT))
    if type(group._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass

        group._skin_toolbar_group = True
        surface(group, radius=BUTTON_HEIGHT / 2, background='transparent', outlined=False, eink_outlined=False)
        outline_card(group)
        try:
            effect = ObjCClass('UIGlassEffect').effectWithStyle(0)
        except NameError:
            return group
        for button in buttons:
            bar_control(button)
        glass = ObjCClass('UIVisualEffectView').alloc().initWithEffect(effect)
        glass.cornerConfiguration = ObjCClass('UICornerConfiguration').capsuleConfiguration()
        host = group._impl.native
        glass.frame = host.bounds
        glass.autoresizingMask = 2 | 16
        glass.userInteractionEnabled = False
        host.addSubview(glass)
        _inline_glass[group] = glass
        glass.setHidden(media.current().profile.high_contrast)
    return group


def action_state(buttons, *, traits=None):
    """Capture bar projection values without retaining widgets or private owners."""
    from ...ui.palette import LIGHT, DARK
    profile = media.current().profile

    def identity(value):
        pointer = getattr(value, 'ptr', None)
        return pointer.value if pointer is not None else id(value) if value is not None else None
    return tuple((id(button), button.enabled, button.text,
                  getattr(button, 'accessible_name', None), getattr(button, 'control_icon', None),
                  getattr(button, '_toolbar_symbol', None), getattr(button, '_toolbar_group', None),
                  getattr(button, '_toolbar_prominent', False), getattr(button, '_toolbar_priority', False),
                  getattr(button, '_toolbar_horizontal', False), (LIGHT['accent'], DARK['accent']),
                  getattr(button, '_toolbar_borderless', False), getattr(button, 'action_role', None),
                  identity(button._impl.native.menu), identity(button._impl.native.imageForState(0)),
                  profile, profile.high_contrast and _uses_dark_style(button, traits))
                 for button in buttons)


def _uses_dark_style(button, traits):
    observed = traits if traits is not None else button._impl.native.traitCollection
    return observed.userInterfaceStyle == 2


def mount_actions(controller, owner, buttons, *, overflow=True, supplemental=None):
    """Mount semantic groups in natural order; UIKit handles vertical ordering."""
    from rubicon.objc import ObjCClass, Block, ObjCBlock, objc_id, ns_from_py, SEL
    nav = controller.navigationItem
    buttons = list(buttons)
    supplemental = None if supplemental is None else list(supplemental)
    edge = action_edge(controller)
    use_overflow = overflow and bool(edge)
    grouped = bool(nav.respondsToSelector(SEL('setTrailingItemGroups:')))
    native_supplemental = bool(supplemental) and bool(edge) and grouped
    traits = bar_traits(controller)
    pointer = getattr(controller, 'ptr', None)
    signature = (pointer.value if pointer is not None else id(controller),
                 action_state(buttons, traits=traits), edge, overflow,
                 action_state(supplemental or (), traits=traits), native_supplemental)
    mounted = getattr(owner, '_ios_toolbar_mount', None)
    if grouped and mounted is not None and mounted[0] == signature:
        _, groups, pinned, additional = mounted
        # Layout callbacks must not replace an open menu's native groups. Check
        # actual ownership too: another screen can have reused this controller.
        if (list(nav.trailingItemGroups) == groups and nav.pinnedTrailingGroup == pinned
                and nav.additionalOverflowItems == additional):
            if supplemental is not None:
                mount_leading(controller, [] if native_supplemental else supplemental)
            return owner._ios_toolbar_items
    menus = [button for button in buttons if getattr(button, 'control_icon', None) in ('more', 'overflow')
             and button._impl.native.menu is not None] if use_overflow and not media.current().profile.high_contrast else []
    # Optional drawer/search commands are regular items on the vertical axis.
    # Leading groups are reserved for navigation; regular groups participate in
    # UIKit's activity-aware compression and overflow without a slot estimate.
    actions = [*(supplemental if native_supplemental else ()),
               *(button for button in buttons if button not in menus)]
    groups, pinned, ordinary = [], [], []
    for group in action_groups(actions):
        if (grouped and traits is not None and media.current().profile.high_contrast and len(group) > 1
                and all(getattr(button, 'control_icon', None) for button in group)):
            groups.append(outlined_group(group, edge, traits))
            continue
        items = []
        for button in group:
            primary = (getattr(button, 'control_icon', None) == 'save'
                       or getattr(button, '_toolbar_prominent', False))
            item = bar_item(button, prominent=primary, traits=traits)
            (pinned if primary else items).append(item)
            if not primary:
                ordinary.append(item)
        if items and grouped:
            groups.append(ObjCClass('UIBarButtonItemGroup').fixedGroupWithRepresentativeItem(None, items=items))
    if grouped:
        nav.trailingItemGroups = groups
        nav.pinnedTrailingGroup = (ObjCClass('UIBarButtonItemGroup').fixedGroupWithRepresentativeItem(
            None, items=pinned) if pinned else None)
    else:
        # iOS 15 remains supported; its item arrays run from the outside inward.
        nav.rightBarButtonItems = [*pinned, *reversed(ordinary)]
    # Load live menus at presentation time: document/privacy/busy guards and
    # refreshed menu callbacks remain owned by their original action owners.
    if menus:
        def provide(completion):
            children = [child for button in menus if button.enabled and button._impl.native.menu is not None
                        for child in button._impl.native.menu.children]
            ObjCBlock(completion, None, objc_id)(ns_from_py(children))
        provider = Block(provide, None, objc_id)
        nav.additionalOverflowItems = ObjCClass('UIDeferredMenuElement').elementWithUncachedProvider(provider)
        owner._ios_overflow_provider = provider
    elif nav.respondsToSelector(SEL('setAdditionalOverflowItems:')):
        nav.additionalOverflowItems = None
        owner._ios_overflow_provider = None
    owner._ios_toolbar_items = [button._ios_action_item for button in actions]
    if supplemental is not None:
        mount_leading(controller, [] if native_supplemental else supplemental)
    if grouped:
        owner._ios_toolbar_mount = (signature, groups, nav.pinnedTrailingGroup, nav.additionalOverflowItems)
    return owner._ios_toolbar_items


def mount_leading(controller, buttons, *, replaces_back=False):
    """Retain unchanged groups through UIKit trait/rotation layout callbacks."""
    from rubicon.objc import ObjCClass, SEL
    nav = controller.navigationItem
    buttons = list(buttons)
    grouped = bool(nav.respondsToSelector(SEL('setLeadingItemGroups:')))
    traits = bar_traits(controller)
    navigation = navigation_for(controller)
    stack = list(navigation.viewControllers or ()) if navigation is not None else []
    ink_back = (media.current().profile.high_contrast and not replaces_back and traits is not None
                and controller in stack[1:])
    signature = (action_state(buttons, traits=traits), replaces_back, grouped,
                 (media.current().profile, traits.userInterfaceStyle) if ink_back else None)
    supplement = not (replaces_back or ink_back)
    mounted = getattr(controller, '_ios_leading_mount', None)
    if mounted is not None and mounted[0] == signature:
        current = nav.leadingItemGroups if grouped else nav.leftBarButtonItems
        if (list(current or ()) == mounted[1]
                and bool(nav.leftItemsSupplementBackButton) == supplement
                and bool(nav.hidesBackButton) == replaces_back):
            return
    nav.leftItemsSupplementBackButton = supplement
    nav.hidesBackButton = replaces_back
    items = [bar_item(button, traits=traits) for button in buttons]
    if ink_back:
        items.insert(0, outlined_back(controller, navigation, traits))
    if grouped:
        projection = [ObjCClass('UIBarButtonItemGroup').fixedGroupWithRepresentativeItem(
            None, items=[item]) for item in items]
        nav.leadingItemGroups = projection
    else:
        projection = items
        nav.leftBarButtonItems = projection
    controller._ios_leading_mount = (signature, projection)


def outlined_back(controller, navigation, traits):
    from rubicon.objc import Block, ObjCClass, SEL, objc_id
    from .ink_controls import flat_symbol

    owner, destination = weakref.ref(navigation), weakref.ref(controller)

    def pop(_):
        nav = owner()
        current = destination()
        if nav is not None and current is not None and nav.topViewController == current:
            nav.popViewControllerAnimated(not media.current().profile.simulate)

    symbol = ObjCClass('UIImage').systemImageNamed('chevron.backward')
    action = ObjCClass('UIAction').actionWithTitle('Back', image=flat_symbol(symbol, traits, size=44),
                                                  identifier=None, handler=Block(pop, None, objc_id))
    item = ObjCClass('UIBarButtonItem').alloc().initWithPrimaryAction(action)
    item.accessibilityLabel = 'Back'
    if item.respondsToSelector(SEL('setHidesSharedBackground:')):
        item.hidesSharedBackground = True
    if item.respondsToSelector(SEL('setVisibilityPriority:')):
        item.visibilityPriority = 100
    return item


def clear_actions(nav):
    from rubicon.objc import SEL
    if list(nav.rightBarButtonItems or ()):
        nav.rightBarButtonItems = None
    if nav.respondsToSelector(SEL('setTrailingItemGroups:')):
        if list(nav.trailingItemGroups or ()):
            nav.trailingItemGroups = []
        if nav.pinnedTrailingGroup is not None:
            nav.pinnedTrailingGroup = None
        if nav.additionalOverflowItems is not None:
            nav.additionalOverflowItems = None


def sync_screen(app, view, destination, *, returning_to=None):
    """Apply explicit screen actions and refresh retained folder bars on resize."""
    if not app.routes.apple or app.native_host.adapter is None:
        return
    if returning_to is None:
        if destination == 'files' and getattr(app.routes, 'workspace_return', None) is not None:
            return
        controller = app.native_host.adapter.content_controller(destination)
        screens = app.routes.screens[destination]
    else:
        controller, screens = returning_to, ()
    if not screens and hasattr(view, '_destination_actions'):
        heading = getattr(view, '_destination_heading_state', None)
        if heading is not None and not heading['native_actions']:
            clear_actions(controller.navigationItem)
            mount_leading(controller, [])
            return
    if screens:
        folder = app.routes.folders.screens.get((destination, screens[-1][0]))
        if folder is not None:
            header = getattr(folder.browser, 'location_bar', None)
            if header is not None and getattr(header, '_native_title_mounted', False):
                from ...files.folder_title import mount_actions as mount_folder
                mount_folder(header, controller)
                return
    controls = getattr(view, '_ios_toolbar_buttons', None)
    if controls is None:
        return
    buttons = list(controls() if callable(controls) else controls)
    leading = getattr(view, '_ios_toolbar_leading', ())
    leading = list(leading() if callable(leading) else leading)
    for button in (*buttons, *leading):
        if button.parent is not None:
            button.parent.remove(button)
        button.app, button.window = app, app.main_window
    replaces_back = getattr(view, '_ios_toolbar_replaces_back', False)
    flexible = bool(leading) and not replaces_back and all(
        getattr(button, 'control_icon', None) not in ('close', 'back') for button in leading)
    # Optional drawer/search commands share the existing supplemental budget.
    # Completion/Close/Back remain direct targets even in a short side rail.
    mount_actions(controller, view, buttons, overflow=getattr(view, '_ios_toolbar_overflow', True),
                  supplemental=leading if flexible else None)
    if not flexible and (leading or hasattr(view, '_ios_toolbar_leading')):
        mount_leading(controller, leading, replaces_back=replaces_back)
    for widget in getattr(view, '_ios_toolbar_hidden', ()):
        if widget.parent is not None:
            widget.parent.remove(widget)
    fit_form(app, view, destination)
    title = getattr(view, '_ios_toolbar_title', None)
    if title is not None:
        text = str(title() if callable(title) else title)
        if str(controller.navigationItem.title or '') != text:
            controller.navigationItem.title = text
        if getattr(view, '_ios_toolbar_document_title', False):
            from ...documents.document_title_bar import mount_apple_title
            mount_apple_title(view, controller, text)
    if (drawer := getattr(view, '_document_library_drawer', None)) is not None:
        from ...files.folder_title import mount_title
        mount_title(drawer.browser.location_bar, controller, drawer.breadcrumb.value or drawer.library_title,
                    in_pane=drawer._library_split)



def fit_form(app, view, destination):
    """Refit declared forms to today's safe width, retaining source label text."""
    if getattr(view, '_ios_fitted_form', False):
        from ...settings.forms import fit_section
        fit_section(view, app.adaptive.content_width(destination, margin=0))


def prepare_form(view, *, primary=None, cancel=None, back=None, primary_symbol='checkmark'):
    """Owners explicitly name navigation/completion actions; body actions stay put.

    Runs only for the iOS backend. Labels refer to declared buttons in the form,
    not arbitrary commands discovered or promoted by position/appearance.
    """
    if not type(view._impl).__module__.startswith('toga_iOS.'):
        return
    view._ios_fitted_form = True
    import toga
    def walk(widget):
        yield widget
        if isinstance(widget, toga.ScrollContainer):
            if widget.content is not None:
                yield from walk(widget.content)
        else:
            for child in widget.children:
                yield from walk(child)
    buttons = {widget.text: widget for widget in walk(view) if isinstance(widget, toga.Button)}
    if primary in buttons:
        button = buttons[primary]
        button._toolbar_prominent, button._toolbar_symbol = True, primary_symbol
        view._ios_toolbar_buttons = [button]
    if cancel in buttons or back in buttons:
        cancellation = cancel in buttons
        button = buttons[cancel if cancellation else back]
        button._toolbar_symbol = 'xmark' if cancellation else 'chevron.left'
        button.accessible_name = button.text
        view._ios_toolbar_leading = [button]
        view._ios_toolbar_replaces_back = True
    if not hasattr(view, '_ios_toolbar_buttons') and hasattr(view, '_ios_toolbar_leading'):
        view._ios_toolbar_buttons = []
