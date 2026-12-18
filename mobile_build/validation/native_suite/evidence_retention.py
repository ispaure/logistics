"""Retain the bounded, allowlisted native-suite artifacts from an owned device."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import hashlib
import json
from pathlib import Path
import stat
import subprocess
import tarfile
from threading import Timer

from mobile_build.validation.native_suite.ios_simulators import OWNED_SIMULATOR_PREFIX
from mobile_build.validation.native_suite.report_verification import APP_BUNDLE_ID

# Only these native-suite artifacts may cross the disposable-device boundary.
NATIVE_EVIDENCE = ('pdf-edge-left.png', 'pdf-edge-right.png') + tuple(
    f'notebook-image-evidence/{provider}-{phase}{suffix}.png'
    for provider in ('Local', 'LocalCrypt')
    for phase in ('captured', 'transformed', 'arranged', 'second-page', 'cut-pasted', 'reopened')
    for suffix in ('', '-canvas')) + tuple(
    f'notebook-image-evidence/{provider}-{filename}'
    for provider in ('Local', 'LocalCrypt')
    for filename in ('saved.rmdoc', 'capture-failure.json', 'capture-failure.png',
                     'capture-failure-canvas.png', 'capture-failure-original.png',
                     'capture-failure-current.png', 'capture-failure-clipboard.png'))
EVIDENCE_FILE_LIMIT = 4 * 1024 * 1024
EVIDENCE_TOTAL_LIMIT = 32 * 1024 * 1024
TAR_MTIME_SLACK_NS = 1_000_000_000  # tar timestamps have one-second resolution
ANDROID_TRANSFER_TIMEOUT_S = 30
LEASE_MISMATCH = 'Native evidence simulator does not match its live lease.'


def _flattened(name):
    """Flatten the fixed allowlist; never extract archive paths or links."""
    return name.replace('/', '--')


def retain_native_evidence(entries, output, started_ns):
    """Validate the entire bounded stream before writing any artifact."""
    saved = _read_fresh_evidence(entries, started_ns)
    output = Path(output)
    _clear_evidence_destination(output)
    manifest = []
    for name, (content, modified_ns) in saved.items():
        path = output / _flattened(name)
        if path.is_symlink():
            raise ValueError('Native evidence destination is a symlink.')
        path.write_bytes(content)
        manifest.append(dict(name=name, file=path.name, bytes=len(content),
                             modified_ns=modified_ns, sha256=hashlib.sha256(content).hexdigest()))
    (output / 'manifest.json').write_text(json.dumps(dict(artifacts=manifest), indent=2) + '\n')
    return manifest


def _read_fresh_evidence(entries, started_ns):
    """Read allowlisted entries modified during this run, within per-file and total bounds.

    Each entry is (name, modified_ns, is_regular_file, size, read).
    """
    saved = {}
    total = 0
    for name, modified_ns, regular, size, read in entries:
        if (name not in NATIVE_EVIDENCE or name in saved or not regular
                or not 0 <= size <= EVIDENCE_FILE_LIMIT):
            raise ValueError('Invalid native evidence member: ' + name)
        if modified_ns < started_ns - TAR_MTIME_SLACK_NS:
            continue
        total += size
        if len(saved) >= len(NATIVE_EVIDENCE) or total > EVIDENCE_TOTAL_LIMIT:
            raise ValueError('Native evidence exceeds retention bounds.')
        content = read(size + 1)
        if len(content) != size:
            raise ValueError('Truncated or oversized native evidence: ' + name)
        saved[name] = (content, modified_ns)
    return saved


def _clear_evidence_destination(output):
    """Create output, removing only a previous manifest and allowlisted artifacts."""
    if output.is_symlink() or output.parent.is_symlink():
        raise ValueError('Native evidence destination is a symlink.')
    output.mkdir(parents=True, exist_ok=True)
    if (output / 'manifest.json').is_symlink():
        raise ValueError('Native evidence manifest is a symlink.')
    retained_names = {_flattened(name) for name in NATIVE_EVIDENCE}
    for old in output.iterdir():
        if old.is_symlink() or not old.is_file():
            raise ValueError('Unexpected native evidence destination member.')
        if old.name == 'manifest.json' or old.name in retained_names:
            old.unlink()
        else:
            raise ValueError('Unexpected native evidence destination file.')


def retain_native_cache(cache, output, started_ns):
    """Retain allowlisted evidence from an app cache directory."""
    cache = Path(cache)
    if cache.is_symlink():
        raise ValueError('Native cache is a symlink.')
    def entries():
        for name in NATIVE_EVIDENCE:
            path = cache / name
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError('Native evidence source is a symlink.')
            if path.exists():
                info = path.stat()
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError('Native evidence source is not a regular file.')
                with path.open('rb') as stream:
                    yield name, info.st_mtime_ns, path.is_file(), info.st_size, stream.read
    return retain_native_evidence(entries(), output, started_ns)


def retain_native_tar(stream, output, started_ns):
    """Retain allowlisted evidence from a streamed tar of the app cache."""
    def entries():
        with tarfile.open(fileobj=stream, mode='r|') as archive:
            count = 0
            for item in archive:
                count += 1
                if count > len(NATIVE_EVIDENCE) + 1:
                    raise ValueError('Too many native evidence archive members.')
                if item.isdir() and item.name.rstrip('/') == 'notebook-image-evidence':
                    continue
                if not item.isfile() or item.name not in NATIVE_EVIDENCE:
                    raise ValueError('Invalid native evidence archive member.')
                content = archive.extractfile(item)
                yield item.name, int(item.mtime * 1e9), True, item.size, content.read
    return retain_native_evidence(entries(), output, started_ns)


def collect_owned_android_evidence(emulator, record, device, started_ns, logs):
    """Require the manager's live lease; never discover or select a device."""
    if record.get('serial') != device or json.loads(emulator.marker.read_text()) != record:
        raise ValueError('Native evidence device does not match its owned lease.')
    emulator.verify(record)
    command = [str(emulator.adb), '-s', device, 'exec-out', 'run-as',
               APP_BUNDLE_ID, 'tar', '-C', 'cache', '-cf', '-',
               'pdf-edge-left.png', 'pdf-edge-right.png', 'notebook-image-evidence']
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env=emulator.environment)
    timer = Timer(ANDROID_TRANSFER_TIMEOUT_S, process.kill)
    timer.start()
    try:
        result = retain_native_tar(process.stdout, Path(logs) / 'android-native-ui-evidence', started_ns)
        code = process.wait(timeout=5)
        # tar may report absent optional diagnostics, but must have a valid archive.
        if code not in (0, 1):
            raise RuntimeError('Native evidence transfer failed.')
        return result
    finally:
        timer.cancel()
        process.stdout.close()
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def collect_owned_ios_evidence(device, started_ns, logs):
    """Retain evidence from the hosted run's own leased simulator, when it has one."""
    lease = Path(logs) / 'ios-native-ui-owned.json'
    if not lease.exists():
        return None  # local manager must supply its explicit lease-bound callback
    owner = json.loads(lease.read_text())
    if (owner.get('device') != device or owner.get('removed')
            or not str(owner.get('name', '')).startswith(OWNED_SIMULATOR_PREFIX)):
        raise ValueError('Native evidence simulator does not match its owned lease.')
    from build_manager.apple_simulators import AppleSimulators
    return collect_leased_ios_evidence(AppleSimulators(), lease, owner, device, started_ns, logs)


def collect_leased_ios_evidence(client, lease, owner, device, started_ns, logs):
    """The caller supplies its exact created lease and owning simulator client."""
    if (owner.get('device') != device or owner.get('removed')
            or json.loads(Path(lease).read_text()) != owner):
        raise ValueError(LEASE_MISMATCH)
    try:
        live = client.matching(device, owner['name'])
    except subprocess.TimeoutExpired:
        # CoreSimulator can stall a read after the app suite completes.
        # Retry the same ownership lookup before collecting any data.
        if json.loads(Path(lease).read_text()) != owner:
            raise ValueError(LEASE_MISMATCH) from None
        live = client.matching(device, owner['name'])
    if live is None:
        raise ValueError(LEASE_MISMATCH)
    cache = subprocess.check_output(['xcrun', 'simctl', 'get_app_container', device,
        APP_BUNDLE_ID, 'data'], text=True, timeout=30).strip()
    if not cache:
        raise ValueError('Owned native application container is unavailable.')
    return retain_native_cache(Path(cache) / 'Library/Caches',
                               Path(logs) / 'ios-native-ui-evidence', started_ns)


def finish_native_evidence(collector, device, started_ns, logs, primary=None):
    """Collect evidence; when the run already failed, note a collection failure on it instead."""
    try:
        return collector(device, started_ns, logs)
    except Exception as error:
        if primary is None:
            raise
        primary.add_note('Native evidence collection also failed: ' + repr(error))
        try:
            (Path(logs) / 'native-evidence-error.json').write_text(
                json.dumps(dict(error=repr(error))) + '\n')
        except OSError:
            pass
