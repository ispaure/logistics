"""Scrolling pages use full viewports without hiding their last touch target."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

import toga
from toga.style import Pack
from commonUtils.testing.stages import TestStage
from mobile.ui.appearance.navigation_clearance import reserve_navigation
from mobile.ui.scroll_edges import fill_bottom, refresh_scroll_panel, sync_bottom

TEST_STAGE = TestStage.REGRESSION


def rect(y, height, width=900):
    return NS(origin=NS(y=y), size=NS(height=height, width=width))


def insets(top=0, left=0, bottom=0, right=0):
    return NS(top=top, left=left, bottom=bottom, right=right)


class ScrollEdgesTests(TestCase):
    def test_routes_extend_nested_vertical_lists_and_release_fixed_footers(self):
        leading = toga.ScrollContainer(horizontal=False, style=Pack(flex=1))
        trailing = toga.ScrollContainer(horizontal=False, style=Pack(flex=1))
        panes = toga.Box(children=[leading, trailing], style=Pack(direction='row', flex=1))
        content = toga.Box(children=[toga.Label('Home'), panes], style=Pack(direction='column', flex=1))
        panel = toga.Box(children=[content], style=Pack(direction='column', flex=1))
        panel._route_scroll_panel = True

        self.assertTrue(refresh_scroll_panel(panel))
        self.assertEqual(panel._bottom_scrolls, (leading, trailing))
        sync_bottom(panel, inset=34)
        self.assertEqual(panel.style.margin_bottom, -34)

        controls = toga.Button('Send', style=Pack(height=44))
        content.add(controls)
        self.assertFalse(refresh_scroll_panel(panel))
        self.assertEqual(panel.style.margin_bottom, 0)
        content.remove(controls)

        fill_bottom(content, leading, trailing)
        self.assertFalse(refresh_scroll_panel(panel))
        self.assertEqual(content._bottom_scrolls, (leading, trailing))

    def test_ios_scrolls_reclaim_safe_and_floating_bar_space_through_rotation(self):
        native = NS(contentInset=insets(3, 4, 0, 5), verticalScrollIndicatorInsets=insets(6, 7, 0, 8))
        scroll = NS(_impl=NS(native=native))
        impl = type('AppleBox', (), {'__module__': 'toga_iOS.widgets.box'})()
        impl.container = NS(native=NS(bounds=rect(0, 669), convertRect=lambda *a, **kw: rect(0, 669)),
                            top_inset=0, bottom_inset=34)
        view = NS(_impl=impl, style=Pack(margin=12))
        bar = NS(isHidden=lambda: False, bounds=rect(204, 440, 52),
                 convertRect=lambda *a, **kw: bar.bounds)
        app = NS(native_host=NS(adapter=NS(navigation=[], controller=NS(tabBar=bar))),
                 routes=NS(body=lambda: NS(children=[view])),
                 main_window=NS(_impl=NS(native=NS(bounds=rect(0, 669), safeAreaInsets=insets(bottom=34)))))
        with patch.dict('sys.modules', {'rubicon.objc': NS(UIEdgeInsets=insets)}):
            fill_bottom(view, scroll)
            for safe, bar_frame, expected_padding in ((34, rect(204, 440, 52), 46),
                    (0, rect(204, 440, 52), 46), (83, rect(586, 83), 95),
                    (0, rect(586, 83), 95), (34, rect(204, 440, 52), 46)):
                impl.container.bottom_inset = safe
                bar.bounds = bar_frame
                for _ in range(2):
                    reserve_navigation(app)
                    # Parent safe inset + outer margin no longer clips the viewport.
                    self.assertEqual(safe + view.style.margin_bottom, 0)
                    self.assertEqual(native.contentInset.bottom, expected_padding)
                    self.assertEqual(native.verticalScrollIndicatorInsets.bottom, expected_padding)
            self.assertEqual((native.contentInset.top, native.contentInset.left, native.contentInset.right), (3, 4, 5))
            self.assertEqual(native.contentInsetAdjustmentBehavior, 2)

    def test_expanded_notes_drawer_preserves_last_row_clearance_and_resets_when_closed(self):
        from features.notes_library.mobile.drawers.drawers import NotesDrawers
        drawer = NotesDrawers.__new__(NotesDrawers)
        drawer.host = NS(sync_bottom=sync_bottom)
        impl = type('AppleBox', (), {'__module__': 'toga_iOS.widgets.box'})()
        drawer.sidebar = NS(_impl=impl, style=Pack())
        native = NS(contentInset=insets(), verticalScrollIndicatorInsets=insets())
        drawer.set_files_scrolls(NS(_impl=NS(native=native)))
        drawer.expanded = True
        with patch.dict('sys.modules', {'rubicon.objc': NS(UIEdgeInsets=insets)}):
            self.assertTrue(drawer.extend_files_bottom(34))
            self.assertEqual(drawer.sidebar.style.margin_bottom, -34)
            self.assertEqual(native.contentInset.bottom, 46)
            self.assertFalse(drawer.extend_files_bottom(34))
            drawer.expanded = False
            self.assertTrue(drawer.extend_files_bottom(34))
            self.assertEqual(drawer.sidebar.style.margin_bottom, 0)
            self.assertEqual(native.contentInset.bottom, 12)

    def test_files_pane_beside_an_edge_document_keeps_its_last_row_clear(self):
        from features.notes_library.mobile.drawers.drawers import NotesDrawers
        drawer = NotesDrawers.__new__(NotesDrawers)
        drawer.host = NS(sync_bottom=sync_bottom)
        impl = type('AppleBox', (), {'__module__': 'toga_iOS.widgets.box'})()
        drawer.sidebar = NS(_impl=impl, style=Pack())
        native = NS(contentInset=insets(), verticalScrollIndicatorInsets=insets())
        drawer.set_files_scrolls(NS(_impl=NS(native=native)))
        drawer.expanded = True
        with patch.dict('sys.modules', {'rubicon.objc': NS(UIEdgeInsets=insets)}):
            # The route already reaches the display edge for its document.
            self.assertTrue(drawer.extend_files_bottom(0, 34))
            self.assertEqual(drawer.sidebar.style.margin_bottom, 0)
            self.assertEqual(native.contentInset.bottom, 46)
            self.assertFalse(drawer.extend_files_bottom(0, 34))
            self.assertTrue(drawer.extend_files_bottom(0, 0))
            self.assertEqual(native.contentInset.bottom, 12)

    def test_android_retains_other_padding_and_places_bottom_space_inside_scroller(self):
        native = Mock()
        native.getPaddingLeft.return_value, native.getPaddingTop.return_value = 8, 6
        native.getPaddingRight.return_value, native.getPaddingBottom.return_value = 10, 0
        scroll = NS(_impl=NS(native=native, scale_in=lambda value: int(value * 2)))
        impl = type('AndroidBox', (), {'__module__': 'toga_android.widgets.box'})()
        view = NS(_impl=impl, style=Pack(margin=12))
        fill_bottom(view, scroll)
        self.assertEqual(view.style.margin_bottom, 0)
        self.assertEqual(view.style.margin_left, 12)
        native.setPadding.assert_called_once_with(8, 6, 10, 24)
        native.setClipToPadding.assert_called_with(False)
        native.getPaddingBottom.return_value = 24
        sync_bottom(view)
        native.setPadding.assert_called_once()

    def test_fixed_neural_view_footer_owns_the_home_indicator_clearance(self):
        impl = type('AppleBox', (), {'__module__': 'toga_iOS.widgets.box'})()
        native = NS(contentInset=insets(), verticalScrollIndicatorInsets=insets())
        footer = NS(style=Pack(margin_bottom=4))
        view = NS(_impl=impl, style=Pack(), _bottom_footer=(footer, 4))
        with patch.dict('sys.modules', {'rubicon.objc': NS(UIEdgeInsets=insets)}):
            fill_bottom(view, NS(_impl=NS(native=native)))
            sync_bottom(view, overlap=34.5)
            self.assertEqual(footer.style.margin_bottom, 39)
            self.assertEqual(native.contentInset.bottom, 12)
            sync_bottom(view)
            self.assertEqual(footer.style.margin_bottom, 4)

    def test_ordinary_pages_keep_their_existing_clearance(self):
        view = NS(style=Pack(margin=12))
        self.assertFalse(sync_bottom(view, inset=34, overlap=49))
        self.assertEqual(view.style.margin_bottom, 12)


class EmbeddedCanvasHomeStripTests(TestCase):
    """A library showing its graph or a board reaches the display's bottom edge."""

    def reserve(self, *, embedded):
        impl = type('AppleBox', (), {'__module__': 'toga_iOS.widgets.box'})()
        impl.container = NS(native=NS(bounds=rect(0, 669), convertRect=lambda *a, **kw: rect(0, 669)),
                            top_inset=0, bottom_inset=0)
        canvas = toga.Box(children=[toga.Box()])
        canvas._neural_view_canvas = canvas._neural_view_embedded = embedded
        view = NS(_impl=impl, style=Pack(), children=[canvas])
        bar = NS(isHidden=lambda: True, bounds=rect(0, 0), convertRect=lambda *a, **kw: bar.bounds)
        app = NS(native_host=NS(adapter=NS(navigation=[], controller=NS(tabBar=bar), tabs_hidden=lambda: True)),
                 main_window=NS(_impl=NS(native=NS(bounds=rect(0, 669), safeAreaInsets=insets(bottom=34)))))
        reserve_navigation(app, view=view)
        return view.style.margin_bottom

    def test_embedded_canvas_ignores_the_home_strip(self):
        self.assertEqual(self.reserve(embedded=True), 0)

    def test_other_library_pages_keep_the_home_strip(self):
        self.assertEqual(self.reserve(embedded=False), 34)
