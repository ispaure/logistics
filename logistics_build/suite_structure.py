"""Project-owned test roots and source-only preflight for every supported runner."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def _classify_go(path):
    """Collect bridge test names and their file-level stage from one source read."""
    from commonUtils.testing.stages import Classification, TestStage

    source = path.read_text(encoding='utf-8')
    declarations = re.findall(r'^(?:#|//)\s*TEST_STAGE\s*=\s*TestStage\.(\w+)\s*$', source, re.M)
    for name in declarations:
        if name not in TestStage.__members__:
            raise ValueError(f'{path}: invalid TestStage member {name}')
    if len(declarations) != 1:
        raise ValueError(f'{path}: declare exactly one TEST_STAGE = TestStage member (found {len(declarations)})')
    default = TestStage[declarations[0]]
    cases = tuple((name, default, 'module') for name in re.findall(r'^func (Test\w+)\(', source, re.M))
    return Classification(path, default, {}, cases)


def suite_roots():
    """The runner's own root rules, loaded from this checkout without importing tests."""
    spec = importlib.util.spec_from_file_location('logistics_suite_roots', ROOT / 'Python/tests/suite_roots.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inventory(root=ROOT):
    root = Path(root).resolve()
    sys.path.insert(0, str(root / 'Python'))
    from commonUtils.testing.stages import classify
    declaration = json.loads((root / 'test-structure.json').read_text())
    if (not isinstance(declaration, dict) or declaration.get('schema') != 1
            or not isinstance(declaration.get('roots'), list) or not declaration['roots']):
        raise ValueError('Expected test structure schema 1 and nonempty roots')
    roots = suite_roots()
    owners = {}
    for row in declaration['roots']:
        if (not isinstance(row, dict) or not {'owner', 'directory', 'patterns'} <= set(row)
                or not set(row) <= {'owner', 'directory', 'patterns', 'feature_tests'}
                or row.get('feature_tests', roots.PLATFORMS[0]) not in roots.PLATFORMS
                or not isinstance(row['owner'], str) or not row['owner']
                or not isinstance(row['directory'], str) or not row['directory']
                or Path(row['directory']).is_absolute()
                or not isinstance(row['patterns'], list) or not row['patterns']
                or any(not isinstance(pattern, str) or not pattern or '/' in pattern or '\\' in pattern
                       for pattern in row['patterns'])):
            raise ValueError('Each test root requires an owner, relative directory and filename patterns; '
                             'feature_tests, when present, names desktop or mobile')
        directory = root / row['directory']
        if not directory.is_dir() or not directory.resolve().is_relative_to(root):
            raise ValueError('Missing or escaping test root: ' + row['directory'])
        directories = [directory]
        if 'feature_tests' in row:
            directories.extend(roots.feature_test_directories(root, row['feature_tests']))
        selected = sorted({p for folder in directories for pattern in row['patterns']
                           for p in folder.rglob(pattern) if p.is_file()})
        if not selected:
            raise ValueError('Empty declared test root: ' + row['directory'])
        for path in selected:
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError('Linked/escaping test source: ' + str(path))
            if path in owners:
                raise ValueError('Duplicate test root coverage: ' + str(path))
            owners[path] = row['owner']
    rows, issues = [], []
    for path in sorted(owners):
        try:
            rows.append(_classify_go(path) if path.name.endswith('_test.go') else classify(path))
        except (OSError, SyntaxError, ValueError) as error:
            issues.append(str(error))
    if issues:
        raise ValueError('Invalid test structure:\n' + '\n'.join(issues))
    return [dict(path=r.path.relative_to(root).as_posix(), owner=owners[r.path],
                 stage=r.default.value, cases=r.inventory()) for r in rows]


def bridge_sources(rows, profile):
    """Use the same declared profile selection for Go inventory and execution."""
    from commonUtils.testing.stages import PROFILES
    stages = {stage.value for stage in PROFILES[profile]}
    return [row for row in rows if row.get('owner', 'bridge') == 'bridge'
            and row['path'].endswith('_test.go') and row['stage'] in stages]


def run_bridge(rows, profile, mode, fail_fast):
    from commonUtils.testing.stages import PROFILES, TestStage
    bridge = ROOT / 'mobile_build/rclone_bridge'
    rows = bridge_sources(rows, profile)
    failed = False
    for stage in PROFILES[profile]:
        selected = [row for row in rows if row['stage'] == stage.value]
        if not selected:
            continue
        names = [case['case'] for row in selected for case in row['cases']]
        if not names:
            raise ValueError('No Go test functions in selected stage: ' + stage.value)
        command = ['go', 'test', './...', '-count=1', '-run', '^(' + '|'.join(names) + ')$']
        if fail_fast:
            command.append('-failfast')
        print('Bridge stage: ' + stage.value, flush=True)
        code = subprocess.run(command, cwd=bridge).returncode
        failed |= bool(code)
        if code and (fail_fast or mode == 'fast' and stage is TestStage.SMOKE):
            print('Remaining bridge stages not run after failure.', flush=True)
            break
    return int(failed)


def run_bridge_command(rows, pattern, args, parser):
    """Handle profile-based bridge selection from dev.py."""
    if pattern != 'test*.py' or args.native_python or args.timings:
        parser.error('Bridge selection uses execution profiles, not Python filename/interpreter options.')
    if args.inventory:
        print(json.dumps(bridge_sources(rows, args.profile), indent=2))
        return 0
    if args.dry_run:
        print('Validated bridge profile: ' + args.profile)
        return 0
    try:
        return run_bridge(rows, args.profile, args.mode, args.fail_fast)
    except OSError as error:
        parser.error('Bridge prerequisite unavailable: ' + str(error))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--inventory', action='store_true')
    parser.add_argument('--bridge', action='store_true')
    parser.add_argument('--profile', choices=('smoke', 'daily', 'full'), default='full')
    parser.add_argument('--mode', choices=('fast', 'diagnostic'), default='diagnostic')
    parser.add_argument('--fail-fast', action='store_true')
    args = parser.parse_args(argv)
    try:
        rows = inventory()
        if args.inventory:
            print(json.dumps(dict(schema=1, files=rows), indent=2))
        else:
            print('Test structure valid: ' + str(len(rows)) + ' files; ' + str(dict(Counter(r['stage'] for r in rows))))
        if args.bridge:
            return run_bridge(rows, args.profile, args.mode, args.fail_fast)
    except (ValueError, OSError, SyntaxError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
