"""SendFile06 native Sharesheet checks for a pair of leased Android emulators."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
from uuid import uuid4

from mobile_build.validation.file_sharing.evidence import require, write_json
from mobile_build.validation.file_sharing.incoming import fixture_layout as layout
from mobile_build.validation.file_sharing.incoming.android_device import (
    FIXTURES, QUEUE, RECEIVE_ACTIVITY, RECEIVER, SENDER, content_digest, pair_devices, wait_for)
from mobile_build.validation.file_sharing.incoming.android_navigation import open_each_publication
from mobile_build.validation.file_sharing.incoming.android_sender import build_sender
from mobile_build.validation.file_sharing.incoming.android_ui import (
    has_label, is_receiver_node as owned, sharesheet_app_cell, tap_control, tap_node, wait_for_ui)


@dataclass(frozen=True)
class Scenario:
    """Fixture items one share sends, the receiver's state before sharing, and how the share ends."""
    items: tuple
    lifecycle: str = 'warm'
    action: str = 'deliver'


SCENARIOS = {
    'cold-single': Scenario(('cold',), 'cold'),
    'warm-multiple': Scenario(('warm-a', 'warm-b')),
    'background-resume': Scenario(('resume',), 'background'),
    'duplicate': Scenario(('duplicate-a', 'duplicate-b')),
    'chooser-cancel': Scenario(('dismiss',), 'cold', 'dismiss'),
    'receiver-cancel': Scenario(('cancel-first', 'cancel-second'), 'cold', 'cancel'),
    'source-error': Scenario(('error-first', 'error-second'), 'cold', 'error'),
    'receiver-interrupted': Scenario(('leave-first', 'leave-second'), 'cold', 'leave'),
    'receiver-death': Scenario(('death-first', 'death-second'), 'cold', 'death'),
}
CASES = tuple(SCENARIOS)
# These actions hold the second item at its source gate once the first has completed.
GATED_ACTIONS = frozenset({'cancel', 'error', 'leave', 'death'})
GATED_PREFIX_BYTES = 4096


def read_fixture(device, item):
    """Return (display name, bytes) of one fixture in the sender app, checking its name and marker."""
    name = device.read_app_file(SENDER, f'{FIXTURES}/{item}/name').decode('utf-8')
    require(re.fullmatch(r'SF06 \d\d [A-Za-z ]+\.txt', name), f'Invalid fixture display name: {name!r}')
    contents = device.read_app_file(SENDER, f'{FIXTURES}/{item}/payload')
    require(contents.startswith(f'SendFile06 marker {item}\n'.encode()),
            f'Fixture marker missing in {item} on {device.serial}')
    return name, contents


def _fixture_record(device, item):
    name, contents = read_fixture(device, item)
    return dict(name=name, **content_digest(contents))


def fixture_records(sender, receiver, items):
    """Record each item's name and digest in the sender and in the receiver's relayed source copy."""
    return {item: {'sender': _fixture_record(sender, item), 'receiver_source': _fixture_record(receiver, item)}
            for item in items}


def verify_ready_handoff(receiver, ready, original):
    """Check that a ready queue record holds exactly the original name and bytes; return its record."""
    name, contents = original
    payload = receiver.read_app_file(RECEIVER, f'{QUEUE}/{ready}/{layout.PAYLOAD_FILE}')
    metadata = receiver.read_app_file(RECEIVER, f'{QUEUE}/{ready}/{layout.METADATA_FILE}')
    require(payload == contents, 'Completed first handoff differs from its source')
    require(layout.metadata_name(metadata) == name, 'Completed handoff name differs from its source')
    return dict(name=name, **content_digest(payload))


def relay_fixtures(sender_serial, receiver_serial, adb, output, *, sender_avd, receiver_avd):
    """Seed source bytes in the sender app, relay, and re-read them at both endpoints."""
    output = Path(output)
    sender, receiver = pair_devices(sender_serial, receiver_serial, adb, output, sender_avd, receiver_avd)
    result = dict(sender=sender.identity(), receiver=receiver.identity(), fixtures={})
    result['seed'] = sender.start_activity(SENDER + '/.IncomingSender', '--ez', 'seed', 'true')
    # am start -W can report before onCreate finishes generating the originals.
    items = [item for case in SCENARIOS.values() for item in case.items]
    last_payload = f'{FIXTURES}/{items[-1]}/payload'
    wait_for('sender seed completion', lambda: sender.shell(
        'run-as', SENDER, 'test', '-s', last_payload, check=False).returncode == 0)
    receiver.verify_identity()
    for item in items:
        name, contents = read_fixture(sender, item)
        receiver.write_sender_file(f'{FIXTURES}/{item}/name', name.encode())
        receiver.write_sender_file(f'{FIXTURES}/{item}/payload', contents)
        copy = read_fixture(receiver, item)
        require(copy == (name, contents) == read_fixture(sender, item), f'Binary relay changed {item}')
        result['fixtures'][item] = dict(display_name=name, sender=content_digest(contents),
                                        receiver=content_digest(copy[1]))
    write_json(output / 'transfer.json', result)
    return result


def expected_publications(previous, originals, items):
    """Map the name each saved item should publish under (numbered past earlier names) to that item."""
    expected = {}
    occupied = set(previous)
    for item in items:
        new_name = layout.numbered_copy_name(originals[item][0], occupied)
        occupied.add(new_name)
        expected[new_name] = item
    return expected


def match_admitted_items(snapshot, expected, originals):
    """Match complete files by name and bytes; a native queue can drain out of order."""
    pending = set(expected.values())
    admitted = {}
    for name, expected_item in expected.items():
        display_name = originals[expected_item][0]
        matching = [item for item in pending if originals[item][0] == display_name
                    and content_digest(originals[item][1]) == snapshot.get(name)]
        require(len(matching) == 1, f'Wrong or ambiguous published bytes for {name}')
        admitted[name] = matching[0]
        pending.remove(matching[0])
    return admitted


class _CaseRun:
    """One end-to-end Sharesheet case; run() always writes result.json and best-effort final evidence."""

    def __init__(self, case, sender_serial, receiver_serial, adb, output, *, sender_avd, receiver_avd,
                 tablet, launcher):
        self.scenario = SCENARIOS[case]
        self.output = Path(output)
        self.sender, self.receiver = pair_devices(sender_serial, receiver_serial, adb, self.output,
                                                  sender_avd, receiver_avd)
        self.label = 'On My Tablet' if tablet else 'On My Phone'
        installed_launcher = self.receiver.launcher_component()
        require(launcher is None or launcher == installed_launcher,
                f'Expected the installed normal launcher {installed_launcher}: {launcher}')
        self.launcher = installed_launcher
        self.token = uuid4().hex
        self.action = self.scenario.action
        self.gated = self.action in GATED_ACTIONS
        self.warm = self.scenario.lifecycle != 'cold'
        self.result = dict(case=case, lifecycle=self.scenario.lifecycle, action=self.action,
                           launcher=self.launcher, sender=self.sender.identity(),
                           receiver=self.receiver.identity(), route_label=self.label,
                           token=self.token, success=False)
        self.originals = {}
        self.published_before = self.queue_before = None
        self.saved, self.expected = (), {}
        # Queue observations while a gated case holds its second item.
        self.held_queue = self.partial = self.ready = None
        self.snapshot = self.opened = None

    @property
    def first_original(self):
        return self.originals[self.scenario.items[0]]

    def run(self):
        try:
            self._load_originals()
            self._record_baseline()
            self._prepare_receiver()
            target = self._open_sharesheet()
            if self.action == 'dismiss':
                self._dismiss_sharesheet()
            else:
                self._deliver(target)
            self._verify_publications()
            self._verify_after_relaunch()
            self.result['success'] = True
        except Exception as error:
            self.result['error'] = str(error)
            raise
        finally:
            write_json(self.output / 'result.json', self.result)
            self._save_final_evidence()
        return self.result

    def _load_originals(self):
        for item in self.scenario.items:
            source = read_fixture(self.sender, item)
            require(read_fixture(self.receiver, item) == source, f'Relayed original differs for {item}')
            self.originals[item] = source
        if self.result['case'] == 'duplicate':
            first, second = self.originals.values()
            require(first[0] == second[0] and first[1] != second[1], 'Duplicate fixture identities are invalid')
        self.result['originals_before'] = {
            item: {endpoint: dict(name=name, **content_digest(contents))
                   for endpoint in ('sender', 'receiver_source')}
            for item, (name, contents) in self.originals.items()
        }

    def _record_baseline(self):
        self.published_before = self.receiver.published_digests()
        self.queue_before = self.receiver.queue_sizes()
        require(not any(name.endswith(layout.READY_SUFFIX) for name in self.queue_before),
                f'Prior ready records must drain before the case: {self.queue_before}')
        self.result.update(published_before=self.published_before, queue_before=self.queue_before)
        items = self.scenario.items
        self.saved = () if self.action == 'dismiss' else items[:1] if self.gated else items
        self.expected = expected_publications(self.published_before, self.originals, self.saved)

    def _new_queue_entries(self, queue, suffix):
        return [name for name in queue if name not in self.queue_before and name.endswith(suffix)]

    def _prepare_receiver(self):
        if self.warm:
            self._launch_warm_receiver()
        else:
            self.receiver.force_stop_receiver()
        self.result['pid_before_chooser'] = self.receiver.receiver_pid()
        require(bool(self.result['pid_before_chooser']) == self.warm,
                'Unexpected receiver process state before chooser')
        self.receiver.save_process_evidence('before-chooser')

    def _launch_warm_receiver(self):
        receiver = self.receiver
        self.result['warm_launch'] = receiver.start_activity(self.launcher)
        foreground = receiver.wait_for_resumed(RECEIVER + '/')
        require(RECEIVER + '/' in foreground and RECEIVE_ACTIVITY not in foreground, foreground)
        self.result['warm_foreground'] = foreground
        pid = wait_for('warm receiver process', receiver.receiver_pid)
        wait_for_ui(receiver, 'warm-normal-ui', lambda tree: any(
            owned(node) and has_label(node, 'Workspaces', 'Close document')
            for node in tree.iter('node')), timeout=90)
        require(receiver.receiver_pid() == pid and pid, 'Warm app did not stay alive during startup')
        if self.scenario.lifecycle == 'background':
            receiver.press_key('KEYCODE_HOME')
            wait_for('Home to background the normal app',
                     lambda: RECEIVER + '/' not in receiver.resumed_activity())
            self.result['background_foreground'] = receiver.resumed_activity()

    def _open_sharesheet(self):
        """Ask the sender to share this case's items and return the Logisticks Sharesheet cell."""
        receiver, items, token = self.receiver, self.scenario.items, self.token
        mode = 'error' if self.action == 'error' else 'slow' if self.gated else 'plain'
        self.result['intent_action'] = ('ACTION_SEND' if len(items) == 1 else 'ACTION_SEND_MULTIPLE')
        self.result['uris'] = [f'content://{SENDER}.files/{item}/{mode if index else "plain"}/{token}'
                               for index, item in enumerate(items)]
        self.result['share_launch'] = receiver.start_activity(SENDER + '/.IncomingSender',
                                                              '--es', 'items', ','.join(items),
                                                              '--es', 'token', token, '--es', 'mode', mode)
        self.result['chooser_activity'] = receiver.wait_for_resumed('ChooserActivity')
        chooser_package = re.search(r'\bu\d+ ([A-Za-z0-9_.]+)/', self.result['chooser_activity'])
        require(chooser_package, f'Cannot resolve Sharesheet package: {self.result["chooser_activity"]}')
        target = wait_for_ui(receiver, 'sharesheet', lambda tree: sharesheet_app_cell(tree, chooser_package[1]))
        receiver.screenshot('sharesheet')
        self.result['chooser_target'] = dict(target.attrib)
        return target

    def _dismiss_sharesheet(self):
        receiver = self.receiver
        receiver.press_key('KEYCODE_BACK')
        wait_for('system Sharesheet dismissal', lambda: 'ChooserActivity' not in receiver.resumed_activity())
        receiver.screenshot('chooser-dismissed')
        require(receiver.receiver_pid() is None, 'Dismissed chooser started Logistics')
        require(receiver.queue_sizes() == self.queue_before and receiver.published_digests() == self.published_before,
                'Dismissed chooser changed intake or publication')
        self.result['launch_after_dismiss'] = receiver.start_activity(self.launcher)

    def _deliver(self, target):
        receiver = self.receiver
        tap_node(receiver, target)
        self.result['native_foreground'] = receiver.wait_for_resumed(RECEIVE_ACTIVITY)
        self.result['pid_during_receive'] = wait_for('native receiver process', receiver.receiver_pid)
        receiver.save_process_evidence('during-receive')
        if self.warm:
            require(self.result['pid_during_receive'] == self.result['pid_before_chooser'],
                    'Warm delivery replaced the receiver process')
        if self.gated:
            self._hold_second_item()
        if self.action in {'leave', 'death'}:
            self._relaunch_after_interruption()
        else:
            self._finish_in_native_receiver()

    def _first_ready_second_partial(self):
        """Return the queue once the first item is ready and the second has exactly its gated prefix."""
        current = self.receiver.queue_sizes()
        partials = {name: current[name] for name in self._new_queue_entries(current, layout.PARTIAL_SUFFIX)}
        ready = self._new_queue_entries(current, layout.READY_SUFFIX)
        if len(partials) == 1 and list(partials.values()) == [GATED_PREFIX_BYTES] and len(ready) == 1:
            return current
        return None

    def _hold_second_item(self):
        """Inspect the queue while the source gate holds the second item, interrupt, then open the gate."""
        receiver = self.receiver
        self.held_queue = wait_for('completed first file and second item staged at its source gate',
                                   self._first_ready_second_partial)
        self.result['queue_while_second_blocked'] = self.held_queue
        self.partial = next(iter(self._new_queue_entries(self.held_queue, layout.PARTIAL_SUFFIX)))
        self.ready = next(iter(self._new_queue_entries(self.held_queue, layout.READY_SUFFIX)))
        second_contents = self.originals[self.scenario.items[1]][1]
        require(receiver.read_app_file(RECEIVER, f'{QUEUE}/{self.partial}/{layout.PAYLOAD_FILE}')
                == second_contents[:GATED_PREFIX_BYTES],
                'Gated receiver bytes differ from the source prefix')
        self.result['ready_while_second_blocked'] = verify_ready_handoff(receiver, self.ready, self.first_original)
        receiver.dump_ui('native-second-blocked')
        receiver.screenshot('native-second-blocked')
        self._interrupt_held_delivery()
        receiver.write_sender_file(f'files/gates/{self.token}', b'go\n')
        if self.action == 'error':
            wait_for('source to send a reliable pipe error',
                     lambda: f'source-error {self.token}' in receiver.provider_log())

    def _interrupt_held_delivery(self):
        receiver = self.receiver
        if self.action == 'cancel':
            tap_control(receiver, 'native-cancel', lambda node: owned(node) and has_label(node, 'Cancel remaining files'))
        elif self.action == 'leave':
            receiver.press_key('KEYCODE_BACK')
            wait_for('user to leave native receiver', lambda: RECEIVE_ACTIVITY not in receiver.resumed_activity())
        elif self.action == 'death':
            pid = self.result['pid_during_receive']
            receiver.verify_identity()
            require(receiver.receiver_pid() == pid, 'Receiver process changed before interruption')
            receiver.shell('run-as', RECEIVER, 'kill', '-9', pid)
            wait_for('receiver process death', lambda: receiver.receiver_pid() != pid)
            self.result['queue_after_death'] = receiver.queue_sizes()
            require(self.result['queue_after_death'] == self.held_queue,
                    'Hard death changed completed/partial handoffs')

    def _relaunch_after_interruption(self):
        receiver = self.receiver
        if self.action == 'leave':
            wait_for('native partial cleanup after leaving the activity',
                     lambda: not self._new_queue_entries(receiver.queue_sizes(), layout.PARTIAL_SUFFIX))
        self.result['launch_after_interruption'] = receiver.start_activity(self.launcher)

    def _finish_in_native_receiver(self):
        """Wait for the native completion status, record any terminal queue, then open Logisticks."""
        receiver, label, saved_count = self.receiver, self.label, len(self.saved)

        def native_status(tree):
            return next((node.get('text') for node in tree.iter('node')
                         if owned(node) and (node.get('text') or '').startswith(f'{saved_count} file(s) received.')
                         and label in node.get('text')), None)

        status = wait_for_ui(receiver, 'native-complete', native_status)
        require(('Remaining files cancelled.' in status) == (self.action == 'cancel'), status)
        require(('Some files could not be received' in status) == (self.action == 'error'), status)
        self.result['native_status'] = status
        receiver.screenshot('native-complete')
        if self.action in {'cancel', 'error'}:
            self._save_terminal_native_state(status)
        tap_control(receiver, 'open-logisticks', lambda node: owned(node) and has_label(node, 'Open Logisticks'))
        if self.warm:
            require(receiver.receiver_pid() == self.result['pid_before_chooser'],
                    'Normal launcher replaced the warm process')

    def _save_terminal_native_state(self, status):
        """Before leaving a cancelled or failed delivery, prove only the first completed handoff remains."""
        receiver = self.receiver
        terminal = dict(status=status, foreground=receiver.resumed_activity(), queue=receiver.queue_sizes())
        self.result['native_before_open'] = terminal
        require(RECEIVE_ACTIVITY in terminal['foreground'], 'Native receiver left before queue inspection')
        require(terminal['queue'] == {**self.queue_before, self.ready: self.held_queue[self.ready]},
                f'Terminal native queue should retain only the first completed handoff: {terminal["queue"]}')
        terminal['ready'] = verify_ready_handoff(receiver, self.ready, self.first_original)
        terminal['originals'] = fixture_records(self.sender, receiver, self.originals)
        require(terminal['originals'] == self.result['originals_before'], 'Sender or relayed original changed')
        write_json(self.output / 'native-before-open.json', terminal)

    def _verify_publications(self):
        receiver, before, expected = self.receiver, self.published_before, self.expected
        wait_for('new files in the ordinary root', lambda: set(expected).issubset(receiver.published_names()))
        snapshot = receiver.published_digests()
        require(set(snapshot) == set(before) | set(expected), f'Unexpected publication names: {snapshot}')
        require(all(snapshot[name] == old for name, old in before.items()), 'Existing publications changed')
        opened = match_admitted_items(snapshot, expected, self.originals)
        self.result['published'] = snapshot
        open_each_publication(receiver, self.label, opened, 'delivered')
        self.result['opened'] = opened
        self.snapshot, self.opened = snapshot, opened

    def _verify_after_relaunch(self):
        """Relaunch from the launcher, reopen every publication and check queue and sources are unchanged."""
        receiver = self.receiver
        receiver.force_stop_receiver()
        self.result['relaunch'] = receiver.start_activity(self.launcher)
        open_each_publication(receiver, self.label, self.opened, 'reopened')
        require(receiver.published_digests() == self.snapshot, 'Publication changed after reopen')
        self.result['published_after_reopen'] = self.snapshot
        final_queue = receiver.queue_sizes()
        allowed = set(self.queue_before)
        if self.action == 'death':
            allowed.add(self.partial)
            require(final_queue.get(self.partial) == GATED_PREFIX_BYTES,
                    'Hard-death partial did not retain its observed prefix')
        require(set(final_queue) <= allowed, f'Unexpected native staging after reopen: {final_queue}')
        self.result['queue_after_reopen'] = final_queue
        after = fixture_records(self.sender, receiver, self.originals)
        self.result['originals_after_reopen'] = after
        require(after == self.result['originals_before'], 'Sender or relayed original changed')

    def _save_final_evidence(self):
        """Capture failure screens and final receiver state; log capture errors instead of raising."""
        receiver, output = self.receiver, self.output
        failed = not self.result['success']
        for name, capture in (
            ('failure-screen', lambda: receiver.screenshot('failure-screen') if failed else None),
            ('failure-ui', lambda: receiver.dump_ui('failure-ui') if failed else None),
            ('failure-processes', lambda: receiver.save_process_evidence('failure') if failed else None),
            ('provider-log', lambda: (output / 'provider.log').write_text(receiver.provider_log(), encoding='utf-8')),
            ('final-files', lambda: write_json(output / 'final-files.json', receiver.published_digests())),
            ('final-queue', lambda: write_json(output / 'final-queue.json', receiver.queue_sizes())),
        ):
            try:
                capture()
            except Exception as error:
                with (output / 'evidence-errors.log').open('a', encoding='utf-8') as log:
                    log.write(f'{name}: {error}\n')


def run_case(case, sender_serial, receiver_serial, adb, output, *, sender_avd,
             receiver_avd, tablet=False, launcher=None):
    """Run one end-to-end case with the preinstalled apps and previously relayed originals."""
    return _CaseRun(case, sender_serial, receiver_serial, adb, output, sender_avd=sender_avd,
                    receiver_avd=receiver_avd, tablet=tablet, launcher=launcher).run()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    build_parser = commands.add_parser('build-sender')
    for option in ('workspace', 'sdk', 'java', 'output'):
        build_parser.add_argument('--' + option, type=Path, required=True)
    relay_parser = commands.add_parser('transfer')
    case_parser = commands.add_parser('run-case')
    for command in (relay_parser, case_parser):
        for option in ('sender-serial', 'receiver-serial', 'sender-avd', 'receiver-avd', 'adb', 'output'):
            command.add_argument('--' + option, required=True)
    case_parser.add_argument('case', choices=CASES)
    case_parser.add_argument('--tablet', action='store_true')
    case_parser.add_argument('--launcher')
    arguments = vars(parser.parse_args())
    command = arguments.pop('command')
    if command == 'build-sender':
        print(build_sender(**arguments))
    else:
        operation = relay_fixtures if command == 'transfer' else run_case
        print(json.dumps(operation(**arguments), indent=2))


if __name__ == '__main__':
    main()
