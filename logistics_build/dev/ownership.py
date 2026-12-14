"""Machine-readable source ownership and focused test selection."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def owners(root=ROOT):
    return json.loads((root / 'logistics_build/dev/ownership.json').read_text())['owners']


def _selected_test_files(root, owner):
    groups = owners(root)
    if owner not in groups:
        raise ValueError('Unknown owner. Choose: ' + ', '.join(sorted(groups)))
    from logistics_build.suite_structure import suite_roots
    roots = suite_roots()
    selected = set()
    for suite, patterns in groups[owner]['tests'].items():
        central = {'desktop': 'Python/tests', 'mobile': 'mobile_build/tests'}
        if suite not in central:
            raise ValueError(f'{owner}: unknown test suite {suite!r}')
        folders = roots.suite_directories(root / central[suite], root)
        for pattern in patterns:
            if pattern.startswith(('Python/', 'mobile_build/')):
                # A repository path: a test file, a filename glob in a folder, or every test file in a folder.
                target = root / pattern
                if any(character in pattern for character in '*?['):
                    matches = sorted(path for path in root.glob(pattern) if path.is_file())
                else:
                    matches = sorted(target.rglob('test*.py')) if target.is_dir() else [target] if target.is_file() else []
                scope = target if target.is_dir() else target.parent
                if not any(scope.resolve().is_relative_to(folder.resolve()) for folder in folders):
                    raise ValueError(f'{owner}: {pattern} is outside the {suite} suite')
            else:
                # A filename glob, or a glob relative to the central suite root.
                matches = sorted(path for path in folders[0].glob(pattern) if path.is_file()) if '/' in pattern else \
                    sorted(path for folder in folders for path in folder.rglob(pattern) if path.is_file())
            if not matches:
                raise ValueError(f'{owner}: no {suite} tests match {pattern}')
            for path in matches:
                if path.resolve() != root.resolve() / path.relative_to(root):
                    raise ValueError(f'{owner}: linked test source: {path}')
                selected.add((suite, path.relative_to(root).as_posix()))
    return sorted(selected)


def selected_tests(root, owner):
    return sorted({(suite, Path(path).name) for suite, path in _selected_test_files(root, owner)})


def test_owner(root, owner, python, *, dry_run=False, profile='full', mode='diagnostic', fail_fast=False):
    try:
        selected = _selected_test_files(root, owner)
        sys.path.insert(0, str(root / 'Python'))
        from commonUtils.testing.stages import PROFILES, validate
        stages = set(PROFILES[profile])
        included = {row.path for row in validate(root / path for _, path in selected)
                    if stages.intersection({level for _, level, _ in row.cases} or {row.default})}
        selected = [(suite, path) for suite, path in selected if root / path in included]
        if not selected:
            raise ValueError(f'{owner}: no test sources selected for profile {profile!r}')
    except ValueError as error:
        print(error)
        return 2
    groups = {}
    for suite, path in selected:
        groups.setdefault(suite, []).append(path)
    failed = False
    for suite, paths in groups.items():
        command = [str(python), str(root / 'dev.py'), 'test', suite,
                   '--profile', profile, '--mode', mode]
        for path in paths:
            command.extend(['--exact-file', path])
        if fail_fast:
            command.append('--fail-fast')
        if dry_run:
            for path in paths:
                print(f'{suite}: {path}')
        else:
            code = subprocess.run(command, cwd=root).returncode
            failed |= code != 0
            if code and (fail_fast or mode == 'fast'):
                print('Remaining owner selections not run after failure.')
                break
    return int(failed)
