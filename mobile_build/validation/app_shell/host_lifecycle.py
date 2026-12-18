"""Run an installed, isolated full-host IME/scene/Activity probe, then remove it."""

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
import time

from mobile_build.validation.app_shell.qa_app import EmulatorQaApp, SimulatorQaApp

BUNDLE = 'io.github.ispaure.logisticslifecyclecontinuation'
RESULT = 'native-host-lifecycle.json'
PYTHON_STDERR = 'native-host-python-stderr.log'
FILES = (RESULT, 'native-host-lifecycle-phase.json', 'native-host-lifecycle-progress.json',
         'native-host-lifecycle-history.json', 'logistics-native-ui-fault.log', PYTHON_STDERR)
# Android setting that keeps the soft keyboard visible while the emulator has a hardware keyboard.
HARD_KEYBOARD_IME = ('secure', 'show_ime_with_hard_keyboard')
CALLBACK_ERROR_MARKERS = (b'Error in handler:', b'Traceback (most recent call last)',
                          b'Task exception was never retrieved')


def require_clean_callbacks(errors):
    """Fail when Python stderr shows a swallowed native callback error."""
    assert not any(marker in errors for marker in CALLBACK_ERROR_MARKERS), 'Native Python callback errors; see platform stderr log'


def launch_host_probe(app, output):
    """Remove stale reports and start the probe, showing the IME and capturing iOS output."""
    app.remove_cache(*FILES)
    if app.platform == 'android':
        app.command('shell', 'settings', 'put', *HARD_KEYBOARD_IME, '1')
        app.launch()
    else:
        app.launch('--stdout=' + str(output.resolve() / 'ios-stdout.log'),
                   '--stderr=' + str(output.resolve() / 'ios-stderr.log'))


def wait_for_host_report(app, timeout):
    """Return the probe's parsed result once it is readable."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return json.loads(app.read_cache(RESULT))
        except (ValueError, UnicodeError):
            time.sleep(.5)
    raise TimeoutError('Native host lifecycle timed out; see saved phase and fault diagnostics')


def require_four_activity_owners(report):
    """Require four boots, each owned by a distinct Activity and probe run that retired its predecessor."""
    runs = report['activity_runs']
    assert report['boots'] == 4 and len(runs) == 4
    assert len({item['activity'] for item in runs}) == 4
    assert len({item['run_id'] for item in runs}) == 4
    assert all(item['retired_previous'] for item in runs[1:])
    assert len(runs[0]['landscape_ime']) == 3


def require_accepted_report(app, report, output):
    """Check the native report and both Python stderr channels for the platform."""
    assert report['success'], report.get('error', report)
    assert len(report['ime']) == 3
    errors = app.read_cache(PYTHON_STDERR)
    assert b'NATIVE_HOST_STDERR_CAPTURE=started' in errors, 'Python stderr capture was not installed'
    require_clean_callbacks(errors)
    if app.platform == 'ios':
        assert len(report['windows']) == 3
    else:
        require_four_activity_owners(report)
        errors = app.command('logcat', '-d', '--pid=' + str(report['pid']), '-s', 'python.stderr:W').stdout
        (output / 'android-python-stderr.log').write_bytes(errors)
        require_clean_callbacks(errors)


def save_host_evidence(app, output, accepted):
    """Write the acceptance verdict and copy every probe report that exists."""
    (output / 'host-validation.json').write_text(json.dumps(dict(accepted=accepted, platform=app.platform)) + '\n')
    for name in FILES:
        contents = app.read_cache(name)
        if contents:
            (output / name).write_bytes(contents)


def restore_hard_keyboard_ime(app, original):
    """Restore the Android keyboard setting, deleting it when it was originally unset."""
    if original == 'null':
        app.command('shell', 'settings', 'delete', *HARD_KEYBOARD_IME)
    else:
        app.command('shell', 'settings', 'put', *HARD_KEYBOARD_IME, original)


def validate(platform, device, output, *, adb='adb', timeout=180):
    """Run the host lifecycle probe, save its evidence, restore settings and uninstall the QA app."""
    if platform not in ('android', 'ios'):
        raise ValueError('Choose android or ios')
    if platform == 'android' and not device.startswith('emulator-'):
        raise ValueError('Use a dedicated Android emulator')
    output.mkdir(parents=True, exist_ok=True)
    original_keyboard = None
    if platform == 'android':
        app = EmulatorQaApp(adb, device, BUNDLE)
        original_keyboard = app.command('shell', 'settings', 'get', *HARD_KEYBOARD_IME).stdout.decode().strip()
    else:
        app = SimulatorQaApp(device, BUNDLE)
    app.stop()
    accepted = False
    try:
        launch_host_probe(app, output)
        report = wait_for_host_report(app, timeout)
        require_accepted_report(app, report, output)
        accepted = True
        return report
    finally:
        # Preserve failure evidence too, before deleting this QA package.
        try:
            save_host_evidence(app, output, accepted)
        finally:
            try:
                if platform == 'android':
                    restore_hard_keyboard_ime(app, original_keyboard)
            finally:
                app.uninstall()


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('android', 'ios'))
    parser.add_argument('--device', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--adb', default=shutil.which('adb') or 'adb')
    args = parser.parse_args()
    report = validate(args.platform, args.device, args.output, adb=args.adb)
    print(json.dumps(dict(success=report['success'], checks=report['checks'])))


if __name__ == '__main__':
    main()
