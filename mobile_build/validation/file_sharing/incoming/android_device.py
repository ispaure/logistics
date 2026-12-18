"""ADB access to one verified, manager-owned emulator in the SendFile06 Android checks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
from pathlib import Path
import re
import shlex
import subprocess
import time
from xml.etree import ElementTree as ET

from mobile_build.validation.file_sharing.evidence import require
from mobile_build.validation.file_sharing.incoming import fixture_layout as layout

SENDER = 'io.github.ispaure.logisticsincomingsender'
RECEIVER = 'io.github.ispaure.logisticsinboxqa'
MAIN_PACKAGE = 'io.github.ispaure.logisticsmobile'
RECEIVE_ACTIVITY = 'io.github.ispaure.logisticsmobile.ReceiveActivity'
FIXTURES = 'files/fixtures'
DESTINATION = 'files/data/Files'
QUEUE = f'no_backup/{layout.QUEUE_DIRECTORY}'
LAUNCHER_INTENT = ('-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER')
UI_DUMP = '/data/local/tmp/logistics-sendfile06.xml'
PUBLISHED_NAME = re.compile(r'SF06 \d\d [A-Za-z ]+(?: \(\d+\))?\.txt|\.incoming-[a-f0-9-]+\.ready')
SENDER_FILE = re.compile(r'files/(?:fixtures/[a-z-]+/(?:name|payload)|gates/[a-f0-9]{32})')


def content_digest(contents):
    """Return the byte count and SHA-256 recorded for fixture and publication bytes."""
    return {'bytes': len(contents), 'sha256': sha256(contents).hexdigest()}


def wait_for(description, callback, timeout=35):
    """Poll callback every 0.25 s until it returns a value other than None/False."""
    deadline = time.monotonic() + timeout
    while True:
        value = callback()
        if value is not None and value is not False:
            return value
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Timed out waiting for {description}')
        time.sleep(0.25)


class Device:
    """All ADB calls use one explicit, verified manager-owned AVD serial."""

    def __init__(self, adb, serial, avd, output):
        require(re.fullmatch(r'emulator-\d+', serial), f'Expected an emulator serial: {serial}')
        require(re.fullmatch(r'build-manager-[a-f0-9]{32}', avd), f'Expected an owned AVD name: {avd}')
        self.adb, self.serial, self.avd = str(adb), serial, avd
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.verify_identity()

    def run_adb(self, *args, check=True, stdin=None, timeout=20):
        """Run and log one adb command for this serial; raise on a non-zero exit when check is set."""
        command = [self.adb, '-s', self.serial, *args]
        with (self.output / 'adb-commands.log').open('a', encoding='utf-8') as log:
            log.write(shlex.join(command) + '\n')
        completed = subprocess.run(command, input=stdin, capture_output=True, timeout=timeout)
        if check and completed.returncode:
            error = (completed.stderr or completed.stdout).decode(errors='replace').strip()
            raise RuntimeError(f'{shlex.join(command)} failed ({completed.returncode}): {error}')
        return completed

    def verify_identity(self):
        """Fail unless the serial still answers as the leased AVD."""
        names = self.run_adb('emu', 'avd', 'name').stdout.decode().splitlines()
        require(names and names[0].strip() == self.avd,
                f'{self.serial} does not identify leased AVD {self.avd}')

    def shell(self, *args, check=True, stdin=None, timeout=20):
        """Run one quoted shell command without a PTY."""
        return self.run_adb('shell', '-T', '-e', 'none', shlex.join(args),
                            check=check, stdin=stdin, timeout=timeout)

    def read_app_file(self, package, path):
        """Return the bytes of a file in package's private data, failing if it is missing."""
        self.shell('run-as', package, 'test', '-f', path)
        return self.run_adb('exec-out', 'run-as', package, 'cat', path).stdout

    def receiver_script_output(self, script):
        return self.shell('run-as', RECEIVER, 'sh', '-c', script).stdout.decode()

    def write_sender_file(self, path, contents):
        """Atomically write a fixture or gate file inside the sender app's private data."""
        # POSIX shell stdin without a PTY preserves NUL, CR and trailing newlines.
        require(SENDER_FILE.fullmatch(path), f'Invalid sender file: {path}')
        parent = shlex.quote(str(Path(path).parent))
        name = shlex.quote(path)
        self.shell('run-as', SENDER, 'sh', '-c',
                   f'mkdir -p {parent} && cat > {name}.relay && mv {name}.relay {name}', stdin=contents)

    def system_property(self, name):
        return self.shell('getprop', name).stdout.decode().strip()

    def identity(self):
        return dict(serial=self.serial, avd=self.avd, sdk=self.system_property('ro.build.version.sdk'),
                    fingerprint=self.system_property('ro.build.fingerprint'),
                    model=self.system_property('ro.product.model'))

    def start_activity(self, component, *extras):
        """Start component with `am start -W` (as a launcher intent unless it is the sender) and return the report."""
        self.verify_identity()
        intent = () if component.startswith(SENDER + '/') else LAUNCHER_INTENT
        report = self.shell('am', 'start', '-W', *intent, '-n', component, *extras,
                            timeout=45).stdout.decode(errors='replace')
        require('Error:' not in report and 'Exception' not in report, report)
        return report

    def launcher_component(self):
        """Resolve the receiver's one normal launcher activity (never the native receive activity)."""
        report = self.shell('cmd', 'package', 'resolve-activity', '--brief', *LAUNCHER_INTENT,
                            RECEIVER).stdout.decode()
        names = [line.strip() for line in report.splitlines() if line.strip().startswith(RECEIVER + '/')]
        require(len(names) == 1 and not names[0].endswith(RECEIVE_ACTIVITY),
                f'Cannot resolve normal launcher for {RECEIVER}: {report}')
        return names[0]

    def receiver_pid(self):
        """Return the receiver's only process ID, or None when it is not running."""
        # Package ownership is authoritative even when pidof cannot see an
        # app's argv or Android has just marked its Activity resumed.
        uid = self.shell('run-as', RECEIVER, 'id', '-u').stdout.decode().strip()
        require(uid.isdecimal() and int(uid) >= 10000, f'Unexpected receiver UID: {uid!r}')
        rows = self.shell('ps', '-A', '-o', 'UID,PID').stdout.decode().splitlines()
        require(rows and rows[0].split() == ['UID', 'PID'], 'Cannot inspect Android processes')
        pids = [pid for owner, pid in (line.split() for line in rows[1:]) if owner == uid]
        require(len(pids) <= 1 and all(pid.isdecimal() for pid in pids),
                f'Ambiguous receiver process for UID {uid}: {pids}')
        return pids[0] if pids else None

    def save_process_evidence(self, checkpoint):
        report = self.shell('ps', '-A', '-o', 'PID,UID,NAME,ARGS').stdout
        (self.output / f'{checkpoint}-process-table.txt').write_bytes(report)
        report = self.shell('dumpsys', 'activity', 'processes', RECEIVER).stdout
        (self.output / f'{checkpoint}-receiver-processes.txt').write_bytes(report)

    def resumed_activity(self):
        """Return the single top resumed ActivityRecord line, or '' when none is resumed."""
        report = self.shell('dumpsys', 'activity', 'activities').stdout.decode(errors='replace')
        lines = [line.strip() for line in report.splitlines() if 'topResumedActivity=ActivityRecord' in line]
        if not lines:
            lines = [line.strip() for line in report.splitlines()
                     if line.strip().startswith('ResumedActivity: ActivityRecord')]
        require(len(lines) <= 1, f'Cannot resolve the top resumed activity: {lines}')
        return lines[0] if lines else ''

    def wait_for_resumed(self, component):
        """Wait until component appears in the resumed activity and return that line."""
        def resumed():
            activity = self.resumed_activity()
            return activity if component in activity else None

        return wait_for(f'{component} in the foreground', resumed)

    def force_stop_receiver(self):
        self.verify_identity()
        self.shell('am', 'force-stop', RECEIVER)
        wait_for('receiver process to stop', lambda: self.receiver_pid() is None)

    def press_key(self, name):
        self.shell('input', 'keyevent', name)

    def screenshot(self, name):
        path = self.output / f'{name}.png'
        path.write_bytes(self.run_adb('exec-out', 'screencap', '-p').stdout)

    def dump_ui(self, name):
        """Save a uiautomator hierarchy as name.xml and return its parsed tree."""
        self.shell('rm', '-f', UI_DUMP)
        try:
            self.shell('uiautomator', 'dump', UI_DUMP, timeout=15)
            hierarchy = self.run_adb('exec-out', 'cat', UI_DUMP).stdout
        finally:
            self.shell('rm', '-f', UI_DUMP)
        (self.output / f'{name}.xml').write_bytes(hierarchy)
        return ET.fromstring(hierarchy)

    def queue_sizes(self):
        """Map each partial/ready handoff in the receiver queue to its payload size in bytes."""
        report = self.receiver_script_output(
            f'if [ -d {QUEUE} ]; then '
            f'for d in {QUEUE}/*{layout.PARTIAL_SUFFIX} {QUEUE}/*{layout.READY_SUFFIX}; do '
            '[ -d "$d" ] || continue; '
            f'size=0; [ ! -f "$d/{layout.PAYLOAD_FILE}" ] || '
            f'size=$(stat -c %s "$d/{layout.PAYLOAD_FILE}"); '
            'printf "%s %s\\n" "${d##*/}" "$size"; done; fi')
        return {name: int(size) for name, size in (line.split() for line in report.splitlines())}

    def published_digests(self):
        """Map every file in the receiver's ordinary root to its content digest."""
        names = self.published_names()
        return {name: content_digest(self.read_app_file(RECEIVER, f'{DESTINATION}/{name}')) for name in names}

    def published_names(self):
        report = self.receiver_script_output(f'if [ -d {DESTINATION} ]; then '
                                             f'find {DESTINATION} -maxdepth 1 -type f -print; fi')
        names = sorted(Path(path).name for path in report.splitlines())
        require(len(names) <= 100 and all(PUBLISHED_NAME.fullmatch(name) for name in names),
                f'Unexpected contents in disposable receiver root: {names}')
        return names

    def provider_log(self):
        return self.shell('logcat', '-d', '-v', 'brief', '-s',
                          'LogisticsInboxSender:I', '*:S').stdout.decode(errors='replace')


def pair_devices(sender_serial, receiver_serial, adb, output, sender_avd, receiver_avd):
    """Return (sender, receiver) Devices for two distinct leased AVDs; sender evidence goes under output/sender."""
    require(sender_serial != receiver_serial and sender_avd != receiver_avd,
            'Sender and receiver must be distinct leased AVDs')
    return (Device(adb, sender_serial, sender_avd, Path(output) / 'sender'),
            Device(adb, receiver_serial, receiver_avd, Path(output)))
