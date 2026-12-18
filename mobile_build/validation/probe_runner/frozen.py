"""Load the probe runner exactly as a materialized source revision wrote it.

Acceptance tools that pin a ``--revision`` run that revision's probe runner,
not the checkout's. Revisions before the probe runner became a package keep
it in ``mobile_build/validation/document_storage_tools.py``; both layouts load
to an object with ``run_ios``, ``run_android`` and ``exercise_android_app``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import importlib
import importlib.util
import sys

PACKAGE = 'mobile_build/validation/probe_runner'
LEGACY_MODULE = 'mobile_build/validation/document_storage_tools.py'


class FrozenProbeRunner:
    """A probe runner from a source revision, with synthetic files added to every staged app."""

    def __init__(self, ios, android, *, legacy):
        self.run_ios = self._with_extras(ios.run_ios)
        self.run_android = self._with_extras(android.run_android)
        self.exercise_android_app = android.exercise_android_app
        self.extra_payload_files = {}
        self._legacy = legacy

    def _with_extras(self, run):
        def run_with_extras(*arguments, **options):
            if self.extra_payload_files and not self._legacy:
                options.setdefault('extra_payload_files', dict(self.extra_payload_files))
            return run(*arguments, **options)
        return run_with_extras


def _load_package(source_root, alias):
    folder = source_root / PACKAGE
    spec = importlib.util.spec_from_file_location(alias, folder / '__init__.py',
                                                  submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    # Relative imports inside the frozen package resolve through this alias.
    sys.modules[alias] = package
    spec.loader.exec_module(package)
    return importlib.import_module(alias + '.ios'), importlib.import_module(alias + '.android')


def _load_legacy_module(source_root, alias):
    spec = importlib.util.spec_from_file_location(alias, source_root / LEGACY_MODULE)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    return driver


def load_frozen_probe_runner(source_root, alias):
    """Load the probe runner of the revision materialized at ``source_root`` under ``alias``."""
    if (source_root / PACKAGE / '__init__.py').is_file():
        ios, android = _load_package(source_root, alias)
        return FrozenProbeRunner(ios, android, legacy=False)
    driver = _load_legacy_module(source_root, alias)
    runner = FrozenProbeRunner(driver, driver, legacy=True)
    original_copy = driver.copy_payload

    def copy_with_extras(payload, target, **options):
        # Legacy drivers have no extra-file option: add the files after their copy.
        original_copy(payload, target, **options)
        for relative, data in runner.extra_payload_files.items():
            (target / relative).write_bytes(data)

    driver.copy_payload = copy_with_extras
    return runner
