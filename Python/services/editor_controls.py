"""Editor and viewer controls, declared once and placed by one set of rules.

An editor lists what it offers as ``Control`` values and asks ``place`` where
each one belongs on the current kind of device. Document actions (Close, Save,
Share, mode switches, ⋯) are host-owned "system" buttons: native bar bubbles on
iOS and Android, the menu bar and one on-screen Save on desktop. Undo and
Redo stay with the editor's tools. Tools sit in one docked row at the top, or in a tray
at the bottom that rides above the virtual keyboard while typing on a touch
screen. View controls float at the bottom centre of the document. The rules,
with examples, are in docs/development/architecture/editor-controls.md.

This module imports no toolkit: ``mobile/documents/chrome.py`` turns a
placement into native bar buttons, and ``commands_from`` in
``ui_toolkit/qt/menus/commands.py`` turns the same controls into desktop
menu commands.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable


class Kind(str, Enum):
    DOCUMENT = 'document'      # Close, Save, Share/Export, mode switches, Find, ⋯
    VIEW = 'view'              # Zoom, Fit, Jump: how the document is shown
    HISTORY = 'history'        # Undo, Redo: next to the tools they undo
    TOOL = 'tool'              # Editor-specific: insert, format, brush, colour, shape
    NAVIGATION = 'navigation'  # Back, Forward, breadcrumbs, page field (host-owned)


CLOSE = 'close'
SAVE = 'save'
# How many document buttons a native bar shows besides Close and Save; the rest go to ⋯.
MAX_TRAILING = 3
# Desktop menu for each kind unless a control names its own.
MENU_FOR_KIND = {Kind.DOCUMENT: 'File', Kind.VIEW: 'View', Kind.HISTORY: 'Edit', Kind.TOOL: 'Insert',
                 Kind.NAVIGATION: 'View'}


@dataclass(frozen=True)
class Control:
    id: str
    label: str
    kind: Kind = Kind.DOCUMENT
    # A zero-argument callable; it may return an awaitable on mobile.
    run: Callable[[], Any] | None = None
    # A ``mobile/ui/control_icons.py`` name for native buttons, or the page's own icon name.
    icon: str = ''
    # Adjacent controls with the same group share one glass capsule or sit between dividers.
    group: str = ''
    shortcut: Any = None
    # The pinned, prominent checkmark (Save). Shown on touch only while ``visible``.
    primary: bool = False
    # Listed in the ⋯ menu (touch) or the menu bar (desktop), never as a button.
    menu_only: bool = False
    # Also listed in the ⋯ menu while it has a button of its own.
    in_menu: bool = False
    visible: bool = True
    enabled: bool = True
    # Desktop menu title; empty uses MENU_FOR_KIND.
    menu: str = ''


@dataclass(frozen=True)
class Placement:
    leading: tuple = ()     # Close
    trailing: tuple = ()    # native bar bubbles (touch) or the on-screen Save (desktop)
    overflow: tuple = ()    # the ⋯ menu (touch) or menu-bar-only document commands (desktop)
    tools: tuple = ()       # history first, then tools
    view: tuple = ()        # the floating view pill
    navigation: tuple = ()  # the host's navigation row
    tools_at: str = 'top'   # 'top' row, or 'bottom' tray above the keyboard


def place(controls, *, touch, typing=False, max_trailing=MAX_TRAILING):
    """Where each visible control goes.

    ``touch``: a phone or tablet host with a native bar. ``typing``: the editor
    takes text from a keyboard, so its tools ride above the keyboard on touch.
    """
    shown = [control for control in controls if control.visible]
    if len({control.id for control in shown}) != len(shown):
        raise ValueError('Each control needs its own id.')
    kind = lambda wanted: tuple(control for control in shown if control.kind is wanted)
    document = kind(Kind.DOCUMENT)
    tools = kind(Kind.HISTORY) + kind(Kind.TOOL)
    view = tuple(control for control in kind(Kind.VIEW) if not control.menu_only)
    navigation = kind(Kind.NAVIGATION)
    if not touch:
        # Desktop: every document command is in the menu bar; Save also shows once on screen.
        save = tuple(control for control in document if control.primary and not control.menu_only)
        return Placement(trailing=save[:1], overflow=tuple(c for c in document if c not in save[:1]),
                         tools=tools, view=view, navigation=navigation)
    leading = tuple(control for control in document if control.id == CLOSE and not control.menu_only)[:1]
    buttons = [control for control in document if control not in leading and not control.menu_only]
    primary = [control for control in buttons if control.primary][:1]
    ordinary = [control for control in buttons if control not in primary]
    # Save leads; iOS pins it at the trailing edge, Android shows it first.
    trailing = tuple(primary + ordinary[:max_trailing])
    overflow = tuple(control for control in document
                     if control.in_menu or (control not in leading and control not in trailing))
    return Placement(leading=leading, trailing=trailing, overflow=overflow, tools=tools, view=view,
                     navigation=navigation, tools_at='bottom' if typing else 'top')


def menu_for(control):
    return control.menu or MENU_FOR_KIND[control.kind]


def document_actions(editor):
    """Get the portable controls a document contributes to its host's ⋯ menu."""
    actions = getattr(editor, 'document_actions', None)
    return tuple(actions()) if callable(actions) else ()


def document_action_sections(*, document=(), saving=(), files=(), library=(), closing=()):
    """Order the host's ⋯ sections, with platform-specific rows left to the host."""
    return [section for section in (document, saving, *files, library, closing) if section]
