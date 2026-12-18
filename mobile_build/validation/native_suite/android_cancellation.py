"""Focused Android native cancellation using a previously verified test APK."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
import os
from pathlib import Path
from threading import Event, Thread
import time

from build_manager import Executor, Phase, Plan

CANCEL_CHECKPOINT = 'Native checkpoint: native_hub'
CHECKPOINT_WAIT_S = 120
EXPECTED_STATUSES = ['passed', 'cancelled', 'skipped', 'passed']
EXPECTED_STATUSES_WITH_RUNTIME = ['passed', 'passed', 'cancelled', 'skipped', 'passed']


def _cancellation_phases(project, snapshot, workspace, device, python, environment, runtime_cache):
    """Ready, native, a device phase that must never start, and always-run cleanup."""
    backend = (str(python), '-m', 'logistics_build.android_backend')
    common = ('--root', str(snapshot), '--workspace', str(device))
    phases = (
        Phase('ready', (*backend, 'ready', *common, '--result', str(workspace / 'ready.json')), str(project),
              timeout=360, environment=environment),
        Phase('native', (*backend, 'native', *common, '--result', str(workspace / 'native.json')), str(project),
              timeout=180, environment=environment, dependencies=('ready',)),
        Phase('remaining-device', (str(python), '-c', 'raise AssertionError("must not start after cancellation")'),
              str(project), dependencies=('native',)),
        Phase('cleanup', (*backend, 'cleanup', *common), str(project), timeout=180, environment=environment,
              always=True, kind='cleanup'))
    if runtime_cache is not None:
        runtime = Phase('runtime', (*backend, 'runtime', *common, '--runtime-cache', str(runtime_cache),
                                    '--result', str(workspace / 'runtime.json')),
                        str(project), timeout=300, environment=environment, dependencies=('ready',),
                        artifacts=(str(workspace / 'runtime.json'),))
        phases = (phases[0], runtime, *phases[1:])
    return phases


def _cancel_at_native_hub(output, cancelled, finished, triggered):
    """Cancel the plan once the native log reaches the hub checkpoint, for at most two minutes."""
    deadline = time.monotonic() + CHECKPOINT_WAIT_S
    while not finished.wait(.1) and time.monotonic() < deadline:
        path = output / 'native.log'
        if path.exists() and CANCEL_CHECKPOINT in path.read_text(errors='replace'):
            triggered.set()
            cancelled.set()
            return


def run_cancellation_probe(project, snapshot, workspace, output, python, sdk, java, runtime_cache=None):
    """Cancel a native run mid-suite and verify that cleanup still releases the device lease."""
    source = json.loads((snapshot / '.manager-source.json').read_text())['source']
    device = workspace / 'device'
    environment = dict(PYTHONPATH=os.pathsep.join((str(project), str(project / 'Python'))), ANDROID_HOME=str(sdk),
                       ANDROID_SDK_ROOT=str(sdk), JAVA_HOME=str(java), PYTHONUNBUFFERED='1')
    phases = _cancellation_phases(project, snapshot, workspace, device, python, environment, runtime_cache)
    cancelled, finished, triggered = Event(), Event(), Event()
    watcher = Thread(target=_cancel_at_native_hub, args=(output, cancelled, finished, triggered), daemon=True)
    watcher.start()
    try:
        result = Executor(cancelled=cancelled).run(Plan('Logistics', 'Focused native cancellation',
            dict(scope='cancellation only; not complete native acceptance', native_binary_source=source),
            phases, str(workspace / 'operation')), output)
    finally:
        finished.set()
        watcher.join(timeout=2)
    expected = EXPECTED_STATUSES_WITH_RUNTIME if runtime_cache is not None else EXPECTED_STATUSES
    verified = (triggered.is_set() and result['status'] == 'cancelled'
                and [row['status'] for row in result['phases']] == expected
                and not (device / 'lease.json').exists() and (device / 'removed-lease.json').is_file())
    ready = workspace / 'ready.json'
    report = dict(verified=verified, result=str(output / 'result.json'), native_binary_source=source,
                  ready=json.loads(ready.read_text()) if ready.exists() else None)
    (output / 'probe.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)
    return 0 if verified else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('project', 'snapshot', 'workspace', 'output', 'python', 'sdk', 'java'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--runtime-cache', type=Path)
    args = parser.parse_args()
    return run_cancellation_probe(**vars(args))


if __name__ == '__main__':
    raise SystemExit(main())
