"""Run the outgoing-share journey with a generated endpoint on one owned Android emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import unquote

from logistics_build.build_retention import scratch
from mobile_build.deployment import manager_settings
from mobile_build.validation.probe_runner.android import run_android
from mobile_build.validation.probe_runner.probes import STORAGE_QA_BUNDLE
from mobile_build.validation.file_sharing.evidence import require, write_json
from mobile_build.validation.file_sharing.incoming.android_device import Device, wait_for
from mobile_build.validation.file_sharing.incoming.android_sender import build_fixture_apk
from mobile_build.validation.file_sharing.incoming.android_ui import (
    has_label, tap_control, unique_enabled_node, wait_for_ui)
from mobile_build.validation.file_sharing.outbound.staging import (
    PROBE_RESULT, ROOT, copy_mobile_pyproject, probe_environment, stage_payload)

PACKAGE = 'io.github.ispaure.logisticsoutgoingreceiver'
RECEIVER_LABEL = 'Logistics QA Receiver'
PROBE = 'tests.logisticsmobile.outbound_share_probe'
STAGE = 'cache/outbound-share-stage'
SHARE_URI_PREFIX = 'content://' + STORAGE_QA_BUNDLE + '.outgoing-files/outgoing/'
SELECTED_FILENAME = 'Selected payload.logisticsfixture'
EXPIRED_TIMESTAMP = '202001010000'


def _app_file_exists(device, package, path):
    return device.shell('run-as', package, 'test', '-f', path, check=False).returncode == 0


def _staged_share_location(uri):
    """Return (staging directory, filename) named by the received content URI, checking its shape."""
    directory, storage, filename = uri.removeprefix(SHARE_URI_PREFIX).split('/')
    require(re.fullmatch(r'share-[a-z0-9_]+', directory), 'Unexpected staging directory')
    filename = unquote(filename)
    require(storage == 'payload' and filename == SELECTED_FILENAME,
            f'Unexpected outbound filename: {filename}')
    return directory, filename


class _ReceiverEndpoint:
    """run_android observer: installs the generated receiver and answers each chooser stage the probe posts."""

    def __init__(self, receiver_apk, output):
        self.receiver_apk, self.output = receiver_apk, output
        self.completed = set()

    def __call__(self, phase, emulator, record, evidence):
        if phase not in {'ready', 'poll', 'result'}:
            return
        device = Device(emulator.adb, record['serial'], record['name'], evidence)
        if phase == 'ready':
            device.run_adb('install', str(self.receiver_apk), timeout=180)
        elif phase == 'result':
            self._uninstall_receiver(device)
        else:
            self._answer_chooser_stage(device)

    def _uninstall_receiver(self, device):
        device.run_adb('uninstall', PACKAGE)
        packages = device.shell('pm', 'list', 'packages', PACKAGE).stdout.decode()
        require('package:' + PACKAGE not in packages, 'The generated receiver remains installed')
        write_json(self.output / 'receiver-cleanup.json', dict(uninstalled=True, package=PACKAGE))

    def _answer_chooser_stage(self, device):
        """Handle the probe's current 'cancel' or 'deliver' chooser stage once."""
        status = device.run_adb('exec-out', 'run-as', STORAGE_QA_BUNDLE, 'cat', STAGE, check=False).stdout.decode()
        if status not in {'cancel', 'deliver'} or status in self.completed:
            return
        if status == 'cancel':
            self._cancel_chooser(device)
        else:
            self._deliver_to_receiver(device)
        self.completed.add(status)

    def _cancel_chooser(self, device):
        wait_for_ui(device, 'cancel-chooser', lambda tree: unique_enabled_node(
            tree, lambda node: has_label(node, RECEIVER_LABEL)))
        device.screenshot('cancel-chooser')
        device.press_key('KEYCODE_BACK')

    def _deliver_to_receiver(self, device):
        """Pick the receiver, record the bytes it read, then prove the grant fails once the staging expires."""
        tap_control(device, 'deliver-chooser', lambda node: has_label(node, RECEIVER_LABEL))
        wait_for('receiving app', lambda: _app_file_exists(device, PACKAGE, 'files/receive'))
        uri = device.read_app_file(PACKAGE, 'files/receive').decode()
        require(uri.startswith(SHARE_URI_PREFIX), f'Unexpected receiving URI: {uri}')
        contents = device.read_app_file(PACKAGE, 'files/receive.bin')
        directory, filename = _staged_share_location(uri)
        share = f'cache/OutgoingShares/{directory}'
        cached = f'{share}/payload/{filename}'
        device.shell('run-as', STORAGE_QA_BUNDLE, 'test', '-f', cached)
        wait_for('native chooser selection callback',
                 lambda: _app_file_exists(device, STORAGE_QA_BUNDLE, share + '/.target-chosen'))
        expiry = self._read_after_expiry(device, share, cached)
        write_json(self.output / 'recipient.json', dict(uri=uri, sha256=sha256(contents).hexdigest(),
                                                        bytes=len(contents), expiration=expiry))
        device.shell('run-as', STORAGE_QA_BUNDLE, 'touch', 'cache/outbound-receiver-verified')

    def _read_after_expiry(self, device, share, cached):
        for path in (cached, share):
            device.shell('run-as', STORAGE_QA_BUNDLE, 'touch', '-c', '-t', EXPIRED_TIMESTAMP, path)
        tap_control(device, 'read-after-expiry', lambda node: has_label(node, 'Read again'))
        wait_for('expired file result', lambda: _app_file_exists(device, PACKAGE, 'files/reopen'))
        expiry = device.read_app_file(PACKAGE, 'files/reopen').decode()
        require(expiry == 'java.io.FileNotFoundException', f'Expired grant returned {expiry}')
        return expiry


def exercise_outbound_share_on_emulator(output):
    """Build the generated receiver, run the outbound-share probe on an owned emulator and compare the bytes."""
    output.mkdir(parents=True, exist_ok=True)
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    sdk, java = options['tools.android_sdk'], options['tools.java']
    with scratch(ROOT) as work:
        environment = probe_environment(work, ANDROID_HOME=sdk, ANDROID_SDK_ROOT=sdk, JAVA_HOME=java)
        receiver = build_fixture_apk(work, sdk, java, output,
                                     source=ROOT / 'mobile_build/native_tests/android/outbound',
                                     package=PACKAGE, activity='OutgoingReceiver', artifact='receiver')
        copy_mobile_pyproject(work)
        payload = stage_payload(work, output)
        result = run_android(work, payload, output, environment, options,
                             entry_point=PROBE, result_name=PROBE_RESULT,
                             observe=_ReceiverEndpoint(receiver, output), probe_timeout=120)
        recipient = json.loads((output / 'recipient.json').read_text())
        require((result['bytes'], result['sha256']) == (recipient['bytes'], recipient['sha256']),
                'Generated receiver did not receive the exact selected file bytes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    exercise_outbound_share_on_emulator(options.output.resolve())


if __name__ == '__main__':
    main()
