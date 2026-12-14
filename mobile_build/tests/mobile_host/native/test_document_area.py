"""Every document area at the bottom of its route reaches the display edge."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import toga
from toga.style import Pack

from mobile.documents import area as areas
from mobile.reading.reader_edges import compact_apple_reader
from services.documents.mobile_views import document_area


def rectangle(x, y, width, height):
    return NS(origin=NS(x=x, y=y), size=NS(width=width, height=height))


def column(*children, **style):
    return toga.Box(children=list(children), style=Pack(direction='column', flex=1, **style))


def row(*children, **style):
    return toga.Box(children=list(children), style=Pack(direction='row', flex=1, **style))


def controls():
    return toga.Box(children=[toga.Button('Back')], style=Pack(direction='row', height=44))


class DocumentAreaWalkTests(unittest.TestCase):
    def library(self):
        """The Notes Library shape: host rows above a drawer row holding the article."""
        self.web = toga.WebView(style=Pack(flex=1))
        self.article = document_area(column(self.web))
        self.files = toga.ScrollContainer(content=toga.Box(), horizontal=False, style=Pack(flex=1))
        drawers = row(self.article)
        return column(controls(), controls(), drawers)

    def test_finds_the_area_through_host_rows_and_drawers(self):
        route = self.library()
        self.assertIs(areas.bottom_area(route), self.article)
        self.assertEqual(areas.edge_surfaces(route), (self.web,))
        self.assertTrue(areas.edge_document(route))

    def test_any_document_type_mounted_in_the_area_counts(self):
        route = self.library()
        for content in (toga.MultilineTextInput(style=Pack(flex=1)),
                        toga.ScrollContainer(content=toga.Box(), horizontal=False, style=Pack(flex=1)),
                        column(controls(), toga.WebView(style=Pack(flex=1)))):
            with self.subTest(content=type(content).__name__):
                self.article.clear()
                self.article.add(content)
                self.assertIs(areas.bottom_area(route), self.article)

    def test_a_fixed_control_at_the_bottom_keeps_the_safe_area(self):
        route = self.library()
        self.article.add(controls())
        self.assertIsNone(areas.bottom_area(route), 'A control must never sit under the indicator')
        self.assertFalse(areas.edge_document(route))

    def test_an_area_above_a_status_line_or_margin_is_not_at_the_bottom(self):
        web = toga.WebView(style=Pack(flex=1))
        area = document_area(column(web))
        self.assertIsNone(areas.bottom_area(column(area, toga.Label('Saved'))))
        self.assertIsNone(areas.bottom_area(column(column(area, margin_bottom=12))))
        self.assertIs(areas.bottom_area(column(toga.Label('Saved'), area)), area)

    def test_the_route_margin_belongs_to_the_navigation_reserve(self):
        area = document_area(column(toga.WebView(style=Pack(flex=1))))
        self.assertIs(areas.bottom_area(column(controls(), area, margin=12)), area)
        root_area = document_area(column(controls(), toga.WebView(style=Pack(flex=1)), margin=12))
        self.assertIs(areas.bottom_area(root_area), root_area, 'A route can be its own area')

    def test_empty_placeholder_rows_take_no_room(self):
        web = toga.WebView(style=Pack(flex=1))
        area = document_area(row(web))
        route = column(controls(), area, toga.Box(style=Pack(direction='column')))
        self.assertIs(areas.bottom_area(route), area)

    def test_side_lists_share_the_edge_and_self_managed_panes_keep_theirs(self):
        web = toga.WebView(style=Pack(flex=1))
        area = document_area(column(web))
        contents = toga.ScrollContainer(content=toga.Box(), horizontal=False, style=Pack(flex=1))
        files = column(toga.ScrollContainer(content=toga.Box(), horizontal=False, style=Pack(flex=1)))
        files._bottom_scrolls = (files.children[0],)
        route = column(controls(), row(column(contents), files, area))
        self.assertIs(areas.bottom_area(route), area)
        self.assertEqual(set(areas.edge_surfaces(route)), {web, contents})

    def test_neural_view_and_board_pages_place_their_own_controls(self):
        board = column(toga.WebView(style=Pack(flex=1)))
        board._edge_insets = lambda insets: None
        area = document_area(column(board))
        route = column(controls(), area)
        self.assertIs(areas.bottom_area(route), area)
        with patch.object(areas, '_inset') as inset:
            self.assertTrue(areas.reserve(route, 34))
        inset.assert_not_called()


class DocumentAreaReserveTests(unittest.TestCase):
    def test_reserve_pads_the_edge_and_restores_what_left_it(self):
        web = toga.WebView(style=Pack(flex=1))
        area = document_area(column(web))
        route = column(controls(), area)
        applied = []
        with patch.object(areas, '_inset', lambda widget, bottom: applied.append((widget, bottom))):
            self.assertTrue(areas.reserve(route, 34))
            self.assertEqual(applied, [(web, 34)])
            editor = toga.MultilineTextInput(style=Pack(flex=1))
            area.clear()
            area.add(editor)
            applied.clear()
            self.assertTrue(areas.reserve(route, 34))
            self.assertEqual(applied, [(web, 0), (editor, 34)], 'The retired page gets its inset back')
            area.add(controls())
            applied.clear()
            self.assertFalse(areas.reserve(route, 34))
            self.assertEqual(applied, [(editor, 0)])

    def test_release_without_padding_does_nothing(self):
        route = column(controls())
        with patch.object(areas, '_inset') as inset:
            areas.release(route)
        inset.assert_not_called()


class DocumentAreaHomeIndicatorTests(unittest.TestCase):
    def route(self, *, bottom_content):
        route = column(controls(), document_area(column(bottom_content)))
        window = NS(safeAreaInsets=NS(top=59, bottom=34), bounds=rectangle(0, 0, 402, 874))
        native = NS(window=window, bounds=rectangle(0, 0, 402, 874), safeAreaInsets=NS(bottom=34),
                    convertRect=lambda *a, **kw: rectangle(0, 0, 402, 874))
        container = NS(native=native, top_inset=59, bottom_inset=34, left_inset=0, right_inset=0)
        route._impl.container = container
        container.content = NS(interface=NS(app=NS(body=NS(children=[route])), children=[route]))
        return route, container

    def test_a_document_route_reaches_the_display_bottom(self):
        _, container = self.route(bottom_content=toga.WebView(style=Pack(flex=1)))
        with patch('mobile.platform.ios.toolbar.vertical_edge', return_value=0), \
                patch('mobile.ui.appearance.navigation_clearance.reserve_navigation'):
            self.assertTrue(compact_apple_reader(container))
        self.assertEqual(container.bottom_inset, 0)

    def test_a_route_ending_in_controls_keeps_the_home_indicator_inset(self):
        _, container = self.route(bottom_content=controls())
        with patch('mobile.platform.ios.toolbar.vertical_edge', return_value=0), \
                patch('mobile.ui.appearance.navigation_clearance.reserve_navigation'):
            self.assertFalse(compact_apple_reader(container))
        self.assertEqual(container.bottom_inset, 34)


def android_impl(native, density=2.75):
    """A Toga Android implementation stand-in: the module name selects the backend."""
    impl_type = type('Impl', (), {'__module__': 'toga_android.widgets.fake'})
    impl = impl_type()
    impl.native = native
    impl.scale_in = lambda value: round(value * density)
    impl.scale_out = lambda value: value / density
    return impl


class Scroller:
    def __init__(self, bottom=10):
        self.padding = [0, 4, 0, bottom]
        self.clips = None

    def getPaddingLeft(self):
        return self.padding[0]

    def getPaddingTop(self):
        return self.padding[1]

    def getPaddingRight(self):
        return self.padding[2]

    def getPaddingBottom(self):
        return self.padding[3]

    def setPadding(self, *padding):
        self.padding = list(padding)

    def setClipToPadding(self, value):
        self.clips = value


class FakeJava:
    """The Chaquopy classes document_area uses, recorded instead of called."""

    def __init__(self, *, start_scripts=True, inset=132, keyboard=False):
        self.document_bottom = []
        self.scripts = []
        self.start_scripts = start_scripts
        self.inset, self.keyboard = inset, keyboard
        java = self

        class Handler:
            def __init__(self, script):
                self.script = script

            def remove(self):
                java.scripts.remove(self.script)

        self.classes = {
            areas.SYSTEM_CHROME: NS(setDocumentBottom=self.document_bottom.append,
                                    bottomInset=lambda native: self.inset),
            'androidx.webkit.WebViewFeature': NS(DOCUMENT_START_SCRIPT='DOCUMENT_START_SCRIPT',
                                                 isFeatureSupported=lambda feature: self.start_scripts),
            'androidx.webkit.WebViewCompat': NS(addDocumentStartJavaScript=lambda native, script, rules: (
                self.scripts.append(script), Handler(script))[1]),
            'java.util.Collections': NS(singleton=lambda value: {value}),
            'androidx.core.view.ViewCompat': NS(getRootWindowInsets=lambda native: NS(
                isVisible=lambda kind: self.keyboard)),
            'androidx.core.view.WindowInsetsCompat$Type': NS(ime=lambda: 'ime'),
        }

    def module(self):
        return NS(jclass=self.classes.__getitem__)


class DocumentAreaAndroidTests(unittest.TestCase):
    def java(self, **options):
        java = FakeJava(**options)
        patcher = patch.dict('sys.modules', {'java': java.module()})
        patcher.start()
        self.addCleanup(patcher.stop)
        return java

    def test_native_scrollers_pad_inside_the_scroll_range_and_restore(self):
        self.java()
        editor = toga.MultilineTextInput(style=Pack(flex=1))
        native = Scroller(bottom=10)
        impl = android_impl(native)
        areas._android_inset(editor, impl, native, 48)
        self.assertEqual(native.padding, [0, 4, 0, 10 + 132], 'Own padding kept; the bar height added')
        self.assertIs(native.clips, False, 'Content scrolls beneath the bar instead of being cut above it')
        areas._android_inset(editor, impl, native, 0)
        self.assertEqual(native.padding, [0, 4, 0, 10])

    def test_text_views_are_padded_without_view_group_calls(self):
        self.java()
        editor = toga.MultilineTextInput(style=Pack(flex=1))

        class TextView(Scroller):
            """An EditText is a View, not a ViewGroup: it has no setClipToPadding."""
            setClipToPadding = property(lambda self: (_ for _ in ()).throw(AttributeError('setClipToPadding')))
        native = TextView(bottom=10)
        areas._android_inset(editor, android_impl(native), native, 48)
        self.assertEqual(native.padding[3], 10 + 132)

    def test_web_pages_receive_a_variable_that_survives_reloads(self):
        java = self.java()
        web = toga.WebView(style=Pack(flex=1))
        native = NS(evaluated=[])
        native.evaluateJavascript = lambda script, callback: native.evaluated.append(script)
        areas._android_inset(web, android_impl(native), native, 47.3)
        self.assertEqual(len(java.scripts), 1, 'A document-start script re-applies it on every load')
        self.assertIn("setProperty('--document-bottom-inset','48px')", java.scripts[0])
        self.assertEqual(native.evaluated, java.scripts, 'The current page updates at once')
        areas._android_inset(web, android_impl(native), native, 47.6)
        self.assertEqual(len(native.evaluated), 1, 'An unchanged inset is not re-sent')
        areas._android_inset(web, android_impl(native), native, 0)
        self.assertEqual(java.scripts, [], 'Releasing removes the reload script')
        self.assertIn("removeProperty('--document-bottom-inset')", native.evaluated[-1])

    def test_old_webviews_still_update_the_open_page(self):
        java = self.java(start_scripts=False)
        web = toga.WebView(style=Pack(flex=1))
        native = NS(evaluated=[])
        native.evaluateJavascript = lambda script, callback: native.evaluated.append(script)
        areas._android_inset(web, android_impl(native), native, 30)
        self.assertEqual(java.scripts, [])
        self.assertEqual(len(native.evaluated), 1)

    def route_app(self, route, *, mode='bottom', bar_visible=False):
        bar = NS(getVisibility=lambda: 0 if bar_visible else 8)
        adapter = NS(mode=mode, impl=NS(native_navigationview=bar))
        app = NS(_impl=android_impl(None), native_host=NS(adapter=adapter),
                 routes=NS(body=lambda: NS(children=[route])))
        # Keep the dummy implementation (styles still lay out); add the Android geometry reads.
        route._impl.native = object()
        route._impl.scale_out = lambda value: value / 2.75
        return app

    def test_a_document_route_drops_the_bottom_margin_and_pads_by_the_bar(self):
        java = self.java(inset=132)
        web = toga.WebView(style=Pack(flex=1))
        route = column(controls(), document_area(column(web)))
        app = self.route_app(route)
        with patch.object(areas, '_inset') as inset:
            self.assertTrue(areas.android_route(app))
        self.assertEqual(java.document_bottom, [True])
        inset.assert_called_once_with(web, 48)  # ceil(132 px / 2.75)

    def test_routes_ending_in_controls_or_above_the_destination_bar_keep_the_margin(self):
        java = self.java()
        ending_in_controls = column(document_area(column(toga.WebView(style=Pack(flex=1)))), controls())
        with patch.object(areas, '_inset'):
            self.assertFalse(areas.android_route(self.route_app(ending_in_controls)))
            document = column(controls(), document_area(column(toga.WebView(style=Pack(flex=1)))))
            self.assertFalse(areas.android_route(self.route_app(document, bar_visible=True)))
            self.assertTrue(areas.android_route(self.route_app(document, mode='rail', bar_visible=True)))
        self.assertEqual(java.document_bottom, [False, False, True])

    def test_the_route_margin_drops_while_the_document_reaches_the_edge(self):
        self.java()
        route = column(controls(), document_area(column(toga.WebView(style=Pack(flex=1)))), margin_bottom=12)
        with patch.object(areas, '_inset'):
            areas.android_route(self.route_app(route))
            self.assertEqual(route.style.margin_bottom, 0)
            areas.android_route(self.route_app(route))
            areas.android_route(self.route_app(route, bar_visible=True))
        self.assertEqual(route.style.margin_bottom, 12, 'The route margin returns with the destination bar')

    def test_side_panes_with_their_own_bottom_policy_get_the_bar_height(self):
        self.java(inset=132)
        route = column(controls(), document_area(column(toga.WebView(style=Pack(flex=1)))))
        extended = []
        route._reader_bottom_extension = lambda extension, clearance: extended.append((extension, clearance))
        with patch.object(areas, '_inset'):
            areas.android_route(self.route_app(route))
            areas.android_route(self.route_app(route, bar_visible=True))
        self.assertEqual(extended, [(0, 48), (0, 0)])

    def test_the_keyboard_covers_the_bar_so_nothing_is_padded(self):
        self.java(keyboard=True)
        web = toga.WebView(style=Pack(flex=1))
        route = column(controls(), document_area(column(web)))
        with patch.object(areas, '_inset') as inset:
            self.assertTrue(areas.android_route(self.route_app(route)))
        inset.assert_called_once_with(web, 0)

    def test_other_platforms_are_left_alone(self):
        java = self.java()
        app = NS(_impl=NS())
        self.assertFalse(areas.android_route(app))
        self.assertEqual(java.document_bottom, [])


class DocumentPageStyleTests(unittest.TestCase):
    def test_document_pages_add_the_android_inset_below_their_last_line(self):
        from services.documents.authoring.markdown_style import EDITOR_CSS, READING_CSS
        for name, css in (('reading', READING_CSS), ('editor', EDITOR_CSS)):
            with self.subTest(name):
                self.assertIn('var(--document-bottom-inset', css)
        self.assertIn('body.editing { padding-bottom: var(--document-bottom-inset, 0px); }', EDITOR_CSS,
                      'The formatting row shown below the document keeps clear of the bar')


if __name__ == '__main__':
    unittest.main()
