"""Observe the source fixture's provider telemetry while XCTest holds a Share request at its checkpoint."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time
from unicodedata import normalize

from mobile_build.validation.file_sharing.evidence import write_json
from mobile_build.validation.file_sharing.incoming.ios_cases import line_after_marker
from mobile_build.validation.file_sharing.incoming.ios_receiver import (
    new_share_ready_records, receiver_paths, receiver_state, share_ready_records_kept)
from mobile_build.validation.file_sharing.incoming.ios_sender import sender_documents
from mobile_build.validation.file_sharing.incoming.ios_sender_project import SENDER_BUNDLE

REQUESTED_EVENTS = ['prepared', 'armed', 'requested']
HELD_EVENTS = [*REQUESTED_EVENTS, 'checkpoint-observed']
NATIVE_PHASES = ('selection-start', 'held-main-stopped', 'action-start')
FILE_URL_TYPE = 'public.file-url'


def _offers_content_before_file_url(item, fixture):
    """True when the provider item is the fixture and registers its real content type before its file URL."""
    candidate = item['candidate']
    return (normalize('NFC', item['filename']) == normalize('NFC', fixture['name'])
            and item['content_type'] and candidate['first_data_type'] == item['content_type']
            and item['content_type'] in candidate['registered_types']
            and FILE_URL_TYPE in candidate['registered_types']
            and (candidate['registered_types'].index(item['content_type'])
                 < candidate['registered_types'].index(FILE_URL_TYPE))
            and candidate['file_url_conformance']
            and FILE_URL_TYPE in item['url_writable_types'])


class ProviderObservation:
    """Read the source telemetry and receiver queues while the second representation is held."""

    def __init__(self, device, case, fixtures, before, output, environment):
        self.device, self.case = device, case
        self.mode = 'failure' if case == 'provider-failure' else 'cancel'
        self.before, self.output = before, Path(output)
        self.paths = receiver_paths(device, environment)
        self.telemetry = self._telemetry_path(environment)
        self.environment = environment
        self.next_container_check = 0
        self.telemetry_paths = [str(self.telemetry)]
        self.container_errors = []
        self.binding = None
        self.fixtures = [next(item for item in fixtures if item['id'] == f'{self.mode}-{part}')
                         for part in ('first', 'second')]
        self.held = None

    def _telemetry_path(self, environment):
        return sender_documents(self.device, environment) / 'ProviderEvidence' / f'{self.mode}.json'

    def refresh_source_container(self, *, force=False):
        """Re-resolve the telemetry path (at most once a second) until the telemetry file exists."""
        if self.telemetry.is_file() or (not force and time.monotonic() < self.next_container_check):
            return
        self.next_container_check = time.monotonic() + 1
        try:
            # XCTest may reinstall its target after the suite's initial install.
            # Resolve that source app again instead of retaining its old data UUID.
            current = self._telemetry_path(self.environment)
            if str(current) != self.telemetry_paths[-1]:
                self.telemetry_paths.append(str(current))
            self.telemetry = current
        except (subprocess.SubprocessError, FileNotFoundError) as error:
            self.container_errors = [*self.container_errors[-7:], repr(error)]

    def observe(self):
        """Poll once during XCTest; acknowledge the held request only after saving the exact held state."""
        if self.held is not None:
            return
        self.refresh_source_container()
        if not self.telemetry.is_file():
            return
        telemetry_bytes = self.telemetry.read_bytes()
        evidence = json.loads(telemetry_bytes)
        if self.binding is None:
            self._bind_telemetry(telemetry_bytes, evidence)
        events = evidence['events']
        if [event['event'] for event in events] != REQUESTED_EVENTS:
            return
        state = receiver_state(self.device, self.paths)
        # A second atomic telemetry read brackets the snapshot before release/cancellation.
        following = json.loads(self.telemetry.read_bytes())
        if following['events'] != events:
            return
        first = self.fixtures[0]
        expected = dict(name=normalize('NFC', first['name']), length=first['length'], sha256=first['sha256'])
        if not self._holds_only_first_ready(state, expected):
            return
        self.held = dict(passed=True, telemetry_before=evidence, telemetry_after=following,
                         receiver=state, expected_first=expected,
                         observation='Exact first Share ready record saved before acknowledging the source fixture; main queue and ordinary root unchanged.')
        self.save()
        self._acknowledge_checkpoint(events[-1]['uptime'])

    def _bind_telemetry(self, telemetry_bytes, evidence):
        if evidence.get('schema') != 1 or evidence.get('mode') != self.mode:
            raise ValueError('The source telemetry does not identify this provider case.')
        self.binding = dict(device=self.device, source_bundle=SENDER_BUNDLE,
                            telemetry_path=str(self.telemetry), initial_sha256=sha256(telemetry_bytes).hexdigest(),
                            initial_evidence=evidence, resolved_paths=list(self.telemetry_paths))
        write_json(self.output / f'{self.case}-provider-binding.json', self.binding, ensure_ascii=False)

    def _holds_only_first_ready(self, state, expected):
        """True when only the first file is ready in the Share queue and nothing else has changed."""
        main, share = state['queues']['main'], state['queues']['share']
        added = new_share_ready_records(self.before, share)
        ready = [{key: item.get(key) for key in expected} for item in added.values()]
        return (ready == [expected] and main == self.before['queues']['main']
                and share_ready_records_kept(self.before, share)
                and not share['partial'] and not share['failure'] and not state['publication_temporary']
                and state['publications'] == self.before['publications']
                and state['publication_raw_filenames'] == self.before['publication_raw_filenames'])

    def _acknowledge_checkpoint(self, requested_uptime):
        # Acknowledge only in the source fixture's private telemetry directory.
        # XCTest waits for the source to observe this before Cancel/release.
        acknowledgement = self.telemetry.with_name(f'{self.mode}-checkpoint.json')
        temporary = acknowledgement.with_suffix('.tmp')
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(dict(schema=1, mode=self.mode, requested_uptime=requested_uptime), stream)
        temporary.replace(acknowledgement)

    def save(self):
        """Write and return the provider observation record with the latest telemetry."""
        self.refresh_source_container(force=True)
        telemetry = json.loads(self.telemetry.read_bytes()) if self.telemetry.is_file() else None
        record = dict(case=self.case, mode=self.mode, telemetry=telemetry, held_checkpoint=self.held,
                      binding=self.binding, resolved_telemetry_paths=self.telemetry_paths,
                      container_errors=self.container_errors,
                      source_documents_present=self.telemetry.parent.parent.is_dir())
        write_json(self.output / f'{self.case}-provider-observation.json', record, ensure_ascii=False)
        return record

    def verify(self, xctest):
        """Accept the case only for a held, correctly typed request inside the native UI timeline."""
        result = self.save()
        result['passed'] = False
        try:
            telemetry = result['telemetry']
            events = telemetry['events']
            self._require_held_then_terminal(telemetry, events)
            self._require_content_before_file_url(telemetry['items'])
            times = self._native_phase_uptimes(xctest['log'])
            _require_request_held_during_selection(events, times)
            if xctest['returncode'] != 0:
                raise ValueError('Provider acceptance requires a passing native UI test.')
            result.update(passed=True, native_uptime=times)
        except Exception as error:
            result['error'] = repr(error)
            raise
        finally:
            write_json(self.output / f'{self.case}-provider-verification.json', result, ensure_ascii=False)
        return result

    def _require_held_then_terminal(self, telemetry, events):
        names = [event['event'] for event in events]
        allowed_terminal = {'released', 'cancelled'} if self.mode == 'cancel' else {'released'}
        if (telemetry['schema'] != 1 or telemetry['mode'] != self.mode or self.held is None
                or self.binding is None
                or len(events) != 5 or names[:4] != HELD_EVENTS
                or names[-1] not in allowed_terminal):
            raise ValueError('Expected one armed, selected, held request and an explicit terminal event.')

    def _require_content_before_file_url(self, items):
        if len(items) != 2:
            raise ValueError('Expected the two concrete file provider inventories.')
        for item, fixture in zip(items, self.fixtures):
            if not _offers_content_before_file_url(item, fixture):
                raise ValueError('The candidate must offer the actual file content before its file URL.')

    def _native_phase_uptimes(self, log):
        """Read each `[IncomingFiles] <mode>-provider-<phase>` uptime the UI test logged."""
        lines = Path(log).read_text(encoding='utf-8').splitlines()
        times = {}
        for phase in NATIVE_PHASES:
            uptime = line_after_marker(lines, f'[IncomingFiles] {self.mode}-provider-{phase}')
            if uptime is None:
                raise ValueError(f'Missing or ambiguous provider {phase} timestamp.')
            times[phase] = float(uptime)
        return times


def _require_request_held_during_selection(events, times):
    prepared, armed, requested, checkpoint, terminal = [event['uptime'] for event in events]
    if not (prepared <= armed <= times['selection-start'] <= requested
            <= times['held-main-stopped'] <= times['action-start'] <= terminal
            and requested <= checkpoint <= times['action-start']):
        raise ValueError('The held content request must follow selection while the main app remains stopped.')
