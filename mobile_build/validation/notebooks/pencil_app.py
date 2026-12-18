"""Fresh normal Toga QA build for native Pencil mounting/chrome/persisted dots.

No reusable-shell option: compiled producer must be built from selected source.
Run only in a coordinator-granted native slot; no personal device is selected.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from urllib.request import urlopen

from build_manager.resources import HostResourceSlots

from logistics_build.locations import go_bin, release_wheels
from logistics_build.build_retention import scratch, compiler_cache
from logistics_build.build_snapshots import materialize
from mobile_build.tools import stage
from mobile_build.validation import probe_runner
from mobile_build.validation.notebooks.frozen_workspace import (
    REPO, adopt_deploy_workspace, copy_mobile_pyproject, manager_options)
from mobile_build.validation.probe_runner.ios import run_ios


OWNED_SOURCES = (
    'Python/features/notebooks/mobile/ios/NotebookInputWindow.m',
    'Python/features/notebooks/ink/mobile/pencil/native_pen.py',
    'Python/features/notebooks/ink/mobile/pencil/input_window.py',
    'mobile_build/build_support/scene_build.py',
    'mobile_build/native_tests/tests/logisticsmobile/notebook_native_pen_probe.py',
    *probe_runner.source_files(),
    'mobile_build/validation/notebooks/frozen_workspace.py',
    'mobile_build/validation/notebooks/pencil_app.py',
)
# Go cache variable -> folder inside the leased compiler cache.
GO_CACHE_FOLDERS = (('GOCACHE', 'go-build'), ('GOMODCACHE', 'modules'), ('GOPATH', 'path'), ('GOTMPDIR', 'tmp'))
BUILD_SLOTS = {'host.mobile-build': 1, 'host.signing-keychain': 1}
# Reviewed duoctl pose helper, pinned to one upstream commit and to these file hashes.
DUO_POSE_TOOL_URL = ('https://raw.githubusercontent.com/skarol/duoctl/caad72ec15cae2e6090a4ae2749c6fed721b275e/'
                     'skills/duoctl/scripts/')
DUO_POSE_TOOL_SHA256 = {'duoctl': '9d9d151afb303ddec426beffadb9bfb21309e8ca9ce52fdd6cc4dcc3fd1dbf45',
    'duoctl-helper.m': 'b2d8fb45b0abab1802316ac0c0fa953e9cf644ac54dfbf06281593d4bae28b1f'}
DUO_POSE_TOOL_LIMIT = 256 * 1024


def parse_arguments():
    """Parse the revision, simulator family and optional iPhone Duo pose."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runtime', required=True)
    parser.add_argument('--family', choices=('iPhone', 'iPad', 'iPhone Duo'), default='iPhone Duo')
    parser.add_argument('--pose', choices=('open', 'closed', 'partial'))
    args = parser.parse_args()
    if args.pose is not None and args.family != 'iPhone Duo':
        parser.error('--pose is only supported for the owned iPhone Duo Simulator')
    return args


def git(*args):
    """Run git in this checkout and return its stripped output."""
    return subprocess.check_output(['git', '-C', str(REPO), *args], text=True).strip()


def is_selected_clean_head(selected):
    """Whether HEAD is still ``selected`` and the checkout, submodules included, has no changes."""
    return selected == git('rev-parse', 'HEAD') and not git('status', '--porcelain', '--ignore-submodules=none')


def fresh_build_environment(options, output):
    """Environment for a fresh Xcode/Go build: local Go toolchain, no SDK stat cache, release wheels."""
    config = output / 'no-sdk-stat-cache.xcconfig'
    config.write_text('SDK_STAT_CACHE_ENABLE = NO\n')
    env = dict(os.environ, DEVELOPER_DIR=options['tools.xcode'],
        GOTOOLCHAIN='local', GOTELEMETRY='off', GOMAXPROCS='2',
        XCODE_XCCONFIG_FILE=str(config),
        PATH=os.pathsep.join((str(Path(sys.executable).parent), str(go_bin()), os.environ.get('PATH', ''))))
    wheels = release_wheels()
    if wheels.is_dir():
        env['PIP_FIND_LINKS'] = str(wheels)
    return env


def owned_source_hashes(root):
    """Hash every build-owner source under ``root``."""
    return {name: sha256((root / name).read_bytes()).hexdigest() for name in OWNED_SOURCES}


def lease_go_caches(leases, env):
    """Lease the rebuildable Go compiler cache and point the Go cache variables into it."""
    cache = leases.enter_context(compiler_cache('notebook-native-pen-go', REPO))
    for name, folder in GO_CACHE_FOLDERS:
        path = cache / folder
        path.mkdir(exist_ok=True)
        env[name] = str(path)
    os.environ.update(env)


def fetch_duo_pose_tool(work, output, env, pose):
    """Download the pinned duoctl pose helper into ``work`` and return its executable path."""
    folder = work / 'duo-pose-tool'
    folder.mkdir()
    for name, digest in DUO_POSE_TOOL_SHA256.items():
        with urlopen(DUO_POSE_TOOL_URL + name, timeout=30) as response:
            content = response.read(DUO_POSE_TOOL_LIMIT + 1)
        if len(content) > DUO_POSE_TOOL_LIMIT or sha256(content).hexdigest() != digest:
            raise ValueError('Pinned owning pose helper bytes changed: ' + name)
        (folder / name).write_bytes(content)
    if pose == 'open':
        env['SIMCTL_CHILD_LOGISTICS_NATIVE_PEN_EXPECT_OPEN'] = '1'
    env['XDG_CACHE_HOME'] = str(work / 'duo-tool-cache')
    (output / 'pose-tool.json').write_text(json.dumps(DUO_POSE_TOOL_SHA256, indent=2))
    return folder / 'duoctl'


def require_sources_match(hashes, root, message):
    """Raise ``message`` + the first owned source under ``root`` whose bytes differ from ``hashes``."""
    for name, digest in hashes.items():
        if sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(message + name)


def build_and_run_probe(args, work, output, env, hashes, proof):
    """Stage the committed snapshot and run the native pen probe on an owned disposable Simulator."""
    adopt_deploy_workspace(env, work)
    copy_mobile_pyproject(REPO, work)
    source = work / 'source'
    proof['committed_source'] = materialize(REPO, source, revision=args.revision)
    require_sources_match(hashes, source, 'Selected committed source differs from active build owner: ')
    payload = work / 'payload'
    proof['payload'] = stage(source, payload)
    (output / 'source-provenance.json').write_text(json.dumps(proof, indent=2))
    # Existing owner patches Xcode Support with the current native source,
    # rebuilds it, then creates/removes its own disposable Simulator.
    duoctl = None if args.pose is None else fetch_duo_pose_tool(work, output, env, args.pose)
    # The probe runner stages every QA module from this committed snapshot.
    run_ios(work, payload, output, env, source_root=source,
        bundle='io.github.ispaure.logisticsnotebookqa',
        entry_point='tests.logisticsmobile.notebook_native_pen_probe',
        result_name='notebook-native-pen-result.json',
        family=args.family, runtime_id=args.runtime, pose=args.pose, duoctl=duoctl)


def main():
    """Build the selected clean HEAD fresh and run the native Pencil probe, recording source provenance."""
    args = parse_arguments()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    selected = git('rev-parse', args.revision + '^{commit}')
    if not is_selected_clean_head(selected):
        raise ValueError('Normal QA requires the selected exact clean HEAD, including submodules')
    env = fresh_build_environment(manager_options(REPO), output)
    os.environ.update(env)
    hashes = owned_source_hashes(REPO)
    proof = dict(diagnostic_only=True, physical_pencil_tested=False, fresh_native_build=True,
                 source_hashes=hashes)
    try:
        with ExitStack() as leases:
            lease_go_caches(leases, env)
            leases.enter_context(HostResourceSlots().acquire(BUILD_SLOTS, BUILD_SLOTS,
                cancelled=Event(), timeout=1800))
            work = leases.enter_context(scratch(REPO))
            build_and_run_probe(args, work, output, env, hashes, proof)
            if not is_selected_clean_head(selected):
                raise ValueError('Exact clean build HEAD changed during QA')
            require_sources_match(hashes, REPO, 'Build owner source changed during normal QA build: ')
            proof['source_unchanged_after_build'] = True
    finally:
        (output / 'source-provenance.json').write_text(json.dumps(proof, indent=2))


if __name__ == '__main__':
    main()
