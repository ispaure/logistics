"""Build the Send File iOS source fixture and relay its exported fixtures between two simulators."""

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
import plistlib
import subprocess
import tempfile
import time
from unicodedata import normalize
from uuid import UUID

from mobile_build.validation.file_sharing.evidence import evidence_directory, write_json
from mobile_build.validation.file_sharing.incoming.ios_sender_project import (
    RUNNER_BUNDLE, SENDER_BUNDLE, SENDER_SOURCE_FILES, run_logged, write_sender_project, xcodebuild_command)

EXPORT_TIMEOUT = 25


def sender_app_matches(info):
    """True when a built sender's Info.plist keeps its bundle identity and Files integration."""
    return (info.get('CFBundleIdentifier') == SENDER_BUNDLE
            and info.get('UIFileSharingEnabled') is True
            and info.get('LSSupportsOpeningDocumentsInPlace') is True)


def build_sender(workspace, environment, output):
    """Generate and build the tiny sender and UI runner in the supplied workspace."""
    workspace = Path(tempfile.mkdtemp(prefix='incoming-ios-sender-', dir=Path(workspace).resolve(strict=True)))
    output = evidence_directory(output)
    project = write_sender_project(workspace)
    log = output / 'sender-build.log'
    command = [*xcodebuild_command(project, 'generic/platform=iOS Simulator'), 'build-for-testing']
    if run_logged(command, environment, log, timeout=300):
        raise RuntimeError(f'Sender build failed. See {log}')
    derived_data = workspace / 'DerivedData'
    app = derived_data / 'Build' / 'Products' / 'Debug-iphonesimulator' / 'Sender.app'
    info = plistlib.loads((app / 'Info.plist').read_bytes())
    if not sender_app_matches(info):
        raise RuntimeError('The built sender lacks its required identity or Files integration')
    result = dict(project=str(project), app=str(app), derived_data=str(derived_data),
                  sender_bundle=SENDER_BUNDLE, runner_bundle=RUNNER_BUNDLE,
                  executable_sha256=sha256((app / info['CFBundleExecutable']).read_bytes()).hexdigest(),
                  sources={filename: sha256((workspace / filename).read_bytes()).hexdigest()
                           for filename in SENDER_SOURCE_FILES})
    write_json(output / 'sender-build.json', result)
    return result


def simulator_udid(device):
    """Normalise a simulator identifier to its upper-case UUID form."""
    return str(UUID(str(device))).upper()


def app_container(device, bundle, kind, environment):
    """Return the resolved simctl container path (data, app or an app group) of bundle on device."""
    completed = subprocess.run(
        ['xcrun', 'simctl', 'get_app_container', simulator_udid(device), bundle, kind],
        env=environment, capture_output=True, text=True, timeout=20, check=True,
    )
    return Path(completed.stdout.strip()).resolve(strict=True)


def sender_documents(device, environment):
    return app_container(device, SENDER_BUNDLE, 'data', environment) / 'Documents'


def _require_plain_component(component):
    if not component or component in ('.', '..') or Path(component).name != component:
        raise ValueError(f'Unsafe fixture path: {component!r}')


def read_fixture_export(root):
    """Read and check a fixture export folder.

    Returns (manifest bytes, manifest record, {id/name: payload bytes}, {id: raw filename}).
    """
    manifest = (root / 'manifest.json').read_bytes()
    metadata = json.loads(manifest)
    if metadata.get('version') != 1 or not metadata.get('fixtures'):
        raise ValueError(f'Invalid fixture manifest: {root}')
    payloads = {}
    filenames = {}
    for entry in metadata['fixtures']:
        fixture_id, name = entry['id'], entry['name']
        for component in (fixture_id, name):
            _require_plain_component(component)
        relative = Path(fixture_id) / name
        matching = [path for path in (root / fixture_id).iterdir()
                    if normalize('NFC', path.name) == normalize('NFC', name)]
        if len(matching) != 1 or matching[0].is_symlink() or not matching[0].is_file():
            raise ValueError(f'Fixture filename differs: {relative}')
        actual = matching[0]
        contents = actual.read_bytes()
        if (relative in payloads or len(contents) != entry['length']
                or sha256(contents).hexdigest() != entry['sha256']):
            raise ValueError(f'Unexpected fixture bytes: {relative}')
        payloads[relative] = contents
        filenames[fixture_id] = actual.name
    return manifest, metadata, payloads, filenames


def _write_new_or_verify(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('xb') as stream:
            stream.write(contents)
    except FileExistsError:
        if path.read_bytes() != contents:
            raise ValueError(f'Existing intake differs: {path}') from None


def _fixture_folders(sender_udid, receiver_udid, environment):
    """Return both normalised UDIDs and the sender's Export and the receiver-side source app's Intake folders."""
    sender, receiver = simulator_udid(sender_udid), simulator_udid(receiver_udid)
    if sender == receiver:
        raise ValueError('The sender and receiver simulators must differ')
    export = sender_documents(sender, environment) / 'Export'
    intake = sender_documents(receiver, environment) / 'Intake'
    return sender, receiver, export, intake


def _wait_for_export(export):
    deadline = time.monotonic() + EXPORT_TIMEOUT
    while not (export / 'manifest.json').is_file():
        if time.monotonic() >= deadline:
            raise FileNotFoundError(f'Source app did not export its fixtures: {export}')
        time.sleep(0.25)


def relay_fixtures(sender_udid, receiver_udid, output, environment):
    """Copy exact payloads and index between the two source app Documents folders."""
    sender, receiver, export, intake = _fixture_folders(sender_udid, receiver_udid, environment)
    if export.parent == intake.parent:
        raise ValueError('The sender app containers must differ')
    _wait_for_export(export)
    manifest, _, payloads, _ = read_fixture_export(export)
    for relative, contents in payloads.items():
        _write_new_or_verify(intake / relative, contents)
    _write_new_or_verify(intake / 'manifest.json', manifest)
    return verify_relayed_fixtures(sender, receiver, output, environment, filename='transfer.json')


def verify_relayed_fixtures(sender_udid, receiver_udid, output, environment, *, filename='source-postcheck.json'):
    """Read both source-app copies and record the manifest and byte comparison."""
    sender, receiver, export, intake = _fixture_folders(sender_udid, receiver_udid, environment)
    sender_manifest, metadata, sender_files, sender_names = read_fixture_export(export)
    receiver_manifest, _, receiver_files, receiver_names = read_fixture_export(intake)
    if sender_manifest != receiver_manifest or sender_files != receiver_files:
        raise ValueError('Source and intake copies differ')
    result = dict(sender=sender, receiver=receiver, bundle=SENDER_BUNDLE,
                  manifest_sha256=sha256(sender_manifest).hexdigest(), fixtures=metadata['fixtures'],
                  exact_bytes_match=True, canonical_filename_identity=True,
                  sender_raw_filenames=sender_names, receiver_source_raw_filenames=receiver_names)
    write_json(evidence_directory(output) / filename, result, ensure_ascii=False)
    return result
