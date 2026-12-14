"""Apple Pencil double-tap and squeeze in drawing documents, as chosen in Settings › Apple Pencil.

UIKit reports the user's choice for a double-tap (``preferredTapAction``) and,
on Apple Pencil Pro, a squeeze (``preferredSqueezeAction``): switch to the
eraser, switch to the previous tool, show the color palette or ink
attributes, or nothing. The document page applies it through the JavaScript
function its host names: ``board.pencilAction`` on boards,
``notebookPencilAction`` in notebooks. Only iPad and iPhone Duo pair a
Pencil; elsewhere nothing is attached.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from time import monotonic
from weakref import ref

from commonUtils.ui.native.text_size import native_backend

# UIPencilPreferredAction. A system shortcut is run by iPadOS itself.
ACTIONS = {1: "switchEraser", 2: "switchPrevious", 3: "showColorPalette", 4: "showInkAttributes",
           5: "showContextualPalette"}
SQUEEZE_ENDED = 2  # UIPencilInteractionPhase
_delegate_class = None


def preferred_action(selector):
    """The board action UIKit names for ``preferredTapAction`` or ``preferredSqueezeAction``."""
    from ctypes import c_long
    from rubicon.objc import ObjCClass, SEL, send_message
    interaction = ObjCClass("UIPencilInteraction")
    if not interaction.respondsToSelector_(SEL(selector)):
        return None
    return ACTIONS.get(int(send_message(interaction, selector, restype=c_long, argtypes=[])))


def _delegate():
    from rubicon.objc import ObjCClass, ObjCProtocol, objc_method
    global _delegate_class
    if _delegate_class is None:
        class LogisticsPencilActions(ObjCClass("NSObject"), protocols=(ObjCProtocol("UIPencilInteractionDelegate"),)):
            # iOS 12.1-17.4; newer systems call the tap method below instead.
            @objc_method
            def pencilInteractionDidTap_(self, interaction) -> None:
                owner = self.owner() if self.owner is not None else None
                if owner is not None:
                    owner.tapped()

            @objc_method
            def pencilInteraction_didReceiveTap_(self, interaction, tap) -> None:
                owner = self.owner() if self.owner is not None else None
                if owner is not None:
                    owner.tapped()

            @objc_method
            def pencilInteraction_didReceiveSqueeze_(self, interaction, squeeze) -> None:
                owner = self.owner() if self.owner is not None else None
                if owner is not None and int(squeeze.phase) == SQUEEZE_ENDED:
                    owner.squeezed()
        _delegate_class = LogisticsPencilActions
    return _delegate_class


class PencilActions:
    """Owns one UIPencilInteraction on a document's web view until ``close()``."""

    def __init__(self, web, function):
        from rubicon.objc import ObjCClass
        self.native = web._impl.native
        self.delegate = _delegate().alloc().init()
        self.delegate.owner = ref(self)
        self.interaction = ObjCClass("UIPencilInteraction").alloc().init()
        self.interaction.delegate = self.delegate
        self.native.addInteraction(self.interaction)
        self.function = function  # the page's handler, e.g. "window.board?.pencilAction"
        self.closed = False
        self.last_tap = -1.0

    def run(self, action):
        if self.closed or action is None:
            return
        self.native.evaluateJavaScript(
            self.function + "?.(" + json.dumps(action) + ")", completionHandler=None)

    def tapped(self):
        # A system that calls both tap methods acts once.
        now = monotonic()
        if now - self.last_tap < .15:
            return
        self.last_tap = now
        self.run(preferred_action("preferredTapAction"))

    def squeezed(self):
        self.run(preferred_action("preferredSqueezeAction"))

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.native.removeInteraction(self.interaction)
        self.interaction.delegate = None
        self.delegate.owner = None


def attach(web, function):
    """Pencil double-tap and squeeze calling ``function`` (a page handler), on iOS systems that offer them."""
    if not native_backend(web).startswith("toga_iOS."):
        return None
    try:
        from rubicon.objc import ObjCClass
        ObjCClass("UIPencilInteraction")
        return PencilActions(web, function)
    except (ImportError, NameError, AttributeError, OSError):
        return None
