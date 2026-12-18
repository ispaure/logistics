"""Validate the requests and reports a running probe exchanges with its host driver.

A probe asks for host actions (a screenshot, a touch, a restart) by writing a
small file into its app cache; the driver performs the action and answers with
a ``-done`` marker. These helpers parse those files and verify the restart
reports that a probe sends from more than one process.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import re
import time

CREATION_KEYBOARD_POSES = ('portrait', 'landscape-left', 'landscape-right')
_PROGRESS_CAPTURE = re.compile(r'progress-(?:fixture-epub(?:-home)?|secret-passage-epub)-(?:before|after)')


def lockscreen_capture_name(raw):
    """The requested lock-screen screenshot name, or None while the request is absent or partial."""
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    name = value.get('name') if isinstance(value, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9-]+', name):
        raise ValueError('Unexpected lock-screen screenshot name')
    return name


def screen_capture_name(raw):
    """A screenshot file stem made only of lowercase letters, digits and dashes."""
    return re.sub(r'[^a-z0-9-]', '', raw.strip().lower())[:60] or 'screen'


def progress_capture_name(value):
    name = value.get('name')
    if not isinstance(name, str) or not _PROGRESS_CAPTURE.fullmatch(name):
        raise ValueError('Unexpected progress screenshot name')
    return name


def creation_keyboard_pose(value):
    pose = value['pose']
    if pose not in CREATION_KEYBOARD_POSES:
        raise ValueError('Unexpected creation keyboard pose')
    return pose


def progress_report_pid(result, checkpoint_pid):
    """Accept one checkpoint, then a report from a distinct process; return the reporting PID."""
    phase, pid = result.get('phase'), result.get('pid')
    if type(pid) is not int or pid <= 0:
        raise ValueError('Progress probe did not report a valid process ID')
    if checkpoint_pid is None and phase == 'checkpoint':
        return pid
    if checkpoint_pid is not None and phase == 'restarted' and pid != checkpoint_pid:
        return pid
    raise ValueError(f'Unexpected progress probe phase/process: {phase!r}, {pid!r}')


def is_unfinished(result):
    """Lock-screen and drawer probes rewrite their report until it is complete or failed."""
    return result.get('phase') not in ('complete', 'failed')


def verify_notebook_restart(read, write, background, launch, stop):
    """Background and resume, then terminate and relaunch only the isolated notebook QA app.

    ``read`` and ``write`` reach the app cache; the other callables act on the app.
    Returns the final notebook report once both the resume and the restart are verified.
    """
    background()
    time.sleep(1)
    launch()
    time.sleep(1)
    write('notebook-ui/acceptance/resume', b'resume')

    def wait_for_report(name):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            value = read(name)
            if value:
                try:
                    result = json.loads(value)
                except json.JSONDecodeError:
                    time.sleep(.1)
                    continue
                if not result['success']:
                    raise RuntimeError(result.get('error', 'Notebook lifecycle failed'))
                return result
            time.sleep(.2)
        raise TimeoutError('Notebook lifecycle acknowledgement missing: ' + name)

    wait_for_report('notebook-ui/acceptance/resumed.json')
    write('notebook-result.json', b'')
    stop()
    launch()
    result = wait_for_report('notebook-result.json')
    if not result.get('process_restart') or not result.get('background_resume'):
        raise RuntimeError('Notebook process restart/resume was not verified')
    return result


def failure_message(result):
    return result.get('error') or result.get('errors') or 'Native layout assertions failed'
