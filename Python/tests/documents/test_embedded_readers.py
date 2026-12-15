"""Readers lent between features by document kind, without either importing the other."""

from importlib.util import find_spec
import sys
import unittest

from commonUtils.testing.stages import TestStage
from services.documents import embedded_readers

TEST_STAGE = TestStage.REGRESSION


class EmbeddedReaderTests(unittest.TestCase):
    def setUp(self):
        saved = dict(embedded_readers._readers)
        self.addCleanup(lambda: (embedded_readers._readers.clear(), embedded_readers._readers.update(saved)))
        embedded_readers._readers.clear()

    def test_nothing_provided_means_the_screen_works_without_a_reader(self):
        self.assertIsNone(embedded_readers.find('pdf', 'desktop'))
        self.assertFalse(embedded_readers.provided('pdf', 'desktop'))

    def test_references_import_only_when_found_and_can_be_withdrawn(self):
        embedded_readers.provide('sample', 'desktop', 'json:loads')
        embedded_readers.provide('sample', 'mobile', 'json')
        self.assertTrue(embedded_readers.provided('sample', 'desktop'))
        import json
        self.assertIs(embedded_readers.find('sample', 'desktop'), json.loads)
        self.assertIs(embedded_readers.find('sample', 'mobile'), json)
        embedded_readers.withdraw('sample', 'desktop')
        self.assertIsNone(embedded_readers.find('sample', 'desktop'))
        with self.assertRaises(ValueError):
            embedded_readers.provide('sample', 'web', 'json')
        with self.assertRaises(ValueError):
            embedded_readers.provide('', 'desktop', 'json')

    def test_reading_lends_its_pdf_reader_lazily_for_both_platforms(self):
        from features.reading.pdf import embedding
        embedding.install()
        references = dict(embedded_readers._readers)
        self.assertEqual(set(references), {('pdf', 'desktop'), ('pdf', 'mobile')})
        for reference in references.values():
            module = reference.partition(':')[0]
            self.assertIsNotNone(find_spec(module), module)
            self.assertNotIn(module, sys.modules, 'installing must not import a reader')


if __name__ == '__main__':
    unittest.main()
