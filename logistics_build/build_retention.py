"""Logistics build retention and disposable scratch workspaces.

Run without --apply to preview expired outputs. A .keep file pins an artifact.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from build_manager.locking import workspace_lock
from build_manager.retention import lease, linked, prune, prune_cache_groups, remove_tree, has_retention_protection, nested_workflow_hold_reason, protection_reason
from commonUtils.filesystem.native_paths import native_path
from logistics_build.device_workspace_paths import DEVICE_WORKSPACES, LEGACY_DEVICE_WORKSPACES

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_MARKER = '.manager-build-output'
GIB = 1024 ** 3
SNAPSHOT_BUDGET = 4 * GIB
DEVICE_BUDGET = 3 * GIB  # Per platform across both workspace roots.
COMPILER_BUDGET = 3 * GIB
PROVIDER_BUDGET = GIB  # Per provider.
XCODE_BUDGET = 4 * GIB
WINDOWS_TOOL_MAX_AGE = 24 * 60 * 60

RESERVED_OUTPUTS = {'firebase', 'play', 'testflight', 'mobile_app', 'logisticsmobile',
                    'physical-device', 'cloud-host', 'go-cache'}

COMPILER_CACHE_MARKER = '.manager-compiler-cache'
COMPILER_CACHE_DIRECTORY = 'tmp/cache/compiler'
LEGACY_COMPILER_CACHE_DIRECTORY = 'mobile_build/.tools/build-manager/compiler-caches'
SCRATCH_DIRECTORY = 'tmp/runs/scratch'
LEGACY_SCRATCH_DIRECTORY = 'test-results/build-scratch'


def compiler_cache_group(parent):
    return dict(root=parent,
                eligible=lambda p: bool(re.fullmatch('[a-z][a-z0-9-]*', p.name))
                and not linked(p / COMPILER_CACHE_MARKER) and (p / COMPILER_CACHE_MARKER).is_file(),
                ownership_files=(COMPILER_CACHE_MARKER,),
                lock_path=lambda p: parent / (p.name + '.lock'))


def compiler_cache_groups(root):
    # Keep the legacy cleanup group ID for selections made before the cutover.
    return {
        'Probe compiler caches': compiler_cache_group(root / LEGACY_COMPILER_CACHE_DIRECTORY),
        'Probe compiler caches / tmp': compiler_cache_group(root / COMPILER_CACHE_DIRECTORY),
    }


@contextmanager
def compiler_cache(name, root=ROOT):
    """Lease an explicitly owned cache under the shared compiler retention policy."""
    if not re.fullmatch('[a-z][a-z0-9-]*', name):
        raise ValueError('Invalid compiler cache name.')
    spec = compiler_cache_group(Path(root) / COMPILER_CACHE_DIRECTORY)
    path = spec['root'] / name
    if any(linked(p) for p in (path, *path.parents)):
        raise ValueError('Compiler caches refuse linked paths.')
    with workspace_lock(spec['lock_path'](path)):
        if path.exists() and not spec['eligible'](path):
            raise ValueError('Compiler cache directory is not owned by the manager.')
        path.mkdir(parents=True, exist_ok=True)
        marker = path / COMPILER_CACHE_MARKER
        marker.touch()
        with lease(path):
            try:
                yield path
            finally:
                marker.touch()


def enroll_output(name, root=ROOT):
    """Explicitly enroll a reviewed, disposable legacy build; never infer ownership."""
    if (not name or name in {'.', '..'} or name.startswith('.')
            or '/' in name or '\\' in name or name in RESERVED_OUTPUTS):
        raise ValueError('Select a named disposable build, not a provider or persistent build root.')
    parent = Path(root).absolute() / 'mobile_build/build'
    path = parent / name
    if any(linked(part) for part in (path, *path.parents)):
        raise ValueError('Build output enrollment refuses linked paths.')
    if not path.is_dir():
        raise ValueError('Build output must already exist under mobile_build/build.')
    with workspace_lock(parent / '.retention.lock'):
        with workspace_lock(parent / ('.' + name + '.retention.lock')):
            marker = path / OUTPUT_MARKER
            if marker.is_symlink():
                raise ValueError('Build output marker must not be a link.')
            # Enrollment starts a fresh review window; it never deletes on its own.
            marker.write_text('Reviewed disposable build output; evidence saved separately.\n')
            os.utime(path, None)
    return path


def owned_snapshot(path):
    marker = path / '.manager-source.json'
    return bool(re.fullmatch('[0-9a-f]{64}', path.name)) and not linked(marker) and marker.is_file()


def owned_scratch(path):
    marker = path / '.manager-scratch'
    return not linked(marker) and marker.is_file()


def scratch_location(path, root):
    """Recognize a direct run path, including a saved path already cleaned up."""
    root = Path(root).resolve()
    return (path.parent in (root / SCRATCH_DIRECTORY, root / LEGACY_SCRATCH_DIRECTORY)
            and path.name.startswith('run-')
            and not any(linked(part) for part in (path, path.parent, *path.parent.parents)))


def scratch_groups(root):
    # Preserve the legacy group ID for existing cleanup selections.
    return {
        label: dict(root=root / directory, eligible=owned_scratch,
                    ownership_files=('.manager-scratch',), protection=nested_workflow_hold_reason)
        for label, directory in (('Disposable scratch', LEGACY_SCRATCH_DIRECTORY),
                                 ('Disposable scratch / tmp', SCRATCH_DIRECTORY))
    }


def device_group(root, platform, directory=LEGACY_DEVICE_WORKSPACES):
    parent = Path(root) / directory / platform

    def eligible(path):
        if not re.fullmatch('[0-9a-f]{32}', path.name):
            return False
        recipe = path / 'recipe.json'
        try:
            if linked(recipe) or recipe.stat().st_size > 262144:
                return False
            data = json.loads(recipe.read_text())
            return (data.get('schema') == 1 and data.get('platform') == platform
                    and Path(data.get('workspace', '')).absolute() == path.absolute())
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    return dict(root=parent, eligible=eligible, lock_path=lambda p: p / 'operation.lock', ownership_files=('recipe.json',))


EMULATOR_RUN_DIRECTORY = 'tmp/build/workspaces/android'
LEGACY_EMULATOR_RUN_DIRECTORY = 'mobile_build/.tools/build-manager/workspaces/android'
EMULATOR_RUN_BUDGET = 2 * GIB
EMULATOR_RUN_GRACE = 60 * 60


def emulator_run(path):
    """Per-run Android emulator workspaces from android_emulator_plan."""
    return (bool(re.fullmatch('emulator-[0-9a-f]{32}', path.name)) and not linked(path)
            and any(not linked(path / name) and (path / name).exists() for name in ('device', 'build.json')))


def emulator_run_access(path):
    """Newest run output; dot markers such as pins, holds and locks are not use."""
    newest = None
    for folder, directories, files in os.walk(path, followlinks=False):
        directories[:] = [name for name in directories if not linked(Path(folder) / name)]
        for name in files:
            if name.startswith('.'):
                continue
            try:
                newest = max(newest or 0, os.lstat(os.path.join(folder, name)).st_mtime)
            except OSError:
                pass
    return path.lstat().st_mtime if newest is None else newest


def emulator_run_protection(path):
    """Never remove a workspace an emulator, build or test process still references."""
    import time
    if reason := nested_workflow_hold_reason(path):
        return reason
    try:
        # One listing per inventory: a ps per workspace times out on a loaded host.
        processes = _process_table() if os.name != 'nt' else ''
    except (OSError, subprocess.SubprocessError):
        return 'Process state unavailable; protected'
    if any(str(path) in line for line in processes.splitlines()):
        return 'In use by a running emulator or build'
    if time.time() - emulator_run_access(path) < EMULATOR_RUN_GRACE:
        return 'Recently written'
    return ''


def emulator_run_group(root, directory=EMULATOR_RUN_DIRECTORY):
    return dict(root=Path(root) / directory, eligible=emulator_run,
                protection=emulator_run_protection)


def emulator_run_groups(root):
    # Legacy selections keep their original group ID; the tmp root adds a suffix.
    return {'Android emulator runs': emulator_run_group(root, LEGACY_EMULATOR_RUN_DIRECTORY),
            'Android emulator runs / tmp': emulator_run_group(root)}


def snapshot_group(parent):
    return dict(root=parent, eligible=owned_snapshot, ownership_files=('.manager-source.json',),
                protection=snapshot_native_activity, lock_path=lambda p: p.with_suffix('.lock'))


def retiring(group):
    """Legacy roots keep their original group IDs; only the tmp roots receive new runs.

    A legacy root is never refreshed with newer entries, so a per-root newest
    count would retain its last entries forever. Retire them by age instead."""
    return not group.endswith(' / tmp')


def snapshot_groups(root):
    from logistics_build.locations import snapshot_parents
    new, legacy = snapshot_parents(root)
    return {'Source snapshots': snapshot_group(legacy), 'Source snapshots / tmp': snapshot_group(new)}


def device_groups(root, platform):
    # Saved storage selections address a group and basename. Keep each bound
    # to its original root even if both roots contain the same basename.
    name = 'Device workspaces / ' + platform
    return {
        name: device_group(root, platform),
        name + ' / tmp': device_group(root, platform, DEVICE_WORKSPACES),
    }


def device_workspaces(spec):
    parent = spec['root']
    if parent.is_dir() and not any(linked(p) for p in (parent, *parent.parents)):
        for path in sorted(parent.iterdir()):
            if not linked(path) and path.is_dir() and spec['eligible'](path):
                yield path


def device_access(path):
    # Opening operation.lock must not make an abandoned workspace look newly used.
    files = [p for p in path.glob('*.json') if not linked(p) and p.is_file()]
    return max((p.stat().st_mtime for p in files), default=path.stat().st_mtime)


def prune_device_workspaces(root, platform, *, apply=False):
    specs = device_groups(root, platform).values()
    accessed = {}
    for spec in specs:
        for path in device_workspaces(spec):
            try:
                accessed[path] = device_access(path)
            except FileNotFoundError:
                continue  # A concurrent cleanup removed the workspace.
    newest = set(sorted(accessed, key=lambda p: (accessed[p], p.name, p), reverse=True)[:3])

    # The pinned Manager can share a budget across roots and recheck caller
    # protection under the operation lock, but has no cross-root keep count.
    def protection(path):
        if path in newest:
            return 'Among the three newest device workspaces'
        try:
            if path not in accessed or device_access(path) > accessed[path]:
                return 'Workspace used during retention'
        except FileNotFoundError:
            return 'Workspace changed during retention'
        return ''

    return prune_cache_groups(
        [dict(spec, last_used=device_access, protection=protection) for spec in specs],
        age_days=1, max_bytes=DEVICE_BUDGET, grace_days=1/24, apply=apply,
    )


# Reuse process and pin checks within a read-only listing or dry run.
# Deletion always rechecks live state under the owning operation locks.
_INVENTORY_MEMO = ContextVar('logistics_storage_inventory_memo', default=None)


def _memoized(key, compute):
    memo = _INVENTORY_MEMO.get()
    if memo is None:
        return compute()
    if key not in memo:
        try:
            memo[key] = (True, compute())
        except (OSError, subprocess.SubprocessError) as error:
            memo[key] = (False, error)
    ok, value = memo[key]
    if not ok:
        raise value
    return value


def _process_table():
    return _memoized('processes', lambda: subprocess.check_output(
        ['/bin/ps', '-Ao', 'command='], text=True, stderr=subprocess.DEVNULL, timeout=15))


def keep_marker(path):
    """Answer retention.has_keep_marker from directory entry types, without a stat per folder."""
    pending = [os.fspath(native_path(Path(path)))]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    # Symlinks are never entered; Windows junctions report as directories.
                    if os.name != 'nt' or not linked(Path(entry.path)):
                        pending.append(entry.path)
                elif entry.name == '.keep' and not entry.is_dir():
                    return True
    return False


def _pinned(path):
    """explicitly_pinned, read once per inventory call."""
    return _memoized(('pinned', Path(path)), lambda: keep_marker(path))


def cache_idle(path, *, xcode=False):
    """Non-manager native writers do not necessarily take our operation locks."""
    try:
        processes = _process_table()
    except (OSError, subprocess.SubprocessError):
        return False
    for line in processes.splitlines():
        if xcode and re.search(r'/Xcode[^/]*\.app/Contents/MacOS/Xcode(?:\s|$)', line):
            return False
        if str(path) in line and any(word in line for word in ('xcodebuild', 'briefcase', 'gradle', 'logistics_build')):
            return False
    return True


def snapshot_native_activity(snapshot):
    build = snapshot / 'mobile_build/build'
    project = build / 'logisticsmobile/ios/xcode'
    if os.name != 'nt' and build.is_dir() and not cache_idle(snapshot, xcode=project.is_dir()):
        return 'Native build activity cannot be ruled out'
    return ''


def device_intermediates(root):
    """Keep reviewed packages/receipts while retiring their reproducible build tree."""
    for platform in ('ios', 'android'):
        for group, spec in device_groups(root, platform).items():
            cache_group = group.replace('Device workspaces', 'Device build caches', 1)
            yield from device_group_intermediates(cache_group, spec, platform)


def device_group_intermediates(group, spec, platform):
    for workspace in device_workspaces(spec):
        def eligible(path, workspace=workspace, platform=platform, owner=spec['eligible']):
            if (path.name != 'build' or not owner(workspace) or _pinned(workspace)
                    or not cache_idle(workspace, xcode=platform == 'ios')):
                return False
            prepared = workspace / 'prepared.json'
            try:
                if linked(prepared) or prepared.stat().st_size > 262144:
                    return False
                data = json.loads(prepared.read_text())
                package = workspace / ('app.zip' if platform == 'ios' else 'app.apk')
                return (data.get('workspace') == str(workspace) and data.get('platform') == platform
                        and data.get('package') == str(package) and package.is_file() and not linked(package)
                        and re.fullmatch('[0-9a-f]{64}', data.get('package_sha256', '')) is not None)
            except (OSError, ValueError, TypeError, AttributeError):
                return False
        yield (group + ' / ' + workspace.name,
               dict(root=workspace, eligible=eligible, lock_path=lambda p: p.parent / 'operation.lock'))


def cache_access(path):
    return (path.parent / 'prepared.json').stat().st_mtime


def packaged_device_cache(path):
    """Require proof that a new recipe finished and kept the signed package."""
    from commonUtils.runtime.streams import file_sha256
    from logistics_build.storage_extras import read

    try:
        record = read(path.parent / 'prepared.json')
        if record.get('compiler_output_disposable') is not True:
            return False
        package = path.parent / ('app.zip' if path.parent.parent.name == 'ios' else 'app.apk')
        return (record['package'] == str(package) and not linked(package)
                and file_sha256(package) == record['package_sha256'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def prune_packaged_device_caches(groups, *, apply=False):
    removed = []
    for _, spec in groups:
        owned = spec['eligible']
        build = spec['root'] / 'build'
        if not build.is_dir() or linked(build) or not packaged_device_cache(build):
            continue
        removed += prune(**dict(spec, eligible=lambda path: owned(path) and packaged_device_cache(path)),
                         keep=0, age_days=0, apply=apply)
    return removed


def snapshot_intermediates(root, *, expiring=()):
    from logistics_build.locations import snapshot_parents
    for parent in snapshot_parents(root):
        yield from _snapshot_intermediates(parent, expiring)


def _snapshot_intermediates(parent, expiring):
    if not parent.is_dir() or any(linked(p) for p in (parent, *parent.parents)):
        return
    for snapshot in sorted(parent.iterdir()):
        if snapshot in expiring or linked(snapshot) or not snapshot.is_dir() or not owned_snapshot(snapshot):
            continue
        build = snapshot / 'mobile_build/build'
        if linked(build.parent) or linked(build):
            continue
        specs = [
            (build / 'logisticsmobile/android/gradle/app/build', {'intermediates', 'tmp', 'generated'}, False),
            (build / 'logisticsmobile/android/gradle', {'.gradle'}, False),
            (build / 'logisticsmobile/ios/xcode/build', {'Logistics Mobile.build', 'XCBuildData',
                'EagerLinkingTBDs', 'ExplicitPrecompiledModules', 'SharedPrecompiledHeaders',
                'SwiftExplicitPrecompiledModules'}, True),
        ]
        provider = build / 'testflight'
        if not linked(provider) and provider.is_dir():
            specs.extend((path, {'derived'}, True) for path in provider.iterdir()
                         if path.name.isdigit() and not linked(path) and path.is_dir())
        for cache_root, names, xcode in specs:
            def eligible(path, names=names, snapshot=snapshot, xcode=xcode):
                return (path.name in names and owned_snapshot(snapshot) and not _pinned(snapshot)
                        and cache_idle(snapshot, xcode=xcode))

            yield ('Snapshot build caches / ' + snapshot.name[:12] + ' / ' + cache_root.relative_to(snapshot).as_posix(),
                   dict(root=cache_root, eligible=eligible, lock_path=lambda p, snapshot=snapshot: snapshot.with_suffix('.lock')))


def verified_legacy_android_payload(payload):
    """Recognize staging whose report already retained the exact source manifest."""
    from logistics_build.storage_extras import read

    if payload.name != 'runtime-payload':
        return False
    workspace = payload.parent
    device = workspace / 'device'
    if (linked(device) or any(os.path.lexists(device / name) for name in ('lease.json', 'avds', 'user'))
            or linked(workspace / 'runtime.log') or not (workspace / 'runtime.log').is_file()):
        return False
    try:
        record = read(device / 'removed-lease.json')
        token = record['token']
        manifest = read(payload / 'source.json')
        report = read(workspace / 'runtime.json')
        return (bool(re.fullmatch('[0-9a-f]{32}', token)) and record['name'] == 'build-manager-' + token
                and record['workspace'] == str(device) and report.get('success') is True
                and report.get('target') == 'android' and manifest == report['source']
                and report.get('local_source_sha256') == manifest['source_sha256']
                and bool(re.fullmatch('[0-9a-f]{64}', manifest['source_sha256'])))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def prune_legacy_android_payloads(root, *, apply=False):
    android = Path(root) / 'mobile_build/.tools/build-manager/workspaces/android'
    if not android.is_dir() or any(linked(path) for path in (android, *android.parents)):
        return []
    removed = []
    with ExitStack() as locks:
        try:
            locks.enter_context(workspace_lock(android / 'operation.lock'))
        except RuntimeError:
            return removed
        if has_retention_protection(android):
            return removed
        for payload in android.glob('emulator-*/runtime-payload'):
            workspace = payload.parent
            if (not re.fullmatch('emulator-[0-9a-f]{32}', workspace.name)
                    or linked(workspace) or has_retention_protection(workspace)):
                continue
            removed += prune(workspace, eligible=verified_legacy_android_payload,
                             keep=0, age_days=7, apply=apply, ownership_files=('source.json',),
                             protection=nested_workflow_hold_reason)
    return removed


def clean(root=ROOT, *, apply=False, snapshots=True, warnings=None):
    if apply:
        return _clean(root, apply=True, snapshots=snapshots, warnings=warnings)
    token = _INVENTORY_MEMO.set({})
    try:
        return _clean(root, apply=False, snapshots=snapshots, warnings=warnings)
    finally:
        _INVENTORY_MEMO.reset(token)


def _clean(root, *, apply, snapshots, warnings):
    root = Path(root)
    mobile = root / 'mobile_build'
    removed = []
    for provider in ('testflight', 'firebase', 'play'):
        removed += prune(mobile / 'build' / provider, eligible=lambda p: p.name.isdigit(),
                         order_key=lambda p: int(p.name), max_bytes=PROVIDER_BUDGET,
                         grace_days=1/24, apply=apply)
    removed += prune(mobile / 'build', eligible=reviewed_output, ownership_files=(OUTPUT_MARKER,), age_days=5, apply=apply)
    if snapshots:
        expired_snapshots = []
        for group, spec in snapshot_groups(root).items():
            expired_snapshots += prune(**spec, keep=0 if retiring(group) else 3, age_days=1, max_bytes=SNAPSHOT_BUDGET, grace_days=1/24, apply=apply)
        removed += expired_snapshots
        expired_devices = []
        for platform in ('ios', 'android'):
            expired_devices += prune_device_workspaces(root, platform, apply=apply)
        removed += expired_devices
        removed += prune_legacy_android_payloads(root, apply=apply)
        for group, spec in emulator_run_groups(root).items():
            removed += prune(**spec, keep=0 if retiring(group) else 3, age_days=1, max_bytes=EMULATOR_RUN_BUDGET,
                             grace_days=EMULATOR_RUN_GRACE / 86400, last_used=emulator_run_access, apply=apply)
        expired_devices = set(map(Path, expired_devices))
        device_caches = [(group, spec) for group, spec in device_intermediates(root)
                         if spec['root'] not in expired_devices]
        packaged = prune_packaged_device_caches(device_caches, apply=apply)
        removed += packaged
        package_caches = {Path(path) for path in packaged}
        caches = [dict(spec, last_used=cache_access) for _, spec in device_caches
                  if spec['root'] / 'build' not in package_caches]
        caches += [spec for _, spec in snapshot_intermediates(root, expiring=set(map(Path, expired_snapshots)))]
        caches.extend(dict(spec, last_used=lambda p: (p / COMPILER_CACHE_MARKER).stat().st_mtime)
                      for spec in compiler_cache_groups(root).values())
        removed += prune_cache_groups(caches, age_days=1, max_bytes=COMPILER_BUDGET, grace_days=1/24, apply=apply)
        if sys.platform == 'darwin':
            from logistics_build.xcode_storage import storage_group, access_order
            try:
                processes = None if apply else _process_table()
                removed += prune(**storage_group(root, processes=processes, pinned=_pinned), age_days=1, max_bytes=XCODE_BUDGET,
                                 order_key=access_order, last_used=lambda p: access_order(p)[0], apply=apply)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                message = 'Xcode cache cleanup unavailable: ' + str(error)
                print(message, file=sys.stderr)
                if warnings is not None:
                    warnings.append(message)
        from logistics_build.storage_extras import directory_groups, MARKER, clean_simulators
        for _, spec in directory_groups(root):
            removed += prune(**spec, keep=0, age_days=5,
                             last_used=lambda p: (p / MARKER).stat().st_mtime, apply=apply)
        if sys.platform == 'darwin':
            removed += clean_simulators(root, apply=apply, warnings=warnings)
        from logistics_build.standalone_evidence import prune as prune_standalone_evidence
        removed += prune_standalone_evidence(root, apply=apply)
    for group in scratch_groups(root).values():
        removed += prune(**group, keep=1, age_days=1, apply=apply)
    return removed


def storage_maintenance(root=ROOT):
    from logistics_build.apk_storage import coalesce_test_apks

    warnings = []
    removed = clean(root, apply=True, warnings=warnings)
    coalesced = coalesce_test_apks(root, apply=True)
    return dict(status='incomplete' if warnings else 'passed', removed=removed, warnings=warnings,
                coalesced_test_apks=coalesced)


def clean_builds(mobile):
    """Deployment helpers also run outside the UI and inside source snapshots."""
    try:
        owner = Path(os.environ.get('LOGISTICS_STORAGE_OWNER_ROOT', Path(mobile).parent))
        removed = clean(owner, apply=True, snapshots=not (owner / '.manager-source.json').is_file())
        if removed:
            print('Build retention removed ' + str(len(removed)) + ' expired directories.', flush=True)
    except (OSError, RuntimeError) as error:
        print('Build retention incomplete: ' + str(error), flush=True)


@contextmanager
def scratch(root=ROOT):
    parent = Path(root).resolve() / SCRATCH_DIRECTORY
    if any(linked(part) for part in (parent, *parent.parents)):
        raise ValueError('Scratch workspaces refuse linked storage.')
    parent.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix='run-', dir=parent))
    with lease(path):
        (path / '.manager-scratch').touch()
        try:
            yield path
        finally:
            # Retain reports outside this directory before leaving the context.
            if not has_retention_protection(path) and not nested_workflow_hold_reason(path):
                remove_tree(path, ownership_files=('.manager-scratch',))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--apply', action='store_true', help='Delete expired owned outputs')
    evidence = parser.add_mutually_exclusive_group()
    evidence.add_argument('--register-standalone-evidence', nargs='+', type=Path,
                          metavar='PATH', help='Register a retained standalone report followed by reviewed raw files')
    evidence.add_argument('--standalone-evidence', action='store_true',
                          help='Preview or apply cleanup of expired registered standalone evidence only')
    parser.add_argument('--coalesce-test-apks', nargs='*', type=Path, metavar='RUN',
                        help='Preview exact duplicate Android test APKs for saved Manager runs, optionally at explicit run paths')
    parser.add_argument('--enroll-directory', type=Path, help='Adopt a reviewed disposable temporary build directory (five days)')
    parser.add_argument('--enroll-simulator', help='Adopt an explicitly disposable simulator UUID (one day)')
    parser.add_argument('--enroll-output', action='append', default=[], metavar='NAME',
                        help='Enroll a reviewed disposable build folder; save useful evidence first. Does not prune.')
    parser.add_argument('--scratch', nargs=argparse.REMAINDER,
                        help='Run a command with disposable cwd and commonUtils storage; {workspace} arguments expand to its path')
    args = parser.parse_args()
    if args.register_standalone_evidence or args.standalone_evidence:
        from logistics_build import standalone_evidence

        if args.coalesce_test_apks is not None or args.enroll_directory or args.enroll_simulator or args.enroll_output or args.scratch:
            parser.error('Review standalone evidence in a separate operation.')
        if args.register_standalone_evidence:
            report, *attachments = args.register_standalone_evidence
            if args.apply or not attachments:
                parser.error('Register a report and at least one raw attachment separately from cleanup.')
            try:
                result = dict(registered=standalone_evidence.register(args.root, report, attachments))
            except (OSError, ValueError, RuntimeError) as error:
                parser.error(str(error))
        else:
            result = dict(apply=args.apply, expired=standalone_evidence.prune(args.root, apply=args.apply))
        print(json.dumps(result, indent=2))
        return 0
    if args.coalesce_test_apks is not None:
        if args.enroll_directory or args.enroll_simulator or args.enroll_output or args.scratch:
            parser.error('Review test APK copies separately from adoption and scratch execution.')
        from logistics_build.apk_storage import coalesce_test_apks
        copies = coalesce_test_apks(args.root, apply=args.apply, runs=args.coalesce_test_apks or None)
        print(json.dumps(dict(apply=args.apply, coalesced_test_apks=copies), indent=2))
        return 0
    if args.enroll_directory or args.enroll_simulator:
        if args.apply or args.enroll_output or args.scratch or args.enroll_directory and args.enroll_simulator:
            parser.error('Adopt one disposable location separately from other operations.')
        from logistics_build.storage_extras import enroll
        print(json.dumps(enroll(args.root, 'directory' if args.enroll_directory else 'simulator',
                                str(args.enroll_directory or args.enroll_simulator)), indent=2))
        return 0
    if args.enroll_output:
        if args.apply or args.scratch:
            parser.error('Enroll outputs separately from pruning or scratch execution.')
        try:
            enrolled = [str(enroll_output(name, args.root)) for name in args.enroll_output]
        except (OSError, ValueError, RuntimeError) as error:
            parser.error(str(error))
        print(json.dumps(dict(enrolled=enrolled), indent=2))
        return 0
    if args.scratch:
        with scratch(args.root) as path:
            command = [value.replace('{workspace}', str(path)) for value in args.scratch]
            # Native probes can open document hosts that automatically record
            # recent files. A disposable cwd alone still writes to the user's
            # real cache; override inherited storage before the child imports UI.
            environment = dict(os.environ, COMMONUTILS_STORAGE_ROOT=str(path / 'commonutils'))
            return subprocess.call(command, cwd=path, env=environment)
    print(json.dumps(dict(apply=args.apply, expired=clean(args.root, apply=args.apply)), indent=2))
    return 0


def reviewed_output(path):
    marker = path / OUTPUT_MARKER
    return path.name not in RESERVED_OUTPUTS and not linked(marker) and marker.is_file()


def storage_groups(root=ROOT):
    """Manual cleanup owns the same declared generated trees as retention."""
    root = Path(root)
    mobile = root / 'mobile_build'
    groups = {
        'iOS / TestFlight': dict(root=mobile / 'build/testflight', eligible=lambda p: p.name.isdigit()),
        'Android / Firebase': dict(root=mobile / 'build/firebase', eligible=lambda p: p.name.isdigit()),
        'Android / Google Play': dict(root=mobile / 'build/play', eligible=lambda p: p.name.isdigit()),
        'Reviewed build outputs': dict(root=mobile / 'build', eligible=reviewed_output, ownership_files=(OUTPUT_MARKER,)),
        **snapshot_groups(root),
        **device_groups(root, 'ios'),
        **device_groups(root, 'android'),
        **scratch_groups(root),
        **emulator_run_groups(root),
    }
    groups.update(device_intermediates(root))
    groups.update(snapshot_intermediates(root))
    groups.update(compiler_cache_groups(root))
    from logistics_build.storage_extras import directory_groups
    groups.update(directory_groups(root))

    if sys.platform == 'darwin':
        from logistics_build.xcode_storage import storage_group
        try:
            processes = _process_table() if _INVENTORY_MEMO.get() is not None else None
            groups['Xcode project caches'] = storage_group(root, processes=processes, pinned=_pinned)
        except (OSError, subprocess.SubprocessError) as error:
            print('Xcode cache inventory unavailable: ' + str(error), file=sys.stderr)
    return groups


def inventory_protection(path):
    """retention.protection_reason, scanning for .keep without a stat per folder."""
    path = Path(path)
    if os.path.lexists(path.parent / ('.' + path.name + '.manager-holds.json')):
        reason = protection_reason(path)
        # The public hold check already inspected the entire tree if unprotected.
        # Reuse that negative result when listing child compiler caches.
        memo = _INVENTORY_MEMO.get()
        if not reason and memo is not None:
            memo[('pinned', path)] = (True, False)
        return reason
    try:
        return 'Pinned by .keep' if _pinned(path) else ''
    except OSError:
        return 'Unreadable pin state; protected'


def inventory_entries(root, *, eligible, lock_path=None, protection=None, ownership_files=()):
    """List owned entries like retention.owned_entries, without measuring them.

    The Manager measures and caches every reported directory in its own storage
    index, so a per-entry tree walk here only repeats that work on each refresh.
    Eligibility, locks and protection reasons are unchanged; delete_storage
    still revalidates them live.
    """
    root = Path(root)
    if not root.is_dir() or any(linked(p) for p in (root, *root.parents)):
        return []
    lock_path = lock_path or (lambda path: root / ('.' + path.name + '.retention.lock'))
    rows = []
    with workspace_lock(root / '.retention.lock'):
        for path in sorted(root.iterdir()):
            if linked(path) or not path.is_dir() or not eligible(path):
                continue
            reason = ''
            try:
                with workspace_lock(lock_path(path)):
                    if (any(linked(part) for part in (path, *path.parents))
                            or not path.is_dir() or not eligible(path)):
                        continue
                    reason = inventory_protection(path) or (protection(path) if protection else '')
            except RuntimeError:
                reason = 'In use by an active operation'
            rows.append(dict(name=path.name, path=str(path), protected=reason))
    return rows


def storage_inventory(root=ROOT):
    token = _INVENTORY_MEMO.set({})
    try:
        return _storage_inventory(root)
    finally:
        _INVENTORY_MEMO.reset(token)


def _storage_inventory(root):
    rows = [dict(row, group=group) for group, spec in storage_groups(root).items()
            for row in inventory_entries(**spec)]
    for row in rows:
        if row['group'].startswith(('Device build caches / ', 'Snapshot build caches / ')):
            platform = 'Android' if '/android/' in row['path'] or '/devices/android/' in row['path'] else 'iOS'
            row['category'] = 'Rebuildable caches / ' + platform
            parts = row['group'].split(' / ')
            owner = parts[-1] if parts[0] == 'Device build caches' else parts[1]
            row['label'] = owner[:12] + ' / ' + row['name']
    if sys.platform == 'darwin':
        from logistics_build.storage_extras import simulator_inventory
        rows += simulator_inventory(root)
    return rows


def delete_storage(root, selections):
    from build_manager.retention import delete_owned
    groups = storage_groups(root)
    result = dict(removed=[], skipped=[])
    if any(group not in groups and group != 'Owned disposable simulators' for group in selections):
        raise ValueError('Unknown cleanup group')
    for group, names in selections.items():
        if group == 'Owned disposable simulators':
            if sys.platform != 'darwin':
                raise ValueError('Simulator cleanup requires macOS.')
            from logistics_build.storage_extras import delete_simulators
            outcome = delete_simulators(root, names)
        else:
            outcome = delete_owned(**groups[group], names=names)
        for key in result:
            result[key].extend(outcome[key])
    return result


if __name__ == '__main__':
    raise SystemExit(main())
