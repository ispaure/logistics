"""Discover optional feature packages without letting a failed import hide the app."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import importlib
from types import ModuleType

from services.sub_features import FOLDER as SUB_FEATURES_FOLDER, names as get_sub_feature_names

FEATURES_PACKAGE = 'features'
FEATURES_PATH = Path(__file__).parents[1] / FEATURES_PACKAGE


def get_feature_names(features_path=None) -> list[str]:
    """
    Return the package names of features available in the features directory.

    A valid feature is a public direct package of ``features/``.
    Discovery does not import packages, so packages that fail to import remain
    visible to the registry with their load error.
    """

    features_path = Path(features_path) if features_path is not None else FEATURES_PATH
    feature_names = []

    for path in features_path.iterdir():
        if path.name.startswith('_'):
            continue

        if not path.is_dir():
            continue

        if path.name == 'emulation':
            from services.ally_integration import is_active
            if not is_active(path):
                continue

        if not (path / '__init__.py').is_file():
            continue

        feature_names.append(path.name)

    return sorted(feature_names)


def load_sub_features(feature_names, features_path, package):
    """Load each feature's sub-features (``<feature>/subfeatures/<name>/``).

    Folders starting with ``_`` are skipped. A sub-feature that fails to import
    stays visible with its load error, like a feature.
    """
    features_path = Path(features_path)
    modules = []
    for name in feature_names:
        modules.extend(load_named_features(get_sub_feature_names(features_path / name),
                                           f'{package}.{name}.{SUB_FEATURES_FOLDER}'))
    return modules


def load_named_features(names, package):
    features = []
    for name in names:
        try:
            feature = importlib.import_module(f'{package}.{name}')
        except Exception as error:
            feature = ModuleType(f'{package}.{name}')
            feature.FEATURE_LOAD_ERROR = f'{type(error).__name__}: {error}'
        features.append(feature)
    return features
