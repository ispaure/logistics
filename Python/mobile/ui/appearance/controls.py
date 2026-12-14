"""Command, list and selection styles built on painted surfaces."""

from .surfaces import _surfaces, _widgets, paint_surface, surface


def action_button(button, *, destructive=False, secondary=False):
    """Apply the command role while retaining native disabled and focus states."""
    role = 'destructive' if destructive else 'secondary' if secondary else 'primary'
    button.action_role = role
    button._impl._action_role = button.action_role
    _widgets.add(button._impl)
    foreground = {'destructive': 'destructive', 'secondary': 'text', 'primary': 'accent'}[role]
    return surface(button, radius=8, foreground=foreground, outlined=role == 'secondary')


def outline_command(impl):
    """Default for native buttons; rows and selections can override explicitly.

    Called during backend creation, before the interface has its _impl assigned.
    Do not set _row_hint: list_button must still install its shrinking row hint.
    """
    impl._surface_roles = ('surface', 'text', False)
    _surfaces[impl] = 8
    paint_surface(impl, 8)


def list_button(button):
    """Keep native row sizing/alignment and the app's filled surface."""
    from commonUtils.ui.native.presentation import list_button as native_list_button
    native_list_button(button)
    if button._impl in _surfaces:
        paint_surface(button._impl, _surfaces[button._impl])
    return button


def described_button(button, description):
    """Put a smaller italic description inside a native two-line button."""
    list_button(button)
    button.description = description
    text = button.text + '\n' + description
    start = len(button.text) + 1
    backend = type(button._impl).__module__
    if backend.startswith('toga_iOS.'):
        from rubicon.objc import NSRange, ObjCClass
        native = button._impl.native
        font = ObjCClass('UIFont')
        title = ObjCClass('NSMutableAttributedString').alloc().initWithString(text,
            attributes={'NSFont': native.titleLabel.font})
        title.addAttribute('NSFont', value=font.italicSystemFontOfSize(12),
                           range=NSRange(start, len(description)))
        native.titleLabel.numberOfLines = 2
        native.setAttributedTitle(title, forState=0)
        native.accessibilityHint = description
    elif backend.startswith('toga_android.'):
        native = button._impl.native
        from android.graphics import Typeface
        from android.text import SpannableString, Spanned
        from android.text.style import AbsoluteSizeSpan, StyleSpan
        title = SpannableString(text)
        for span in (StyleSpan(Typeface.ITALIC), AbsoluteSizeSpan(12, True)):
            title.setSpan(span, start, len(text), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        native.setSingleLine(False)
        native.setMaxLines(2)
        native.setText(title)
        native.setContentDescription(text[:start - 1] + '. ' + description)
    return button


def selection_row(row, selected, controls=(), *, eink_outlined=None):
    """Paint a selection and its child targets as one readable surface.

    Declared child roles keep ordinary theme colors, while high contrast uses
    the same inverted foreground for every selected title and template icon.
    """
    surface(row, radius=8, background='hover' if selected else 'surface',
            outlined=False, eink_outlined=selected if eink_outlined is None else eink_outlined,
            eink_selected=selected)

    def descendants(parent):
        for child in parent.children:
            roles = getattr(child._impl, '_surface_roles', None)
            if roles is not None and roles[1]:
                yield child, roles[1]
            yield from descendants(child)

    targets = dict(descendants(row))
    targets.update((control, role) for control, role in controls if control is not None)
    for control, foreground in targets.items():
        surface(control, radius=0, background='transparent', foreground=foreground,
                outlined=False, eink_outlined=False, eink_selected=selected)
    return row


def hierarchy_row_style(row, selected=False):
    """One quiet browser-style row for contents and documentation trees."""
    from ...workspaces.style import folder_name, folder_row
    folder_row(row)
    folder_name(row.title_button)
    selection_row(row, selected, ((row.title_button, 'text'), (row.disclosure, 'muted')))
    row.title_button.style.font_weight = 'bold' if selected else 'normal'
    backend = type(row.title_button._impl).__module__
    if backend.startswith('toga_iOS.'):
        row.title_button._impl.native.accessibilityTraits = 1 | (4 if selected else 0)
    elif backend.startswith('toga_android.'):
        row.title_button._impl.native.setSelected(selected)
    return row
