"""Compile native video adapters against pinned upstream SDK interfaces.

This is a syntax/API check, not device playback acceptance. Downloads and compiler
outputs live only inside the build manager's disposable scratch lease.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from urllib.request import urlopen
from zipfile import ZipFile

from logistics_build.build_retention import scratch
from mobile_build.build_support.video_build import ANDROID_VLC_DEPENDENCY, VLC_REVISION, install_remux_headers

ROOT = Path(__file__).resolve().parents[3]
ADAPTERS = ROOT / 'Python/features/video/mobile'
ANDROID_ADAPTER = ADAPTERS / 'android/io/github/ispaure/logistics/video/VideoPlayer.java'
IOS_ADAPTER = ADAPTERS / 'ios/VideoPlayer.m'
# Matching libVLC revision from the pinned VLCKit build script's TESTEDHASH.
LIBVLC_REVISION = '005e69e67'


def download(url, destination):
    """Stream a URL into a file."""
    with urlopen(url, timeout=60) as source, destination.open('wb') as output:
        shutil.copyfileobj(source, output)


def compile_android_adapter(workspace):
    """Compile the Java adapter against the pinned LibVLC AAR and run the audio-track switch checks."""
    config = ROOT / 'mobile_build/.tools/android-sdk.json'
    values = json.loads(config.read_text()) if config.exists() else {}
    sdk = Path(os.environ.get('ANDROID_HOME') or values.get('ANDROID_HOME', ''))
    platforms = sorted(sdk.glob('platforms/android-*/android.jar'))
    if not platforms:
        raise RuntimeError('An existing Android SDK platform is required.')
    aar = workspace / 'libvlc.aar'
    group, name, version = ANDROID_VLC_DEPENDENCY.split(':')
    download(f'https://repo.maven.apache.org/maven2/{group.replace(".", "/")}/{name}/{version}/{name}-{version}.aar', aar)
    with ZipFile(aar) as archive:
        (workspace / 'classes.jar').write_bytes(archive.read('classes.jar'))
    extra = [ROOT / 'Python/mobile/platform/android/java/io/github/ispaure/logistics/audio/AudioOutputs.java',
             ROOT / 'Python/features/reading/mobile/android/io/github/ispaure/logistics/books/SpeechMediaService.java',
             ROOT / 'mobile_build/validation/video/native_checks/AudioTrackSwitchChecks.java']
    subprocess.run(['javac', '-cp', str(platforms[-1]) + os.pathsep + str(workspace / 'classes.jar'),
                    '-d', str(workspace / 'compiled'), *map(str, ANDROID_ADAPTER.parent.glob('*.java')), *map(str, extra)], check=True)
    subprocess.run(['java', '-cp', str(workspace / 'compiled'),
                    'io.github.ispaure.logistics.video.AudioTrackSwitchChecks'], check=True)


def extract_headers(archive, marker, destination):
    """Copy every ``.h`` file whose archive path contains ``marker`` flat into ``destination``."""
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            if member.isfile() and marker in member.name and member.name.endswith('.h'):
                file = tar.extractfile(member)
                if file is not None:
                    destination.mkdir(exist_ok=True)
                    (destination / Path(member.name).name).write_bytes(file.read())


def compile_ios_adapter(workspace):
    """Syntax-check the Objective-C adapter against pinned VLCKit and libVLC headers."""
    install_remux_headers(workspace)
    archive = workspace / 'vlckit.tar.gz'
    download(f'https://api.github.com/repos/videolan/vlckit/tarball/{VLC_REVISION}', archive)
    includes = workspace / 'include/VLCKit'
    includes.mkdir(parents=True)
    extract_headers(archive, '/Headers/', includes)
    core = workspace / 'libvlc.tar.gz'
    download(f'https://api.github.com/repos/videolan/vlc/tarball/{LIBVLC_REVISION}', core)
    extract_headers(core, '/include/vlc/', includes / 'vlc')
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], text=True).strip()
    subprocess.run(['xcrun', 'clang', '-fsyntax-only', '-fobjc-arc', '-fmodules',
        '-fmodules-cache-path=' + str(workspace / 'modules'),
        '-target', 'arm64-apple-ios15.0-simulator', '-isysroot', sdk,
        '-I', str(includes.parent), '-I', str(includes), '-I', str(workspace / 'VideoFFmpeg'),
        '-I', str(ROOT / 'Python/mobile/platform/ios/native'), str(IOS_ADAPTER)], check=True)


# platform: (compile step, adapter source, adapter-folder glob, pinned SDK)
PLATFORMS = {
    'android': (compile_android_adapter, ANDROID_ADAPTER, '*.java', ANDROID_VLC_DEPENDENCY.split(':', 1)[1]),
    'ios': (compile_ios_adapter, IOS_ADAPTER, '*.m', VLC_REVISION),
}


def write_compile_report(platform, source, pattern, sdk):
    """Write the passed-compile evidence for one platform; return its path."""
    report = ROOT / 'tmp/evidence/media' / f'{platform}-api-compile.json'
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(dict(status='passed', scope='native SDK API compile only',
        platform=platform, checked_at=datetime.now(timezone.utc).isoformat(),
        source_sha256=sha256(source.read_bytes()).hexdigest(),
        sources={str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
                 for path in sorted(source.parent.glob(pattern))},
        sdk=sdk, scratch_removed=True), indent=2) + '\n')
    return report


def main():
    """Compile one platform's adapter in scratch and record the result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('android', 'ios'))
    args = parser.parse_args()
    compile_adapter, source, pattern, sdk = PLATFORMS[args.platform]
    with scratch() as workspace:
        compile_adapter(workspace)
    report = write_compile_report(args.platform, source, pattern, sdk)
    print(args.platform + ' video adapter API compile passed; scratch removed.')
    print(f'Report: {report}')


if __name__ == '__main__':
    main()
