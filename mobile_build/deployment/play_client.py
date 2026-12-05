"""Locate the Build Manager's Google Play client for Logistics deployment helpers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import importlib
import importlib.util
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def google_play():
    """Prefer the pinned manager; fall back to the running manager checkout until the pin includes Play."""
    try:
        return importlib.import_module('build_manager.google_play')
    except ImportError:
        pass
    candidates = [os.environ.get('BUILD_MANAGER_PYTHONPATH', '')]
    if os.environ.get('LOGISTICS_MANAGER_CHECKOUT'):
        candidates.append(str(Path(os.environ['LOGISTICS_MANAGER_CHECKOUT']) / 'Python'))
    candidates.append(str(ROOT.parents[1] / 'build-deployment-manager/Python'))
    for candidate in filter(None, candidates):
        path = Path(candidate) / 'build_manager/google_play.py'
        if path.is_file():
            import build_manager  # noqa: F401  The client's relative imports resolve against the loaded manager.
            spec = importlib.util.spec_from_file_location('build_manager.google_play', path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            return module
    raise ValueError('No Build Manager Google Play client found. Update the pinned manager or set BUILD_MANAGER_PYTHONPATH.')
