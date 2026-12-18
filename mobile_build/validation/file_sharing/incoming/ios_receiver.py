"""Snapshot the disposable iOS QA receiver and verify its publications and handoff queues."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
from pathlib import Path
import time
from typing import NamedTuple
from unicodedata import normalize

from mobile_build.validation.file_sharing.evidence import evidence_directory, write_json
from mobile_build.validation.file_sharing.incoming import fixture_layout as layout
from mobile_build.validation.file_sharing.incoming.ios_cases import DELIVERED, DIRECT_OPEN_CASES
from mobile_build.validation.file_sharing.incoming.ios_sender import (
    app_container, read_fixture_export, sender_documents, simulator_udid, verify_relayed_fixtures)

RECEIVER_BUNDLE = 'io.github.ispaure.logisticsinboxqa'
INCOMING_GROUP = 'group.io.github.ispaure.logisticsmobile'
DIGEST_FIELDS = ('sha256', 'length')


class ReceiverPaths(NamedTuple):
    documents: Path
    main_queue: Path
    share_queue: Path


def file_digest(path):
    """Return the length and SHA-256 of a file, read in 1 MiB blocks."""
    digest = sha256()
    length = 0
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
            length += len(block)
    return dict(length=length, sha256=digest.hexdigest())


def _delivery_record(delivery, kind):
    """Describe one ready or partial handoff folder; ready payloads are hashed, partial ones only sized."""
    entry = {}
    payload = delivery / layout.PAYLOAD_FILE
    if payload.is_file() and not payload.is_symlink():
        entry.update(file_digest(payload) if kind == 'ready' else dict(length=payload.stat().st_size))
    metadata = delivery / layout.METADATA_FILE
    if metadata.is_file() and not metadata.is_symlink():
        entry['raw_name'] = layout.metadata_name(metadata.read_bytes())
        entry['name'] = normalize('NFC', entry['raw_name'])
    return entry


def queue_state(root):
    """Record a handoff queue's producer lock, failure marker and ready/partial deliveries."""
    records = dict(exists=root.is_dir(), ready={}, partial={}, failure=False, producer=False)
    if root.is_dir():
        records['producer'] = (root / layout.PRODUCER_LOCK).is_file()
        records['failure'] = (root / layout.FAILURE_MARKER).is_file()
        for delivery in sorted(root.iterdir()):
            if (delivery.suffix not in (layout.READY_SUFFIX, layout.PARTIAL_SUFFIX)
                    or delivery.is_symlink() or not delivery.is_dir()):
                continue
            kind = delivery.suffix.removeprefix('.')
            try:
                entry = _delivery_record(delivery, kind)
            except FileNotFoundError:
                # Publication or cancellation can retire a record during this read.
                continue
            if delivery.is_dir():
                records[kind][delivery.name] = entry
    return records


def receiver_paths(device, environment):
    """Resolve the receiver's Documents root, main-app queue and Share-extension group queue."""
    receiver = simulator_udid(device)
    container = app_container(receiver, RECEIVER_BUNDLE, 'data', environment)
    group = app_container(receiver, RECEIVER_BUNDLE, INCOMING_GROUP, environment)
    return ReceiverPaths(container / 'Documents',
                         container / 'Library/Application Support/Logistics' / layout.QUEUE_DIRECTORY,
                         group / layout.QUEUE_DIRECTORY)


def receiver_state(device, paths):
    """Return the receiver's published files (by NFC name), temporary files and both queue states."""
    documents, main_queue, share_queue = paths
    publications = {}
    filenames = {}
    temporary = []
    if documents.is_dir():
        for path in sorted(documents.iterdir()):
            name = normalize('NFC', path.name)
            if name.startswith('.incoming-'):
                temporary.append(name)
            elif path.is_file() and not path.is_symlink():
                if name in filenames:
                    raise ValueError(f'Multiple published filenames share the same canonical identity: {name}')
                filenames[name] = path.name
                publications[name] = file_digest(path)
    return dict(receiver=simulator_udid(device), bundle=RECEIVER_BUNDLE, group=INCOMING_GROUP,
                publications=publications, publication_raw_filenames=filenames,
                publication_temporary=temporary, queues={
                    'main': queue_state(main_queue),
                    'share': queue_state(share_queue),
                })


def snapshot_receiver(device, output, environment, *, checkpoint='receiver-before'):
    """Record ordinary root files and both queues on the disposable QA receiver."""
    record = receiver_state(device, receiver_paths(device, environment))
    write_json(evidence_directory(output) / f'{checkpoint}.json', record, ensure_ascii=False)
    return record


def new_share_ready_records(before, share_queue):
    """Return Share-queue ready records that were not present in the before snapshot."""
    previous = before['queues']['share']['ready']
    return {key: record for key, record in share_queue['ready'].items() if key not in previous}


def share_ready_records_kept(before, share_queue):
    """True when every Share-queue ready record from the before snapshot is still there unchanged."""
    previous = before['queues']['share']['ready']
    return all(share_queue['ready'].get(key) == record for key, record in previous.items())


def _require_same_receiver(before, receiver):
    if before['receiver'] != receiver or before['bundle'] != RECEIVER_BUNDLE:
        raise ValueError('The publication baseline belongs to a different receiver')


def expected_publications(fixtures, existing):
    """Map each fixture to the name it should publish under, numbered past existing and earlier names."""
    destinations = {}
    for fixture in fixtures:
        name = layout.numbered_copy_name(normalize('NFC', fixture['name']), {*existing, *destinations})
        destinations[name] = dict(id=fixture['id'], length=fixture['length'], sha256=fixture['sha256'])
    return destinations


def _publication_progress(before, after, target_files):
    """Evaluate one receiver snapshot against the baseline and the expected final file set."""
    existing = before['publications']
    raw_before = before.get('publication_raw_filenames', {})
    raw_after = after['publication_raw_filenames']
    queues = after['queues'].values()
    return dict(
        original_files_preserved=all(after['publications'].get(name) == entry for name, entry in existing.items()),
        original_filenames_preserved=all(raw_after.get(name) == raw_name for name, raw_name in raw_before.items()),
        complete=after['publications'] == target_files,
        queue_drained=all(not queue['ready'] and not queue['failure'] for queue in queues),
        partials_absent=not after['publication_temporary'] and all(not queue['partial'] for queue in queues),
    )


def _wait_for_publications(receiver, paths, before, target_files, timeout):
    """Poll until publication is complete with drained queues, or timeout; return the last state and checks."""
    deadline = time.monotonic() + timeout
    while True:
        after = receiver_state(receiver, paths)
        progress = _publication_progress(before, after, target_files)
        if ((progress['complete'] and progress['queue_drained'] and progress['partials_absent'])
                or time.monotonic() >= deadline):
            return after, progress
        time.sleep(0.25)


def _compare_published_bytes(expected, fixture_index, raw_after, documents, source_bytes):
    """Return per-name exact byte matches and canonical filename identity for the expected publications."""
    matches = {}
    filename_identity = {}
    for name, entry in expected.items():
        fixture = fixture_index[entry['id']]
        raw_name = raw_after.get(name)
        filename_identity[name] = raw_name is not None and normalize('NFC', raw_name) == name
        path = documents / (raw_name or name)
        payload = source_bytes[Path(fixture['id']) / fixture['name']]
        matches[name] = path.is_file() and not path.is_symlink() and path.read_bytes() == payload
    return matches, filename_identity


def _queue_route_matches(case, before, after):
    """Direct opens must use the main queue only; a dismissed chooser must leave both queues unchanged."""
    if case in DIRECT_OPEN_CASES:
        return after['queues']['main']['producer'] and after['queues']['share'] == before['queues']['share']
    if case == 'chooser-dismiss':
        return after['queues'] == before['queues']
    return True


def verify_publication(sender_udid, receiver_udid, case, before, output, environment, *,
                       checkpoint=None, already_published=False, prior_ready_fixtures=(), timeout=20):
    """Verify exact publications, earlier originals, both sources and clean queues."""
    receiver = simulator_udid(receiver_udid)
    _require_same_receiver(before, receiver)
    checkpoint = checkpoint or f'{case}-publication'
    output = evidence_directory(output)
    transfer_record = verify_relayed_fixtures(sender_udid, receiver, output, environment,
                                              filename=f'{checkpoint}-source-postcheck.json')
    fixture_index = {entry['id']: entry for entry in transfer_record['fixtures']}
    fixtures = [fixture_index[fixture_id] for fixture_id in (*prior_ready_fixtures, *DELIVERED[case])]
    existing = before['publications']
    expected = expected_publications(fixtures, {} if already_published else existing)
    expected_digests = {name: {key: value for key, value in item.items() if key != 'id'}
                        for name, item in expected.items()}
    if already_published and any(existing.get(name) != digest for name, digest in expected_digests.items()):
        raise ValueError('The relaunch baseline does not contain the expected published originals')
    target_files = existing | expected_digests
    _, _, source_bytes, _ = read_fixture_export(sender_documents(sender_udid, environment) / 'Export')
    paths = receiver_paths(receiver, environment)
    after, progress = _wait_for_publications(receiver, paths, before, target_files, timeout)
    matches, filename_identity = _compare_published_bytes(
        expected, fixture_index, after['publication_raw_filenames'], paths.documents, source_bytes)
    queue_route_matches = _queue_route_matches(case, before, after)
    canonical_names_match = all(filename_identity.values())
    passed = (progress['complete'] and progress['original_files_preserved']
              and progress['original_filenames_preserved'] and canonical_names_match and all(matches.values())
              and progress['queue_drained'] and progress['partials_absent'] and queue_route_matches)
    result = dict(case=case, passed=passed, before=before, after=after, expected=expected,
                  exact_bytes_match=matches, prior_publications_preserved=progress['original_files_preserved'],
                  prior_raw_filenames_preserved=progress['original_filenames_preserved'],
                  canonical_filename_identity=canonical_names_match, filename_identity=filename_identity,
                  source_raw_filenames=dict(sender=transfer_record['sender_raw_filenames'],
                                            receiver=transfer_record['receiver_source_raw_filenames']),
                  exactly_expected_publications=progress['complete'], queues_drained=progress['queue_drained'],
                  partials_absent=progress['partials_absent'], queue_route_matches=queue_route_matches,
                  source_originals_match=True,
                  observation='cooperative source delivery; 24-hour force-kill expiry outside this check')
    write_json(output / f'{checkpoint}.json', result, ensure_ascii=False)
    if not passed:
        raise AssertionError(f'Unexpected iOS publications or queue state. See {output / (checkpoint + ".json")}')
    return result


def verify_share_handoff(sender_udid, receiver_udid, before, output, environment):
    """Verify two new complete extension handoffs while the main receiver is stopped."""
    receiver = simulator_udid(receiver_udid)
    _require_same_receiver(before, receiver)
    output = evidence_directory(output)
    source = verify_relayed_fixtures(sender_udid, receiver, output, environment, filename='share-handoff-source.json')
    fixtures = {item['id']: item for item in source['fixtures']}
    expected = {normalize('NFC', fixtures[key]['name']): {name: fixtures[key][name] for name in DIGEST_FIELDS}
                for key in DELIVERED['share']}
    after = receiver_state(receiver, receiver_paths(receiver, environment))
    main, share = after['queues']['main'], after['queues']['share']
    added = new_share_ready_records(before, share)
    ready = {record.get('name'): {key: record.get(key) for key in DIGEST_FIELDS}
             for record in added.values()}
    passed = (ready == expected and len(added) == len(expected)
              and share_ready_records_kept(before, share)
              and not main['ready'] and not main['partial'] and not share['partial']
              and not main['failure'] and not share['failure']
              and before['publications'] == after['publications'] and not after['publication_temporary'])
    receipt = output / 'share-handoff.json'
    write_json(receipt, dict(passed=passed, before=before, after=after, expected=expected,
                             canonical_filename_identity=ready.keys() == expected.keys()), ensure_ascii=False)
    if not passed:
        raise AssertionError(f'Unexpected extension handoff. See {receipt}')
    return after
