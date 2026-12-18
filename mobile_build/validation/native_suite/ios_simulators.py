"""Select, create, boot and remove the iOS simulators the native suite runs on."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import time
from uuid import uuid4

REPO = Path(__file__).resolve().parents[3]
OWNED_SIMULATOR_PREFIX = 'Logistics Native Gate '
SIMCTL_BOOT_STAGES = {'boot': 'boot', 'bootstatus': 'bootstatus', 'list': 'inventory'}
RECOVERABLE_BOOT_STAGES = ('boot', 'bootstatus', 'inventory')
HOSTED_BOOT_RECOVERY_S = 150


def _family_label(*, ipad, duo):
    return 'iPhone Duo (iOS 27.1+)' if duo else 'iPad' if ipad else 'ordinary iPhone'


def select_ios_device(data, *, ipad=False, duo=False):
    """Select a distinct hardware family, including renamed simulator instances."""
    def matches(device):
        identity = device.get('deviceTypeIdentifier', '') or device['name']
        if duo:
            return 'iPhone-Duo' in identity or 'iPhone Duo' in identity
        if ipad:
            return 'iPad' in identity
        return 'iPhone' in identity and 'Duo' not in identity
    devices = [device for runtime, items in data['devices'].items() if '.iOS-' in runtime
               for device in items if device.get('isAvailable') and matches(device)]
    if not devices:
        raise RuntimeError('No available ' + _family_label(ipad=ipad, duo=duo) + ' Simulator device.')
    return sorted(devices, key=lambda device: device['state'] != 'Booted')[0]['udid']


def find_available_ios_device(*, ipad=False, duo=False):
    """Return an existing available simulator of the family, preferring a booted one.

    This can be one of Xcode's default simulators. Prefer ``leased_ios_device``
    (``runner.py run ios`` without ``--device``) when the Build Manager is available.
    """
    inventory = json.loads(subprocess.check_output(['xcrun', 'simctl', 'list', 'devices', 'available', '--json']))
    return select_ios_device(inventory, ipad=ipad, duo=duo)


def boot_timeout_details(error, started, record, lease):
    """Capture the known owned lease and failing stage without another device action."""
    def decoded(value):
        return value.decode(errors='replace') if isinstance(value, bytes) else value or ''
    command = [str(part) for part in error.cmd] if isinstance(error.cmd, (tuple, list)) else str(error.cmd)
    tokens = command if isinstance(command, list) else command.split()
    stage = 'unknown'
    for index, token in enumerate(tokens[:-1]):
        if Path(token).name == 'simctl':
            stage = SIMCTL_BOOT_STAGES.get(tokens[index + 1], 'unknown')
            break
    return dict(device=record['device'], command=command, stage=stage, timeout=error.timeout,
        elapsed_seconds=time.monotonic() - started, lease=str(lease), lease_record=dict(record),
        stdout=decoded(error.stdout), stderr=decoded(error.stderr))


def wait_for_hosted_boot(client, device, name, *, budget=HOSTED_BOOT_RECOVERY_S):
    """Observe the same already-started simulator through a transient service stall."""
    deadline = time.monotonic() + budget
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            row = client.matching(device, name, timeout=min(10, remaining))
            if row is None or row['state'] not in ('Booting', 'Booted'):
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            client.invoke('bootstatus', device, '-b', timeout=min(25, remaining))
            return True
        except subprocess.TimeoutExpired:
            time.sleep(min(.5, max(0, deadline - time.monotonic())))
    return False


def owned_ios_device(lease, *, ipad=False, duo=False, client=None, sdk=None, recover_boot=False):
    """Use the same fresh, owned simulator lifecycle as local native QA."""
    from build_manager.apple_simulators import AppleSimulators
    client = client or AppleSimulators()
    lease = Path(lease)
    if lease.exists():
        raise ValueError('Clean the previous owned simulator lease before creating another.')
    sdk = sdk or subprocess.check_output(
        ['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'], text=True).strip()
    parts = sdk.split('.')
    if len(parts) < 2 or not all(part.isdigit() for part in parts):
        raise ValueError('Invalid selected Simulator SDK version.')
    runtime, profile = _family_runtime_profile(client, ipad=ipad, duo=duo)
    name = OWNED_SIMULATOR_PREFIX + uuid4().hex
    device = client.create(name, profile['deviceTypeIdentifier'], runtime)
    lease.parent.mkdir(parents=True, exist_ok=True)
    record = dict(device=device, name=name, runtime=runtime,
                  device_type=profile['deviceTypeIdentifier'], sdk=sdk)
    lease.write_text(json.dumps(record))
    _boot_owned_device(client, device, name, record, lease, recover_boot=recover_boot)
    return device


@contextmanager
def leased_ios_device(*, ipad=False, duo=False, client=None, manager=None):
    """Borrow a booted shared simulator of the family, on its pinned runtime, from the Build Manager.

    The Manager uninstalls the app, resets the device and shuts it down afterwards.
    """
    from build_manager.apple_simulators import AppleSimulators
    from logistics_build.simulator_leases import Simulator, lending_manager
    manager = manager or lending_manager()
    if not manager:
        raise RuntimeError('Set BUILD_MANAGER_CLI to the Build Manager command so it lends a simulator, '
                           'or pass --device.')
    client = client or AppleSimulators()
    runtime, profile = _family_runtime_profile(client, ipad=ipad, duo=duo)
    family = _family_label(ipad=ipad, duo=duo)
    with Simulator(client, None, profile['deviceTypeIdentifier'], runtime, manager=manager,
                   purpose='Logistics native suite (' + family + ')') as simulator:
        yield simulator.device


def _family_runtime_profile(client, *, ipad, duo):
    """Return the family's pinned runtime and a device profile available in it."""
    # The 27.1 runtime is Duo-only; ordinary phones/tablets use 27.0 with
    # that SDK. Preserve the selected family's compatible runtime major.
    from logistics_build.environment_matrix import load, runtime_id
    family = 'duo' if duo else 'ipad' if ipad else 'iphone'
    required = runtime_id(load(REPO), family)
    devices = {runtime: rows for runtime, rows in client.devices()['devices'].items() if runtime == required}
    selected = select_ios_device(dict(devices=devices), ipad=ipad, duo=duo)
    return next((runtime, row) for runtime, rows in devices.items()
                for row in rows if row['udid'] == selected)


def _boot_owned_device(client, device, name, record, lease, *, recover_boot):
    """Boot the owned device; a hosted timeout may recover, and is always recorded."""
    boot_started = time.monotonic()
    try:
        client.boot(device, name=name)
    except subprocess.TimeoutExpired as error:
        if not _record_boot_timeout(client, error, boot_started, record, lease, recover_boot=recover_boot):
            raise


def _record_boot_timeout(client, error, boot_started, record, lease, *, recover_boot):
    """Save the boot timeout details and return whether the same boot recovered."""
    device, name = record['device'], record['name']
    recovered = False
    try:
        details = boot_timeout_details(error, boot_started, record, lease)
        if isinstance(error.__context__, subprocess.TimeoutExpired):
            details['prior_timeout'] = boot_timeout_details(error.__context__, boot_started, record, lease)
        if recover_boot and details['stage'] in RECOVERABLE_BOOT_STAGES:
            # Hosted CoreSimulator can stop answering both bootstatus and
            # inventory, then recover while the runner gathers diagnostics.
            # Wait for a successful bootstatus on the original owned lease.
            try:
                recovered = wait_for_hosted_boot(client, device, name)
            except (OSError, RuntimeError, ValueError) as failure:
                error.add_note(f'Owned boot recovery ended with {type(failure).__name__}.')
            details['recovered'] = recovered
        lease.with_name('ios-native-ui-boot-timeout.json').write_text(json.dumps(details))
    except Exception:
        error.add_note('Owned boot timeout diagnostics could not be captured or saved.')
    return recovered


def cleanup_owned_ios_device(lease, *, client=None):
    """Remove the leased native-gate simulator and record that it is gone."""
    lease = Path(lease)
    if not lease.exists():
        return
    from build_manager.apple_simulators import AppleSimulators
    record = json.loads(lease.read_text())
    if not record['name'].startswith(OWNED_SIMULATOR_PREFIX):
        raise ValueError('Refusing cleanup without the native gate ownership label.')
    client = client or AppleSimulators()
    client.remove(record['device'], record['name'])
    record['removed'] = client.matching(record['device'], record['name']) is None
    lease.write_text(json.dumps(record))
    if not record['removed']:
        raise RuntimeError('Owned native gate simulator remains after cleanup.')
