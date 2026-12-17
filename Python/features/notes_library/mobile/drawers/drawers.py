"""Compact Notes Library drawers, with persistent Files on wide allocations."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Callable
import toga
from toga.style import Pack
from toga.style.pack import ROW
from services.mobile_prompts import choose as prompt_choose

from . import gestures, motion


@dataclass(frozen=True)
class DrawerHost:
    """Native window and presentation capabilities supplied by the mobile host."""
    loop: object
    window: Callable
    prompt_window: Callable
    division: Callable
    overlay: Callable
    surface: Callable
    prompt_content: Callable
    sync_bottom: Callable
    opening_blocked: Callable
    eink: Callable


class NotesDrawers:
    expanded = False

    def __init__(self, files, article, links, *, host):
        self.host, self.sidebar, self.detail, self.links = host, files, article, links
        self.view = toga.Box(children=[article], style=Pack(direction=ROW, flex=1))
        self.policy = SimpleNamespace(sidebar_width=320, gap=0)
        self.overlay = None
        self.action_choice = None
        self._dismissed_action = None
        self.action_overlay = None
        self.choice_panel = None
        self.side = None
        self.wide = False
        self.wide_files_open = True
        self.files_bottom_extension = self.files_bottom_clearance = 0
        self.gestures = []
        self.opening_gestures = []
        self.retiring = []
        self.open_links = self.show_links
        self.on_close = lambda: None
        self.on_change = lambda: None
        self.on_files_shown = lambda: None
        self.canvas_document = lambda: None
        self.breadcrumb_scroll = None
        for panel in (files, links):
            panel.hide = self.show_detail
            panel.overlay = None
            panel.overlay_height = 480

    @property
    def sidebar_open(self):
        return self.side is not None

    def reflow(self, width):
        gestures.install_opening_swipes(self)
        fold = self.host.division(self.view)
        vertical_fold = fold is not None and fold.vertical
        self.wide = vertical_fold or width >= 840  # 320 for Files, at least 520 for the document.
        # The host passes the document width minus its 24-unit inset. Leave
        # at least 44 units opposite the drawer for outside dismissal.
        drawer_width = min(320, max(1, width - 32))
        # UIKit reports the crease and its interaction margins in this row's
        # coordinates, including any offset from a system bar or safe area.
        files_width, gap = (fold.x, fold.width) if vertical_fold else (drawer_width, 0)
        previous_gap = self.policy.gap

        def apply():
            self.policy.sidebar_width = files_width
            self.policy.gap = gap
            if self.side != 'files':
                self.sidebar.style.width = files_width
            self.links.style.width = drawer_width
            self.view.style.gap = gap
            self.layout_files()

        if ((vertical_fold or previous_gap)
                and (self.expanded or (self.wide and self.wide_files_open))
                and (files_width, gap) != (self.policy.sidebar_width, previous_gap)):
            motion.resize_panes(self.view, apply, eink=self.host.eink())
        else:
            apply()
        if self.overlay is not None:
            self.overlay.reposition()
        if self.action_overlay is not None:
            if self.choice_panel is not None:
                self.action_overlay.width_limit = self.picker_width()
            self.action_overlay.reposition()

    def layout_files(self, *, retain_files=False):
        expanded = self.wide and self.wide_files_open
        if expanded == self.expanded:
            return
        if self.side == 'files':
            self.show_detail()
            self.finish_dismissals()
        self.expanded = expanded
        self.extend_files_bottom(self.files_bottom_extension, self.files_bottom_clearance)
        if expanded:
            self.sidebar.style.width = self.policy.sidebar_width
            self.sidebar.style.flex = 0
            if self.sidebar.parent is not self.view:
                self.view.insert(0, self.sidebar)
        elif not retain_files:
            self.view.remove(self.sidebar)
            self.sidebar.style.flex = 1

    def set_files_scrolls(self, *scrolls):
        self.sidebar._bottom_scrolls = scrolls

    def extend_files_bottom(self, extension, clearance=0):
        """Reach the display edge beside the document.

        ``extension`` grows the pane beneath a vertical bar; ``clearance`` is
        the Home-indicator height to keep the last row and footer above when
        the whole route already reaches the edge for its document.
        """
        self.files_bottom_extension, self.files_bottom_clearance = extension, clearance
        margin = -extension if self.expanded else 0
        overlap = clearance if self.expanded else 0
        if (self.sidebar.style.margin_bottom, getattr(self, '_files_overlap', 0)) == (margin, overlap):
            return False
        self._files_overlap = overlap
        return self.host.sync_bottom(self.sidebar, inset=-margin, overlap=overlap)

    def toggle(self, widget=None, **kwargs):
        if self.expanded:
            self.set_wide_files(False)
        elif self.side == 'files':
            self.show_detail()
        else:
            self.show_sidebar()

    def show_sidebar(self):
        """User-requested Files; restoring a drawer after a dialog uses show()."""
        self.show('files')
        if self.side == 'files' or self.expanded:
            self.on_files_shown()

    def show_links(self):
        self.show('links')

    def set_wide_files(self, opening):
        if self.expanded == opening:
            return

        def apply(*, retain_files=False):
            self.wide_files_open = opening
            self.layout_files(retain_files=retain_files)
            self.on_change()

        def finish():
            if not self.expanded and self.sidebar.parent is self.view:
                self.view.remove(self.sidebar)
                self.sidebar.style.margin_left = 0
                self.sidebar.style.flex = 1

        canvas = self.canvas_document()
        motion.change_split(self.view, self.sidebar, apply, opening=opening, width=self.policy.sidebar_width,
                            gap=self.policy.gap, eink=self.host.eink(), breadcrumbs=self.breadcrumb_scroll,
                            layout_canvas=getattr(canvas, 'layout_canvas_viewport', None),
                            finish_canvas=getattr(canvas, 'finish_canvas_split', None), finish=finish)

    def show(self, side):
        if self.host.opening_blocked():
            return
        if side == 'files' and self.wide:
            self.show_detail()
            self.set_wide_files(True)
            return
        if self.side == side:
            return
        self.show_detail()
        self.finish_dismissals()
        self.side = side
        self.on_change()
        panel = self.sidebar if side == 'files' else self.links
        if side == 'files':
            del panel.style.width
        self.overlay = self.host.overlay(
            panel, self.view, leading=side == 'files', full_height=True,
            label='Files' if side == 'files' else 'Links', dim=True, edge_panel=True,
            android_radius=8, width_limit=352 if side == 'files' else 320,
            opposite_gutter=28 if side == 'files' else None)
        self.overlay.chapter_owner = self.view
        panel.overlay = self.overlay
        gestures.install_dismiss_swipe(self, panel)
        motion.slide_in(self.overlay, -1 if side == 'files' else 1, eink=self.host.eink())

    async def choose_action(self, dialog, window, *, apple_native=False):
        drawer = self.overlay
        backend = type(self.sidebar._impl).__module__
        if self.action_choice is not None:
            return None
        window = window or self.host.prompt_window()
        if apple_native and backend.startswith('toga_iOS.'):
            outside_tap = drawer.outside_tap if drawer is not None else None
            if outside_tap is not None:
                # The drawer's window-level recognizer also sees taps on UIKit alerts.
                outside_tap.enabled = False
            task = self.action_choice = self.host.loop.create_task(prompt_choose(window, dialog))
            try:
                return await task
            except asyncio.CancelledError:
                if self._dismissed_action is not task or asyncio.current_task().cancelling():
                    raise
                return None
            finally:
                if outside_tap is not None and self.overlay is drawer:
                    outside_tap.enabled = True
                self._dismissed_action = None
                self.action_choice = None
        if drawer is None or not backend.startswith(('toga_iOS.', 'toga_android.')):
            return await prompt_choose(window, dialog)

        async def render(prompt):
            if self.overlay is drawer and self.action_choice is None:
                return await self._render_action(prompt, drawer)

        return await prompt_choose(window, dialog, render=render)

    def picker_width(self):
        return self.policy.sidebar_width if self.wide else 480

    def presents_choice(self, panel):
        return self.choice_panel is panel and self.action_overlay is not None

    async def choose_panel(self, panel, result, load, *, title):
        """Present the file browser along the same edge as the Files drawer."""
        if self.host.opening_blocked() or self.action_choice is not None:
            return None
        underlying = self.overlay
        outside = underlying.outside_tap if underlying is not None else None
        if outside is not None:
            outside.enabled = False
        self.action_choice, self.choice_panel = result, panel
        panel.hide = self.cancel_action
        overlay = loading = None
        try:
            overlay = self.action_overlay = self.host.overlay(panel, self.view, leading=True, full_height=True,
                label=title, dim=True, edge_panel=True, android_radius=8,
                width_limit=self.picker_width(), opposite_gutter=0)
            overlay.chapter_owner = self.view
            loading = self.host.loop.create_task(load())
            ready, _ = await asyncio.wait((loading, result), return_when=asyncio.FIRST_COMPLETED)
            if loading in ready:
                loading.result()
            return await result
        finally:
            if loading is not None and not loading.done():
                loading.cancel()
            if overlay is not None:
                overlay.close()
            if outside is not None and self.overlay is underlying:
                outside.enabled = True
            panel.hide = lambda: None
            self.action_choice = self.action_overlay = self.choice_panel = None

    async def _render_action(self, dialog, drawer):
        result = self.action_choice = self.host.loop.create_future()
        def finish(value):
            if not result.done():
                result.set_result(value)

        content = self.host.prompt_content(dialog, finish)
        panel = toga.ScrollContainer(content=content, horizontal=False)
        panel.overlay_height = 76 + sum(control.style.height for control in content.children
                                        if isinstance(control, toga.Button))
        panel.hide = lambda: finish(None)
        self.host.surface(panel, radius=12, background='surface', outlined=False)
        if drawer.outside_tap is not None:
            drawer.outside_tap.enabled = False
        choice = None
        try:
            choice = self.action_overlay = self.host.overlay(
                panel, self.view, dim=True, centered=True, label='File actions', android_radius=12)
            return await result
        finally:
            if choice is not None:
                choice.close()
            if drawer.outside_tap is not None:
                drawer.outside_tap.enabled = True
            self.action_choice = self.action_overlay = None

    def cancel_action(self):
        if self.action_choice is not None and not self.action_choice.done():
            if isinstance(self.action_choice, asyncio.Task):
                self._dismissed_action = self.action_choice
                self.action_choice.cancel()
            else:
                self.action_choice.set_result(None)

    def swipe(self, direction):
        if self.action_choice is not None:
            return False
        if (self.side == 'files' and direction < 0) or (self.side == 'links' and direction > 0):
            self.show_detail()
            return True
        return False

    def open_swipe(self, direction):
        if self.side is not None or not gestures.opening_swipes_allowed(self):
            return False
        if direction > 0:
            if self.expanded:
                return False
            self.show_sidebar()
        else:
            self.open_links()
        return True

    def finish_dismissals(self):
        for overlay, handle in self.retiring:
            handle.cancel()
            overlay.close()
        self.retiring.clear()

    def dispose(self):
        gestures.clear_opening_swipes(self)
        self.show_detail()
        self.finish_dismissals()

    def refresh_gestures(self):
        # Both native backends observe the overlay container, so replacing
        # rows does not require replacing the active recognizer/touch stream.
        if self.overlay is not None and not self.gestures:
            gestures.install_dismiss_swipe(self, self.sidebar if self.side == 'files' else self.links)

    def show_detail(self):
        self.cancel_action()
        if self.side is not None:
            self.on_close()
        self.side = None
        self.on_change()
        gestures.clear_dismiss_swipes(self)
        overlay, self.overlay = self.overlay, None
        if overlay is not None:
            overlay.panel.overlay = None
            duration = motion.slide_out(overlay, -1 if overlay.leading else 1, eink=self.host.eink())
            if duration:
                def finish():
                    overlay.close()
                    self.retiring.remove((overlay, handle))
                handle = self.host.loop.call_later(duration, finish)
                self.retiring.append((overlay, handle))
            else:
                overlay.close()
