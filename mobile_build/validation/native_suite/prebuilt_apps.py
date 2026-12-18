"""Verify that a cached native test application was built from this source."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import io
import json
from pathlib import Path
import plistlib
import re
import zipfile

from mobile_build.validation.native_suite.report_verification import checkout_commits

ANDROID_TEST_APK = Path('build/logisticsmobile/android/gradle/app/build/outputs/apk/debug/app-debug.apk')
MANAGER_SOURCE_KEYS = ('logistics_commit', 'commonUtils_commit', 'dirty', 'commonUtils_dirty')


def _is_sha256(value):
    return re.fullmatch('[0-9a-f]{64}', str(value)) is not None


def verify_prebuilt_android(*, local=False, manager_source=None):
    """Fail unless the cached debug APK carries this source's native test application."""
    expected = json.loads(Path('payload/source.json').read_text())
    if manager_source is not None:
        fingerprint = manager_source['fingerprint']
        if (not re.fullmatch('[0-9a-f]{64}', fingerprint)
                or expected.get('manager_source_fingerprint') != fingerprint
                or not _is_sha256(expected.get('source_sha256', ''))
                or any(expected.get(key) != manager_source[key] for key in MANAGER_SOURCE_KEYS)):
            raise ValueError('Android test application does not match the captured Build Manager source.')
    elif not local:
        root, shared = checkout_commits()
        if (expected.get('dirty') is not False or expected.get('logistics_commit') != root
                or expected.get('commonUtils_commit') != shared
                or not _is_sha256(expected.get('source_sha256', ''))):
            raise ValueError('Shared Android test application came from a different source.')
    with zipfile.ZipFile(ANDROID_TEST_APK) as archive:
        with zipfile.ZipFile(io.BytesIO(archive.read('assets/chaquopy/app.imy'))) as application:
            actual = json.loads(application.read('mobile/source.json'))
            if actual != expected or not any(name.startswith('tests/logisticsmobile/') for name in application.namelist()):
                raise ValueError('Cached Android APK is not the matching native test application.')


def verify_prebuilt_ios(*, local=False, workspace=Path('.'), app=None):
    """Fail instead of silently rebuilding a missing or mismatched shared app."""
    project = workspace / 'build/logisticsmobile/ios/xcode'
    if app is None:
        app = project / 'build/Debug-iphonesimulator/Logistics Mobile.app'
    if not (project / 'briefcase.toml').is_file() or not (app / 'Logistics Mobile').is_file():
        raise ValueError('Shared iOS test application or Briefcase metadata is missing.')
    with (app / 'Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    if info.get('MainModule') != 'tests.logisticsmobile':
        raise ValueError('Shared iOS application was not built in test mode.')
    source = json.loads((app / 'app/mobile/source.json').read_text())
    expected = json.loads((workspace / 'payload/source.json').read_text())
    root, shared = checkout_commits()
    if (source != expected or (not local and source.get('dirty') is not False)
            or source.get('logistics_commit') != root or source.get('commonUtils_commit') != shared):
        raise ValueError('Shared iOS test application came from a different source.')
