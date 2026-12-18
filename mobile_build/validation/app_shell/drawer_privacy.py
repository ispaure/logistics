"""Verify a copyable iOS shell and optionally run the two-drawer privacy probe."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess

from logistics_build.build_retention import scratch
from logistics_build.build_snapshots import materialize
from logistics_build.ios_backend import bundle_digest
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage
from mobile_build.validation.app_shell.staged_probe import use_scratch_storage
from mobile_build.validation.probe_runner.frozen import load_frozen_probe_runner

ROOT = Path(__file__).resolve().parents[3]
# The revision that fixed drawer privacy; every verified source revision must contain it.
FIX = '97f26369ee0fb8624b2445169780d0ab06660aaa'
TITLE_HELPER = 'ScrollingTitle.m'
# One granted simulator slot, in seconds.
SIMULATOR_SLOT_SECONDS = 300


def git(*arguments, root=ROOT):
    """Return the raw output of ``git -C ROOT ARGUMENTS...``."""
    return subprocess.check_output(['git', '-C', str(root), *arguments])


def committed_native_input(native_name, revision, shared_commit, tracked_paths):
    """Return ``(repository path, committed bytes)`` of one native shell input at ``revision``."""
    if native_name == TITLE_HELPER:
        # The title helper lives in the commonUtils submodule at its pinned commit.
        source = 'ui/native/ios/' + TITLE_HELPER
        return source, git('show', shared_commit + ':' + source, root=ROOT / 'Python/commonUtils')
    matches = [path for path in tracked_paths if path.endswith('/' + native_name)]
    if len(matches) != 1:
        raise ValueError('Native shell input is not uniquely declared: ' + native_name)
    return matches[0], git('show', revision + ':' + matches[0])


def verify_native_inputs(receipt, revision, shared_commit):
    """Require each compiled native source to equal its commit; return their paths and hashes."""
    tracked_paths = git('ls-tree', '-r', '--name-only', revision).decode().splitlines()
    inputs = {}
    for native in Path(receipt['support']).iterdir():
        if native.suffix not in ('.m', '.swift'):
            continue
        source, committed = committed_native_input(native.name, revision, shared_commit, tracked_paths)
        if native.read_bytes() != committed:
            raise ValueError('Compiled native source differs: ' + native.name)
        inputs[native.name] = dict(source=source, sha256=sha256(committed).hexdigest())
    return inputs


def verify_shell(receipt, revision):
    """Verify a shell receipt against ``revision`` and return the proof recorded in ``plan.json``."""
    shared_commit = git('ls-tree', revision, 'Python/commonUtils').decode().split()[2]
    inputs = verify_native_inputs(receipt, revision, shared_commit)
    if git('diff', '--name-only', receipt['source'], revision, '--', 'mobile_build/rclone_bridge').strip():
        raise ValueError('Compiled credential bridge inputs changed')
    app = Path(receipt['app'])
    if bundle_digest(app) != receipt['bundle_sha256']:
        raise ValueError('Copyable shell bundle no longer matches its receipt')
    label = app / 'app_packages/toga_iOS/widgets/label.py'
    if sha256(label.read_bytes()).hexdigest() != receipt['label_sha256']:
        raise ValueError('Native toolkit label differs from receipt')
    subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', FIX, revision], check=True)
    return dict(source_commit=revision, commonUtils_commit=shared_commit, fix_commit=FIX,
                native_inputs=inputs, native_bundle_sha256=receipt['bundle_sha256'],
                shell_receipt=receipt, scope='UIKit floating-panel privacy functional acceptance only')


def write_plan(output, proof):
    """Write the shell proof and native status as ``plan.json``."""
    (output / 'plan.json').write_text(json.dumps(proof, indent=2) + '\n')


@contextmanager
def granted_simulator_slot():
    """Raise ``TimeoutError`` in the body once the granted simulator slot expires."""
    def expire(signal_number, frame):
        signal.alarm(0)
        raise TimeoutError('Granted five-minute drawer privacy slot expired')
    previous = signal.signal(signal.SIGALRM, expire)
    signal.alarm(SIMULATOR_SLOT_SECONDS)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def run_drawer_privacy_probe(receipt, revision, output, runtime, proof):
    """Freeze ``revision`` in scratch, run its drawer privacy probe from the verified shell and record the pass."""
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    env = dict(os.environ, DEVELOPER_DIR=options['tools.xcode'])
    with scratch(ROOT) as workspace:
        use_scratch_storage(env, workspace)
        frozen = workspace / 'source'
        captured = materialize(ROOT, frozen, revision=revision)
        payload = workspace / 'payload'
        staged = stage(frozen, payload)
        (output / 'source.json').write_text(json.dumps(dict(source=captured, payload=staged), indent=2))
        driver = load_frozen_probe_runner(frozen, 'drawer_privacy_frozen_driver')
        with granted_simulator_slot():
            driver.run_ios(workspace, payload, output, env,
                bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.drawer_privacy_probe',
                result_name='drawer-privacy-result.json', family='iPhone',
                source_app=Path(receipt['app']), runtime_id=runtime)
        proof.update(native_started=True, native_acceptance='passed')
        write_plan(output, proof)


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shell-receipt', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-revision', default='HEAD')
    parser.add_argument('--runtime', help='Optional explicit installed iOS simulator runtime identifier')
    parser.add_argument('--run', action='store_true', help='Explicitly consume one granted five-minute simulator slot')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    revision = git('rev-parse', args.source_revision + '^{commit}').decode().strip()
    receipt = json.loads(args.shell_receipt.read_text())
    proof = verify_shell(receipt, revision)
    proof.update(native_started=False, native_acceptance='unverified')
    write_plan(output, proof)
    if not args.run:
        print('Shell verified; no simulator created, copied app signed or native job started.')
        return
    run_drawer_privacy_probe(receipt, revision, output, args.runtime, proof)


if __name__ == '__main__':
    main()
