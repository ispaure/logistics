"""Portable contracts for borrowing shared simulators from the Build Manager; native leases are separate."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.SMOKE
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistics_build import simulator_leases
from logistics_build.simulator_leases import Simulator, lending_manager, remove_recorded, simulator_cleaned

UDID = '0A0A0A0A-0000-4000-8000-000000000001'
SHARED = 'Shared · iPhone 17 · iOS 27.0 · 1'

# Speaks `build-manager simulator lease --hold`: one JSON line, then hold until stdin closes.
FAKE_MANAGER = '''#!{python}
import json, os, sys
log = os.environ["FAKE_LOG"]
with open(log, "a") as stream:
    stream.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_REFUSE"):
    sys.exit(3)
if os.environ.get("FAKE_ERROR"):
    print(json.dumps(dict(ok=False, error=dict(code="request_failed", message="Unknown device type"))), flush=True)
    sys.exit(1)
print(json.dumps(dict(udid="{udid}", name="{name}", erased=False)), flush=True)
sys.stdin.read()
with open(log, "a") as stream:
    stream.write("released\\n")
sys.exit(int(os.environ.get("FAKE_RESET_EXIT", "0")))
'''


class Client:
    """Records the owned-simulator calls the fallback makes."""

    def __init__(self):
        self.calls = []

    def create(self, name, model, runtime):
        self.calls.append(('create', name, model, runtime))
        return UDID

    def boot(self, device, *, name=None):
        self.calls.append(('boot', device, name))

    def remove(self, device, name):
        self.calls.append(('remove', device, name))


class SimulatorLeaseTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        script = FAKE_MANAGER.format(python=sys.executable, udid=UDID, name=SHARED)
        if os.name == 'nt':
            # Windows cannot run a shebang script: a command file hands it to this interpreter.
            (self.root / 'fake-manager.py').write_text(script)
            self.manager = self.root / 'build-manager.cmd'
            self.manager.write_text(f'@"{sys.executable}" "%~dp0fake-manager.py" %*\r\n')
        else:
            self.manager = self.root / 'build-manager'
            self.manager.write_text(script)
            self.manager.chmod(0o755)
        self.log = self.root / 'manager.log'
        environment = patch.dict(os.environ, {'FAKE_LOG': str(self.log)})
        environment.start()
        self.addCleanup(environment.stop)

    def logged(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_the_manager_lends_only_where_it_runs_and_never_on_github_actions(self):
        self.assertEqual(lending_manager({'BUILD_MANAGER_CLI': '/m'}), '/m')
        self.assertIsNone(lending_manager({}))
        self.assertIsNone(lending_manager({'BUILD_MANAGER_CLI': '/m', 'GITHUB_ACTIONS': 'true'}))
        self.assertIsNone(lending_manager({'BUILD_MANAGER_CLI': '/m', 'LOGISTICS_OWNED_SIMULATORS': '1'}))

    def test_a_borrowed_simulator_is_held_until_release_and_never_booted_or_removed_here(self):
        client = Client()
        simulator = Simulator(client, 'Build Manager iphone x', 'iPhone-17', 'iOS-27-0', purpose='QA',
                              fresh=True, manager=str(self.manager))
        self.assertEqual(simulator.acquire(), UDID)
        self.assertEqual((simulator.name, simulator.shared), (SHARED, True))
        simulator.boot()
        self.assertEqual(simulator.record(model='m'), dict(device=UDID, name=SHARED, shared=True, model='m'))
        arguments = json.loads(self.logged()[0])
        self.assertEqual(arguments, ['simulator', 'lease', '--hold', '--device-type', 'iPhone-17',
                                     '--runtime', 'iOS-27-0', '--purpose', 'QA', '--fresh'])
        self.assertNotIn('released', self.logged())
        simulator.release()
        self.assertEqual(self.logged()[-1], 'released')
        self.assertEqual(client.calls, [])

    def test_a_refused_lease_or_a_failed_reset_is_an_error(self):
        with patch.dict(os.environ, {'FAKE_REFUSE': '1'}), self.assertRaisesRegex(RuntimeError, 'could not lend'):
            Simulator(Client(), 'n', 'iPhone-17', 'iOS-27-0', purpose='QA', manager=str(self.manager)).acquire()
        with patch.dict(os.environ, {'FAKE_ERROR': '1'}), self.assertRaisesRegex(RuntimeError, 'did not lend.*Unknown device type'):
            Simulator(Client(), 'n', 'iPhone-17', 'iOS-27-0', purpose='QA', manager=str(self.manager)).acquire()
        with patch.dict(os.environ, {'FAKE_RESET_EXIT': '1'}):
            simulator = Simulator(Client(), 'n', 'iPhone-17', 'iOS-27-0', purpose='QA', manager=str(self.manager))
            simulator.acquire()
            with self.assertRaisesRegex(RuntimeError, 'could not reset'):
                simulator.release()

    def test_without_the_manager_an_owned_simulator_is_created_booted_and_removed(self):
        client = Client()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('BUILD_MANAGER_CLI', None)
            with Simulator(client, 'Build Manager iphone x', 'iPhone-17', 'iOS-27-0', purpose='QA') as simulator:
                simulator.boot()
                self.assertFalse(simulator.shared)
        self.assertEqual(client.calls, [('create', 'Build Manager iphone x', 'iPhone-17', 'iOS-27-0'),
                                        ('boot', UDID, 'Build Manager iphone x'),
                                        ('remove', UDID, 'Build Manager iphone x')])

    def test_cleanup_leaves_a_shared_simulator_to_the_manager(self):
        client = Client()
        self.assertFalse(remove_recorded(client, dict(device=UDID, name=SHARED, shared=True)))
        self.assertTrue(remove_recorded(client, dict(device=UDID, name='Build Manager iphone x')))
        self.assertEqual(client.calls, [('remove', UDID, 'Build Manager iphone x')])
        self.assertTrue(simulator_cleaned(dict(owned_simulator_removed=True)))
        self.assertTrue(simulator_cleaned(dict(shared_simulator_returned=True)))
        self.assertFalse(simulator_cleaned(dict(shared_simulator_returned=False)))

    def test_backend_cleanup_never_deletes_a_shared_simulator(self):
        from logistics_build import ios_backend
        lease = self.root / 'iphone-lease.json'
        lease.write_text(json.dumps(dict(device=UDID, name=SHARED, shared=True)))
        client = Client()
        with patch.object(ios_backend, 'AppleSimulators', return_value=client):
            ios_backend.cleanup(lease)
        self.assertFalse(lease.exists())
        self.assertEqual(client.calls, [])

    def test_incoming_sharing_borrows_and_gives_each_simulator_back_at_cleanup(self):
        from logistics_build import incoming_acceptance
        client = Client()
        workspace = self.root / 'incoming'
        # Hosted runners set GITHUB_ACTIONS, which turns lending off; this case is the lending one.
        lending = {key: value for key, value in os.environ.items() if key not in ('GITHUB_ACTIONS', 'LOGISTICS_OWNED_SIMULATORS')}
        with patch.dict(os.environ, dict(lending, BUILD_MANAGER_CLI=str(self.manager)), clear=True):
            row = incoming_acceptance.create_ios(client, workspace, 'sender', 'iPhone-17', 'iOS-27-0')
        self.assertEqual((row['device'], row['name'], row['shared'], row['role']), (UDID, SHARED, True, 'sender'))
        outcomes = incoming_acceptance.cleanup_ios(client, workspace, self.root / 'cleanup.json')
        self.assertEqual([(item['removed'], item['returned']) for item in outcomes], [(True, True)])
        self.assertEqual(self.logged()[-1], 'released')
        self.assertTrue((workspace / 'sender-removed-lease.json').exists())
        self.assertEqual(client.calls, [])


if __name__ == '__main__':
    unittest.main()
