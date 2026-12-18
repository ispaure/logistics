"""Watch a physical Boox device's kernel log while the SD-write probe writes to its card."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import re
import subprocess
import time

from .android import MAIN_ACTIVITY
from .probes import BOOX_SD_WRITE_BUNDLE

# A new SD transport timeout or exFAT/MMC error means the card is no longer safe to write.
_SD_ERROR = re.compile(r'(?:\bmmc\d+\b.*timeout waiting for hardware interrupt|'
                       r'(?:\bmmcblk\d+\b|\bexfat[-_]fs\b).*\b(?:error|timed out)\b)', re.I)


def boox_sd_error_observer(*, recovery=False):
    """An ``observe`` callback that stops the probe's bounded writes on the first new SD error.

    Errors already in the kernel log when the device is ready are the baseline.
    With ``recovery``, the probe is also restarted once when it asks to be.
    """
    baseline = set()
    last_poll = 0.0
    stop_sent = False
    restarted = False

    def observe(phase, emulator, record, output):
        nonlocal last_poll, stop_sent, restarted
        serial = record['serial']

        def app_shell(*arguments):
            return emulator.invoke('-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE, *arguments)

        if recovery and phase == 'installed':
            app_shell('mkdir', '-p', 'cache')
            app_shell('touch', 'cache/boox-sd-recovery')
        if phase not in ('ready', 'poll', 'result') or (phase == 'poll' and time.monotonic() - last_poll < 2):
            return
        last_poll = time.monotonic()
        raw = emulator.invoke('-s', serial, 'logcat', '-d', '-b', 'kernel', '-v', 'epoch', '-t', '900')
        errors = [line for line in raw.splitlines() if _SD_ERROR.search(line)]
        if phase == 'ready':
            baseline.update(errors)
            return
        new_errors = [line for line in errors if line not in baseline]
        if new_errors:
            (output / 'boox-sd-kernel-errors.txt').write_text('\n'.join(new_errors) + '\n')
            if not stop_sent and phase == 'poll':
                app_shell('touch', 'cache/boox-sd-stop')
                stop_sent = True
        if recovery and phase == 'poll' and not stop_sent and not restarted:
            marker = subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE,
                                     'test', '-f', 'cache/boox-sd-restart'], capture_output=True, timeout=15)
            if marker.returncode == 0:
                emulator.invoke('-s', serial, 'shell', 'am', 'force-stop', BOOX_SD_WRITE_BUNDLE)
                emulator.invoke('-s', serial, 'shell', 'am', 'start', '-n', BOOX_SD_WRITE_BUNDLE + MAIN_ACTIVITY)
                (output / 'qa-process-restarted.txt').write_text('Stopped after the previous file was moved aside.\n')
                restarted = True

    return observe
