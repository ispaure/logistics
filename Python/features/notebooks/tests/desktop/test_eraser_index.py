"""Indexed eraser broad phase must preserve the exact full-scan cut geometry."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage, stage

TEST_STAGE = TestStage.REGRESSION
import random
import unittest
from unittest.mock import patch

from features.notebooks.ink.eraser import erase
from features.notebooks.ink.native_ink import Stroke


class EraserIndexTests(unittest.TestCase):
    def test_index_prunes_distant_candidates_without_a_timing_threshold(self):
        from features.notebooks.ink import eraser

        class Sweeps(list):
            reads = 0

            def __getitem__(self, index):
                self.reads += 1
                return super().__getitem__(index)

        path = [[i * 16, (i % 2) * 8, .5] for i in range(128)]
        stroke = Stroke('ink', 'visible', 17, 0, [[0, -20, .5, 2], [0, 20, .5, 2]])
        layers = [('visible', 'Ink', True)]
        indexed_sweeps = Sweeps(eraser._sweeps(path))
        baseline_sweeps = Sweeps(indexed_sweeps)
        with patch.object(eraser, '_sweeps', return_value=indexed_sweeps):
            indexed = erase([stroke], layers, path, 8)
        with patch.object(eraser, '_sweeps', return_value=baseline_sweeps), \
                patch.object(eraser, '_INDEX_THRESHOLD', float('inf')):
            baseline = erase([stroke], layers, path, 8)
        self.assertEqual([s.points for s in indexed], [s.points for s in baseline])
        self.assertGreater(indexed_sweeps.reads, 0)
        self.assertLess(indexed_sweeps.reads * 4, baseline_sweeps.reads)

    def test_indexed_local_sweeps_dots_and_hidden_ink_match_full_scan(self):
        # Corners survive simplification and exceed the actual index threshold.
        layers = [('visible', 'Ink', True), ('hidden', 'Hidden', False)]
        strokes = [Stroke('line', 'visible', 15, 6,
                          [[0, 50, .5, 2], [100, 50, .8, 8]]),
                   Stroke('dot', 'visible', 17, 0, [[50, 50, .5, 4]]),
                   Stroke('hidden', 'hidden', 17, 0, [[50, 50, .5, 4]])]
        path = [[45 + i % 2 * 10, i * 5, .5] for i in range(21)]
        for whole in (False, True):
            with self.subTest(whole=whole):
                indexed = erase(strokes, layers, path, 8, whole)
                with patch('features.notebooks.ink.eraser._INDEX_THRESHOLD', float('inf')):
                    baseline = erase(strokes, layers, path, 8, whole)
                self.assertEqual([s.points for s in indexed], [s.points for s in baseline])
                self.assertIs(indexed[-1], strokes[-1])
                self.assertNotEqual([s.points for s in indexed], [s.points for s in strokes])

    def test_tangent_contact_does_not_remove_the_entire_segment(self):
        stroke = Stroke('ink', 'visible', 15, 0, [[0, 20, .5, 4], [100, 20, .5, 4]])
        actual = erase([stroke], [('visible', 'Ink', True)], [[50, 10, .5]], 8)
        self.assertEqual(actual, [stroke])
        self.assertIs(actual[0], stroke)

    def test_redundant_path_samples_preserve_cuts_and_reverse_sweeps(self):
        stroke = Stroke('ink', 'visible', 15, 0, [[x, y, .5, 4] for x, y in
            ((0, 20), (100, 20), (100, 80), (0, 80))])
        layers = [('visible', 'Ink', True)]
        paths = ([[50, y, .5] for y in range(101)],
                 [[50, 50, p / 10] for p in range(11)],
                 [[50, 10, .5], [50, 90, .5], [50, 20, .5]],
                 [[20, 10, .5], [50, 50, .5], [70, 20, .5]])
        for path in paths:
            for whole in (False, True):
                with self.subTest(path=path, whole=whole):
                    actual = erase([stroke], layers, path, 8, whole)
                    with patch('features.notebooks.ink.eraser._sweeps',
                               lambda p: list(zip(p, p[1:])) or [(p[0], p[0])]):
                        baseline = erase([stroke], layers, path, 8, whole)
                    self.assertEqual([s.points for s in actual], [s.points for s in baseline])

    @stage(TestStage.EXTENDED)
    def test_dense_paths_wide_sweeps_dots_and_hidden_ink_match_full_scan(self):
        randomizer = random.Random(12345)
        layers = [('visible', 'Ink', True), ('hidden', 'Hidden', False)]
        strokes = [Stroke(str(i), 'hidden' if i == 0 else 'visible', 15, 6,
                          [[randomizer.uniform(0, 1000), randomizer.uniform(0, 1500), .6,
                            randomizer.uniform(.25, 20)] for _ in range(12)]) for i in range(12)]
        strokes += [Stroke('dot', 'visible', 17, 0, [[128, 256, .5, 4]])]
        paths = [[[i * 4, 256 + randomizer.uniform(-20, 20), .5] for i in range(200)],
                 [[0, 0, .5], [1000, 1500, .5]] * 20,
                 [[128, 256, .5]] * 40]
        for path in paths:
            for whole in (False, True):
                for radius in (8, 16, 32):
                    with self.subTest(whole=whole, radius=radius):
                        indexed = erase(strokes, layers, path, radius, whole)
                        with patch('features.notebooks.ink.eraser._INDEX_THRESHOLD', float('inf')):
                            baseline = erase(strokes, layers, path, radius, whole)
                        def geometry(items):
                            return [(s.layer, s.tool, s.color, s.scale, s.color_rgba, s.points) for s in items]
                        self.assertEqual(geometry(indexed), geometry(baseline))
                        self.assertIs(indexed[0], strokes[0])
