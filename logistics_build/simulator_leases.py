"""Borrow an iOS simulator from the running Build Manager, or own one where it lends none.

Under the Manager, ``BUILD_MANAGER_CLI`` names its command. ``simulator lease --hold``
lends a booted shared simulator for as long as this process keeps the pipe open;
then the Manager uninstalls what was installed, resets the keychain and shuts the
device down. A ``fresh`` lease is erased before and after, for probes that change
device-wide settings (appearance, content size, a Duo pose). If this process dies,
the pipe closes and the Manager still takes the device back.

On GitHub Actions, with ``LOGISTICS_OWNED_SIMULATORS=1``, or without the Manager,
the simulator is created under its ownership label and removed afterwards, as
before. Never pick one of Xcode's default simulators instead.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import os
import subprocess

MANAGER_CLI = 'BUILD_MANAGER_CLI'
OWNED = 'LOGISTICS_OWNED_SIMULATORS'
RELEASE_TIMEOUT_S = 600


def lending_manager(environment=None):
    """The running Manager's command when it lends shared simulators here, else None."""
    environment = os.environ if environment is None else environment
    if environment.get('GITHUB_ACTIONS') == 'true' or environment.get(OWNED) == '1':
        return None
    return environment.get(MANAGER_CLI) or None


class Simulator:
    """One simulator a probe runs on: borrowed from the Manager's pool, or created and owned.

    ``name`` is the ownership label of an owned device; a borrowed one keeps the
    Manager's shared name, so use ``simulator.name`` after ``acquire``.
    """

    def __init__(self, client, name, model, runtime, *, purpose, fresh=False, manager=None, environment=None):
        self.client, self.name, self.model, self.runtime = client, name, model, runtime
        self.purpose, self.fresh = purpose, fresh
        # The probe's own environment, such as a pinned DEVELOPER_DIR, for the Manager's simctl too.
        self.environment = os.environ if environment is None else environment
        self.manager = lending_manager() if manager is None else manager or None
        self.device = None
        self.shared = False
        self._process = None

    def acquire(self):
        """Borrow or create the device and return its UDID. A borrowed device is already booted."""
        if self.manager:
            argv = [self.manager, 'simulator', 'lease', '--hold', '--device-type', self.model,
                    '--runtime', self.runtime, '--purpose', self.purpose, *(['--fresh'] if self.fresh else [])]
            # The Manager runs on its own interpreter, without this snapshot's import paths.
            environment = {k: v for k, v in self.environment.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
            self._process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                             env=environment)
            line = self._process.stdout.readline()
            if not line:
                code = self._process.wait()
                self._process = None
                raise RuntimeError(f'The Build Manager could not lend a {self.model} simulator (exit {code}).')
            try:
                row = json.loads(line)
                self.device, self.name = row['udid'], row['name']
            except (ValueError, TypeError, KeyError):
                self._process.stdin.close()
                code = self._process.wait()
                self._process = None
                raise RuntimeError(f'The Build Manager did not lend a {self.model} simulator (exit {code}): '
                                   f'{line.strip()[:500]}') from None
            self.shared = True
        else:
            self.device = self.client.create(self.name, self.model, self.runtime)
        return self.device

    def boot(self, **options):
        """Boot an owned device; the Manager boots a borrowed one before lending it."""
        if not self.shared:
            self.client.boot(self.device, name=self.name, **options)

    def record(self, **extra):
        """What a lease file keeps so a later cleanup phase handles this device correctly."""
        return dict(device=self.device, name=self.name, shared=self.shared, **extra)

    def release(self):
        """Give a borrowed device back (the Manager resets it) or remove an owned one."""
        if self.device is None:
            return
        if self.shared:
            process, self._process = self._process, None
            if process is not None:
                process.stdin.close()
                process.stdout.read()
                code = process.wait(timeout=RELEASE_TIMEOUT_S)
                if code:
                    raise RuntimeError(f'The Build Manager could not reset shared simulator {self.name} (exit {code}).')
        else:
            self.client.remove(self.device, self.name)

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def simulator_cleaned(result):
    """Whether a native iOS result shows its simulator gone: removed if owned, returned if shared."""
    return result.get('owned_simulator_removed') is True or result.get('shared_simulator_returned') is True


def remove_recorded(client, record):
    """Cleanup for a lease file: remove an owned device; a shared one is already back with the Manager."""
    if record.get('shared'):
        return False
    client.remove(record['device'], record['name'])
    return True
