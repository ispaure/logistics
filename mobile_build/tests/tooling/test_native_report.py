"""UI evidence verifier contracts; these fixtures are not native device evidence."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import base64
import importlib.util
import json
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('native_suite_runner', REPO / 'mobile_build/validation/native_suite/runner.py')
runner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)
from mobile_build.validation.native_suite import (
    evidence_retention, ios_failure_diagnostics, ios_simulators, prebuilt_apps, progress_monitor,
    report_verification, stall_capture)


class NativePreflightTests(unittest.TestCase):
    def test_absent_lease_cleanup_is_noop_without_installed_manager(self):
        import builtins
        original=builtins.__import__
        def no_manager(name,*args,**kwargs):
            if name=='build_manager' or name.startswith('build_manager.'):
                raise ModuleNotFoundError('synthetic missing manager SDK')
            return original(name,*args,**kwargs)
        with TemporaryDirectory() as directory, patch('builtins.__import__',side_effect=no_manager):
            lease=Path(directory)/'never-created.json'
            self.assertIsNone(ios_simulators.cleanup_owned_ios_device(lease))
            self.assertFalse(lease.exists())

    def test_existing_lease_with_missing_manager_fails_closed_without_changing_receipt(self):
        import builtins
        original=builtins.__import__
        def no_manager(name,*args,**kwargs):
            if name=='build_manager' or name.startswith('build_manager.'):
                raise ModuleNotFoundError('synthetic missing manager SDK')
            return original(name,*args,**kwargs)
        with TemporaryDirectory() as directory:
            lease=Path(directory)/'existing.json'
            lease.write_text(json.dumps(dict(name='Logistics Native Gate fixture',device='owned-device')))
            before=lease.read_bytes()
            with patch('builtins.__import__',side_effect=no_manager),self.assertRaises(ModuleNotFoundError):
                ios_simulators.cleanup_owned_ios_device(lease)
            self.assertEqual(lease.read_bytes(),before)

    def test_boot_timeout_command_classification_preserves_inventory_and_unknown(self):
        for action,stage in (('boot','boot'),('bootstatus','bootstatus'),('list','inventory'),('unexpected','unknown')):
            command=['xcrun','simctl',action,'fixture-device']
            error=subprocess.TimeoutExpired(command,60)
            proof=ios_simulators.boot_timeout_details(error,ios_simulators.time.monotonic(),dict(device='fixture-device'),Path('lease'))
            self.assertEqual(proof['stage'],stage);self.assertEqual(proof['command'],command)
        command='xcrun simctl list devices --json'
        proof=ios_simulators.boot_timeout_details(subprocess.TimeoutExpired(command,60),ios_simulators.time.monotonic(),dict(device='fixture-device'),Path('lease'))
        self.assertEqual(proof['stage'],'inventory');self.assertEqual(proof['command'],command)

    def test_boot_timeout_diagnostics_never_reread_lease_or_mask_primary_write_failure(self):
        for fail_write in (False,True):
            with self.subTest(fail_write=fail_write),TemporaryDirectory() as directory:
                lease=Path(directory)/'lease.json';evidence=lease.with_name('ios-native-ui-boot-timeout.json')
                client=Mock();client.devices.return_value={'devices':{'com.apple.CoreSimulator.SimRuntime.iOS-27-1':[
                    dict(udid='profile',name='iPhone Duo',state='Shutdown',isAvailable=True,
                         deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.iPhone-Duo')]}}
                client.create.return_value='known-owned'
                timeout=subprocess.TimeoutExpired(['xcrun','simctl','list','devices','--json'],60)
                client.boot.side_effect=timeout
                original_read,original_write=Path.read_text,Path.write_text
                def read(path,*args,**kwargs):
                    if path==lease:raise AssertionError('Lease must remain the known in-memory record')
                    return original_read(path,*args,**kwargs)
                def write(path,*args,**kwargs):
                    if fail_write and path==evidence:raise OSError('synthetic diagnostic write failure')
                    return original_write(path,*args,**kwargs)
                with patch.object(Path,'read_text',read),patch.object(Path,'write_text',write):
                    with self.assertRaises(subprocess.TimeoutExpired) as caught:
                        ios_simulators.owned_ios_device(lease,client=client,sdk='27.1',duo=True)
                self.assertIs(caught.exception,timeout)
                if not fail_write:
                    proof=json.loads(evidence.read_text())
                    self.assertEqual(proof['stage'],'inventory')
                    self.assertEqual(proof['lease_record']['device'],'known-owned')
                self.assertTrue(lease.exists());client.remove.assert_not_called()

    def test_android_stall_does_not_inspect_local_or_physical_devices(self):
        with TemporaryDirectory() as directory, patch.dict(stall_capture.os.environ, {}, clear=True), \
                patch.object(stall_capture.subprocess, 'run') as run:
            path = Path(directory) / 'android-native-ui.log'
            stall_capture.record_android_stall(path, {})
            run.assert_not_called()
            with patch.dict(stall_capture.os.environ, {'GITHUB_ACTIONS': 'true', 'ANDROID_HOME': '/sdk'}):
                run.return_value = SimpleNamespace(stdout=b'List of devices attached\nphysical-device\tdevice\n')
                stall_capture.record_android_stall(path, {})
                self.assertEqual(run.call_count, 1)
                receipt = json.loads(path.with_name('android-focus-stall.json').read_text())
                self.assertEqual(receipt['status'], 'no-single-hosted-emulator')

    def test_android_stall_retains_hosted_emulator_screen_and_window_evidence(self):
        with TemporaryDirectory() as directory, patch.dict(stall_capture.os.environ,
                {'GITHUB_ACTIONS': 'true', 'ANDROID_HOME': '/sdk'}), \
                patch.object(stall_capture.subprocess, 'run') as run:
            path = Path(directory) / 'android-native-ui.log'
            run.side_effect = [SimpleNamespace(stdout=b'List of devices attached\nemulator-5554\tdevice\n'),
                              *[SimpleNamespace(stdout=data, returncode=0) for data in (
                                  b'evidence', b'Window{abc u0 Application Not Responding: com.android.systemui}',
                                  b'evidence', b'evidence', b'evidence')]]
            stall_capture.record_android_stall(path, {'reason': 'keyboard'})
            receipt = json.loads(path.with_name('android-focus-stall.json').read_text())
            self.assertEqual(receipt['status'], 'captured')
            self.assertEqual(receipt['serial'], 'emulator-5554')
            self.assertEqual(receipt['external_blocker'], 'com.android.systemui ANR dialog')
            self.assertEqual(path.with_name('android-focus-stall-screen.png').read_bytes(), b'evidence')
            self.assertEqual(path.with_name('android-focus-stall-logcat.txt').read_bytes(), b'evidence')
            for call in run.call_args_list[1:]:
                self.assertEqual(call.args[0][1:3], ['-s', 'emulator-5554'])
            stall_capture.record_android_stall(path, {})
            self.assertEqual(run.call_count, 6)

    def test_hosted_system_ui_anr_prompt_is_answered_wait_and_recorded(self):
        devices = SimpleNamespace(stdout=b'List of devices attached\nemulator-5554\tdevice\n')
        system_anr = SimpleNamespace(stdout=b'Window{2 u0 Application Not Responding: com.android.systemui}')
        other_anr = SimpleNamespace(stdout=b'Window{3 u0 Application Not Responding: com.example.app}')
        ok = SimpleNamespace(stdout=b'', returncode=0)
        with TemporaryDirectory() as directory, patch.object(stall_capture.subprocess, 'run') as run:
            path = Path(directory) / 'android-native-ui.log'
            receipt = path.with_name('android-system-anr.jsonl')
            with patch.dict(stall_capture.os.environ, {}, clear=True):
                self.assertFalse(stall_capture.dismiss_hosted_system_anr(path))
            run.assert_not_called()
            with patch.dict(stall_capture.os.environ, {'GITHUB_ACTIONS': 'true', 'ANDROID_HOME': '/sdk'}):
                run.side_effect = [devices, other_anr]
                self.assertFalse(stall_capture.dismiss_hosted_system_anr(path))
                self.assertFalse(receipt.exists())
                self.assertEqual(run.call_count, 2)

                # UI Automator writes to its file, and a plain "Wait" elsewhere is unrelated.
                run.reset_mock()
                unrelated = (b'<hierarchy><node text="Wait" resource-id="com.example:id/wait" '
                             b'enabled="true" bounds="[70,40][120,80]" /></hierarchy>')
                run.side_effect = [devices, system_anr, ok, SimpleNamespace(stdout=unrelated, returncode=0), ok]
                self.assertFalse(stall_capture.dismiss_hosted_system_anr(path))
                self.assertEqual(run.call_count, 5)
                self.assertEqual(run.call_args.args[0][4:6], ['rm', '-f'])

                run.reset_mock()
                hierarchy = (b'<hierarchy><node text="Close app" resource-id="android:id/aerr_close" '
                             b'enabled="true" bounds="[70,1200][1010,1320]" />'
                             b'<node bounds="[70,1330][1010,1450]" enabled="true" text="Wait" '
                             b'resource-id="android:id/aerr_wait" /></hierarchy>')
                run.side_effect = [devices, system_anr, ok, SimpleNamespace(stdout=hierarchy, returncode=0), ok, ok]
                self.assertTrue(stall_capture.dismiss_hosted_system_anr(path))

            calls = [call.args[0][4:] for call in run.call_args_list[1:]]
            dump_path = calls[1][2]
            self.assertRegex(dump_path, r'^/data/local/tmp/logistics-system-anr-[0-9a-f]{32}\.xml$')
            self.assertEqual(calls, [['dumpsys', 'window', 'windows'], ['uiautomator', 'dump', dump_path],
                                     ['cat', dump_path], ['input', 'tap', '540', '1390'], ['rm', '-f', dump_path]])
            records = [json.loads(line) for line in receipt.read_text().splitlines()]
            self.assertEqual([record['status'] for record in records], ['wait-unavailable', 'tapped-wait'])
            self.assertTrue(all(record['dump_removed'] for record in records))

    def test_ios_stall_samples_only_the_identified_test_app(self):
        with TemporaryDirectory() as directory, patch.object(stall_capture.sys, 'platform', 'darwin'):
            path = Path(directory) / 'ios-native-ui.log'
            for pid, command, permitted in ((123, '/usr/bin/python', False),
                    (124, '/tmp/Fixture/Logistics Mobile.app/Logistics Mobile', True)):
                process = SimpleNamespace(returncode=0, stdout=command + '\n', stderr='')
                with patch.object(stall_capture.subprocess, 'run', return_value=process) as run:
                    stall_capture.record_ios_stall(path, dict(pid=pid))
                self.assertEqual(run.call_count, 2 if permitted else 1)
                if permitted:
                    self.assertEqual(run.call_args.args[0][:3], ['sample', str(pid), '3'])
                    self.assertNotIn('-mayDie', run.call_args.args[0])
                    self.assertEqual(run.call_args.kwargs['timeout'], 60)
            for invalid in (None, True, 1, -1, '123'):
                with patch.object(stall_capture.subprocess, 'run') as run:
                    stall_capture.record_ios_stall(path, dict(pid=invalid))
                    run.assert_not_called()

    def test_ios_stall_sampling_failure_does_not_change_acceptance(self):
        with TemporaryDirectory() as directory, patch.object(stall_capture.sys, 'platform', 'darwin'), \
                patch.object(stall_capture.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ps', 5)):
            stall_capture.record_ios_stall(Path(directory) / 'ios-native-ui.log', dict(pid=123))
            receipt = json.loads((Path(directory) / 'ios-webview-stall-123.json').read_text())
            self.assertEqual(receipt['status'], 'capture-error')
            self.assertIn('TimeoutExpired', receipt['error'])

    def test_app_stack_collection_does_not_wait_for_service_diagnostics(self):
        from threading import Event
        started, release, finished = Event(), Event(), Event()
        def service(*args):
            started.set()
            release.wait(2)
            finished.set()
        def command(args, **kwargs):
            if args[0] == 'sample':
                self.assertTrue(started.wait(.5))
                self.assertFalse(finished.is_set())
                Path(args[-1]).write_text('Call graph:\n Thread_123\n')
                release.set()
            return SimpleNamespace(returncode=0, stdout='/tmp/Fixture/Logistics Mobile.app/Logistics Mobile\n', stderr='')
        with TemporaryDirectory() as directory, patch.object(stall_capture.sys, 'platform', 'darwin'), patch(
                'mobile_build.validation.native_suite.screen_time_rpc_capture.capture_screen_time_services', side_effect=service), patch.object(
                stall_capture.subprocess, 'run', side_effect=command):
            path = Path(directory) / 'ios-native-ui.log'
            path.with_name('ios-native-ui-owned.json').write_text('{}')
            stall_capture.record_ios_stall(path, dict(pid=123))
            self.assertTrue(finished.is_set())

    def test_ios_stall_requires_thread_stacks_not_just_a_successful_tool_exit(self):
        for graph, status in (('Call graph:\n\nBinary Images:\n', 'empty-sample'),
                              ('Call graph:\n Thread_123 DispatchQueue_1\n', 'sampled')):
            with TemporaryDirectory() as directory, patch.object(stall_capture.sys, 'platform', 'darwin'):
                path = Path(directory) / 'ios-native-ui.log'
                def command(args, **kwargs):
                    if args[0] == 'sample':
                        Path(args[-1]).write_text(graph)
                    return SimpleNamespace(returncode=0,
                        stdout='/tmp/Fixture/Logistics Mobile.app/Logistics Mobile\n', stderr='')
                with patch.object(stall_capture.subprocess, 'run', side_effect=command):
                    stall_capture.record_ios_stall(path, dict(pid=123))
                receipt = json.loads(path.with_name('ios-webview-stall-123.json').read_text())
                self.assertEqual(receipt['status'], status)
                self.assertEqual(receipt['thread_stacks_present'], status == 'sampled')

    def test_late_stall_signal_preserves_process_unavailability_and_transport_timestamps(self):
        with TemporaryDirectory() as directory, patch.object(stall_capture.sys, 'platform', 'darwin'), \
                patch.object(stall_capture.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout='')) as run:
            path = Path(directory) / 'ios-native-ui.log'
            stall_capture.record_ios_stall(path, dict(pid=123, sent_ns=1))
            receipt = json.loads(path.with_name('ios-webview-stall-123.json').read_text())
            self.assertEqual(receipt['status'], 'process-unavailable')
            self.assertEqual(receipt['sent_ns'], 1)
            self.assertGreater(receipt['received_ns'], 1)
            self.assertEqual(run.call_count, 1)

    def test_real_preflight_accepts_valid_sources_and_blocks_invalid_sources_before_launch_or_reuse(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            tests = root / 'tests'
            tests.mkdir()
            source = tests / 'test_fixture.py'
            source.write_text('# TEST_STAGE = TestStage.SMOKE\nraise RuntimeError("must not import")\n')
            (root / 'test-structure.json').write_text(json.dumps(dict(schema=1, roots=[
                dict(owner='fixture', directory='tests', patterns=['test*.py'])])))
            with patch.object(runner, 'REPO', root), patch.object(sys, 'path', list(sys.path)), \
                    patch.object(runner, 'verify_prebuilt_ios', side_effect=RuntimeError('preflight accepted')) as prebuilt, \
                    patch.object(runner.subprocess, 'Popen') as process:
                with self.assertRaisesRegex(RuntimeError, 'preflight accepted'):
                    runner.run('ios', 'fixture', no_update=True)
                prebuilt.assert_called_once_with(local=False)
                prebuilt.reset_mock()
                source.write_text('# TEST_STAGE = TestStage.INVALID\n')
                for target in ('ios', 'android'):
                    for no_update in (False, True):
                        with self.subTest(target=target, no_update=no_update), \
                                self.assertRaisesRegex(ValueError, 'invalid TestStage member INVALID'):
                            runner.run(target, 'fixture', no_update=no_update, local=True)
                prebuilt.assert_not_called()
                process.assert_not_called()


class NativeReportTests(unittest.TestCase):
    def setUp(self):
        # Report/transport scenarios do not need to rescan the checkout for every launch.
        self.enterContext(patch('logistics_build.suite_structure.inventory', return_value=[]))

    def test_hosted_emulator_records_sdk_revision_and_current_software_backend(self):
        import os
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'emulator').mkdir()
            (root / 'emulator/source.properties').write_text('Pkg.Revision = 37.2.12\n')
            logs = root / 'logs'
            logs.mkdir()
            with patch.dict(os.environ, {'ANDROID_HOME': str(root)}):
                progress_monitor.record_android_emulator(logs)
            self.assertEqual(json.loads((logs / 'android-emulator.json').read_text()),
                             dict(revision='37.2.12', renderer='software'))

    def test_host_memory_identifies_process_pressure_without_reading_private_arguments(self):
        with TemporaryDirectory() as directory:
            proc = Path(directory)
            (proc / 'meminfo').write_text('MemTotal: 16384 kB\nMemAvailable: 1024 kB\nSwapFree: 0 kB\n')
            (proc / 'vmstat').write_text('oom_kill 2\n')
            for pid, name, rss in ((11, 'qemu-system', 8192), (12, 'java', 2048)):
                entry = proc / str(pid)
                entry.mkdir()
                (entry / 'status').write_text(f'Name: {name}\nVmRSS: {rss} kB\n')
                # Deliberately no cmdline or environ: only public status is needed.
            (proc / '13').mkdir()  # A process disappearing during sampling is harmless.
            row = progress_monitor.linux_host_memory(proc)
            self.assertEqual(row['oom_kill'], 2)
            self.assertEqual(row['memory_mib']['MemAvailable'], 1)
            self.assertEqual(row['processes'], [dict(pid=11, name='qemu-system', rss_kib=8192),
                                                dict(pid=12, name='java', rss_kib=2048)])

    def test_direct_owned_cleanup_bootstraps_real_manager_without_pythonpath(self):
        import sys, shutil
        import build_manager
        from logistics_build.guest_source_readiness import SHARED

        package = Path(build_manager.__file__).resolve().parent
        checkout = package.parents[1]
        shared = next(path for path in SHARED if (checkout / path / '__init__.py').is_file())
        code = '''
import runpy, sys
from pathlib import Path
sys.path = [p for p in sys.path if not ((Path(p)/'build_manager').is_dir() or (Path(p)/'commonUtils').is_dir())]
sys.path.insert(0, sys.argv[1])
sys.argv = [sys.argv[2], 'ios-cleanup']
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        with TemporaryDirectory() as directory:
            manager = Path(directory) / 'manager'
            staged_package = manager / package.relative_to(checkout)
            shutil.copytree(package, staged_package,
                            ignore=shutil.ignore_patterns('__pycache__'))
            # The imported SDK resolves its pinned dependency relative to its checkout.
            shutil.copytree(checkout / shared, manager / shared,
                            ignore=shutil.ignore_patterns('__pycache__', '.git', 'tests'))
            result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-c', code,
                str(staged_package.parent), str(REPO / 'mobile_build/validation/native_suite/runner.py')],
                cwd=directory, capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_owned_simulator_matches_sdk_and_cleanup_uses_its_saved_identity(self):
        old = dict(udid='old', name='iPhone', state='Booted', isAvailable=True,
                   deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro')
        current = dict(old, udid='current', state='Shutdown')
        client = Mock()
        client.devices.return_value = {'devices': {
            'com.apple.CoreSimulator.SimRuntime.iOS-26-5': [old],
            'com.apple.CoreSimulator.SimRuntime.iOS-27-0': [current]}}
        client.create.return_value = 'fresh-owned-device'
        client.matching.return_value = None
        with TemporaryDirectory() as directory:
            lease = Path(directory) / 'lease.json'
            device = ios_simulators.owned_ios_device(lease, client=client, sdk='27.1')
            record = json.loads(lease.read_text())
            self.assertEqual(device, 'fresh-owned-device')
            client.create.assert_called_once_with(record['name'], current['deviceTypeIdentifier'],
                'com.apple.CoreSimulator.SimRuntime.iOS-27-0')
            client.boot.assert_called_once_with(device, name=record['name'])
            with self.assertRaisesRegex(ValueError, 'previous owned'):
                ios_simulators.owned_ios_device(lease, client=client, sdk='27.1')
            ios_simulators.cleanup_owned_ios_device(lease, client=client)
            client.remove.assert_called_once_with(device, record['name'])
            self.assertTrue(json.loads(lease.read_text())['removed'])

    def test_owned_boot_failure_retains_cleanup_lease_and_foreign_label_is_refused(self):
        client = Mock()
        client.devices.return_value = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-0': [
            dict(udid='profile', name='iPad', state='Shutdown', isAvailable=True,
                 deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.iPad-Pro')]}}
        client.create.return_value = 'created-before-failure'
        client.boot.side_effect = RuntimeError('synthetic boot failure')
        with TemporaryDirectory() as directory:
            lease = Path(directory) / 'lease.json'
            with self.assertRaisesRegex(RuntimeError, 'boot failure'):
                ios_simulators.owned_ios_device(lease, client=client, sdk='27.1', ipad=True)
            record = json.loads(lease.read_text())
            self.assertEqual(record['device'], 'created-before-failure')
            lease.write_text(json.dumps(dict(record, name='Personal simulator')))
            with self.assertRaisesRegex(ValueError, 'ownership label'):
                ios_simulators.cleanup_owned_ios_device(lease, client=client)
            client.remove.assert_not_called()

    def test_owned_boot_timeout_preserves_phase_output_and_cleanup_identity(self):
        client = Mock()
        client.devices.return_value = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-1': [
            dict(udid='profile', name='iPhone Duo', state='Shutdown', isAvailable=True,
                 deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.iPhone-Duo')]}}
        client.create.return_value = 'owned-timeout'
        client.boot.side_effect = subprocess.TimeoutExpired(
            ['xcrun', 'simctl', 'bootstatus'], 180, output=b'Waiting on Data Migration', stderr=None)
        with TemporaryDirectory() as directory:
            lease = Path(directory) / 'lease.json'
            with self.assertRaises(subprocess.TimeoutExpired):
                ios_simulators.owned_ios_device(lease, client=client, sdk='27.1', duo=True)
            self.assertEqual(json.loads(lease.read_text())['device'], 'owned-timeout')
            evidence = json.loads(lease.with_name('ios-native-ui-boot-timeout.json').read_text())
            self.assertEqual(evidence['stdout'], 'Waiting on Data Migration')
            self.assertEqual(evidence['stderr'], '')
            self.assertEqual(evidence['timeout'], 180)
            self.assertEqual(evidence['command'], ['xcrun', 'simctl', 'bootstatus'])
            self.assertEqual(evidence['stage'], 'bootstatus')
            self.assertGreaterEqual(evidence['elapsed_seconds'], 0)
            self.assertEqual(evidence['lease_record'], json.loads(lease.read_text()))
            client.boot.assert_called_once_with('owned-timeout', name=evidence['lease_record']['name'])
            client.matching.return_value = None
            ios_simulators.cleanup_owned_ios_device(lease, client=client)
            self.assertTrue(json.loads(lease.read_text())['removed'])

    def test_hosted_boot_rechecks_existing_owned_device_after_inventory_stall(self):
        client = Mock()
        client.devices.return_value = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-1': [
            dict(udid='profile', name='iPhone Duo', state='Shutdown', isAvailable=True,
                 deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.iPhone-Duo')]}}
        client.create.return_value = 'owned-boot'
        inventory = subprocess.TimeoutExpired(['xcrun', 'simctl', 'list', 'devices'], 60)
        inventory.__context__ = subprocess.TimeoutExpired(
            ['xcrun', 'simctl', 'bootstatus'], 180, output=b'Waiting on Data Migration')
        client.boot.side_effect = inventory
        client.matching.side_effect = [inventory, {'state': 'Booting'}]
        with TemporaryDirectory() as directory, patch.object(ios_simulators.time, 'sleep'):
            lease = Path(directory) / 'lease.json'
            self.assertEqual(ios_simulators.owned_ios_device(
                lease, client=client, sdk='27.1', duo=True, recover_boot=True), 'owned-boot')
            record = json.loads(lease.read_text())
            proof = json.loads(lease.with_name('ios-native-ui-boot-timeout.json').read_text())
            self.assertTrue(proof['recovered'])
            self.assertEqual(proof['prior_timeout']['stdout'], 'Waiting on Data Migration')
            self.assertEqual(client.matching.call_count, 2)
            self.assertTrue(all(row.args == ('owned-boot', record['name']) for row in client.matching.call_args_list))
            client.boot.assert_called_once_with('owned-boot', name=record['name'])
            client.invoke.assert_called_once_with('bootstatus', 'owned-boot', '-b', timeout=25)
            client.remove.assert_not_called()

    def test_hosted_boot_does_not_accept_missing_or_shut_down_simulator(self):
        for row in (None, {'state': 'Shutdown'}):
            with self.subTest(row=row):
                client = Mock()
                client.matching.return_value = row
                self.assertFalse(ios_simulators.wait_for_hosted_boot(client, 'owned-boot', 'owned-label'))
                client.invoke.assert_not_called()

    def test_shared_test_app_is_reused_and_wrong_or_missing_builds_fail_before_launch(self):
        import os
        from unittest.mock import patch
        report = self.report()
        def revision(args, **kwargs):
            key = 'commonUtils_commit' if 'commonUtils' in args[2] else 'logistics_commit'
            return report['source'][key]
        def launch(command, *, stdout, **kwargs):
            self.assertIn('--no-update', command)
            stdout.write(report_verification.REPORT_PREFIX + json.dumps(report) + '\n')
            stdout.flush()
            return SimpleNamespace(wait=lambda **kwargs: 0)
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen', side_effect=launch) as process, \
                patch.object(runner.subprocess, 'check_output', side_effect=revision):
            previous = Path.cwd()
            os.chdir(directory)
            try:
                project = Path('build/logisticsmobile/ios/xcode')
                app = project / 'build/Debug-iphonesimulator/Logistics Mobile.app'
                (app / 'app/mobile').mkdir(parents=True)
                (app / 'Logistics Mobile').write_text('synthetic binary')
                (project / 'briefcase.toml').write_text('[briefcase]\n')
                Path('payload').mkdir()
                Path('payload/source.json').write_text(json.dumps(report['source']))
                manifest = app / 'app/mobile/source.json'
                manifest.write_text(json.dumps(report['source']))
                info = app / 'Info.plist'
                info.write_bytes(plistlib.dumps(dict(MainModule='tests.logisticsmobile')))
                for family in ('iphone', 'duo'):
                    # Separate jobs restore the same project, without rebuilding.
                    self.assertEqual(runner.run('ios', family, no_update=True), report)
                    self.assertEqual(manifest.read_text(), json.dumps(report['source']))
                self.assertEqual(process.call_count, 2)
                process.reset_mock()
                for source in (dict(report['source'], dirty=True),
                               dict(report['source'], logistics_commit='0' * 40),
                               dict(report['source'], commonUtils_commit='0' * 40)):
                    manifest.write_text(json.dumps(source))
                    with self.assertRaisesRegex(ValueError, 'different source'):
                        runner.run('ios', 'device', no_update=True)
                manifest.write_text(json.dumps(report['source']))
                info.write_bytes(plistlib.dumps(dict(MainModule='logisticsmobile')))
                with self.assertRaisesRegex(ValueError, 'test mode'):
                    runner.run('ios', 'device', no_update=True)
                (app / 'Logistics Mobile').unlink()
                with self.assertRaisesRegex(ValueError, 'missing'):
                    runner.run('ios', 'device', no_update=True)
                process.assert_not_called()
            finally:
                os.chdir(previous)

    def test_simulator_selection_keeps_duo_separate_from_renamed_iphone(self):
        def device(kind, name, state='Shutdown'):
            return dict(isAvailable=True, name=name, state=state, udid=name,
                        deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.' + kind)
        data = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-1': [
            device('iPhone-Duo', 'iPhone Duo', 'Booted'),
            device('iPhone-18-Pro', 'Review phone'), device('iPad-Pro', 'Review tablet')]}}
        self.assertEqual(ios_simulators.select_ios_device(data), 'Review phone')
        self.assertEqual(ios_simulators.select_ios_device(data, duo=True), 'iPhone Duo')
        self.assertEqual(ios_simulators.select_ios_device(data, ipad=True), 'Review tablet')
        data['devices']['com.apple.CoreSimulator.SimRuntime.iOS-27-1'].pop(0)
        with self.assertRaisesRegex(RuntimeError, 'Duo'):
            ios_simulators.select_ios_device(data, duo=True)

    def test_duo_gate_rejects_missing_poses_or_incomplete_rotation(self):
        samples = [dict(panel=panel, orientation=orientation, pose=dict(duo_capable=True))
                   for panel in ('workspaces', 'folder', 'comic', 'documentation')
                   for orientation in ('portrait', 'landscape-left', 'landscape-right')]
        report = dict(ui_review=dict(rotation_samples=samples))
        report_verification.verify_duo_rotation(report)
        for broken in (samples[:-1], [dict(row, pose=dict(duo_capable=False)) for row in samples], []):
            with self.assertRaises(ValueError):
                report_verification.verify_duo_rotation(dict(ui_review=dict(rotation_samples=broken)))

    def test_repeated_running_callback_keeps_one_exercise_per_app(self):
        coroutine, task = object(), Mock()
        exercise = Mock(return_value=coroutine)
        loop = Mock()
        loop.create_task.return_value = task
        app = SimpleNamespace(loop=loop)
        self.assertIs(report_verification.contract.start_native_check(app, exercise), task)
        self.assertIs(report_verification.contract.start_native_check(app, exercise), task)
        exercise.assert_called_once_with(app)
        loop.create_task.assert_called_once_with(coroutine)
        # A report being flushed must not trigger a second run either.
        task.done.return_value = True
        self.assertIs(report_verification.contract.start_native_check(app, exercise), task)
        self.assertEqual(loop.create_task.call_count, 1)
        other = SimpleNamespace(loop=loop)
        report_verification.contract.start_native_check(other, exercise)
        self.assertEqual(loop.create_task.call_count, 2)

    def test_native_report_requires_every_case_and_exact_source(self):
        source = dict(dirty=False,
            logistics_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
            commonUtils_commit=subprocess.check_output(['git', '-C', 'Python/commonUtils', 'rev-parse', 'HEAD'],
                                                       cwd=REPO, text=True).strip())
        report = dict(schema=1, suite='logistics-native-ui', target='android', backend='toga_android.app',
                      cases=list(report_verification.contract.CASES), expected_cases=list(report_verification.contract.CASES),
                      success=True, error='', source=source)
        with TemporaryDirectory() as directory:
            log, output = Path(directory) / 'native.log', Path(directory) / 'native.json'
            def write(data):
                log.write_text('native stdout: ' + report_verification.REPORT_PREFIX + json.dumps(data) + '\n')
            write(report)
            self.assertEqual(report_verification.verify_logged_report(log, 'android', output), report)
            for changes in (dict(cases=[]),
                            dict(cases=[case for case in report['cases'] if case != 'native_rotation_safe_areas']),
                            dict(success=False), dict(backend='toga_dummy.app'),
                            dict(source=dict(source, dirty=True)),
                            dict(source=dict(source, logistics_commit='0' * 40))):
                write(dict(report, **changes))
                with self.assertRaises(ValueError):
                    report_verification.verify_logged_report(log, 'android', output)

    def test_chunked_local_report_requires_complete_matching_snapshot(self):
        source = dict(dirty=True, source_sha256='a' * 64,
            logistics_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
            commonUtils_commit=subprocess.check_output(['git', '-C', 'Python/commonUtils', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip())
        report = dict(schema=1, suite='logistics-native-ui', target='ios', backend='toga_iOS.app',
                      cases=list(report_verification.contract.CASES), expected_cases=list(report_verification.contract.CASES),
                      success=True, error='', source=source)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            log, output, manifest = root / 'run.log', root / 'result.json', root / 'source.json'
            manifest.write_text(json.dumps(source))
            encoded = base64.b64encode(json.dumps(report).encode()).decode()
            parts = [encoded[index:index+450] for index in range(0, len(encoded), 450)]
            lines = ['LOGISTICS_NATIVE_UI_CHUNK=' + json.dumps(dict(index=index, count=len(parts), encoding='base64', data=data)) for index, data in enumerate(parts)]
            log.write_text('\n'.join(lines))
            self.assertEqual(report_verification.verify_logged_report(log, 'ios', output, local_manifest=manifest), report)
            with self.assertRaises(ValueError):
                report_verification.verify_logged_report(log, 'ios', output)
            for invalid in (lines[:-1], lines + lines[:1], lines[::-1]):
                log.write_text('\n'.join(invalid))
                with self.assertRaises(ValueError):
                    report_verification.verify_logged_report(log, 'ios', output, local_manifest=manifest)
            log.write_text('\n'.join(lines))
            manifest.write_text(json.dumps(source | {'source_sha256': 'b' * 64}))
            with self.assertRaises(ValueError):
                report_verification.verify_logged_report(log, 'ios', output, local_manifest=manifest)

    def report(self):
        return dict(schema=1, suite='logistics-native-ui', target='ios', backend='toga_iOS.app',
            cases=list(report_verification.contract.CASES), expected_cases=list(report_verification.contract.CASES),
            success=True, error='', source=dict(dirty=False,
                logistics_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
                commonUtils_commit=subprocess.check_output(['git', '-C', 'Python/commonUtils', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()))

    def test_simulator_file_rejects_missing_and_previous_results(self):
        import os
        from unittest.mock import patch
        from types import SimpleNamespace
        report = self.report()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'Library/Caches/logistics-native-ui-result.json'
            path.parent.mkdir(parents=True)
            result = SimpleNamespace(returncode=0, stdout=directory)
            with patch.object(runner.subprocess, 'run', return_value=result):
                self.assertIsNone(report_verification.read_simulator_report('device', 2_000_000_000))
                path.write_text(json.dumps(report))
                os.utime(path, ns=(1_000_000_000, 1_000_000_000))
                self.assertIsNone(report_verification.read_simulator_report('device', 2_000_000_000))
                os.utime(path, ns=(3_000_000_000, 3_000_000_000))
                self.assertEqual(report_verification.read_simulator_report('device', 2_000_000_000), report)

    def test_lost_log_exit_marker_uses_only_complete_verified_file(self):
        import os
        from unittest.mock import patch
        report = self.report()
        def revision(args, **kwargs):
            key = 'commonUtils_commit' if 'commonUtils' in args[2] else 'logistics_commit'
            return report['source'][key]
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen') as process, \
                patch.object(runner.subprocess, 'check_output', side_effect=revision):
            process.return_value.wait.return_value = 200
            previous = Path.cwd()
            os.chdir(directory)
            try:
                with patch.object(runner, 'read_simulator_report', return_value=report):
                    self.assertEqual(runner.run('ios', 'device'), report)
                    transport = json.loads(Path('logs/ios-report-transport.json').read_text())
                    self.assertEqual(transport['briefcase_exit_code'], 200)
                    with self.assertRaisesRegex(ValueError, 'independent system windows'):
                        runner.run('ios', 'device', require_independent_windows=True)
                for invalid in (dict(report, success=False), dict(report, cases=[]),
                                dict(report, source=dict(report['source'], logistics_commit='0' * 40))):
                    with patch.object(runner, 'read_simulator_report', return_value=invalid):
                        with self.assertRaises(ValueError):
                            runner.run('ios', 'device')
            finally:
                os.chdir(previous)

    def test_fatal_fault_is_retained_without_a_json_result_or_stale_previous_device(self):
        import os
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache, logs = root / 'Library/Caches', root / 'logs'
            cache.mkdir(parents=True)
            logs.mkdir()
            fault = cache / 'logistics-native-ui-fault.log'
            fault.write_text('Fatal Python error: Segmentation fault\nNative callback stack')
            os.utime(fault, ns=(3_000_000_000, 3_000_000_000))
            (logs / 'ios-native-ui-cached.json').write_text('previous phone success')
            (logs / 'ios-native-ui-error.txt').write_text('previous phone error')
            result = SimpleNamespace(returncode=0, stdout=str(root))
            with patch.object(runner.subprocess, 'run', return_value=result):
                self.assertIsNone(report_verification.read_simulator_report('duo', 2_000_000_000, diagnostics=logs))
                self.assertEqual((logs / 'ios-native-ui-fault.log').read_text(), fault.read_text())
                self.assertFalse((logs / 'ios-native-ui-cached.json').exists())
                self.assertFalse((logs / 'ios-native-ui-error.txt').exists())
                os.utime(fault, ns=(1_000_000_000, 1_000_000_000))
                self.assertIsNone(report_verification.read_simulator_report('duo', 2_000_000_000, diagnostics=logs))
                self.assertFalse((logs / 'ios-native-ui-fault.log').exists())

    def test_native_fault_logger_uses_a_real_file_not_the_os_log_stream(self):
        from unittest.mock import patch
        with TemporaryDirectory() as directory, patch('faulthandler.enable') as enable:
            with report_verification.contract.enable_native_fault_log(directory) as stream:
                self.assertGreaterEqual(stream.fileno(), 0)
                enable.assert_called_once_with(stream, all_threads=True)

    def test_rejected_simulator_report_and_traceback_are_retained(self):
        import os
        from unittest.mock import patch
        rejected = dict(self.report(), success=False, cases=[], error='AssertionError: iPad fixture')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / 'Library/Caches'
            cache.mkdir(parents=True)
            result = cache / 'logistics-native-ui-result.json'
            error = cache / 'logistics-native-ui-error.txt'
            result.write_text(json.dumps(rejected))
            error.write_text('Traceback: actual iPad fixture\nAssertionError: iPad fixture\n')
            for path in (result, error):
                os.utime(path, ns=(3_000_000_000, 3_000_000_000))
            logs = root / 'logs'
            with patch.object(runner.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=str(root))):
                actual = report_verification.read_simulator_report('ipad-device', 2_000_000_000, diagnostics=logs)
            validated = logs / 'ios-native-ui.json'
            with self.assertRaises(ValueError):
                report_verification.verify_report(actual, 'ios', validated)
            self.assertFalse(validated.exists())
            self.assertEqual(json.loads((logs / 'ios-native-ui-cached.json').read_text()), rejected)
            self.assertEqual((logs / 'ios-native-ui-error.txt').read_text(), error.read_text())
            self.assertNotIn('iphone', (logs / 'ios-native-ui-error.txt').read_text())

    def test_diagnostics_use_failed_owned_device_without_relaunch(self):
        import os
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                Path('logs').mkdir()
                Path('logs/ios-native-ui-device.json').write_text(json.dumps(dict(
                    device='failed-ipad', started_ns=123)))
                Path('logs/ios-native-ui-owned.json').write_text(json.dumps(dict(
                    device='failed-ipad', name='Logistics Native Gate unit')))
                events = []
                def capture(device, started, **kwargs):
                    events.append(('capture', device, started))
                def run(command, **kwargs):
                    events.append(('command', command))
                    return SimpleNamespace(stdout=b'', stderr=b'')
                with patch.object(ios_failure_diagnostics, 'read_simulator_report', side_effect=capture), \
                        patch.object(ios_simulators, 'find_available_ios_device', side_effect=AssertionError('Wrong-device fallback')), \
                        patch.object(runner.subprocess, 'run', side_effect=run), \
                        patch.object(runner.Path, 'home', return_value=Path(directory)):
                    ios_failure_diagnostics.collect_ios_failure_diagnostics()
                self.assertEqual(events[0], ('capture', 'failed-ipad', 123))
                self.assertEqual(events[1][1][3], 'failed-ipad')
                self.assertFalse(any('launch' in command for kind, command, *rest in events if kind == 'command'))
                self.assertFalse(Path('logs/ios-launch.result').exists())
            finally:
                os.chdir(previous)

    def test_unresponsive_simulator_does_not_suppress_host_diagnostics(self):
        import os
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                Path('logs').mkdir()
                Path('logs/ios-native-ui-owned.json').write_text(json.dumps(dict(device='boot-stalled', name='Logistics Native Gate unit')))
                Path('logs/ios-native-ui-device.json').write_text(json.dumps(dict(device='boot-stalled', started_ns=123)))
                commands = []
                def run(command, **kwargs):
                    commands.append(command)
                    if 'spawn' in command or 'get_app_container' in command:
                        raise subprocess.TimeoutExpired(command, 60)
                    if command[0] == 'ps':
                        return SimpleNamespace(stdout='123 1 S 0 2048 Simulator\n', stderr='')
                    kwargs['stdout'].write('host evidence\n')
                    return SimpleNamespace(returncode=0)
                with patch.object(runner.subprocess, 'run', side_effect=run), \
                        patch.object(runner.Path, 'home', return_value=Path(directory)):
                    ios_failure_diagnostics.collect_ios_failure_diagnostics()
                self.assertIn('timed out', Path('logs/ios-system.log').read_text())
                self.assertFalse(Path('logs/ios-launch.result').exists())
                self.assertFalse(any('launch' in command for command in commands))
                for name in ('host-memory.txt', 'host-vm.txt', 'host-webkit-processes.txt'):
                    self.assertTrue((Path('logs') / name).read_text())
                self.assertEqual(commands[0][3], 'boot-stalled')
                self.assertEqual(json.loads(Path('logs/ios-cache-capture.json').read_text())['status'], 'unavailable')
            finally:
                os.chdir(previous)

    def test_process_failures_without_verified_result_still_fail(self):
        import os
        from unittest.mock import patch
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen') as process:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                for code in (1, 200, -15):
                    process.return_value.wait.return_value = code
                    with patch.object(runner, 'read_simulator_report', return_value=None):
                        with self.assertRaises(RuntimeError):
                            runner.run('ios', 'device')
            finally:
                os.chdir(previous)

    def test_successful_native_reports_do_not_hide_unhandled_errors(self):
        import os
        from unittest.mock import patch
        markers = ('Error in handler: fixture', 'Error in handler cleanup: fixture',
                   'Error in async handler: fixture', 'Error in async handler cleanup: fixture',
                   'Task exception was never retrieved', 'Task was destroyed but it is pending',
                   'Exception in callback fixture',
                   'objc: -[UIColor release]: message sent to deallocated instance 0x1234')
        with TemporaryDirectory() as directory:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                for target, transport in (('ios', 'stdout'), ('ios', 'simulator-file'), ('android', 'stdout')):
                    for marker in markers:
                        with self.subTest(target=target, transport=transport, marker=marker):
                            report = self.report()
                            report.update(target=target, backend='toga_iOS.app' if target == 'ios' else 'toga_android.app')
                            def revision(args, **kwargs):
                                key = 'commonUtils_commit' if 'commonUtils' in args[2] else 'logistics_commit'
                                return report['source'][key]
                            def launch(command, *, stdout, **kwargs):
                                if transport == 'stdout':
                                    stdout.write(report_verification.REPORT_PREFIX + json.dumps(report) + '\n')
                                stdout.write('native-log: ' + marker + '\n')
                                stdout.flush()
                                return SimpleNamespace(wait=lambda **kwargs: 0)
                            with patch.object(runner.subprocess, 'Popen', side_effect=launch), \
                                    patch.object(runner.subprocess, 'check_output', side_effect=revision), \
                                    patch.object(runner, 'read_simulator_report', return_value=report):
                                with self.assertRaisesRegex(ValueError, 'Unhandled native app error'):
                                    runner.run(target, 'device')
            finally:
                os.chdir(previous)

    def test_failed_stdout_preserves_assertion_without_accepting_failed_exit(self):
        import os
        from unittest.mock import patch
        report = self.report()
        def launch(command, *, stdout, **kwargs):
            stdout.write(report_verification.REPORT_PREFIX + json.dumps(report) + '\n')
            stdout.flush()
            return SimpleNamespace(wait=lambda **kwargs: 232)
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen', side_effect=launch), \
                patch.object(runner, 'read_simulator_report', side_effect=AssertionError('No simulator probe needed')):
            previous = Path.cwd()
            os.chdir(directory)
            try:
                for error in ('AssertionError: Previous page overlaps Home indicator', None):
                    report['error'] = error
                    report['success'] = not error
                    with self.assertRaisesRegex(RuntimeError, error or 'process failed after reporting'):
                        runner.run('ios', 'device')
                    saved = json.loads(Path('logs/ios-native-ui-stdout.json').read_text())
                    self.assertEqual(saved['error'], error)
            finally:
                os.chdir(previous)

    def test_complete_stdout_does_not_depend_on_simulator_service(self):
        import os
        from unittest.mock import patch
        report = self.report()
        def revision(args, **kwargs):
            key = 'commonUtils_commit' if 'commonUtils' in args[2] else 'logistics_commit'
            return report['source'][key]
        def launch(command, *, stdout, **kwargs):
            import sys
            self.assertEqual(command[:4], [sys.executable, '-u', '-m', 'briefcase'])
            stdout.write(report_verification.REPORT_PREFIX + json.dumps(report) + '\n')
            stdout.flush()
            return SimpleNamespace(wait=lambda **kwargs: code)
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen', side_effect=launch), \
                patch.object(runner.subprocess, 'check_output', side_effect=revision), \
                patch.object(runner, 'read_simulator_report', side_effect=AssertionError('Simulator service unavailable')) as cache:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                for code in (0, 200):
                    self.assertEqual(runner.run('ios', 'device'), report)
                    transport = json.loads(Path('logs/ios-report-transport.json').read_text())
                    self.assertEqual(transport['transport'], 'stdout')
                    self.assertEqual(transport['briefcase_exit_code'], code)
                cache.assert_not_called()
            finally:
                os.chdir(previous)

    def test_failed_structured_stdout_cannot_fall_back_to_successful_cache(self):
        import os
        from unittest.mock import patch
        report = self.report()
        def revision(args, **kwargs):
            key = 'commonUtils_commit' if 'commonUtils' in args[2] else 'logistics_commit'
            return report['source'][key]
        def launch(command, *, stdout, **kwargs):
            stdout.write(report_verification.REPORT_PREFIX + json.dumps(emitted) + '\n')
            stdout.flush()
            return SimpleNamespace(wait=lambda **kwargs: 0)
        with TemporaryDirectory() as directory, patch.object(runner.subprocess, 'Popen', side_effect=launch), \
                patch.object(runner.subprocess, 'check_output', side_effect=revision), \
                patch.object(runner, 'read_simulator_report', return_value=report) as cache:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                for emitted in (dict(report, success=False), dict(report, cases=[]),
                                dict(report, source=dict(report['source'], logistics_commit='0' * 40))):
                    with self.assertRaises(ValueError):
                        runner.run('ios', 'device')
                cache.assert_not_called()
                self.assertFalse(Path('logs/ios-native-ui.json').exists())
            finally:
                os.chdir(previous)


    def test_android_reuse_rejects_normal_apps_and_mismatched_payloads(self):
        import io
        import os
        import zipfile
        with TemporaryDirectory() as directory:
            previous=Path.cwd();os.chdir(directory)
            try:
                apk=Path('build/logisticsmobile/android/gradle/app/build/outputs/apk/debug/app-debug.apk')
                apk.parent.mkdir(parents=True);Path('payload').mkdir()
                source={'dirty':True,'source_sha256':'a'*64}
                Path('payload/source.json').write_text(json.dumps(source))
                def package(tests):
                    stream=io.BytesIO()
                    with zipfile.ZipFile(stream,'w') as application:
                        application.writestr('mobile/source.json',json.dumps(source))
                        if tests:application.writestr('tests/logisticsmobile/__main__.pyc',b'synthetic test bytecode')
                    with zipfile.ZipFile(apk,'w') as archive:archive.writestr('assets/chaquopy/app.imy',stream.getvalue())
                package(False)
                with self.assertRaisesRegex(ValueError,'matching native test'):prebuilt_apps.verify_prebuilt_android(local=True)
                package(True);prebuilt_apps.verify_prebuilt_android(local=True)
                manager_source = dict(fingerprint='c'*64, logistics_commit='d'*40, commonUtils_commit='e'*40,
                                      dirty=True, commonUtils_dirty=False)
                source.update({key: manager_source[key] for key in ('logistics_commit','commonUtils_commit','commonUtils_dirty')})
                source['manager_source_fingerprint'] = manager_source['fingerprint']
                Path('payload/source.json').write_text(json.dumps(source))
                package(True)
                prebuilt_apps.verify_prebuilt_android(manager_source=manager_source)
                with self.assertRaisesRegex(ValueError, 'captured Build Manager source'):
                    prebuilt_apps.verify_prebuilt_android(manager_source=dict(manager_source, fingerprint='f'*64))
                Path('payload/source.json').write_text(json.dumps(dict(source,source_sha256='b'*64)))
                with self.assertRaisesRegex(ValueError,'matching native test'):prebuilt_apps.verify_prebuilt_android(local=True)
            finally:os.chdir(previous)

    def test_hosted_android_reuse_checks_exact_test_apk_before_launch_and_disables_rebuild(self):
        import io
        import os
        import zipfile
        with TemporaryDirectory() as directory:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                apk = Path('build/logisticsmobile/android/gradle/app/build/outputs/apk/debug/app-debug.apk')
                apk.parent.mkdir(parents=True)
                Path('payload').mkdir()
                source = dict(source_sha256='a' * 64, logistics_commit='1' * 40,
                              commonUtils_commit='2' * 40, dirty=False)
                Path('payload/source.json').write_text(json.dumps(source))
                def package(tests=True, sha='a' * 64):
                    stream = io.BytesIO()
                    with zipfile.ZipFile(stream, 'w') as application:
                        application.writestr('mobile/source.json', json.dumps(dict(source, source_sha256=sha)))
                        if tests:
                            application.writestr('tests/logisticsmobile/__main__.pyc', b'test bytecode')
                    with zipfile.ZipFile(apk, 'w') as archive:
                        archive.writestr('assets/chaquopy/app.imy', stream.getvalue())
                with patch.object(runner, 'Thread'), patch.object(runner, 'record_host_memory'), \
                        patch.object(runner, 'record_android_emulator'), \
                        patch.object(runner.subprocess, 'check_output', side_effect=lambda argv, **kwargs:
                            source['commonUtils_commit' if 'commonUtils' in argv[2] else 'logistics_commit']), \
                        patch.object(runner.subprocess, 'Popen', side_effect=RuntimeError('verified launch')) as launch:
                    for tests, sha in ((False, 'a' * 64), (True, 'b' * 64)):
                        package(tests, sha)
                        with self.assertRaisesRegex(ValueError, 'matching native test'):
                            runner.run('android', 'hosted-emulator', no_update=True)
                        launch.assert_not_called()
                    for invalid in (dict(source, dirty=True), dict(source, logistics_commit='3' * 40),
                                    dict(source, commonUtils_commit='4' * 40), dict(source, source_sha256='invalid')):
                        # APK and restored manifest can agree yet belong to another checkout.
                        stream = io.BytesIO()
                        with zipfile.ZipFile(stream, 'w') as application:
                            application.writestr('mobile/source.json', json.dumps(invalid))
                            application.writestr('tests/logisticsmobile/__main__.pyc', b'test bytecode')
                        with zipfile.ZipFile(apk, 'w') as archive:
                            archive.writestr('assets/chaquopy/app.imy', stream.getvalue())
                        Path('payload/source.json').write_text(json.dumps(invalid))
                        with self.assertRaisesRegex(ValueError, 'different source'):
                            runner.run('android', 'hosted-emulator', no_update=True)
                        launch.assert_not_called()
                    Path('payload/source.json').write_text(json.dumps(source))
                    package()
                    with self.assertRaisesRegex(RuntimeError, 'verified launch'):
                        runner.run('android', 'hosted-emulator', no_update=True)
                    command = launch.call_args.args[0]
                    self.assertIn('--no-update', command)
                    self.assertIn('--test', command)
                    self.assertIn('--shutdown-on-exit', command)
                    self.assertIn('--Xemulator=-no-window', command)
            finally:
                os.chdir(previous)

    def test_local_ios_cached_app_requires_exact_dirty_manifest(self):
        import os
        from unittest.mock import patch
        source=dict(self.report()['source'],dirty=True,source_sha256='c'*64)
        def revision(argv, **kwargs):
            return source['commonUtils_commit' if 'commonUtils' in argv[2] else 'logistics_commit']
        with TemporaryDirectory() as directory, patch.object(runner.subprocess,'check_output',side_effect=revision):
            previous=Path.cwd();os.chdir(directory)
            try:
                project=Path('build/logisticsmobile/ios/xcode');app=project/'build/Debug-iphonesimulator/Logistics Mobile.app'
                (app/'app/mobile').mkdir(parents=True);(app/'Logistics Mobile').write_bytes(b'synthetic')
                (project/'briefcase.toml').write_text('[briefcase]\n');(app/'Info.plist').write_bytes(plistlib.dumps(dict(MainModule='tests.logisticsmobile')))
                Path('payload').mkdir();Path('payload/source.json').write_text(json.dumps(source))
                manifest=app/'app/mobile/source.json';manifest.write_text(json.dumps(source))
                with self.assertRaisesRegex(ValueError,'different source'):prebuilt_apps.verify_prebuilt_ios()
                prebuilt_apps.verify_prebuilt_ios(local=True)
                manifest.write_text(json.dumps(dict(source,source_sha256='d'*64)))
                with self.assertRaisesRegex(ValueError,'different source'):prebuilt_apps.verify_prebuilt_ios(local=True)
            finally:os.chdir(previous)

    def test_local_checkpoints_are_streamed_from_a_real_child_log(self):
        from contextlib import redirect_stdout
        import io
        import sys
        import time
        from threading import Event,Thread
        with TemporaryDirectory() as directory:
            path=Path(directory)/'native.log';path.touch();stopped=Event();output=io.StringIO()
            worker=Thread(target=progress_monitor.follow_native_log,args=(path,stopped))
            section=json.dumps(dict(name='rotation-panel',details={'panel':'synthetic'},elapsed_s=1.25))
            code='print("LOGISTICS_NATIVE_CASE=synthetic-native");print('+repr('LOGISTICS_NATIVE_TIMING='+section)+')'
            with redirect_stdout(output):
                worker.start()
                try:
                    with path.open('w') as stream:subprocess.run([sys.executable,'-c',code],stdout=stream,check=True,timeout=10)
                    deadline=time.monotonic()+2
                    while 'Native section:' not in output.getvalue() and time.monotonic()<deadline:time.sleep(.01)
                finally:stopped.set();worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertIn('Native checkpoint: synthetic-native',output.getvalue())
            self.assertIn('Native section: rotation-panel',output.getvalue())
            self.assertIn('1.25s',output.getvalue())

    def test_failed_local_launch_stops_its_progress_reader(self):
        import os
        from threading import Event
        from unittest.mock import patch
        retired=Event();original=runner.follow_native_log
        def progress(path,stopped):
            try:original(path,stopped)
            finally:retired.set()
        with TemporaryDirectory() as directory:
            previous=Path.cwd();os.chdir(directory)
            try:
                with patch.object(runner, 'follow_native_log',side_effect=progress), patch.object(runner.subprocess,'Popen',side_effect=OSError('synthetic missing tool')):
                    with self.assertRaisesRegex(OSError,'synthetic missing tool'):runner.run('ios','synthetic',local=True)
                self.assertTrue(retired.is_set())
            finally:os.chdir(previous)

    def test_local_ios_open_call_has_a_separate_deadline(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'ios-native-ui.log'
            cases = (([runner.IOS_LAUNCH_STARTED], True),
                     ([runner.IOS_LAUNCH_STARTED, runner.IOS_LAUNCH_FINISHED], False))
            for lines, stalls in cases:
                with self.subTest(stalls=stalls), patch.object(runner, 'LOCAL_IOS_LAUNCH_TIMEOUT_S', .05), \
                        patch.object(runner, 'IOS_RUN_TIMEOUT_S', 5):
                    delay = 10 if stalls else 1.5
                    output = '\n'.join(lines)
                    code = f'import time; print({output!r}, flush=True); time.sleep({delay})'
                    args = ([sys.executable, '-c', code], path, 'ios')
                    if stalls:
                        with self.assertRaises(runner.SimulatorLaunchTimeout):
                            runner._run_briefcase(*args, local=True, logs=path.parent)
                    else:
                        self.assertEqual(runner._run_briefcase(*args, local=True, logs=path.parent), 0)


class IgnoredNativeCallbackTests(unittest.TestCase):
    def test_ctypes_callback_exception_is_a_native_validation_failure(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'ios-native-ui.log'
            path.write_text('Exception ignored on calling ctypes callback function: objc setter\n'
                            "TypeError: cannot create weak reference to 'NoneType' object\n")
            with self.assertRaisesRegex(ValueError, 'Unhandled native app error'):
                report_verification.verify_native_diagnostics(path)


class NativeEvidenceRetentionTests(unittest.TestCase):
    def test_failed_notebook_capture_retains_diagnostics_from_cache_and_tar(self):
        import io
        import tarfile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / 'cache'
            notebook = cache / 'notebook-image-evidence'
            notebook.mkdir(parents=True)
            files = {
                'LocalCrypt-capture-failure.json': b'{}',
                'LocalCrypt-capture-failure-current.png': b'current background',
                'LocalCrypt-capture-failure-clipboard.png': b'clipboard result',
            }
            for name, content in files.items():
                (notebook / name).write_bytes(content)
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w') as archive:
                archive.add(notebook, arcname=notebook.name)
            data.seek(0)
            for output, manifest in (
                (root / 'ios', evidence_retention.retain_native_cache(cache, root / 'ios', 0)),
                (root / 'android', evidence_retention.retain_native_tar(data, root / 'android', 0)),
            ):
                self.assertEqual({entry['name'] for entry in manifest},
                                 {f'{notebook.name}/{name}' for name in files})
                for name, content in files.items():
                    self.assertEqual((output / f'{notebook.name}--{name}').read_bytes(), content)

    def test_fixed_files_fresh_only_manifest_and_old_output_removed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); cache = root/'cache'; cache.mkdir()
            fresh = cache/'pdf-edge-left.png'; fresh.write_bytes(b'png')
            old = cache/'pdf-edge-right.png'; old.write_bytes(b'old')
            runner.os.utime(old, ns=(1, 1))
            output = root/'output'; output.mkdir()
            (output/'pdf-edge-right.png').write_bytes(b'previous-run')
            result = evidence_retention.retain_native_cache(cache, output, fresh.stat().st_mtime_ns)
            self.assertEqual([row['name'] for row in result], ['pdf-edge-left.png'])
            self.assertEqual(result[0]['sha256'], evidence_retention.hashlib.sha256(b'png').hexdigest())
            self.assertFalse((output/'pdf-edge-right.png').exists())
            self.assertEqual(json.loads((output/'manifest.json').read_text())['artifacts'], result)

    def test_symlink_source_and_destination_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); cache = root/'cache'; cache.mkdir()
            secret = root/'secret'; secret.write_bytes(b'preserve')
            (cache/'pdf-edge-left.png').symlink_to(secret)
            with self.assertRaises(ValueError):
                evidence_retention.retain_native_cache(cache, root/'out', 0)
            output = root/'output'; output.symlink_to(cache, target_is_directory=True)
            with self.assertRaises(ValueError):
                evidence_retention.retain_native_evidence([], output, 0)
            self.assertEqual(secret.read_bytes(), b'preserve')

    def test_archive_traversal_links_duplicate_oversize_rejected_before_write(self):
        import io
        import tarfile
        for name, kind, size in (('../secret', tarfile.REGTYPE, 1),
                ('pdf-edge-left.png', tarfile.SYMTYPE, 0),
                ('pdf-edge-left.png', tarfile.REGTYPE, evidence_retention.EVIDENCE_FILE_LIMIT+1)):
            with self.subTest(name=name, kind=kind, size=size), TemporaryDirectory() as directory:
                data = io.BytesIO()
                with tarfile.open(fileobj=data, mode='w') as archive:
                    item = tarfile.TarInfo(name); item.type = kind; item.size = size
                    archive.addfile(item, io.BytesIO(b'x'*size) if kind == tarfile.REGTYPE else None)
                data.seek(0)
                with self.assertRaises(ValueError):
                    evidence_retention.retain_native_tar(data, Path(directory)/'out', 0)
                self.assertFalse((Path(directory)/'out').exists())
        entry = ('pdf-edge-left.png', 1, True, 1, lambda count: b'x')
        with TemporaryDirectory() as directory, self.assertRaises(ValueError):
            evidence_retention.retain_native_evidence([entry, entry], Path(directory)/'out', 0)

    def test_total_and_short_read_bounds(self):
        with TemporaryDirectory() as directory:
            entry = ('pdf-edge-left.png', 1, True, 2, lambda count: b'x')
            with self.assertRaises(ValueError):
                evidence_retention.retain_native_evidence([entry], Path(directory)/'out', 0)
            entries = [(name, 1, True, 2, lambda count: b'xx') for name in evidence_retention.NATIVE_EVIDENCE[:2]]
            with patch.object(evidence_retention, 'EVIDENCE_TOTAL_LIMIT', 3), self.assertRaises(ValueError):
                evidence_retention.retain_native_evidence(entries, Path(directory)/'out', 0)

    def test_owned_android_mismatch_never_contacts_adb(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory)/'lease.json'; record = dict(serial='owned')
            marker.write_text(json.dumps(record)); emulator = SimpleNamespace(marker=marker, verify=Mock())
            with patch.object(runner.subprocess, 'Popen') as launch, self.assertRaises(ValueError):
                evidence_retention.collect_owned_android_evidence(emulator, record, 'other', 0, directory)
            launch.assert_not_called(); emulator.verify.assert_not_called()

    def test_owned_ios_lease_and_matching_required_before_container_read(self):
        with TemporaryDirectory() as directory:
            lease = Path(directory) / 'ios-native-ui-owned.json'
            owner = dict(device='owned', name='Logistics Native Gate example')
            lease.write_text(json.dumps(owner)); client = Mock()
            client.matching.return_value = None
            with patch.object(runner.subprocess, 'check_output') as command, self.assertRaises(ValueError):
                evidence_retention.collect_leased_ios_evidence(client, lease, owner, 'owned', 0, directory)
            client.matching.assert_called_once_with('owned', owner['name'])
            command.assert_not_called()
            cache = Path(directory)/'container/Library/Caches'; cache.mkdir(parents=True)
            (cache/'pdf-edge-left.png').write_bytes(b'actual')
            client.matching.reset_mock()
            client.matching.side_effect = [
                subprocess.TimeoutExpired(['xcrun', 'simctl', 'list', 'devices', '--json'], 60),
                dict(udid='owned'),
            ]
            with (patch('build_manager.apple_simulators.AppleSimulators', return_value=client),
                  patch.object(runner.subprocess, 'check_output', return_value=str(cache.parents[1])) as command):
                result = evidence_retention.collect_owned_ios_evidence('owned', 0, directory)
            self.assertEqual([call.args for call in client.matching.call_args_list],
                             [('owned', owner['name'])] * 2)
            self.assertEqual(result[0]['name'], 'pdf-edge-left.png')
            self.assertEqual(command.call_args.args[0][3:5], ['owned', 'io.github.ispaure.logisticsmobile'])

    def test_primary_exception_preserved_and_collection_only_failure_raises(self):
        failure = RuntimeError('native failed'); secondary = ValueError('collection failed')
        collector = Mock(side_effect=secondary)
        with TemporaryDirectory() as directory:
            evidence_retention.finish_native_evidence(collector, 'owned', 0, directory, failure)
            self.assertIn('collection failed', failure.__notes__[0])
            self.assertTrue((Path(directory)/'native-evidence-error.json').exists())
            with self.assertRaises(ValueError) as raised:
                evidence_retention.finish_native_evidence(collector, 'owned', 0, directory)
            self.assertIs(raised.exception, secondary)

    def test_run_collects_after_body_before_return_and_preserves_body_error(self):
        calls = []; collector = Mock(side_effect=lambda *args: calls.append('collect'))
        logs = Path('alternate-logs')
        with patch.object(runner, '_run_once', side_effect=lambda *args, **kwargs: calls.append('body') or {'passed': True}) as run_body:
            result = runner.run('android', 'owned', local=True, evidence_collector=collector, logs=logs)
        self.assertEqual(run_body.call_args.kwargs['logs'], logs)
        self.assertEqual(collector.call_args.args[2], logs)
        self.assertEqual(calls, ['body', 'collect']); self.assertTrue(result['passed'])
        primary = RuntimeError('body')
        with patch.object(runner, '_run_once', side_effect=primary):
            with self.assertRaises(RuntimeError) as raised:
                runner.run('android', 'owned', local=True, evidence_collector=collector)
        self.assertIs(raised.exception, primary)

    def test_progress_timings_uses_literal_not_diagnostic_position(self):
        source = (REPO/'mobile_build/validation/probe_runner/ios.py').read_text()
        self.assertIn("timings = self.cache / 'logistics-native-ui-timings.json'", source)
        self.assertNotIn('NATIVE_UI_EVIDENCE[0]', source)
