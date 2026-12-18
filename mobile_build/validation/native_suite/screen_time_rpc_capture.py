"""Read-only server-side diagnostics for a manager-owned simulator WebView stall."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import platform
import re
import subprocess
import time
from uuid import UUID

SERVICES = {
    'com.apple.ScreenTimeSettingsAgent': ('/ScreenTimeSettingsFoundation.framework/ScreenTimeSettingsAgent',),
    'com.apple.ScreenTimeAgent': ('/ScreenTimeCore.framework/ScreenTimeAgent', '/usr/libexec/ScreenTimeAgent'),
    'com.apple.SpringBoard': ('/CoreServices/SpringBoard.app/SpringBoard',),
    'com.apple.ManagedSettingsAgent': ('/ManagedSettings.framework/ManagedSettingsAgent', '/ManagedSettings.framework/Support/ManagedSettingsAgent'),
    'com.apple.FamilyControlsAgent': ('/FamilyControls.framework/FamilyControlsAgent', '/FamilyControls.framework/Support/FamilyControlsAgent'),
}
ANY_SERVICE_PROGRAM = tuple(suffix for suffixes in SERVICES.values() for suffix in suffixes)
PRIMARY_SERVICE = 'com.apple.ScreenTimeSettingsAgent'
LAUNCHD_NAMESPACES = ('user/foreground', 'system')
RELATED_NAME_WORDS = ('screentime', 'managedsettings', 'familycontrols')
APPLE_NAME = r'\bcom\.apple\.[A-Za-z0-9_.-]+'
CAPTURE_BUDGET_S = 40
TIMELINE_BYTES = 1024 * 1024
# Hosted Macs can have only three CPUs. Bound sampler concurrency so
# collecting more evidence does not crowd out the app's own sample.
SAMPLER_WORKERS = 2
SUMMARY_KEYS = ('pid', 'program', 'service', 'state', 'thread_stacks_present', 'sample_exit_code')


def capture_screen_time_services(log_path, executable, app_pid, *, run_command=subprocess.run):
    """Identify and sample the owned simulator's Screen Time services, without changing them."""
    if type(app_pid) is not int or app_pid <= 1:
        raise ValueError('Invalid app PID.')
    logs = Path(log_path).parent
    receipt = logs / f'ios-screen-time-rpc-{app_pid}.json'
    record = dict(status='received', captured_ns=time.time_ns(), app_pid=app_pid)
    capture = _ServiceCapture(logs, app_pid, run_command, time.monotonic() + CAPTURE_BUDGET_S)
    try:
        capture.collect(executable, record)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        record.update(status='capture-error', error=type(error).__name__ + ': ' + str(error)[:400])
    record['finished_ns'] = time.time_ns()
    receipt.write_text(json.dumps(record, indent=2) + '\n')
    return record


def _launchd_field(listing, name):
    match = re.search(r'^\s*' + re.escape(name) + r' = (.+)$', listing, re.MULTILINE)
    if match is None:
        raise ValueError('Missing service field: ' + name)
    return match[1].strip()


def _error_summary(error):
    return type(error).__name__ + ': ' + str(error)[:300]


class _ServiceCapture:
    """One bounded capture: every command shares the same overall deadline."""

    def __init__(self, logs, app_pid, run_command, deadline):
        self.logs = logs
        self.app_pid = app_pid
        self.run_command = run_command
        self.deadline = deadline
        self.device = None

    def remaining(self):
        """Seconds left in the shared budget; raises once it has expired."""
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Service capture budget expired.')
        return remaining

    def command(self, args, timeout=5):
        """Return a read-only command's stdout within the budget; a failed exit raises."""
        result = self.run_command(args, capture_output=True, text=True, timeout=min(timeout, self.remaining()),
                                  check=False)
        if result.returncode:
            raise RuntimeError('Diagnostic command failed: ' + str(result.returncode))
        return result.stdout

    def collect(self, executable, record):
        """Fill record with the owned simulator, its toolchain and each service's samples."""
        self.device, owner = self._owned_device(executable)
        runtime = self._booted_runtime(owner)
        record.update(device=self.device, runtime=dict(identifier=runtime),
                      host=dict(macos=platform.mac_ver()[0], cpus=os.cpu_count()),
                      developer_dir=os.environ.get('DEVELOPER_DIR'))
        self._retain_timeline(record)
        self._record_toolchain(record, runtime)
        candidates = [*SERVICES, *sorted(self._related_launchd_names(record) - SERVICES.keys())[:3]]
        # The original SettingsAgent assumption was not established by a
        # causal reproduction. Capture the other Screen Time candidates and
        # SpringBoard too, within this same explicitly owned simulator.
        with ThreadPoolExecutor(max_workers=SAMPLER_WORKERS) as pool:
            services = list(pool.map(self._describe_service, candidates))
            unique = {}
            for row in services:
                if row['status'] == 'identified':
                    unique.setdefault(row['pid'], row)
            sampled = list(pool.map(self._sample_service, unique.values()))
        record['services'] = services
        preferred = next((row for row in sampled if row['status'] == 'sampled'), None)
        if preferred is not None:
            record.update({key: preferred[key] for key in SUMMARY_KEYS})
            record['status'] = 'sampled'
        else:
            record.update(status='capture-error', error='; '.join(row.get('error', row['status']) for row in services)[:1000])

    def _owned_device(self, executable):
        """Return (device UDID, owner lease) when the app runs on the active native-gate simulator."""
        match = re.search(r'/Devices/([A-Fa-f0-9-]{36})/data/Containers/Bundle/Application/', executable)
        if match is None:
            raise ValueError('App executable has no simulator identity.')
        device = str(UUID(match[1]))
        owner = json.loads((self.logs / 'ios-native-ui-owned.json').read_text())
        if (str(UUID(owner['device'])) != device or owner.get('removed')
                or not re.fullmatch(r'Logistics Native Gate [a-f0-9]{32}', owner['name'])):
            raise ValueError('No matching active native-gate owner.')
        return device, owner

    def _booted_runtime(self, owner):
        """Return the runtime identifier of the owned device, which must be booted."""
        inventory = json.loads(self.command(['xcrun', 'simctl', 'list', 'devices', '--json']))
        found = [(runtime, row) for runtime, rows in inventory['devices'].items() for row in rows
                 if str(UUID(row['udid'])) == self.device]
        if len(found) != 1 or found[0][1]['name'] != owner['name'] or found[0][1]['state'] != 'Booted':
            raise ValueError('Owned simulator is not booted.')
        return found[0][0]

    def _retain_timeline(self, record):
        """Retain the pre-stall launch/connection timeline before its rolling
        file can be replaced by minutes of later rotation-test messages."""
        timeline = self.logs / 'ios-webkit-live.log'
        if timeline.exists():
            with timeline.open('rb') as stream:
                stream.seek(max(0, timeline.stat().st_size - TIMELINE_BYTES))
                (self.logs / f'ios-screen-time-rpc-{self.app_pid}.timeline.log').write_bytes(stream.read(TIMELINE_BYTES))
            record['timeline_captured_ns'] = time.time_ns()

    def _record_toolchain(self, record, runtime):
        """Add the runtime's name/version/build and the Xcode version, or why each is missing."""
        try:
            runtimes = json.loads(self.command(['xcrun', 'simctl', 'list', 'runtimes', '--json']))
            row = next(row for row in runtimes['runtimes'] if row['identifier'] == runtime)
            record['runtime'].update({key: row[key] for key in ('name', 'version', 'buildversion') if key in row})
        except (ValueError, KeyError, StopIteration, RuntimeError, subprocess.SubprocessError) as error:
            record['runtime_error'] = type(error).__name__
        try:
            record['xcode_version'] = self.command(['xcodebuild', '-version'])[:500]
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            record['xcode_error'] = type(error).__name__

    def _related_launchd_names(self, record):
        """Record and return Screen Time related Apple launchd names in both namespaces."""
        related = set()
        record['related_launchd_names'] = {}
        for namespace in LAUNCHD_NAMESPACES:
            try:
                listing = self.command(['xcrun', 'simctl', 'spawn', self.device, 'launchctl', 'print', namespace])
                names = sorted({name for name in re.findall(APPLE_NAME, listing)
                    if any(word in name.lower() for word in RELATED_NAME_WORDS)})[:100]
                record['related_launchd_names'][namespace] = names
                related.update(names)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                record['related_launchd_names'][namespace] = dict(error=type(error).__name__)
        return related

    def _print_service(self, label):
        """Return (service, launchd listing) from the first namespace that has label."""
        for namespace in LAUNCHD_NAMESPACES:
            service = namespace + '/' + label
            try:
                return service, self.command(['xcrun', 'simctl', 'spawn', self.device, 'launchctl', 'print', service])
            except RuntimeError:
                continue
        raise ValueError('Service is absent in both simulator namespaces.')

    def _describe_service(self, label):
        """Identify label's running process from selected launchd fields."""
        row = dict(label=label, started_ns=time.time_ns())
        try:
            service, listing = self._print_service(label)
            row.update(service=service, state=_launchd_field(listing, 'state'),
                       program=_launchd_field(listing, 'program'), pid=int(_launchd_field(listing, 'pid')))
            # Launchd descriptors can include environment values. Persist
            # selected fields and Apple service names, never the raw dump.
            row['advertised_apple_names'] = sorted(set(re.findall(APPLE_NAME, listing)))[:100]
            for key in ('runs', 'last exit code', 'active count'):
                try:
                    row[key] = int(_launchd_field(listing, key))
                except ValueError:
                    pass
            allowed = SERVICES.get(label, ANY_SERVICE_PROGRAM)
            if row['pid'] <= 1 or not row['program'].endswith(allowed):
                raise ValueError('Unexpected simulator service identity.')
            observed = self.command(['ps', '-ww', '-p', str(row['pid']), '-o', 'comm=']).strip()
            if not observed.endswith(allowed):
                raise ValueError('Service process changed before sampling.')
            row['process'] = self.command(['ps', '-p', str(row['pid']), '-o', 'pid=,ppid=,state=,%cpu=,rss=,comm=']).strip()
            row['status'] = 'identified'
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            row.update(status='capture-error', error=_error_summary(error))
        row['identified_ns'] = time.time_ns()
        return row

    def _sample_service(self, row):
        """Sample an identified service's stacks into its own file."""
        try:
            suffix = '' if row['label'] == PRIMARY_SERVICE else '.' + row['label']
            output = self.logs / f'ios-screen-time-rpc-{self.app_pid}{suffix}.sample.txt'
            row['sample_started_ns'] = time.time_ns()
            sampled = self.run_command(['sample', str(row['pid']), '2', '-file', str(output)],
                capture_output=True, text=True, timeout=min(15, self.remaining()), check=False)
            graph = output.read_text(errors='replace') if output.is_file() else ''
            row.update(sample_exit_code=sampled.returncode,
                       thread_stacks_present='Thread_' in graph or 'DispatchQueue_' in graph)
            row['status'] = 'sampled' if sampled.returncode == 0 and row['thread_stacks_present'] else 'sample-failed'
        except (OSError, subprocess.SubprocessError) as error:
            row.update(status='capture-error', error=_error_summary(error))
        row['sample_finished_ns'] = time.time_ns()
        return row
