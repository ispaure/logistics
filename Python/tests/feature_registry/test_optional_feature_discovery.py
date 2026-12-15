"""Behavioral regressions owned by this feature."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from commonUtils.testing.stages import TestStage
from unittest.mock import patch
from types import ModuleType
from feature_registry.discovery import get_feature_names, load_named_features

TEST_STAGE = TestStage.REGRESSION


class OptionalFeatureDiscoveryTests(unittest.TestCase):
    def test_discovery_lists_public_feature_packages_only(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('zebra', '_private', 'alpha'):
                package = root / name
                package.mkdir()
                # Discovery must not import packages or require register().
                (package / '__init__.py').write_text('raise AssertionError("not imported")\n')
            (root / 'assets').mkdir()
            (root / 'helper.py').write_text('')
            self.assertEqual(get_feature_names(root), ['alpha', 'zebra'])

    def test_application_discovery_does_not_expose_the_registry_as_a_feature(self):
        from feature_registry.registry import FeatureRegistry
        names = FeatureRegistry().get_feature_names()
        self.assertNotIn('feature_registry', names)
        self.assertIn('reading', names)
        self.assertNotIn('books', names)

    def test_application_registry_loads_the_feature_packages(self):
        from feature_registry.registry import FeatureRegistry
        loaded = {feature.__name__: feature for feature in FeatureRegistry().load_features()}
        self.assertIn('features.reading', loaded)
        self.assertIsNone(getattr(loaded['features.reading'], 'FEATURE_LOAD_ERROR', None))

    def test_broken_optional_feature_does_not_hide_healthy_feature(self):
        healthy = ModuleType('features.good')
        def load(name):
            if name.endswith('.bad'):
                raise ImportError('missing optional dependency')
            return healthy
        with patch('feature_registry.discovery.importlib.import_module', side_effect=load):
            broken, good = load_named_features(['bad', 'good'], 'features')
        self.assertIn('missing optional dependency', broken.FEATURE_LOAD_ERROR)
        self.assertIs(good, healthy)
