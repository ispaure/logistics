"""The mobile PDF page bar, "‹ [page] of N ›", shared by every host that shows a PDF.

The page box is a number field, so phones bring up the number keyboard. A
typed page is followed once typing pauses, so "12" does not stop at page 1.
Hosts decide where the bar sits and whether it carries its own previous and
next buttons (the standalone reader already has them in its page rail).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import inspect

import toga
from commonUtils.ui.native.presentation import document_tool_row
from toga.style import Pack

TYPING_PAUSE = 0.8


class PDFPageBar:
    def __init__(self, count, go, *, loop, previous=None, following=None):
        """``go(index)`` moves to a page (it may be a coroutine function)."""
        self.count, self.go, self.loop = max(1, int(count)), go, loop
        self.previous, self.following = previous, following
        self.index, self.typing, self.showing = 0, None, 1
        self.number = toga.NumberInput(min=1, max=self.count, step=1, value=1,
                                       on_change=self._typed, style=Pack(width=64))
        self.label = toga.Label(f'of {self.count}', style=Pack(margin_left=4, margin_right=2))
        children = [button for button in (previous, self.number, self.label, following) if button is not None]
        self.widget, tools = document_tool_row()
        tools.add(*children)

    @property
    def editing(self):
        """Whether a typed page is still waiting to be followed."""
        return self.typing is not None

    def show(self, index):
        """Reflect the page on screen, unless the reader is typing another."""
        self.index = index
        if self.typing is None and (self.number.value is None or int(self.number.value) != index + 1):
            self.showing = index + 1
            self.number.value = index + 1
        if self.previous is not None:
            self.previous.enabled = index > 0
        if self.following is not None:
            self.following.enabled = index + 1 < self.count

    def dispose(self):
        if self.typing is not None:
            self.typing.cancel()
            self.typing = None

    def _typed(self, widget):
        if self.showing == widget.value:
            return
        if self.typing is not None:
            self.typing.cancel()
        self.typing = self.loop.call_later(TYPING_PAUSE, self._go_typed)

    def _go_typed(self):
        self.typing = None
        value = self.number.value
        if value is None or not 1 <= int(value) <= self.count:
            self.showing = self.index + 1
            self.number.value = self.index + 1
        elif int(value) - 1 != self.index:
            result = self.go(int(value) - 1)
            if inspect.isawaitable(result):
                asyncio.ensure_future(result)
