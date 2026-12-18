"""Disposable silent audio app for real system reservation changes in QA."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import plistlib
import subprocess
import time
import wave

BUNDLE = 'io.github.ispaure.logisticsshellmediaqa'


def prepare(workspace, output):
    """Compile the silent media app into ``workspace``; return the ad-hoc signed app."""
    app = workspace / 'MediaQA.app'
    app.mkdir()
    with wave.open(str(app / 'silence.wav'), 'wb') as stream:
        stream.setparams((1, 2, 8000, 8000, 'NONE', 'not compressed'))
        stream.writeframes(b'\0' * 16000)
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], text=True).strip()
    source = Path(__file__).resolve().parents[2] / 'native_tests/tests/logisticsmobile/silent_media.m'
    result = subprocess.run(['xcrun', 'clang', '-fobjc-arc', '-fmodules',
        '-fmodules-cache-path=' + str(workspace / 'modules'), '-target', 'arm64-apple-ios17.0-simulator',
        '-isysroot', sdk, '-framework', 'UIKit', '-framework', 'AVFoundation', '-framework', 'MediaPlayer',
        str(source), '-o', str(app / 'MediaQA')], capture_output=True, text=True)
    (output / 'media-compile.log').write_text(result.stdout + result.stderr)
    result.check_returncode()
    info = dict(CFBundleIdentifier=BUNDLE, CFBundleName='Media QA', CFBundleExecutable='MediaQA',
        CFBundlePackageType='APPL', CFBundleVersion='1', CFBundleShortVersionString='1.0',
        MinimumOSVersion='17.0', UIDeviceFamily=[1, 2], UIBackgroundModes=['audio'], UILaunchScreen={},
        UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False,
            UISceneConfigurations={'UIWindowSceneSessionRoleApplication': [dict(
                UISceneConfigurationName='QA', UISceneDelegateClassName='MediaQA')]}),
        UISupportedInterfaceOrientations=['UIInterfaceOrientationPortrait',
            'UIInterfaceOrientationLandscapeLeft', 'UIInterfaceOrientationLandscapeRight'])
    (app / 'Info.plist').write_bytes(plistlib.dumps(info))
    subprocess.run(['codesign', '--force', '--sign', '-', str(app)], check=True, capture_output=True)
    return app


def wait_for_media_ready(ready):
    """Return the media app's readiness report, waiting up to 20 seconds for it."""
    deadline = time.monotonic() + 20
    while not ready.exists():
        if time.monotonic() > deadline:
            raise TimeoutError('Native audio did not start')
        time.sleep(.2)
    return json.loads(ready.read_text())


def advance(client, device, cache, output, phase, host_bundle):
    """Start or stop the silent media app for a probe phase, then let the probe continue.

    The probe, not the runner, asserts measured expansion AND contraction.
    """
    if phase == 'audio':
        client.invoke('launch', device, BUNDLE)
        ready = Path(client.invoke('get_app_container', device, BUNDLE, 'data')) / 'Documents/media-ready.json'
        state = wait_for_media_ready(ready)
        (output / 'media-ready.json').write_text(json.dumps(state))
        if not state.get('playing'):
            raise RuntimeError('Native audio did not play: ' + str(state))
        time.sleep(3)  # Let SpringBoard publish the real activity before returning.
        client.invoke('launch', device, host_bundle)
    elif phase == 'stopped':
        client.invoke('terminate', device, BUNDLE)
    else:
        raise ValueError('Unexpected media phase: ' + phase)
    (cache / 'continue').write_text(phase)
