"""An embedded Notes graph reaches the display edges beside the rail and below."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from mobile.reading import reader_edges

TEST_STAGE = TestStage.REGRESSION


def rect(x, y, width, height):
    return NS(origin=NS(x=x, y=y), size=NS(width=width, height=height))


class EdgeCanvasEdgeTests(unittest.TestCase):
    def layout(self, *, edge, x, width=700, container_width=1000, left=84, right=0,
               bottom=640, window_height=669, home=21, opaque=False, board=False, side_only=False):
        web = NS(style=NS(margin_left=0, margin_right=0))
        resting = dict(x=x, width=width)

        def frame(bounds, toView):
            # The current margins move the frame, as UIKit layout would.
            moved = resting['x'] + web.style.margin_left
            grown = resting['width'] - web.style.margin_left - web.style.margin_right
            return rect(moved, 0, grown, bottom)

        web._impl = NS(native=NS(bounds=None, convertRect=frame))
        view = NS(children=[web], _neural_view_canvas=not board, _neural_view_embedded=not board,
                  _edge_canvas_embedded=board)
        applied = []
        view._edge_insets = applied.append
        if side_only:
            web._side_rail_insets = lambda left, right: applied.append((left, right))
            view = web
        self.applied = applied
        container = NS(native=NS(bounds=rect(0, 0, container_width, window_height)),
                       left_inset=left, right_inset=right)
        window = NS(bounds=rect(0, 0, container_width, window_height),
                    safeAreaInsets=NS(bottom=home))
        rails = []
        regions = ([(0, 0, left, 200)] if edge == 1 else
                   [(container_width - right, 0, right, 200)] if edge == 2 else [])
        with patch('mobile.reading.reader_edges.layout_notebook_rail',
                   lambda w, c, l, r, *, material_weight, cover_header: rails.append((l, r, material_weight, cover_header))), \
                patch('mobile.reading.reader_edges.clear_notebook_rail', lambda w: rails.append('clear')), \
                patch('mobile.platform.ios.reader_chrome.occlusion_geometry', return_value=regions), \
                patch('mobile.platform.ios.content_background.reduce_transparency', lambda: opaque):
            reader_edges.layout_embedded_edges(view, container, edge, window)
            reader_edges.layout_embedded_edges(view, container, edge, window)
        return web, view, rails

    def test_left_rail_side_extends_with_native_blur(self):
        web, view, rails = self.layout(edge=1, x=84)
        self.assertEqual((web.style.margin_left, web.style.margin_right), (-84, 0))
        self.assertEqual(rails, [(84, 0, .72, True), (84, 0, .72, True)], 'Measured from the resting frame each pass')
        left, right, top, bottom, rail_left, rail_right, opaque = view._edge_canvas_insets
        self.assertEqual((left, right, top), (84, 0, 0))
        self.assertEqual((rail_left, rail_right, opaque), (0, 0, False), 'No second, page-drawn blur')
        self.assertEqual(bottom, 0, 'The canvas above the Home indicator needs no page clearance')

    def test_right_rail_side_extends(self):
        web, _, rails = self.layout(edge=2, x=0, width=916, left=0, right=84)
        self.assertEqual((web.style.margin_left, web.style.margin_right), (0, -84))
        self.assertEqual(rails[-1], (0, 84, .72, True))

    def test_side_only_document_extends_and_blurs_its_view(self):
        web, _, rails = self.layout(edge=2, x=0, width=916, left=0, right=84, side_only=True)
        self.assertEqual(web.style.margin_right, -84)
        self.assertEqual(rails[-1], (0, 84, .72, False))
        self.assertEqual(self.applied[-1], (0, 84))
        page = NS(children=[NS(children=[web])])
        self.assertIs(reader_edges.embedded_edge_surface(page), web)
        self.assertIsNone(reader_edges.embedded_edge_surface(page, include_side_only=False))

    def test_visible_files_pane_keeps_its_place(self):
        web, _, rails = self.layout(edge=1, x=384, width=616)
        self.assertEqual((web.style.margin_left, web.style.margin_right), (0, 0))
        self.assertEqual(rails, ['clear', 'clear'])

    def test_canvas_below_the_safe_area_reports_home_clearance(self):
        _, view, _ = self.layout(edge=0, x=0, width=1000, left=0, bottom=669)
        self.assertEqual(view._edge_canvas_insets[3], 21)

    def test_reduced_transparency_keeps_an_opaque_inset(self):
        web, view, rails = self.layout(edge=1, x=84, opaque=True)
        self.assertEqual(web.style.margin_left, 0)
        self.assertEqual(rails, ['clear', 'clear'])
        self.assertTrue(view._edge_canvas_insets[-1])

    def test_board_extends_with_page_palette_even_when_transparency_is_reduced(self):
        web, view, rails = self.layout(edge=2, x=0, width=916, left=0, right=84, opaque=True, board=True)
        self.assertEqual(web.style.margin_right, -84)
        self.assertEqual(rails, ['clear', 'clear'])
        self.assertEqual(view._edge_canvas_insets[:2], (0, 84))
        self.assertTrue(view._edge_canvas_insets[-1])

    def test_header_fill_reaches_both_rail_edges_only_for_adjacent_rows(self):
        frame = reader_edges.notes_header_rail_frame
        rows = [(84, 20, 916, 44), (84, 64, 916, 44), (384, 108, 616, 44)]
        self.assertEqual(frame(rows, edge=1, width=1000, inset=84), (0, 20, 84, 88))
        rows = [(0, 20, 916, 44), (0, 64, 916, 44)]
        self.assertEqual(frame(rows, edge=2, width=1000, inset=84), (916, 20, 84, 88))
        self.assertIsNone(frame(rows, edge=0, width=1000, inset=0))

    def test_finds_only_an_embedded_neural_view_with_a_canvas(self):
        graph = NS(children=[object()], _neural_view_canvas=True, _neural_view_embedded=True)
        page = NS(children=[NS(children=[NS(children=[graph])])])
        self.assertIs(reader_edges.embedded_edge_surface(page), graph)
        graph.children = []
        self.assertIsNone(reader_edges.embedded_edge_surface(page), 'A closed Neural view is ignored')
        standalone = NS(children=[object()], _neural_view_canvas=True)
        self.assertIsNone(reader_edges.embedded_edge_surface(NS(children=[standalone])))

    def test_finds_an_embedded_board_editor(self):
        board = NS(children=[object()], _edge_canvas_embedded=True)
        self.assertIs(reader_edges.embedded_edge_surface(NS(children=[NS(children=[board])])), board)

    def test_insets_reach_the_page_once_per_change(self):
        self.layout(edge=1, x=84)
        self.assertEqual(len(self.applied), 1, 'Repeated layout passes send nothing new')
        self.assertEqual(self.applied[0][:2], (84, 0))



class MaterialTintTests(unittest.TestCase):
    def test_the_rail_blur_drops_the_gray_tint_and_keeps_the_backdrop(self):
        def view(name, alpha=1.0):
            return NS(objc_class=NS(name=name), alpha=alpha)
        backdrop, tint, filter_tint = (view('_UIVisualEffectBackdropView'), view('_UIVisualEffectSubview'),
                                       view('_UIVisualEffectSubview', .4))
        blur = NS(subviews=[backdrop, tint, filter_tint, NS()])
        reader_edges.clear_material_tint(blur)
        self.assertEqual([backdrop.alpha, tint.alpha, filter_tint.alpha], [1.0, 0, 0])
        tint.alpha = 1.0  # UIKit rebuilt the overlay after an appearance change.
        reader_edges.clear_material_tint(blur)
        self.assertEqual(tint.alpha, 0)

    def test_subviews_read_as_a_bound_method_still_clear_the_tint(self):
        # On a UIVisualEffectView Rubicon returned ``subviews`` as a method; iterating
        # it raised and stopped the notebook layout before its page was loaded.
        tint = NS(objc_class=NS(name='_UIVisualEffectSubview'), alpha=1.0)
        blur = NS(subviews=lambda: [tint])
        reader_edges.clear_material_tint(blur)
        self.assertEqual(tint.alpha, 0)

if __name__ == '__main__':
    unittest.main()
