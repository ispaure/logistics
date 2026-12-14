import tempfile
import unittest
from pathlib import Path

from features.notebooks.ink.paper_appearance import dark_paper, load_appearance, save_appearance
from commonUtils.testing.stages import TestStage
TEST_STAGE = TestStage.REGRESSION


class PaperAppearanceTests(unittest.TestCase):
    def test_follows_the_system_until_chosen_and_keeps_the_choice(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Notebooks" / "notebook-paper.json"
            self.assertEqual(load_appearance(path), "system")
            self.assertTrue(dark_paper(load_appearance(path), app_dark=True))
            self.assertFalse(dark_paper(load_appearance(path), app_dark=False))
            save_appearance("light", path)
            self.assertEqual(load_appearance(path), "light")
            self.assertFalse(dark_paper("light", app_dark=True))
            self.assertTrue(dark_paper("dark", app_dark=False))
            with self.assertRaises(ValueError):
                save_appearance("sepia", path)
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_appearance(path), "system")


if __name__ == "__main__":
    unittest.main()
