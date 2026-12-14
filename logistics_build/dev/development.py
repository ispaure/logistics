"""Standard-library-only check planning, execution and contributor setup."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from fnmatch import fnmatchcase
from contextlib import nullcontext
import os
from pathlib import Path
import shutil
import subprocess


def build_parser(description):
    """Declare the commands and options exposed by dev.py."""
    parser = argparse.ArgumentParser(description=description)
    commands = parser.add_subparsers(dest='command', required=True)
    setup_parser = commands.add_parser('setup', help='Install a declared desktop or mobile host environment')
    setup_parser.add_argument('suite', choices=('desktop', 'mobile'))
    setup_parser.add_argument('--dry-run', action='store_true')
    commands.add_parser('compatibility', help='List compatibility imports, canonical owners and current consumers')
    commands.add_parser('hygiene', help='Inspect indexed paths and recognizable private-key/token patterns')
    commands.add_parser('owners', help='List source owners and their developer guides')
    commands.add_parser('test-map', help='Print the project-owned suite inventory as JSON')
    structure = commands.add_parser('test-structure', help='Validate every test classification before execution')
    structure.add_argument('--inventory', action='store_true')
    owned_tests = commands.add_parser('test-owner', help='Run the test groups declared for a source owner')
    owned_tests.add_argument('owner')
    owned_tests.add_argument('--dry-run', action='store_true')
    owned_tests.add_argument('--profile', choices=('smoke', 'daily', 'full'), default='full')
    owned_tests.add_argument('--mode', choices=('fast', 'diagnostic'), default='diagnostic')
    owned_tests.add_argument('--fail-fast', action='store_true')
    commands.add_parser('toolchain', help='Check dependency pin consistency across host and app manifests')
    commands.add_parser('architecture', help='Check reviewed import boundaries without loading features')
    commands.add_parser('doctor', help='Inspect contributor environments without changing them')
    tests = commands.add_parser('test', help='Run desktop, mobile or shared host tests in isolated processes')
    tests.add_argument('suite', choices=('desktop', 'mobile', 'shared', 'bridge'))
    tests.add_argument('pattern', nargs='?',
                       help='Test filename or quoted glob (default: all test files)')
    tests.add_argument('--exact-file', action='append', default=[],
                       help='Select a repository-relative desktop or mobile test file (repeatable)')
    tests.add_argument('--native-python', type=Path,
                       help='Override the shared matrix Toga interpreter; --python overrides its Qt interpreter')
    tests.add_argument('--profile', choices=('smoke', 'daily', 'full'), default='full')
    tests.add_argument('--mode', choices=('fast', 'diagnostic'), default='diagnostic')
    tests.add_argument('--fail-fast', action='store_true')
    tests.add_argument('--workers', type=int, choices=(1, 2, 4, 8), default=1,
                       help='Use up to eight workers for reviewed Python test files (default: one)')
    tests.add_argument('--inventory', action='store_true')
    tests.add_argument('--timings', type=Path,
                       help='Existing JSON timing report used to order tests on the same environment; '
                            'new reports are saved automatically under tmp/evidence/test-timings')
    lint = commands.add_parser('lint', help='Run the CI correctness lint scope')
    for command in (tests, lint):
        command.add_argument('--python', type=Path, help='Use a specific environment Python executable')
        command.add_argument('--dry-run', action='store_true', help='Show the command without running it')
    return parser


def shared_test_groups(root, pattern):
    """Keep Qt in the desktop environment and replay native contracts with Toga."""
    directory = root / 'Python/commonUtils/tests'
    groups = [('shared Qt/portable', False, directory, pattern,
               ['--require-module', 'PySide6'])]
    native = directory / 'native'
    if any(path.is_file() and fnmatchcase(path.name, pattern)
           for path in native.rglob('test_native*.py')):
        groups.append(('shared native', True, native, 'test_native*.py',
                       ['--include-pattern', pattern, '--require-module', 'toga',
                        '--require-module', 'toga_dummy']))
    return groups


def run_test_command(root, args, parser, environment_python):
    """Validate the suite selection and route it to its runner."""
    if args.workers > 1 and args.suite == 'bridge':
        parser.error('--workers applies to Python tests.')
    if args.exact_file and (args.pattern is not None or args.suite not in ('desktop', 'mobile')):
        parser.error('--exact-file requires desktop or mobile selection without a filename pattern.')
    pattern = 'test*.py' if args.pattern is None else args.pattern
    from logistics_build import suite_structure
    try:
        rows = suite_structure.inventory(root)
    except (ValueError, OSError, SyntaxError) as error:
        parser.error(str(error))
    if args.suite == 'bridge':
        return suite_structure.run_bridge_command(rows, pattern, args, parser)
    return run_python_tests(root, rows, pattern, args, parser, environment_python)


def _host_test_group(root, rows, pattern, args, parser):
    mobile = args.suite == 'mobile'
    suite = root / ('mobile_build/tests' if mobile else 'Python/tests')
    extra = []
    if args.exact_file:
        # The suite's root and the feature tests colocated with it.
        prefix = suite.relative_to(root).as_posix() + '/'
        owner = 'mobile-host' if mobile else 'logistics'
        declared = {row['path'] for row in rows if row['path'].startswith(prefix) or row.get('owner') == owner}
        if len(set(args.exact_file)) != len(args.exact_file):
            parser.error('Duplicate --exact-file selection.')
        for path in args.exact_file:
            if path not in declared:
                parser.error(f'Not a declared {args.suite} test file: {path!r}')
            extra.extend(('--exact-file', path.removeprefix(prefix)))
    return args.suite, mobile, suite, pattern, extra


def run_python_tests(root, rows, pattern, args, parser, environment_python):
    """Plan and run the desktop, mobile or shared Python test groups."""
    shared = args.suite == 'shared'
    if args.native_python and not shared:
        parser.error('--native-python is only available for the shared suite.')
    if not pattern.endswith('.py') or any(c in pattern for c in '/\\\\'):
        parser.error('Use a test filename or quoted filename glob, not a path.')
    if shared:
        groups = shared_test_groups(root, pattern)
    else:
        groups = [_host_test_group(root, rows, pattern, args, parser)]
    selection_root = groups[0][2]
    from logistics_build.suite_structure import suite_roots
    folders = suite_roots().suite_directories(selection_root, root)
    if not args.exact_file and not any(path.is_file() for folder in folders for path in folder.rglob(pattern)):
        parser.error(f'No test files match {pattern!r} in {selection_root.relative_to(root)}'
                     + (' or its colocated feature tests.' if len(folders) > 1 else '.'))

    checks = []
    for label, mobile, suite, group_pattern, extra in groups:
        override = args.native_python if shared and mobile else args.python
        interpreter, environment = _check_environment(root, override, mobile, environment_python)
        if shared and not mobile:
            environment.pop('TOGA_BACKEND', None)
        pattern_args = [] if args.exact_file else ['--pattern', group_pattern]
        command = [str(interpreter), str(root / 'Python/tests/run_regressions.py'),
                   str(suite), *pattern_args, '--isolate-modules', *extra,
                   '--profile', args.profile, '--mode', args.mode]
        if args.workers > 1 and not (shared and mobile):
            command.extend(['--workers', str(args.workers)])
        if args.fail_fast:
            command.append('--fail-fast')
        if args.inventory:
            command.append('--inventory')
        if args.timings:
            command.extend(['--timings', str(args.timings)])
        checks.append((label, interpreter, command, environment))
    try:
        return run_checks(root, checks, dry_run=args.dry_run,
                          stop_on_failure=args.fail_fast or args.mode == 'fast')
    except (OSError, ValueError) as error:
        parser.error(str(error))


def run_lint_command(root, args, parser, environment_python):
    """Run Ruff with the same source scope as CI."""
    interpreter, environment = _check_environment(root, args.python, False, environment_python)
    command = [str(interpreter), '-m', 'ruff', 'check', '--config',
               'Python/pyproject.toml', 'dev.py', 'Python', 'mobile_build', 'Scripts', 'logistics_build', '.github/scripts']
    try:
        return run_checks(root, [('lint', interpreter, command, environment)], dry_run=args.dry_run)
    except (OSError, ValueError) as error:
        parser.error(str(error))


def _check_environment(root, override, mobile, environment_python):
    # Resolving the interpreter symlink escapes a virtual environment.
    interpreter = Path(os.path.abspath(override.expanduser())) if override else environment_python(mobile)
    environment = os.environ.copy()
    # Unrelated PYTHONPATH entries can shadow this checkout's packages.
    environment['PYTHONPATH'] = os.pathsep.join((str(root / 'Python'), str(root)))
    environment['QT_QPA_PLATFORM'] = 'offscreen'
    if mobile:
        environment['TOGA_BACKEND'] = 'toga_dummy'
    return interpreter, environment


def run_checks(root, checks, *, dry_run=False, stop_on_failure=False):
    """Validate all interpreters before running; retain failures across matrix legs."""
    import shlex
    if not dry_run:
        for label, interpreter, command, environment in checks:
            if not interpreter.is_file():
                raise ValueError(f'Environment Python is missing: {interpreter}. '
                                 'See docs/development/testing/testing.md for setup, or pass --python / --native-python PATH.')
        if not (root / 'Python/commonUtils/__init__.py').is_file():
            raise ValueError('commonUtils is missing. Run git submodule update --init --recursive '
                             'in a fresh checkout; preserve any existing submodule edits first.')
    result = 0
    for label, interpreter, command, environment in checks:
        print(f'Check: {label}', flush=True)
        print(f'Working directory: {root}', flush=True)
        for name in ('PYTHONPATH', 'QT_QPA_PLATFORM', 'TOGA_BACKEND'):
            if name in environment:
                print(f'{name}={environment[name]}', flush=True)
        print(subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command), flush=True)
        if not dry_run:
            code = subprocess.run(command, cwd=root, env=environment).returncode
            if code and not result:
                result = code
            if code and stop_on_failure:
                print('Remaining check groups not run after failure.', flush=True)
                break
    return result


def find_uv():
    return shutil.which('uv') or next((str(path) for path in (
        Path.home() / '.local/bin/uv', Path.home() / '.cargo/bin/uv',
    ) if path.is_file()), None)


def doctor(root, interpreter):
    """Read environment metadata, never credentials or private configuration."""
    checks = [('commonUtils', (root / 'Python/commonUtils/__init__.py').is_file()),
              ('uv', bool(find_uv()))]
    for mobile, packages in ((False, ['PySide6', 'ruff']),
                             (True, ['toga', 'markdown_it', 'pygments', 'pypdf', 'briefcase', 'pip'])):
        name = 'mobile' if mobile else 'desktop'
        python = interpreter(mobile)
        if not python.is_file():
            print(f'MISSING {name}: run python3 dev.py setup {name}')
            checks.append((name, False))
            continue
        code = ('import importlib.util,json,sys; print(json.dumps(dict('
                'python=sys.version.split()[0], missing=[p for p in '
                + repr(packages) + ' if importlib.util.find_spec(p) is None])))')
        try:
            result = subprocess.run([str(python), '-c', code], cwd=root,
                                    capture_output=True, text=True, timeout=30,
                                    env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'})
            info = json.loads(result.stdout) if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            info = None
        ready = info is not None and not info['missing']
        hint = '' if ready else f'; run python3 dev.py setup {name}'
        print(f'{"OK" if ready else "MISSING"} {name}: {info if info else "interpreter check failed"}{hint}')
        checks.append((name, ready))
    for name, ready in checks[:2]:
        print(f'{"OK" if ready else "MISSING"} {name}')
    from logistics_build.native_tooling import status as native_status
    native = native_status(root)
    if native['applicable']:
        print(('OK' if native['ready'] else 'MISSING') + ' native prerequisites: ' + json.dumps(native))
        checks.append(('native prerequisites', native['ready']))
    for tool in ('git', 'java', 'adb', 'xcodebuild'):
        print(f'{"AVAILABLE" if shutil.which(tool) else "OPTIONAL / absent"} native tool: {tool}')
    print('Setup: python3 dev.py setup desktop | python3 dev.py setup mobile')
    print('Missing commonUtils: git submodule update --init --recursive (preserve local edits first).')
    print('Generated environments, mobile_build/build, payload, logs and deployment workspaces stay local.')
    return int(not all(ready for _, ready in checks))


class _SetupFailed(Exception):
    def __init__(self, code):
        self.code = code


def setup(root, suite, interpreter, *, dry_run=False):
    """Install a declared host environment; never build or deploy an application."""
    import shlex
    uv = find_uv()
    if not uv:
        print('uv is missing. Install it with a desktop launcher, then rerun setup.')
        return 1
    environment = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(root / '.venv'))
    if suite == 'desktop':
        commands = [[uv, 'sync', '--project', str(root / 'Python'), '--locked', '--python', '3.12.2']]
    else:
        python = interpreter(True)
        commands = [] if python.is_file() else [[uv, 'venv', '--python', '3.12.2', str(root / 'mobile_build/.venv')]]
        # Additive installation preserves native build tools in an existing environment.
        commands.append([uv, 'pip', 'install', '--python', str(python), '--require-hashes',
                         '-r', str(root / 'mobile_build/requirements-host.txt')])
    from logistics_build.tooling_bootstrap import environment_sync, run_command
    try:
        with nullcontext() if dry_run else environment_sync(root):
            for command in commands:
                print(subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command), flush=True)
                if not dry_run:
                    result = run_command(command, cwd=root, env=environment)
                    if result.returncode:
                        raise _SetupFailed(result.returncode)
    except _SetupFailed as error:
        return error.code
    return 0
