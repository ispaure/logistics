"""Finish an installed disposable Destination QA probe on an iOS simulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time

BUNDLE = 'io.github.ispaure.logisticsdestinationqa'
# Probe checkpoints this driver advances; dark appearance is switched on before the last one.
HIDDEN_PHASES = ('hidden-light', 'hidden-tiles', 'hidden-dark')
EVIDENCE_FILES = ('destination-state.json', 'destination-result.json', 'destination-python.log')


def simctl(*arguments):
    """Return the stripped text output of ``xcrun simctl ARGUMENTS...``."""
    return subprocess.check_output(['xcrun', 'simctl', *arguments], text=True, timeout=30).strip()


def wait_for_phase(cache, phase):
    """Wait up to 30 seconds for the probe to report ``phase``; fail if it completes first."""
    path = cache / 'destination-state.json'
    for _ in range(300):
        state = json.loads(path.read_text()) if path.exists() else {}
        if state.get('phase') == phase:
            return
        if state.get('phase') == 'complete':
            raise RuntimeError(state)
        time.sleep(.1)
    raise TimeoutError('QA did not reach ' + phase)


def read_result(cache):
    """Wait up to 15 seconds for the probe result and return it when it succeeded."""
    result = cache / 'destination-result.json'
    for _ in range(150):
        if result.exists():
            break
        time.sleep(.1)
    report = json.loads(result.read_text())
    if not report.get('success'):
        raise RuntimeError(report)
    return report


def copy_evidence(cache, output):
    """Copy the probe's state, result, log and hidden-destination screenshots into ``output``."""
    for name in EVIDENCE_FILES:
        if (cache / name).exists():
            shutil.copyfile(cache / name, output / name)
    for path in cache.glob('hidden-*.png'):
        shutil.copyfile(path, output / path.name)


def finish_destination_probe(device, output):
    """Advance the probe through its hidden-destination phases and return its successful result."""
    cache = Path(simctl('get_app_container', device, BUNDLE, 'data')) / 'Library/Caches'
    output.mkdir(parents=True, exist_ok=True)
    original_appearance = simctl('ui', device, 'appearance').lower()
    if original_appearance not in ('light', 'dark'):
        raise ValueError('Cannot preserve simulator appearance: ' + original_appearance)
    try:
        simctl('launch', device, BUNDLE)
        for phase in HIDDEN_PHASES:
            wait_for_phase(cache, phase)
            if phase == 'hidden-dark':
                simctl('ui', device, 'appearance', 'dark')
                time.sleep(.5)
            (cache / 'destination-command').write_text('next')
            time.sleep(.3)
        return read_result(cache)
    finally:
        copy_evidence(cache, output)
        simctl('ui', device, 'appearance', original_appearance)


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(finish_destination_probe(args.device, args.output), indent=2))


if __name__ == '__main__':
    main()
