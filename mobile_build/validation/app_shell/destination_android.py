"""Native taps/checkpoints for the separately installed disposable Destination QA app."""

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
import re
import subprocess
import time
from xml.etree import ElementTree

PACKAGE = 'io.github.ispaure.logisticsdestinationqa'
UI_DUMP = '/sdcard/destination-ui.xml'
KEYCODE_BACK = '4'
HIDDEN_PHASES = ('hidden-light', 'hidden-tiles', 'hidden-dark')
# Screenshots the probe saves of each hidden destination, copied as evidence.
PROBE_SCREENSHOTS = ('light', 'tiles', 'dark', 'search')


class DestinationQaDevice:
    """The Destination QA app on one ADB device, with its evidence folder."""

    def __init__(self, serial, output):
        self.serial = serial
        self.output = output

    def adb(self, *arguments, check=True):
        """Run ``adb -s SERIAL ARGUMENTS...`` with captured output."""
        return subprocess.run(['adb', '-s', self.serial, *arguments], check=check, capture_output=True, timeout=20)

    def read_cache(self, name):
        """Return the raw bytes of a file in the QA app's cache."""
        return self.adb('shell', 'run-as', PACKAGE, 'cat', 'cache/' + name).stdout

    def state(self):
        """Return the probe's current ``destination-state.json``."""
        return json.loads(self.read_cache('destination-state.json'))

    def ui_nodes(self):
        """Dump the UI hierarchy, save it as evidence and return its nodes."""
        self.adb('shell', 'uiautomator', 'dump', UI_DUMP)
        hierarchy = self.adb('shell', 'cat', UI_DUMP).stdout
        (self.output / 'android-ui.xml').write_bytes(hierarchy)
        return list(ElementTree.fromstring(hierarchy).iter('node'))

    def tap(self, label=None, kind=None, contains=None):
        """Tap the centre of the first enabled node matching the label, class suffix and text."""
        for node in self.ui_nodes():
            if label is not None and label not in (node.get('text'), node.get('content-desc')):
                continue
            if kind is not None and not node.get('class', '').endswith(kind):
                continue
            if contains is not None and contains not in node.get('text', ''):
                continue
            if node.get('enabled') != 'true':
                continue
            left, top, right, bottom = map(int, re.findall(r'\d+', node.get('bounds')))
            print('Tap', label or kind, flush=True)
            self.adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
            return
        raise RuntimeError('Control absent ' + str(label))

    def key(self, keycode):
        """Send one key event."""
        self.adb('shell', 'input', 'keyevent', keycode)

    def type_text(self, text):
        """Type ``text`` (``%s`` is a space for ``input text``)."""
        self.adb('shell', 'input', 'text', text)

    def wait_for_phase(self, phase):
        """Wait about ten seconds for ``phase``; fail if the probe completes first."""
        for _ in range(100):
            state = self.state()
            if state['phase'] == phase:
                return
            if state['phase'] == 'complete':
                raise RuntimeError(state)
            time.sleep(.1)
        raise RuntimeError(self.state())

    def wait_until_ready(self):
        """Return the first readable probe state."""
        for _ in range(100):
            try:
                return self.state()
            except (subprocess.CalledProcessError, json.JSONDecodeError):
                time.sleep(.2)
        raise RuntimeError('QA app did not become ready')


def save_through_picker(device):
    """Create a folder and save a renamed copy there, then move it from the same picker."""
    # A fresh launch starts with the untouched picker.
    device.tap('New folder', kind='Button')
    time.sleep(.6)
    device.tap('New folder name', kind='EditText')
    device.type_text('Native%sfolder')
    device.key(KEYCODE_BACK)
    device.tap('Create', kind='Button')
    time.sleep(.4)
    device.tap('Source.md', kind='EditText')
    device.key('KEYCODE_MOVE_END')
    for _ in range(9):
        device.key('KEYCODE_DEL')
    device.type_text('Native%ssaved')
    device.key(KEYCODE_BACK)
    device.tap('Save here', kind='Button')
    device.wait_for_phase('move-ui')
    device.tap('Move here', kind='Button')


def capture_hidden_phases(device):
    """Screenshot each hidden-destination phase (switching to night mode for the last) and advance it."""
    for phase in HIDDEN_PHASES:
        device.wait_for_phase(phase)
        if phase == 'hidden-dark':
            device.adb('shell', 'cmd', 'uimode', 'night', 'yes')
            time.sleep(.5)
        (device.output / ('android-' + phase + '.png')).write_bytes(device.adb('exec-out', 'screencap', '-p').stdout)
        device.adb('shell', 'run-as', PACKAGE, 'touch', 'cache/destination-command')


def collect_result(device):
    """Wait briefly for completion, then save the probe result and its screenshots; return the result."""
    for _ in range(100):
        if device.state()['phase'] == 'complete':
            break
        time.sleep(.1)
    result = json.loads(device.read_cache('destination-result.json'))
    (device.output / 'android-result.json').write_text(json.dumps(result, indent=2))
    for screenshot in PROBE_SCREENSHOTS:
        hidden = device.adb('exec-out', 'run-as', PACKAGE, 'cat', 'cache/hidden-' + screenshot + '.png').stdout
        (device.output / ('android-hidden-' + screenshot + '.png')).write_bytes(hidden)
    return result


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    device = DestinationQaDevice(args.serial, args.output)
    current = device.wait_until_ready()
    print(current, flush=True)
    if current['phase'] == 'save-ui':
        save_through_picker(device)
    capture_hidden_phases(device)
    result = collect_result(device)
    print(result, flush=True)
    device.adb('shell', 'cmd', 'uimode', 'night', 'no')
    assert result['success']


if __name__ == '__main__':
    main()
