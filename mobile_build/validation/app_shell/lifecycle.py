"""Drive the isolated native_lifecycle_probe entry point on installed test apps.

The fixed test bundle is deliberately different from the main Logistics app.
Build/stage current commonUtils plus the probe before running this driver.
"""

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

BUNDLE = 'io.github.ispaure.logisticsnativelifecycle'
RESULT_FILE = 'native-lifecycle.json'
CONTINUE_FILE = 'native-lifecycle-continue'
PHASE_FILE = 'native-lifecycle-phase.json'
# Tells the probe that this driver, not the probe itself, backgrounds and resumes it.
EXTERNAL_MARKER = 'native-lifecycle-external'
PROBE_PHASES = ('navigation', 'canvas', 'speech')
# Tablet sizes forced during the Android navigation phase, with the expected destination layout.
ANDROID_TABLET_LAYOUTS = (('1860x2480', 'rail'), ('2480x1860', 'rail'))


def open_lifecycle_app(platform, device, adb):
    """Return the stopped lifecycle QA app with its previous probe reports removed."""
    if platform == 'android':
        if not device.startswith('emulator-'):
            raise ValueError('This driver requires a dedicated Android emulator')
        app = EmulatorQaApp(adb, device, BUNDLE)
        app.stop()
    else:
        app = SimulatorQaApp(device, BUNDLE)
        app.cache.mkdir(parents=True, exist_ok=True)
        app.stop()
    app.remove_cache(RESULT_FILE, CONTINUE_FILE, PHASE_FILE)
    return app


class LifecycleValidation:
    """Background and resume each probe phase, then check the probe's final report."""

    def __init__(self, app, output):
        self.app = app
        self.platform = app.platform
        self.output = output
        self.expected_run_id = None
        self.checks = []

    def save_report(self, report):
        """Write the probe report as ``<platform>-lifecycle.json`` evidence."""
        (self.output / (self.platform + '-lifecycle.json')).write_text(json.dumps(report, indent=2) + '\n')

    def wait_for(self, filename, predicate, timeout=45):
        """Return the first readable state in ``filename`` that satisfies ``predicate``."""
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                last = json.loads(self.app.read_cache(filename))
            except (ValueError, UnicodeError):
                pass
            if last and self.expected_run_id is not None and last.get('run_id') != self.expected_run_id:
                raise AssertionError('Native probe instance was replaced during validation')
            if last and predicate(last):
                return last
            # Report an earlier case failure instead of timing out at its checkpoint.
            if filename != RESULT_FILE:
                self.fail_if_probe_finished()
            time.sleep(.2)
        raise TimeoutError(f'{filename}: last native state {last!r}')

    def fail_if_probe_finished(self):
        """Save and raise a final report that appeared before the awaited checkpoint."""
        try:
            finished = json.loads(self.app.read_cache(RESULT_FILE))
        except (ValueError, UnicodeError):
            return
        self.save_report(finished)
        raise AssertionError(f'Probe finished before checkpoint: {finished}')

    def wait_for_phase(self, predicate):
        """Wait for a phase checkpoint state that satisfies ``predicate``."""
        return self.wait_for(PHASE_FILE, predicate)

    def send_to_background(self):
        """Bring another app forward so the QA app is backgrounded but keeps its process."""
        if self.platform == 'android':
            self.app.command('shell', 'input', 'keyevent', 'KEYCODE_HOME')
        else:
            self.app.command('launch', self.app.device, 'com.apple.mobilesafari')

    def exercise_phase(self, name):
        """Background and resume the probe at phase ``name`` and require the same process."""
        phase = self.wait_for_phase(lambda state: state['name'] == name)
        if self.expected_run_id is None:
            self.expected_run_id = phase['run_id']
        self.send_to_background()
        time.sleep(1)
        suspended = self.wait_for_phase(lambda state: state['name'] == name)
        self.app.launch()
        resumed = self.wait_for_phase(lambda state: state['name'] == name
                                      and state['tick'] > suspended['tick'])
        assert resumed['pid'] == phase['pid'], 'Background/resume replaced the process'
        if self.platform == 'android' and name == 'navigation':
            self.check_android_tablet_layouts()
        self.checks.append(dict(case=name + '-resume', phase=resumed))
        self.app.write_cache(CONTINUE_FILE, name)

    def check_android_tablet_layouts(self):
        """Force tablet sizes, require the rail layout, then return to the phone's bottom bar."""
        for size, mode in ANDROID_TABLET_LAYOUTS:
            self.app.command('shell', 'wm', 'size', size)
            self.app.command('shell', 'wm', 'density', '300')
            state = self.wait_for_phase(lambda value: value['state']['mode'] == mode
                                        and value['state']['width'] >= 600
                                        and (size != '2480x1860' or value['state']['width'] > value['state']['height']))
            self.checks.append(dict(case=size, phase=state))
        self.app.command('shell', 'wm', 'size', 'reset')
        self.app.command('shell', 'wm', 'density', 'reset')
        self.wait_for_phase(lambda value: value['state']['mode'] == 'bottom')

    def collect_result(self):
        """Save the probe's final report with the external checks, then require it to pass."""
        result = self.wait_for(RESULT_FILE, lambda value: True)
        events = result['visibility_events']
        result['external_checks'] = self.checks
        result['external_passed'] = events.count('hide') >= 3 and events.count('show') >= 4
        result['passed'] = result['passed'] and result['external_passed']
        self.save_report(result)
        assert result['passed'], result['cases']
        assert events.count('hide') >= 3, 'Native background events were not observed'
        assert events.count('show') >= 4, 'Native foreground events were not observed'
        return result

    def restore_device(self):
        """Undo display overrides and remove the external-driver marker, ignoring failures on Android."""
        if self.platform == 'android':
            self.app.command('shell', 'wm', 'size', 'reset', check=False)
            self.app.command('shell', 'wm', 'density', 'reset', check=False)
            self.app.remove_cache(EXTERNAL_MARKER, check=False)
        else:
            self.app.remove_cache(EXTERNAL_MARKER)


def validate(platform, device, output, adb='adb'):
    """Run the lifecycle probe through every phase and return its saved, passing report."""
    output.mkdir(parents=True, exist_ok=True)
    validation = LifecycleValidation(open_lifecycle_app(platform, device, adb), output)
    validation.app.write_cache(EXTERNAL_MARKER, '1')
    try:
        validation.app.launch()
        for name in PROBE_PHASES:
            validation.exercise_phase(name)
        return validation.collect_result()
    finally:
        validation.restore_device()


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('android', 'ios'))
    parser.add_argument('--device', required=True, help='Dedicated simulator UUID or ADB serial')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--adb', default=shutil.which('adb') or 'adb')
    args = parser.parse_args()
    result = validate(args.platform, args.device, args.output, args.adb)
    print(json.dumps(dict(platform=args.platform, passed=result['passed'], cases=len(result['cases']))))


if __name__ == '__main__':
    main()
