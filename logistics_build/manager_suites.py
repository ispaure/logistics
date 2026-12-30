"""Logistics suite routing, native evidence translation and release acceptance."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import ast
from dataclasses import replace
from fnmatch import fnmatchcase
import json
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

from build_manager.reporting import run_suite, write_junit

from logistics_build.simulator_leases import simulator_cleaned


def selection(root, suite, operation, target, backend, pattern):
    if not suite:
        return
    rows = json.loads((Path(root) / 'build-project.json').read_text())['test_suites']
    if not any(row['id'] == suite and target in row['platforms'] and operation in row['operations'] for row in rows):
        raise ValueError('Unsupported Logistics test suite for this target/operation.')
    if backend == 'GitHub' or backend == 'Local Parallels VM':
        raise ValueError('Named suites currently require the owning local host; hosted/VM plans keep their complete declared gates.')
    if pattern and suite not in {'portable.contracts', 'desktop.ui'}:
        raise ValueError('Focused patterns cannot narrow native or release acceptance.')


def with_suite_projection(plan, suite, pattern):
    phases = plan.phases
    if suite in {'android.native', 'android.runtime'}:
        # Both suites keep emulator setup and cleanup, with one setup input.
        if suite == 'android.native':
            omitted_test, omitted_setup = 'android-runtime', 'android-runtime-tools'
        else:
            omitted_test, omitted_setup = 'android-native', 'android-build'
        phases = tuple(replace(phase, dependencies=tuple(name for name in phase.dependencies if name != omitted_setup))
                       for phase in phases if phase.id not in {omitted_test, omitted_setup})
    elif suite in {'ios.native', 'ios.runtime'}:
        runtime = {'ios-runtime-tools', 'ios-runtime', 'ios-runtime-cleanup'}
        kept = tuple(phase for phase in phases if (phase.id in runtime) == (suite == 'ios.runtime'))
        names = {phase.id for phase in kept}
        phases = tuple(replace(phase, dependencies=tuple(name for name in phase.dependencies if name in names))
                       for phase in kept)
    if not suite and not pattern:
        return plan
    source = dict(plan.source)
    if suite:
        source['test_suite'] = suite
    if pattern:
        source['focused_test_pattern'] = pattern
    return replace(plan, phases=phases, source=source)


def declared_cases(root, runtime=False):
    path = Path(root) / ('Python/tests/mobile_runtime_smoke.py' if runtime else 'mobile_build/native_tests/tests/logisticsmobile/__init__.py')
    variable = 'EXPECTED_TESTS' if runtime else 'CASES'
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == variable for target in node.targets):
            return list(ast.literal_eval(node.value))
    raise ValueError('Missing project-owned native case inventory.')


def native_cases(data, root, target, runtime=False):
    report = data.get('report', data)
    expected = declared_cases(root, runtime)
    valid = (report.get('schema') == 1 and report.get('success') is True and report.get('target') == target
             and report.get('suite') == ('logistics-mobile-documents' if runtime else 'logistics-native-ui')
             and not report.get('error'))
    if runtime:
        valid = valid and (report.get('expected_tests') == expected and report.get('tests_run') == len(expected)
                           and all(report.get(key) == 0 for key in ('failures', 'errors', 'skipped')))
        passed = expected if valid else []
    else:
        passed = report.get('cases', [])
        valid = valid and passed == expected and report.get('expected_cases') == expected
    cases = [dict(name=name, classname=target + ('.runtime' if runtime else '.native'),
                  status='passed' if name in passed and valid else 'skipped', seconds=None,
                  message='' if name in passed and valid else 'No successful verified result for this case in this attempt.') for name in expected]
    if not valid:
        cases.append(dict(name='verified_native_inventory', classname='Logistics.acceptance', status='failed',
                          message=report.get('error') or data.get('error') or 'Native/runtime inventory is incomplete or unsuccessful.'))
    return cases


def with_reports(plan, target):
    if plan.backend == 'GitHub':
        return plan
    directory = Path(plan.workspace) / 'reports' / uuid4().hex
    phases = []
    for phase in plan.phases:
        if phase.kind != 'test':
            phases.append(phase)
            continue
        report = directory / (phase.id + '.xml')
        argv = list(phase.argv)
        if 'dev.py' in argv:
            pattern = argv[argv.index('desktop') + 1]
            argv = [argv[0], 'Python/tests/run_regressions.py', 'Python/tests', '--isolate-modules',
                    '--pattern', pattern]
        reports = {str(report): 'junit'}
        if argv[1:2] == ['Python/tests/run_regressions.py']:
            timing = str(report.with_suffix('.json'))
            argv += ['--junit', str(report), '--report', timing]
            reports[timing] = 'json'
        else:
            native = phase.id in {'android-native', 'android-runtime', 'iphone', 'duo', 'ipad', 'ios-runtime'}
            mode = ['native', '--root', phase.cwd, '--target', target, '--json', phase.artifacts[0]] if native else ['command']
            if phase.id in {'android-runtime', 'ios-runtime'}:
                mode += ['--runtime']
            argv = [argv[0], '-m', 'logistics_build.manager_suites', *mode, '--junit', str(report),
                    '--name', phase.id, '--', *argv[1:]]
        inventory = phase.test_files
        if argv[1:2] == ['Python/tests/run_regressions.py']:
            test_root = Path(phase.cwd) / argv[2]
            pattern = argv[argv.index('--pattern') + 1] if '--pattern' in argv else 'test*.py'
            includes = [argv[index + 1] for index, arg in enumerate(argv) if arg == '--include-pattern']
            inventory = tuple(path.relative_to(test_root).as_posix() for path in sorted(test_root.rglob(pattern))
                              if path.is_file() and all(fnmatchcase(path.name, extra) for extra in includes))
            group = _file_group(argv)
            if group != 'all':
                groups = (_reviewed_groups(phase) or ({},))[0] or {}
                pooled = {(Path(phase.cwd) / folder / name).resolve() for folder, names in groups.items() for name in names}
                inventory = tuple(name for name in inventory
                                  if ((test_root / name).resolve() in pooled) is (group == 'pooled'))
            from commonUtils.testing.stages import PROFILES, validate
            selected = {argv[i + 1] for i, arg in enumerate(argv) if arg == '--stage'}
            if not selected:
                profile = argv[argv.index('--profile') + 1] if '--profile' in argv else 'full'
                selected = {stage.value for stage in PROFILES[profile]}
            classified = validate(test_root / path for path in inventory)
            inventory = tuple(row.path.relative_to(test_root).as_posix() for row in classified
                              if any(stage.value in selected for _, stage, _ in row.cases)
                              or not row.cases and row.default.value in selected)
        reported = replace(phase, test_files=inventory, argv=tuple(argv), artifacts=(*phase.artifacts, *reports),
                           artifact_types={**phase.artifact_types, **reports})
        phases.append(reported)
    return replace(plan, phases=tuple(phases))


def with_worker_budget(plan, target, *, directory=None):
    """Budget host test runners, including the local executor inside CI jobs."""
    if plan.backend in {'GitHub', 'Local Parallels VM'}:
        return plan
    try:
        from build_manager.test_workers import reserve
    except ImportError:
        return plan  # Older pinned managers retain their original serial runners.
    selected, accelerated = [], []
    for phase in plan.phases:
        if (phase.kind != 'test' or phase.always
                or phase.argv[1:2] != ('Python/tests/run_regressions.py',)
                or '--isolate-modules' not in phase.argv):
            continue
        selected.append(phase.id)
        toga = phase.environment.get('TOGA_BACKEND')
        if toga:
            supported = sys.platform == 'darwin' and toga == 'toga_dummy'
        else:
            supported = sys.platform in ('darwin', 'linux', 'win32') and phase.environment.get('QT_QPA_PLATFORM') == 'offscreen'
        if not supported:
            continue
        if _file_group(phase.argv) == 'exclusive':
            continue
        reviewed = _reviewed_groups(phase)
        if reviewed is not None and _parallel_selection(phase, reviewed[0]):
            accelerated.append(phase.id)
    plan = replace(plan, phases=tuple(replace(phase, stop_grace=max(6, phase.stop_grace))
        if phase.id in accelerated else phase for phase in plan.phases))
    return reserve(plan, target, selected, accelerated=accelerated, directory=directory)


def _file_group(argv):
    return argv[argv.index('--file-group') + 1] if '--file-group' in argv else 'all'


def _reviewed_groups(phase):
    """Return a one-item tuple with this host's worker files, or None without worker support."""
    capability = Path(phase.cwd) / 'Python/tests/parallel_regressions.py'
    if not capability.is_file():
        return None
    declarations = {}
    for node in ast.parse(capability.read_text()).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in {'SUPPORTED_WORKERS', 'RESERVATION_ENV', 'QT_GROUPS',
                                      'PORTABLE_GROUPS', 'MOBILE_GROUPS', 'WINDOWS_GROUPS'}:
                declarations[node.targets[0].id] = ast.literal_eval(node.value)
    qt_groups = declarations.pop('QT_GROUPS', None)
    portable_groups = declarations.pop('PORTABLE_GROUPS', {})
    mobile_groups = declarations.pop('MOBILE_GROUPS', {})
    windows_groups = declarations.pop('WINDOWS_GROUPS', {})
    if declarations != dict(SUPPORTED_WORKERS=(1, 2, 4, 8), RESERVATION_ENV='BUILD_MANAGER_RESERVED_TEST_WORKERS'):
        return None
    if phase.environment.get('TOGA_BACKEND'):
        groups = mobile_groups
    elif sys.platform == 'darwin':
        # None identifies the historical Git-only runner capability.
        groups = {**qt_groups, **portable_groups} if qt_groups is not None else None
    elif sys.platform == 'win32':
        groups = {**portable_groups, **windows_groups}
    else:
        groups = portable_groups
    return (groups,)


def _parallel_selection(phase, groups):
    """Read the captured allowlist without importing fixtures or Qt."""
    if groups is None:
        return phase.argv[2] == 'Python/tests'  # Earlier Git-only runner capability.
    from logistics_build.suite_structure import suite_roots
    layout = suite_roots()
    repository = Path(phase.cwd).resolve()
    root = (repository / phase.argv[2]).resolve()
    # A central root also runs its colocated feature tests, named by repository path.
    folders = [Path(folder).resolve() for folder in layout.suite_directories(root, repository)]
    patterns = [phase.argv[i + 1] for i, arg in enumerate(phase.argv[:-1])
                if arg in {'--pattern', '--include-pattern'}] or ['test*.py']
    exact = {phase.argv[i + 1] for i, arg in enumerate(phase.argv[:-1]) if arg == '--exact-file'}
    for directory, names in groups.items():
        for name in names:
            path = (repository / directory / name).resolve()
            if (any(path.is_relative_to(folder) for folder in folders)
                    and all(fnmatchcase(name, pattern) for pattern in patterns)
                    and (not exact or layout.display_name(path, root, repository) in exact)):
                return True
    return False


def with_structure_gate(plan, interpreter):
    """Validate captured test source before tests, builds or native preparation."""
    if plan.backend == 'GitHub' or not any(p.kind == 'test' for p in plan.phases):
        return plan
    from build_manager import Phase
    existing = next((p for p in plan.phases if p.id == 'test-structure'), None)
    if existing is None:
        first = plan.phases[0]
        gate = Phase('test-structure', (interpreter, '-m', 'logistics_build.suite_structure', '--check'),
                     first.cwd, timeout=120, environment=dict(first.environment), kind='setup')
    else:
        gate = existing
    phases = [gate] if existing is None else []
    for phase in plan.phases:
        if phase.id == gate.id:
            if existing is not None:
                phases.append(phase)
            continue
        # Environment bootstrap can be needed before a configured test Python;
        # it does not execute tests. Cleanup retains its original dependency graph.
        dependencies = phase.dependencies
        if not phase.always and phase.id != 'environment' and (phase.kind == 'test' or not dependencies):
            dependencies = tuple(dict.fromkeys((*dependencies, gate.id)))
        phases.append(replace(phase, dependencies=dependencies))
    return replace(plan, phases=tuple(phases))


def same_source(actual, expected):
    if not all(actual.get(key) == expected.get(key) for key in ('logistics_commit', 'commonUtils_commit')):
        return False
    # Dirty snapshots must prove the exact manager capture, not just its base
    # commits. Staging verifies the snapshot bytes before recording this identity.
    if expected.get('dirty'):
        fingerprint = expected.get('fingerprint', '')
        return (len(fingerprint) == 64 and actual.get('manager_source_fingerprint') == fingerprint
                and len(actual.get('source_sha256', '')) == 64)
    return actual.get('dirty') is False


def release_evidence(root, target, native, runtime, require_ipad=False):
    source = json.loads((Path(root) / '.manager-source.json').read_text())['source']
    if not native:
        raise ValueError('Required native UI evidence is missing.')
    if target == 'ios':
        kinds = [json.loads(Path(path).read_text()).get('kind') for path in native]
        expected_kinds = {'iphone', 'duo', 'ipad'} if require_ipad else {'iphone', 'duo'}
        if len(kinds) != len(set(kinds)) or set(kinds) != expected_kinds:
            raise ValueError('Required iOS device-family inventory is incomplete.')
    for path in native:
        data = json.loads(Path(path).read_text())
        report = data.get('report', data)
        if (data.get('status', 'passed') != 'passed' or not same_source(report.get('source', {}), source)
                or any(row['status'] != 'passed' for row in native_cases(data, root, target))):
            raise ValueError('Native UI source, inventory or outcome differs; skips cannot satisfy release acceptance.')
        if target == 'ios' and not simulator_cleaned(data):
            raise ValueError('Required simulator cleanup did not complete.')
    if not runtime or not Path(runtime).is_file():
        raise ValueError('Required ' + target + ' runtime evidence is missing; configure LOGISTICS_IOS_RUNTIME_EVIDENCE for iOS.')
    data = json.loads(Path(runtime).read_text())
    if (data.get('sys_platform') != target or not same_source(data.get('source', {}), source)
            or any(row['status'] != 'passed' for row in native_cases(data, root, target, True))):
        raise ValueError('Runtime source, native host, inventory or outcome differs.')
    return dict(schema=1, status='passed', source=source, target=target, native_reports=list(map(str, native)), runtime_report=str(runtime))


def remaining_mobile_stages(phases):
    """Exclude smoke only when the same required runner already gates the suite."""
    from logistics_build.validation_plans import REMAINING_STAGES, SMOKE_ARGS

    by_id = {phase.id: phase for phase in phases}
    for phase in phases:
        smoke = by_id.get(phase.id + '.smoke')
        if (smoke and smoke.id in phase.dependencies and smoke.required and not smoke.always
                and smoke.kind == phase.kind == 'test' and smoke.cwd == phase.cwd
                and smoke.environment == phase.environment
                and phase.argv[1:2] == ('Python/tests/run_regressions.py',)
                and phase.argv[3:] == ('--isolate-modules',)
                and smoke.argv == (*phase.argv, *SMOKE_ARGS)):
            phase = replace(phase, argv=(*phase.argv, *REMAINING_STAGES))
        yield phase


def with_host_gates(plan, desktop_python, *, release=False):
    """Tester release policy requires host contracts/UI as well as native proof."""
    from build_manager import Phase
    first = plan.phases[0]
    env = dict(first.environment, QT_QPA_PLATFORM='offscreen')
    from build_manager import test_manifest
    if not hasattr(test_manifest, 'structure_contract'):
        raise ValueError('Update the configured build manager: test-structure and smoke-gate manifest support is required.')
    manifest_phases = test_manifest.phases
    hosts = tuple(remaining_mobile_stages(manifest_phases(first.cwd, 'mobile-host',
        {'desktop': desktop_python, 'mobile': first.argv[0]},
        ('Python/tests/run_regressions.py', '{directory}', '--isolate-modules'), environment=env)))
    hosts = tuple(replace(phase, environment=dict(phase.environment, TOGA_BACKEND='toga_dummy'))
                  if phase.id in {'mobile-host', 'mobile-host.smoke'} else phase for phase in hosts)
    from logistics_build.browser_tooling import require_release_browser
    if release:
        hosts = require_release_browser(hosts, first, desktop_python, plan.workspace)
    # Match CI's actual source checks, not just unit tests of their checkers.
    # Captured sources are real detached Git clones, so hygiene inspects their
    # exact committed index rather than another checkout or an empty directory.
    static = tuple(Phase('source-' + name, (str(desktop_python), 'dev.py', name,
            *(('--python', str(desktop_python)) if name == 'lint' else ())),
        first.cwd, timeout=120, environment=dict(first.environment), kind='setup', effect='inspect',
        dependencies=('test-structure',) if any(p.id == 'test-structure' for p in hosts) else (),
        label='Check source ' + name, description='Existing dev.py source gate used by hosted validation.')
        for name in ('architecture', 'toolchain', 'hygiene', 'lint'))
    hosts = (*(p for p in hosts if p.id == 'test-structure'), *static,
        *(replace(phase, dependencies=tuple(dict.fromkeys((*phase.dependencies,
            *(gate.id for gate in static))))) for phase in hosts if phase.id != 'test-structure'))
    dependencies = tuple(phase.id for phase in hosts)
    phases = tuple(replace(phase, dependencies=dependencies) if not phase.dependencies and not phase.always else phase
                   for phase in plan.phases)
    return replace(plan, phases=(*hosts, *phases))


def acceptance_phase(plan, target):
    from build_manager import Phase
    directory = Path(plan.workspace) / 'reports' / uuid4().hex
    output, junit = directory / 'release-acceptance.json', directory / 'release-acceptance.xml'
    native = [phase.artifacts[0] for phase in plan.phases if phase.id in {'android-native', 'iphone', 'duo', 'ipad'}]
    runtime = next((phase.artifacts[0] for phase in plan.phases if phase.id in {'android-runtime', 'ios-runtime'}), '')
    import os
    if target == 'ios' and not runtime:
        runtime = os.environ.get('LOGISTICS_IOS_RUNTIME_EVIDENCE', '')
    first = plan.phases[0]
    argv = [first.argv[0], '-m', 'logistics_build.manager_suites', 'acceptance', '--root', first.cwd,
            '--target', target, '--junit', str(junit), '--output', str(output)]
    for path in native:
        argv += ['--native', path]
    if runtime:
        argv += ['--runtime-report', runtime]
    if any(phase.id == 'ipad' for phase in plan.phases):
        argv += ['--require-ipad']
    retained = (str(junit), str(output), *([str(runtime)] if runtime else []))
    return Phase('release-acceptance', tuple(argv), first.cwd, dependencies=tuple(phase.id for phase in plan.phases),
                 environment=dict(first.environment), kind='acceptance', timeout=120, artifacts=retained,
                 artifact_types={str(junit): 'junit'}, effect='test')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['command', 'native', 'acceptance'])
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--target', choices=['ios', 'android'])
    parser.add_argument('--json', type=Path)
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--junit', type=Path, required=True)
    parser.add_argument('--name', default='release.acceptance')
    parser.add_argument('--native', type=Path, action='append', default=[])
    parser.add_argument('--runtime-report', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--require-ipad', action='store_true')
    # REMAINDER after the action would swallow options. Split only the explicit
    # command delimiter; no command or shell string is inferred from report data.
    values = sys.argv[1:]
    split = values.index('--') if '--' in values else len(values)
    args = parser.parse_args(values[:split])
    command = values[split + 1:]
    args.junit.unlink(missing_ok=True)
    if args.action == 'acceptance':
        value = {}
        class Acceptance(unittest.TestCase):
            def test_required_native_and_runtime_inventory(self):
                value.update(release_evidence(args.root, args.target, args.native, args.runtime_report, args.require_ipad))
        result = run_suite(unittest.defaultTestLoader.loadTestsFromTestCase(Acceptance), args.junit, 'release.acceptance', fail_on_skip=True)
        if result['status'] == 'passed':
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(value, indent=2) + '\n')
        return int(result['status'] != 'passed')
    if not command:
        parser.error('A structured command after -- is required.')
    if args.action == 'native' and args.json:
        args.json.unlink(missing_ok=True)
    # Existing owning backends keep their process/lifecycle cleanup. The outer
    # manager owns this wrapper and its descendant group on cancellation.
    code = subprocess.run([sys.executable, *command], check=False).returncode
    if args.action == 'native':
        try:
            cases = native_cases(json.loads(args.json.read_text()), args.root, args.target, args.runtime)
        except (OSError, ValueError, KeyError, TypeError) as error:
            cases = [dict(name='verified_native_report', classname=args.name, status='error', message=str(error))]
    else:
        cases = [dict(name='command_gate', classname=args.name, status='passed' if code == 0 else 'failed',
                      message='' if code == 0 else 'Owning command exited with code ' + str(code))]
    if code and all(row['status'] == 'passed' for row in cases):
        cases.append(dict(name='command_exit', classname=args.name, status='failed', message='Owning command exited with code ' + str(code)))
    write_junit(args.junit, args.name, cases)
    return int(bool(code) or any(row['status'] != 'passed' for row in cases))


if __name__ == '__main__':
    raise SystemExit(main())
