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

from mobile import document_area as areas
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

    def test_graph_and_board_pages_place_their_own_controls(self):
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
        with patch('mobile.ios_toolbar.vertical_edge', return_value=0), \
                patch('mobile.appearance.reserve_navigation'):
            self.assertTrue(compact_apple_reader(container))
        self.assertEqual(container.bottom_inset, 0)

    def test_a_route_ending_in_controls_keeps_the_home_indicator_inset(self):
        _, container = self.route(bottom_content=controls())
        with patch('mobile.ios_toolbar.vertical_edge', return_value=0), \
                patch('mobile.appearance.reserve_navigation'):
            self.assertFalse(compact_apple_reader(container))
        self.assertEqual(container.bottom_inset, 34)


if __name__ == '__main__':
    unittest.main()
