"""Resolve build commands against the selected source, including historical layout.

Current checkouts have one tooling owner. Historical snapshots retain the code
that belonged to their revision; no obsolete scripts are copied into new source.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import replace
from pathlib import Path
import re


# Tooling modules renamed after older sources were recorded: current name -> name in those sources.
RENAMED_MODULES = {
    'evidence_reuse': 'test_evidence',
    'environment_matrix': 'test_environments',
    'suite_structure': 'test_structure',
    'apk_storage': 'test_apk_storage',
}


def _module_in(root, package, name):
    """Return the module name the selected source provides for a current tooling module."""
    if not (root / package / (name + '.py')).is_file():
        previous = RENAMED_MODULES.get(name)
        if previous is not None and (root / package / (previous + '.py')).is_file():
            return previous
    return name


def adapt_plan(plan):
    phases = []
    for phase in plan.phases:
        root = Path(phase.cwd)
        legacy = (root / 'Scripts/build_project.py').is_file() and not (root / 'logistics_build/build_project.py').is_file()
        current = (root / 'logistics_build/build_project.py').is_file()
        if not legacy and not current:
            phases.append(phase)
            continue
        package = 'Scripts' if legacy else 'logistics_build'
        def adapted(command):
            result = []
            for index, argument in enumerate(command):
                if index and command[index - 1] == '-m' and re.fullmatch(r'logistics_build\.\w+', argument):
                    name = _module_in(root, package, argument.partition('.')[2])
                    if legacy and not (root / 'Scripts' / (name + '.py')).is_file():
                        raise ValueError('Selected source predates the required build adapter: ' + name)
                    argument = package + '.' + name
                result.append(argument)
            return tuple(result)
        adapted_phase = replace(phase, argv=adapted(phase.argv), reuse_probe=adapted(phase.reuse_probe))
        phases.append(phase if adapted_phase == phase else adapted_phase)
    return replace(plan, phases=tuple(phases))
