"""Drive the File Browser with native touch on a disposable Android emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import subprocess
import time

BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
REQUEST = 'cache/file-drag-android-request.json'
GESTURES = ('drag', 'menu', 'tap')
KEYCODE_BACK = '4'


def checked_point(value):
    """Return ``value`` if it is a non-negative ``[x, y]`` integer touch point."""
    if not isinstance(value, list) or len(value) != 2 or any(type(n) is not int or n < 0 for n in value):
        raise ValueError('Expected a synthetic touch point on the Android emulator.')
    return value


def pending_gesture(adb):
    """Return the probe's gesture request, or None when none is waiting."""
    probe = subprocess.run([*adb, 'shell', '-T', 'run-as', BUNDLE, 'cat', REQUEST],
                           capture_output=True, timeout=10)
    if probe.returncode or not probe.stdout.strip():
        return None
    return json.loads(probe.stdout)


def hold_until_menu_opens(adb):
    """Keep the finger down past the long-press delay and require the held tile menu."""
    time.sleep(1.15)
    pending = subprocess.run([*adb, 'shell', 'run-as', BUNDLE, 'test', '-f',
                              'cache/file-drag-held-menu.txt'], timeout=10)
    assert pending.returncode == 0, 'The tile menu did not open while the finger was down.'


def drag_to_target(adb, motion, request, start, target, evidence):
    """Hold, then move in two steps to ``target``; capture the tile drag preview while held."""
    time.sleep(.57)
    motion('MOVE', [(4 * start_axis + end_axis) // 5 for start_axis, end_axis in zip(start, target)])
    motion('MOVE', target)
    if request.get('layout') == 'tiles':
        with (evidence / 'tile-drag-preview.png').open('wb') as image:
            subprocess.run([*adb, 'exec-out', 'screencap', '-p'], stdout=image,
                           timeout=10, check=True)
    time.sleep(1.4)


def observe_touch(event, emulator, record, evidence):
    """On each probe poll, replay the requested File Browser gesture with emulator motion events."""
    if event != 'poll':
        return
    serial = record['serial']
    adb = [str(emulator.adb), '-s', serial]
    request = pending_gesture(adb)
    if request is None:
        return
    gesture = request['gesture']
    start = checked_point(request['start'])
    if gesture not in GESTURES:
        raise ValueError('Unknown File Browser test gesture.')
    target = checked_point(request['target']) if gesture == 'drag' else start

    def motion(action, position):
        emulator.invoke('-s', serial, 'shell', 'input', 'motionevent', action, *map(str, position))

    with (evidence / 'input.jsonl').open('a') as receipt:
        receipt.write(json.dumps(request) + '\n')
    motion('DOWN', start)
    try:
        if gesture == 'menu':
            hold_until_menu_opens(adb)
        elif gesture == 'drag':
            drag_to_target(adb, motion, request, start, target, evidence)
    finally:
        motion('UP', target)
    if gesture == 'menu':
        emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', KEYCODE_BACK)
    emulator.invoke('-s', serial, 'shell', 'run-as', BUNDLE, 'rm', REQUEST)
