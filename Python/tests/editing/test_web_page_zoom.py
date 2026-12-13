"""Notes library web pages never zoom the whole page on a double tap or pinch (iOS)."""

from pathlib import Path
import re
import unittest

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
LIBRARY = Path(__file__).resolve().parents[2] / 'features' / 'notes_library'


class WebPageZoomTests(unittest.TestCase):
    def test_every_library_page_fixes_its_scale_and_ignores_double_tap_zoom(self):
        pages = sorted(LIBRARY.rglob('*.html'))
        self.assertGreaterEqual(len(pages), 4)
        for page in pages:
            text = page.read_text(encoding='utf-8')
            viewport = re.search(r'<meta name="viewport" content="([^"]*)"', text)
            with self.subTest(page=page.relative_to(LIBRARY).as_posix()):
                self.assertIsNotNone(viewport)
                self.assertIn('user-scalable=no', viewport.group(1))
                self.assertIn('maximum-scale=1', viewport.group(1))
                self.assertIn('html,body{touch-action:manipulation}', text)


if __name__ == '__main__':
    unittest.main()
