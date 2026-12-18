"""Check native navigation with a disposable Android or iOS test-mode app.

Run from mobile_build with the current test app installed on an owned emulator
or simulator. The Android probe restores size and density after the check.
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
import os
import shlex
import shutil
from pathlib import Path
import subprocess
from tempfile import mkdtemp
import time

# This file is also run by path, so it imports nothing from the repository.

BUNDLE = 'io.github.ispaure.logisticsmobile'
PROBE = 'cache/navigation-foundation-probe'
WORKSPACE_PROBE = 'cache/workspace-navigation-probe'
SECOND_DOCUMENT_TEXT = 'Independent B workspace draft'
TABLET_PORTRAIT_SIZE = '1860x2480'
TABLET_LANDSCAPE_SIZE = '2480x1860'


class NavigationProbe:
    """Numbered control commands answered by the probe's ``probe.json`` state, plus recorded cases."""

    # Subclasses name the errors of a partly written state file and their timeout message prefix.
    UNREADABLE_STATE = ()
    TIMEOUT_MESSAGE = ''

    def __init__(self, output, *, workspace):
        self.output = output
        self.workspace = workspace
        self.sequence = 0
        self.checks = []

    def read_state(self):
        """Return the probe's current state; raise one of ``UNREADABLE_STATE`` while it is unreadable."""
        raise NotImplementedError

    def write_control(self, payload):
        """Atomically replace the probe's ``control.json`` with ``payload``."""
        raise NotImplementedError

    def capture_screenshot(self, path):
        """Save a screenshot of the device at ``path``."""
        raise NotImplementedError

    def wait(self, predicate, timeout=30):
        """Return the first readable state that satisfies ``predicate``."""
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            try:
                last = self.read_state()
            except self.UNREADABLE_STATE:
                pass
            if last and predicate(last):
                return last
            time.sleep(.2)
        raise RuntimeError(self.TIMEOUT_MESSAGE + repr(last))

    def send(self, action, **values):
        """Send the next numbered command and return the state that acknowledges it."""
        self.sequence += 1
        sequence = self.sequence
        self.write_control(json.dumps(dict(sequence=sequence, action=action, **values)))
        return self.wait(lambda state: state['sequence'] == sequence)

    def record(self, name, state):
        """Record a passed case with its state and screenshot."""
        self.checks.append(dict(case=name, state=state))
        self.capture_screenshot(self.output / (name + '.png'))
        print('NAVIGATION_LIFECYCLE_CASE=' + name, flush=True)


class AndroidNavigationProbe(NavigationProbe):
    """The navigation probe in the main app on an emulator, driven through ``adb``."""

    UNREADABLE_STATE = (ValueError, UnicodeError)
    TIMEOUT_MESSAGE = 'Native lifecycle condition timed out; last state: '

    def __init__(self, adb, device, output, *, workspace):
        super().__init__(output, workspace=workspace)
        self.prefix = [str(adb), '-s', device]
        self.probe = WORKSPACE_PROBE if workspace else PROBE

    def adb(self, *arguments, data=None, check=True):
        """Run ``adb -s DEVICE ARGUMENTS...`` with captured output."""
        return subprocess.run([*self.prefix, *arguments], input=data, capture_output=True, check=check, timeout=30)

    def read_state(self):
        result = self.adb('exec-out', 'run-as', BUNDLE, 'cat', self.probe + '/probe.json', check=False)
        return json.loads(result.stdout)

    def write_control(self, payload):
        # Fixed fixture path; stdin carries data rather than shell interpolation.
        script = 'cat > ' + self.probe + '/control.tmp && mv ' + self.probe + '/control.tmp ' + self.probe + '/control.json'
        self.adb('shell', 'run-as', BUNDLE, 'sh', '-c', "'" + script + "'", data=payload.encode())

    def capture_screenshot(self, path):
        path.write_bytes(self.adb('exec-out', 'screencap', '-p').stdout)

    def launch(self):
        """Start the app with the navigation or workspace hold enabled."""
        hold = 'LOGISTICS_WORKSPACE_HOLD' if self.workspace else 'LOGISTICS_NAVIGATION_HOLD'
        self.adb('shell', 'am', 'start', '-n', BUNDLE + '/org.beeware.android.MainActivity',
                 '--es', 'org.beeware.ENVIRON', shlex.quote(json.dumps({hold: '1'})))

    def stop_app(self, check=True):
        """Force-stop the app."""
        self.adb('shell', 'am', 'force-stop', BUNDLE, check=check)

    def set_display(self, size, density):
        """Override the emulator display size and density."""
        self.adb('shell', 'wm', 'size', size)
        self.adb('shell', 'wm', 'density', density)

    def reset_display(self, check=True):
        """Restore the emulator's own display size and density."""
        self.adb('shell', 'wm', 'size', 'reset', check=check)
        self.adb('shell', 'wm', 'density', 'reset', check=check)

    def start_fresh(self):
        """Stop the app, delete the probe fixture, restore the display and launch."""
        self.stop_app()
        self.adb('shell', 'run-as', BUNDLE, 'rm', '-rf', self.probe)
        self.reset_display()
        self.launch()


class AppleNavigationProbe(NavigationProbe):
    """The navigation probe in the main app on a simulator, driven through ``simctl``."""

    UNREADABLE_STATE = (OSError, ValueError)
    TIMEOUT_MESSAGE = 'Native Apple geometry condition timed out: '

    def __init__(self, device, output, *, workspace):
        super().__init__(output, workspace=workspace)
        self.device = device
        data_root = Path(self.simctl('get_app_container', device, BUNDLE, 'data').stdout.decode().strip())
        self.root = data_root / ('Library/Caches/workspace-navigation-probe' if workspace
                                 else 'Library/Caches/navigation-foundation-probe')
        if self.root.exists():
            shutil.rmtree(self.root)  # Only this explicitly isolated test fixture.

    @staticmethod
    def simctl(*arguments, env=None):
        """Run ``xcrun simctl ARGUMENTS...`` with captured output, failing on errors."""
        return subprocess.run(['xcrun', 'simctl', *arguments], env=env, capture_output=True, check=True, timeout=30)

    def read_state(self):
        return json.loads((self.root / 'probe.json').read_text())

    def write_control(self, payload):
        temporary = self.root / 'control.tmp'
        temporary.write_text(payload)
        temporary.replace(self.root / 'control.json')

    def capture_screenshot(self, path):
        self.simctl('io', self.device, 'screenshot', str(path.resolve()))

    def launch(self):
        """Relaunch the app with the navigation or workspace hold enabled."""
        hold = 'SIMCTL_CHILD_LOGISTICS_WORKSPACE_HOLD' if self.workspace else 'SIMCTL_CHILD_LOGISTICS_NAVIGATION_HOLD'
        self.simctl('launch', '--terminate-running-process', self.device, BUNDLE, env=dict(os.environ, **{hold: '1'}))


def open_second_document(probe, draft):
    """Create an independent second document, reactivate ``draft`` and record both."""
    second = probe.send('create', name='Second.md', text=SECOND_DOCUMENT_TEXT)
    changed = probe.send('activate', resource=draft['document_id'])
    assert len(changed['documents']) == 2
    assert changed['documents'][second['document_id']] == SECOND_DOCUMENT_TEXT
    probe.record('two_documents', changed)
    return changed


def save_report(output, suite, checks, **details):
    """Write and return the passing ``result.json`` for ``suite``."""
    source = json.loads(Path('payload/source.json').read_text())
    report = dict(schema=1, suite=suite, success=True, source=source, **details, checks=checks)
    (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def check_android_keyboard_insets(probe, initial):
    """Focus the editor, require it above the keyboard, then require the insets to clear on blur."""
    probe.send('focus')
    keyboard = probe.wait(lambda state: state['content_height'] < initial['content_height'] - 100)
    assert keyboard['editor_bottom'] <= keyboard['visible_bottom']
    probe.record('keyboard_insets', keyboard)
    probe.send('blur')
    probe.wait(lambda state: state['keyboard_inset'] == 0
               and state['content_height'] > keyboard['content_height'] + 100)


def check_android_tablet_layouts(probe, changed):
    """Switch to tablet portrait and landscape sizes and require the rail with the same draft."""
    probe.set_display(TABLET_PORTRAIT_SIZE, '300')
    tablet = probe.wait(lambda state: state['width'] >= 600 and state['mode'] == 'rail')
    if probe.workspace:
        tablet = probe.wait(lambda state: state['workspace']['layout'] == 'list-detail')
    assert tablet['text'] == changed['text']
    probe.record('android15_tablet', tablet)
    probe.adb('shell', 'wm', 'size', TABLET_LANDSCAPE_SIZE)
    rotated = probe.wait(lambda state: state['width'] > state['height'] and state['mode'] == 'rail')
    probe.record('tablet_landscape', rotated)


def check_android_activity_recreation(probe, changed):
    """Recreate the Activity in the same process and require the draft to survive."""
    before = probe.wait(lambda state: state['width'] > state['height'] and state['mode'] == 'rail')
    probe.send('recreate')
    recreated = probe.wait(lambda state: state['boots'] > before['boots']
                           and state['activity'] != before['activity'] and state['pid'] == before['pid']
                           and state['width'] > 0 and state['height'] > 0 and state['mode'] == 'rail')
    assert recreated['pid'] == before['pid'] and recreated['activity'] != before['activity']
    assert recreated['text'] == changed['text'] and recreated['document_id'] == changed['document_id']
    probe.record('activity_recreation', recreated)
    return recreated


def check_android_process_restoration(probe, changed, recreated):
    """Kill and relaunch the process and require the saved draft (and workspace) to return."""
    probe.stop_app()
    probe.launch()
    restored = probe.wait(lambda state: state['boots'] > recreated['boots'] and state['pid'] != recreated['pid']
                          and state['width'] > 0 and state['height'] > 0)
    assert restored['pid'] != recreated['pid'] and restored['text'] == changed['text']
    if probe.workspace:
        assert restored['documents'] == changed['documents']
    probe.record('process_restoration', restored)


def exercise_android_navigation(adb, device, output, *, workspace=False):
    """Run the Android navigation lifecycle matrix and return its saved report."""
    output.mkdir(parents=True, exist_ok=True)
    probe = AndroidNavigationProbe(adb, device, output, workspace=workspace)
    try:
        probe.start_fresh()
        initial = probe.wait(lambda state: state['width'] > 0 and 0 < state['content_height'] <= state['height'] - 48)
        probe.record('phone', initial)
        changed = probe.send('edit', text='Durable native navigation draft')
        assert changed['recovered_text'] == changed['text']
        if workspace:
            changed = open_second_document(probe, changed)
        probe.record('draft', probe.send('select', destination='documents'))
        check_android_keyboard_insets(probe, initial)
        probe.record('settings', probe.send('select', destination='settings'))
        probe.send('select', destination='documents')
        check_android_tablet_layouts(probe, changed)
        recreated = check_android_activity_recreation(probe, changed)
        check_android_process_restoration(probe, changed, recreated)
        probe.reset_display()
        probe.record('return_to_phone', probe.wait(lambda state: state['width'] < 600 and state['mode'] == 'bottom'))
        return save_report(output, 'navigation-lifecycle-matrix', probe.checks, physical_boox_tested=False)
    finally:
        probe.reset_display(check=False)
        probe.stop_app(check=False)


def check_apple_rotation(probe, changed):
    """Rotate to portrait and landscape and require the same draft in both."""
    probe.send('rotate', orientation='portrait')
    portrait = probe.wait(lambda state: state['height'] > state['width'])
    assert portrait['text'] == changed['text']
    probe.record('portrait', portrait)
    probe.send('rotate', orientation='landscape')
    landscape = probe.wait(lambda state: state['width'] > state['height'])
    assert landscape['text'] == changed['text']
    probe.record('landscape', landscape)


def check_apple_background_resume(probe, changed):
    """Open Settings, return to the app and require the documents destination and draft."""
    probe.simctl('launch', probe.device, 'com.apple.Preferences')
    probe.simctl('launch', probe.device, BUNDLE)
    resumed = probe.wait(lambda state: state['destination'] == 'documents' and state['application_active'])
    assert resumed['text'] == changed['text']
    probe.record('background_resume', resumed)


def check_apple_process_restoration(probe, initial, changed):
    """Terminate and relaunch the app and require the saved draft (and workspace) in a new process."""
    probe.simctl('terminate', probe.device, BUNDLE)
    probe.launch()
    restored = probe.wait(lambda state: state['pid'] != initial['pid'])
    assert restored['text'] == changed['text'] and restored['document_id'] == changed['document_id']
    if probe.workspace:
        assert restored['documents'] == changed['documents']
    probe.record('process_restoration', restored)


def exercise_apple_navigation(device, output, *, workspace=False):
    """Run the Apple navigation lifecycle matrix and return its saved report."""
    output.mkdir(parents=True, exist_ok=True)
    probe = AppleNavigationProbe(device, output, workspace=workspace)
    try:
        probe.launch()
        initial = probe.wait(lambda state: state['width'] > 0)
        probe.record('initial', initial)
        changed = probe.send('edit', text='Durable Apple navigation draft')
        if workspace:
            changed = open_second_document(probe, changed)
        probe.send('select', destination='documents')
        check_apple_rotation(probe, changed)
        check_apple_background_resume(probe, changed)
        check_apple_process_restoration(probe, initial, changed)
        return save_report(output, 'navigation-apple-lifecycle-matrix', probe.checks)
    finally:
        probe.simctl('terminate', device, BUNDLE)


def main(argv=None):
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', type=Path, default=Path(os.environ.get('ANDROID_HOME', '')) / 'platform-tools/adb')
    parser.add_argument('--device', required=True)
    parser.add_argument('--ios', action='store_true', help='Exercise an installed Apple test-mode app')
    parser.add_argument('--workspace', action='store_true', help='Exercise the actual two-document workspace instead of the foundation fixture')
    parser.add_argument('--output', type=Path,
                        help='Report directory (default: a fresh directory under tmp/evidence/navigation)')
    args = parser.parse_args(argv)
    output = args.output
    if output is None:
        reports = Path(__file__).resolve().parents[3] / 'tmp/evidence/navigation'
        reports.mkdir(parents=True, exist_ok=True)
        platform = 'ios' if args.ios else 'android'
        probe = 'workspace' if args.workspace else 'lifecycle'
        output = Path(mkdtemp(prefix=f'{platform}-{probe}-', dir=reports))
    print(f'Navigation reports: {output.resolve()}', flush=True)
    if args.ios:
        exercise_apple_navigation(args.device, output, workspace=args.workspace)
    else:
        exercise_android_navigation(args.adb, args.device, output, workspace=args.workspace)


if __name__ == '__main__':
    main()
