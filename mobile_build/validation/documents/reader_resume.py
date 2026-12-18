"""Drive the disposable reader resume probe on an explicitly selected emulator."""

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
import subprocess
import time

BUNDLE = 'io.github.ispaure.logisticsreaderresumeqa'
MAIN_ACTIVITY = BUNDLE + '/org.beeware.android.MainActivity'
RESULT = 'cache/reader-resume-result.json'
KEYCODE_HOME = '3'
KEYCODE_SLEEP = '223'
KEYCODE_WAKEUP = '224'
# Each case's trim level is this base plus the case sequence number.
TRIM_LEVEL_BASE = 80


def emulator_adb(adb, device):
    """Return a runner for adb commands on ``device`` (captured output, 30 second timeout)."""
    def run_adb(*args, check=True):
        return subprocess.run([str(adb), '-s', device, *args], capture_output=True,
                              check=check, timeout=30)
    return run_adb


def wake_and_resume_reader(run_adb):
    """Wake the screen, dismiss the keyguard and bring the reader activity to the front."""
    run_adb('shell', 'input', 'keyevent', KEYCODE_WAKEUP)
    run_adb('shell', 'wm', 'dismiss-keyguard')
    run_adb('shell', 'am', 'start', '-W', '-n', MAIN_ACTIVITY)


def read_probe_state(run_adb):
    """Return the probe's current JSON state, or None while it is missing or partial."""
    response = run_adb('exec-out', 'run-as', BUNDLE, 'cat', RESULT, check=False)
    if response.returncode:
        return None
    try:
        return json.loads(response.stdout)
    except ValueError:
        return None


def send_background_trim(run_adb, sequence):
    """Deliver a real onTrimMemory callback for this case, retrying while the activity still pauses."""
    # ActivityManager rejects equal/lower levels for the same live
    # process. Increasing background levels ensure every case gets
    # a real onTrimMemory callback instead of relying on deduped UI_HIDDEN.
    trim_deadline = time.monotonic() + 12
    while True:
        trim = run_adb('shell', 'am', 'send-trim-memory', BUNDLE, str(TRIM_LEVEL_BASE + sequence), check=False)
        if not trim.returncode:
            return
        message = trim.stderr.decode(errors='replace')
        if ('background trim level on a foreground process' not in message
                or time.monotonic() >= trim_deadline):
            raise RuntimeError('Emulator trim command failed: ' + message)
        # Activity pause precedes onStop/process-state bookkeeping.
        time.sleep(.2)


def sleep_trim_and_resume(run_adb, sequence):
    """Send the reader home, turn the screen off, trim memory, then wake and resume it."""
    # Put the activity in the background before injecting a background
    # trim: Android treats a screen-off top activity as foreground.
    run_adb('shell', 'input', 'keyevent', KEYCODE_HOME)
    time.sleep(.5)
    run_adb('shell', 'input', 'keyevent', KEYCODE_SLEEP)
    time.sleep(1)
    send_background_trim(run_adb, sequence)
    time.sleep(1)
    wake_and_resume_reader(run_adb)


def collect_diagnostics(run_adb, output):
    """Keep the probe screenshots, a final screen capture and logcat, and leave the screen awake."""
    screenshots = run_adb('exec-out', 'run-as', BUNDLE, 'tar', '-cf', '-', 'cache/reader-resume-evidence', check=False)
    (output / 'screenshots.tar').write_bytes(screenshots.stdout)
    (output / 'screen.png').write_bytes(run_adb('exec-out', 'screencap', '-p').stdout)
    (output / 'logcat.txt').write_bytes(run_adb('logcat', '-d', '-t', '1500').stdout)
    run_adb('shell', 'input', 'keyevent', KEYCODE_WAKEUP, check=False)
    run_adb('shell', 'wm', 'dismiss-keyguard', check=False)


def run_reader_resume_probe(adb, device, output):
    """Drive every sleep/trim/resume case on an explicit emulator; return the probe's success."""
    if not device.startswith('emulator-'):
        raise ValueError('This synthetic sleep/trim driver requires an explicit Android emulator.')
    output.mkdir(parents=True, exist_ok=True)
    run_adb = emulator_adb(adb, device)
    run_adb('shell', 'am', 'force-stop', BUNDLE)
    run_adb('shell', 'run-as', BUNDLE, 'rm', '-f', RESULT)
    wake_and_resume_reader(run_adb)
    (output / 'driver.json').write_text(json.dumps(dict(device=device,
        lifecycle='HOME, screen off, native trim, screen on, resume existing activity',
        injected_trim_levels='80 + case sequence; native callback delivery required'), indent=2) + '\n')
    handled_sequences, last_phase = set(), None
    try:
        started = time.monotonic()
        deadline = started + 600
        while time.monotonic() < deadline:
            state = read_probe_state(run_adb)
            if state is None:
                time.sleep(.2)
                continue
            (output / 'result.json').write_text(json.dumps(state, indent=2) + '\n')
            phase = state.get('phase'), state.get('case')
            if phase != last_phase:
                print(f'{time.monotonic() - started:.1f}s {phase}', flush=True)
                last_phase = phase
            if state.get('phase') == 'complete':
                return bool(state.get('success'))
            sequence = state.get('sequence', 0)
            if state.get('phase') == 'await_sleep' and sequence not in handled_sequences:
                handled_sequences.add(sequence)
                sleep_trim_and_resume(run_adb, sequence)
            time.sleep(.2)
        raise TimeoutError('Reader resume probe timed out; see collected emulator diagnostics.')
    finally:
        collect_diagnostics(run_adb, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', type=Path, required=True)
    parser.add_argument('--device', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if run_reader_resume_probe(args.adb, args.device, args.output) else 1)


if __name__ == '__main__':
    main()
