"""How browser rows and tiles look: filenames, entry icons, breadcrumbs and selection highlight."""

import toga
from toga.style import Pack

from commonUtils.ui.native_browser.recycled import BrowserPresentation

from ...ui.appearance.controls import list_button, selection_row
from ...ui.appearance.surfaces import surface, template_icon
from ...ui.bundled_icons import icon
from ...ui.control_icons import apply_icon
from ...workspaces.style import (
    ENTRY_ICON_MARGIN,
    ENTRY_ICON_SIZE,
)
from ..browser_location import (
    browser_command,
)


def middle_filename(button):
    """Let the native label fit the middle ellipsis without changing identity."""
    backend = type(button._impl).__module__
    if backend.startswith('toga_iOS.'):
        button._impl.native.titleLabel.lineBreakMode = 5  # NSLineBreakByTruncatingMiddle
        button._impl.native.accessibilityLabel = button.text
    elif backend.startswith('toga_android.'):
        from android.text import TextUtils
        button._impl.native.setSingleLine(True)
        button._impl.native.setEllipsize(TextUtils.TruncateAt.MIDDLE)
        button._impl.native.setContentDescription(button.text)


def wrapped_filename(button):
    """Match the File Browser's two-line title and retain the full accessible name."""
    from commonUtils.ui.native.appearance import accessible_name

    accessible_name(button, button.text)
    impl = button._impl
    backend = type(impl).__module__
    if backend.startswith('toga_iOS.'):
        label = impl.native.titleLabel
        label.numberOfLines = 2
        label.lineBreakMode = 4  # NSLineBreakByTruncatingTail
    elif backend.startswith('toga_android.'):
        from android.text import TextUtils

        impl.native.setSingleLine(False)
        impl.native.setMaxLines(2)
        impl.native.setEllipsize(TextUtils.TruncateAt.END)


def entry_icon(directory, *, landing_page=False):
    """A consistent folder/file glyph for ordinary and Notes Library rows."""
    kind = 'folder_document' if directory and landing_page else 'files' if directory else 'documents'
    image = template_icon(toga.ImageView(icon(kind),
        style=Pack(width=ENTRY_ICON_SIZE, height=ENTRY_ICON_SIZE,
                   margin_left=ENTRY_ICON_MARGIN, margin_right=ENTRY_ICON_MARGIN)))
    image.browser_entry_kind = 'folder_document' if directory and landing_page else 'folder' if directory else 'file'
    surface(image, radius=0, background='transparent', foreground='file_icon',
            outlined=False, eink_outlined=False)
    return image


def tile_entry_icon(directory):
    image = entry_icon(directory)
    image.style.update(width=64, height=64, margin_left=0, margin_right=0)
    if type(image._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass
        symbol = ObjCClass('UIImage').systemImageNamed('folder.fill' if directory else 'doc')
        if symbol is not None:
            image._impl.native.image = symbol.imageWithRenderingMode(2)
    return image


def breadcrumb_separator():
    """A passive, theme-tinted File Browser chevron."""
    image = template_icon(toga.ImageView(icon('breadcrumb_chevron'), style=Pack(width=14, height=14)))
    surface(image, radius=0, background='transparent', foreground='muted',
            outlined=False, eink_outlined=False)
    backend = type(image._impl).__module__
    if backend.startswith('toga_iOS.'):
        image._impl.native.isAccessibilityElement = False
    elif backend.startswith('toga_android.'):
        from android.view import View
        image._impl.native.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO)
    return image


def highlight_entry(widget, selected):
    if not isinstance(widget, toga.Button):
        selection_row(widget, selected)
        return
    surface(widget, radius=8, background='hover' if selected else 'surface',
            foreground='muted' if getattr(widget, 'browser_hidden', False) else 'text',
            outlined=False, eink_outlined=selected, eink_selected=selected)


class LogisticsBrowserPresentation(BrowserPresentation):
    command = staticmethod(apply_icon)
    command_style = staticmethod(browser_command)
    entry_icon = staticmethod(tile_entry_icon)
    style_button = staticmethod(list_button)
    middle_filename = staticmethod(middle_filename)
    highlight = staticmethod(highlight_entry)

    def file_icon(self, folder):
        from ..recycled_list import file_list_icon
        return file_list_icon(folder)
