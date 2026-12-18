"""Run synthetic Markdown checks under a separately provisioned iOS QA identity."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
from tempfile import TemporaryDirectory
import time

from mobile_build.validation.notes.markdown_simulator import BUNDLE, prepare_qa_app


def devicectl(*args, check=True, timeout=45):
    """Run ``xcrun devicectl`` with captured text output."""
    return subprocess.run(['xcrun', 'devicectl', *args], capture_output=True,
                          text=True, check=check, timeout=timeout)


def copy_from_app_container(udid, source, destination):
    """Copy ``source`` from the QA app's data container on the device; never raises on failure."""
    return devicectl('device', 'copy', 'from', '--device', udid,
        '--domain-type', 'appDataContainer', '--domain-identifier', BUNDLE,
        '--source', source, '--destination', str(destination), check=False)


def qa_entitlements(profile, udid):
    """Narrow the profile's entitlements to the QA bundle after checking it cannot reach the main app."""
    entitlements = dict(profile['Entitlements'])
    identifier = entitlements.get('application-identifier', '')
    prefix, _, suffix = identifier.partition('.')
    if (suffix not in (BUNDLE, '*')
            or udid not in profile.get('ProvisionedDevices', ())):
        raise ValueError('QA provisioning must match the separate bundle and the exact physical device.')
    if any('logisticsmobile' in str(value) for value in entitlements.values()):
        raise ValueError('QA entitlements must not grant access to the main application.')
    # Wildcard development profiles are valid, but the signed application's
    # actual privileges must be restricted to the exact QA identity.
    entitlements['application-identifier'] = prefix + '.' + BUNDLE
    entitlements['keychain-access-groups'] = [prefix + '.' + BUNDLE]
    return entitlements


def matching_signing_identity(profile):
    """Return the SHA-1 of a local code-signing identity the profile accepts."""
    identities = subprocess.check_output(['security', 'find-identity', '-v', '-p', 'codesigning'], text=True)
    certificates = [hashlib.sha1(certificate).hexdigest().upper() for certificate in profile['DeveloperCertificates']]
    identity = next((certificate for certificate in certificates if certificate in identities), None)
    if identity is None:
        raise ValueError('No local signing identity matches the QA profile.')
    return identity


def sign_for_qa_device(app, udid):
    """Re-sign ``app`` and its frameworks with the narrowed QA entitlements, then verify it."""
    profile = plistlib.loads(subprocess.check_output(
        ['security', 'cms', '-D', '-i', str(app / 'embedded.mobileprovision')]))
    entitlements = qa_entitlements(profile, udid)
    identity = matching_signing_identity(profile)
    for path in sorted((app / 'Frameworks').glob('*'), key=lambda p: len(p.parts), reverse=True):
        if path.suffix in ('.framework', '.dylib'):
            subprocess.run(['codesign', '--force', '--sign', identity, str(path)],
                           check=True, capture_output=True)
    path = app.parent / 'qa-entitlements.plist'
    path.write_bytes(plistlib.dumps(entitlements))
    subprocess.run(['codesign', '--force', '--sign', identity, '--entitlements', str(path), str(app)],
                   check=True, capture_output=True)
    subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True, capture_output=True)


def await_device_report(udid, folder, console, output, timeout):
    """Copy result.json from the device each second until it reports success."""
    deadline = time.monotonic() + timeout
    report = output / 'result.json'
    while time.monotonic() < deadline:
        copied = copy_from_app_container(udid, 'Library/Caches/' + folder + '/result.json', report)
        if copied.returncode == 0 and report.exists():
            result = json.loads(report.read_text())
            if not result.get('success'):
                raise RuntimeError(result.get('error', 'Physical Markdown checks failed.'))
            return result
        if console.poll() is not None:
            raise RuntimeError('Physical QA exited before reporting; inspect native-console.log.')
        time.sleep(1)
    raise TimeoutError('Physical QA timed out; inspect retained evidence.')


def retain_device_evidence(udid, folder, output):
    """Copy the evidence folder and Python log; keep devicectl output for any copy that fails."""
    for source_path, target in (('Library/Caches/' + folder, output / 'evidence'),
                               ('Library/Caches/markdown-qa-python.log', output / 'python.log')):
        copied = copy_from_app_container(udid, source_path, target)
        if copied.returncode:
            (output / ('copy-' + target.name + '.log')).write_text(copied.stdout + copied.stderr)


def run_markdown_device_probe(source, udid, output, *, native_library=None, keyboard=False, timeout=240):
    """Install a QA-signed copy of ``source`` on the physical device, run one probe and always remove it."""
    if output.exists():
        raise ValueError('Choose a fresh evidence directory.')
    output.mkdir(parents=True)
    installed, console = False, None
    folder = 'editor-keyboard-evidence' if keyboard else 'markdown-rework-evidence'
    with TemporaryDirectory(prefix='markdown-physical-qa-') as directory:
        app = prepare_qa_app(source, Path(directory), native_library=native_library)
        sign_for_qa_device(app, udid)
        (output / 'source.json').write_bytes((app / 'app/markdown-qa-source.json').read_bytes())
        try:
            # Installation can complete on the device even when the transport
            # times out. Always attempt QA-only cleanup after dispatch.
            installed = True
            install = devicectl('device', 'install', 'app', '--device', udid, str(app), timeout=180)
            (output / 'install.log').write_text(install.stdout + install.stderr)
            with (output / 'native-console.log').open('w') as stream:
                console = subprocess.Popen(['xcrun', 'devicectl', 'device', 'process', 'launch',
                    '--device', udid, '--terminate-existing', '--console', BUNDLE,
                    *(['--', '--keyboard'] if keyboard else [])], stdout=stream, stderr=subprocess.STDOUT)
            return await_device_report(udid, folder, console, output, timeout)
        finally:
            if installed:
                try:
                    retain_device_evidence(udid, folder, output)
                finally:
                    devicectl('device', 'uninstall', 'app', '--device', udid, BUNDLE)
                    if console is not None:
                        try:
                            console.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            console.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', required=True, type=Path, help='A physical QA .app with its own provisioning profile')
    parser.add_argument('--device', required=True, help='Exact physical UDID included in the QA profile')
    parser.add_argument('--native-library', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--keyboard', action='store_true')
    args = parser.parse_args()
    result = run_markdown_device_probe(args.app, args.device, args.output, native_library=args.native_library,
                                       keyboard=args.keyboard)
    print(json.dumps(dict(success=result['success'], physical=True, keyboard=args.keyboard)))


if __name__ == '__main__':
    main()
