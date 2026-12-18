"""Restage a focused Python video probe into a built APK; use an owned emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from functools import partial
from hashlib import sha1, sha256
from io import BytesIO
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tarfile
import time
from zipfile import ZipFile, ZIP_DEFLATED

from build_manager.android_emulators import AndroidEmulator
from logistics_build.build_retention import scratch
from mobile_build.deployment.android_deploy import deployment_environment, tools_environment, build_tools
from features.video.tests.desktop.video_fixtures import codec_matrix, hdr_movies, multitrack_movie, orientation_fixtures
from mobile_build.tools import stage

# Callers that load this file by path (notebook shell restaging) reassign ROOT to a source snapshot.
ROOT = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsmobile'
IOS_BUNDLE = 'io.github.ispaure.logisticsvideoqa'
EMULATOR_IMAGE = 'system-images;android-36;google_apis;arm64-v8a'
EMULATOR_MODEL = 'pixel_9'
MAIN_ACTIVITY = '/org.beeware.android.MainActivity'
REPORT = 'video-probe-result.json'
CLOUD_FIXTURES = 'video-cloud-fixtures'
# Python packages whose APK copies are replaced by the current source tree.
RESTAGED_PACKAGES = ('mobile/', 'features/', 'services/', 'commonUtils/', 'logisticsmobile/')
# Hinge angles understood by the reviewed simulator-only Duo pose helper.
HINGE_ANGLES = {'closed': 0, 'partial': 127, 'open': 180}


def run_fixture_command(command, *, timeout=45):
    """Run one host fixture tool quietly; any failure stops fixture generation."""
    subprocess.run(command, check=True, capture_output=True, timeout=timeout)


def probe_entrypoint(module):
    """Return the ``__main__`` source that starts one native test probe module."""
    return f'from tests.logisticsmobile.{module} import main\nmain().main_loop()\n'


# Cloud (WebDAV/crypt) fixtures

def cloud_fixtures(workspace, *, rclone=None):
    """Write plain and crypt remote fixtures plus a disposable TLS CA; return their root."""
    from features.rclone.remote import executable
    tool = Path(rclone or executable.get_rclone_path()).resolve()
    if not tool.is_file():
        raise FileNotFoundError('Cloud fixtures require the pinned rclone tool; supply --rclone when running a source snapshot.')
    root = workspace / CLOUD_FIXTURES
    plain, encrypted = root / 'remote/plain', root / 'remote/encrypted'
    write_extended_codec_fixtures(workspace, plain)
    encrypted.mkdir()
    write_caption_and_long_fixture(plain)
    encrypt_remote_copy(tool, workspace, plain, encrypted)
    (root / 'fixture-tool.json').write_text(json.dumps(dict(
        name='rclone', sha256=sha256(tool.read_bytes()).hexdigest(),
        scope='Synthetic fixture encryption only; not application playback'), indent=2))
    write_disposable_tls(root / 'tls')
    return root


def write_extended_codec_fixtures(workspace, plain):
    """Write the codec matrix, each clip looped to six seconds."""
    for _, _, _, path in codec_matrix(plain):
        extended = workspace / ('extended-' + path.name)
        run_fixture_command(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-stream_loop', '2',
            '-i', str(path), '-t', '6', '-c', 'copy', str(extended)])
        shutil.move(extended, path)


def write_caption_and_long_fixture(plain):
    """Add a sidecar caption and a twelve-second clip to the plain remote."""
    (plain / 'h264-aac.srt').write_text('1\n00:00:00,000 --> 00:00:01,900\nCloud fixture caption\n')
    run_fixture_command(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-stream_loop', '5',
        '-i', str(plain / 'h264-aac.mp4'), '-t', '12', '-c', 'copy', str(plain / 'long.mp4')])


def encrypt_remote_copy(tool, workspace, plain, encrypted):
    """Copy the plain remote through a synthetic rclone crypt remote."""
    config = workspace / 'synthetic-video.conf'
    config.write_text('[Secret]\ntype=crypt\nremote=' + str(encrypted) + '\n'
        'password=E7Tt68UUDf297fEq6fQq6vjnnyj003Lrpf5FuniO2qlBJqGXXm5tIg\n')
    run_fixture_command([str(tool), '--config', str(config), 'copy', str(plain), 'Secret:'], timeout=90)


def write_disposable_tls(tls):
    """Write a two-day CA and a localhost server certificate signed by it."""
    tls.mkdir()
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    now = datetime.now(timezone.utc)

    def certificate(subject, issuer, public_key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public_key)
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=2)))

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Disposable Video QA CA')])
    ca = (certificate(name, name, key.public_key())
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True).sign(key, hashes.SHA256()))
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server = (certificate(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')]), name, server_key.public_key())
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1')), x509.DNSName('localhost')]), False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False).sign(key, hashes.SHA256()))
    (tls / 'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tls / 'server.pem').write_bytes(server.public_bytes(serialization.Encoding.PEM))
    (tls / 'server.key').write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))


# Standalone probe fixtures

def idle_fixtures(root, *, android=False):
    """Write a 25-second clip with English and French audio tracks; return its path."""
    root.mkdir(parents=True, exist_ok=True)
    if android:
        from mobile_build.validation.video.android_audio_tail import make_fixture

        source = root / 'tracks.mkv'
        make_fixture(source, 25, 25, vp8_aac=True)
        return source
    source = root / 'tracks.mp4'
    run_fixture_command(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=128x72:rate=12',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-f', 'lavfi', '-i', 'sine=frequency=660:sample_rate=48000',
        '-t', '25', '-map', '0:v', '-map', '1:a', '-map', '2:a',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '24',
        '-c:a', 'aac', '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra',
        '-movflags', '+faststart', str(source)])
    return source


def inline_subtitle_fixtures(root, authored, *, android=False):
    """Mux timed text, positioned ASS and bitmap subtitles into clips; return every written file."""
    root.mkdir(parents=True, exist_ok=True)
    captions = root / 'timeline.srt'
    captions.write_text(
        '1\n00:00:00,500 --> 00:00:01,800\nFirst cue\n\n'
        '2\n00:00:02,500 --> 00:00:02,750\nShort cue\n\n'
        '3\n00:00:03,200 --> 00:00:07,500\nPause cue\n\n'
        '4\n00:00:08,000 --> 00:00:16,000\nSeek cue\nSecond line\n')
    external = root / 'external.mkv'
    if android:
        # Keep the VP8 picture and both AAC tracks from the qualified Android idle probe.
        idle_fixtures(root, android=True).replace(external)
    else:
        run_fixture_command(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x102040:size=640x360:rate=24',
            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '18',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', '-c:a', 'aac', str(external)])
    for name, subtitle in (('embedded', captions), ('positioned', authored / 'positioned.ass'),
                           ('bitmap', authored / 'bitmap.sup')):
        run_fixture_command(['ffmpeg', '-v', 'error', '-i', str(external), '-i', str(subtitle),
            '-map', '0:v', '-map', '0:a', '-map', '1:s', '-disposition:s:0', 'default',
            '-c', 'copy', str(root / (name + '.mkv'))])
    return sorted(root.iterdir())


def audio_route_fixture(root):
    """Write a 24-second VP8/Opus clip for the Android audio-route probe; return its path."""
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'route.webm'
    run_fixture_command(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x96:rate=12',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '24', '-c:v', 'libvpx', '-deadline', 'realtime', '-c:a', 'libopus', str(path)])
    return path


def probe_fixture_paths(root, *, cloud, probe, authored):
    """Return the local media files bundled with the selected Android probe."""
    if probe == 'video_idle_probe':
        return [idle_fixtures(root, android=True)]
    if probe == 'audio_route_probe':
        return [audio_route_fixture(root)]
    if probe == 'video_inline_subtitle_probe':
        return inline_subtitle_fixtures(root, authored, android=True)
    if cloud or probe is not None:
        return []
    return [path for *_, path in [*codec_matrix(root, duration=30), *hdr_movies(root)]]


# Android APK restaging

def prepare(apk, workspace, *, cloud=False, rclone=None, decode_only=False, probe=None, authored=None,
            inline_pre_seek=False):
    """Return an unsigned copy of a managed APK whose Python payload runs one focused probe.

    Native classes and libraries are kept; Python comes from ``stage(ROOT, ...)``.
    """
    fixtures = probe_fixture_paths(workspace / 'fixtures', cloud=cloud, probe=probe, authored=authored)
    fixture_root = cloud_fixtures(workspace, rclone=rclone) if cloud else None
    require_native_video_player(apk)
    staged = workspace / 'payload'
    stage(ROOT, staged, allow_dirty=True)
    module = probe or ('video_cloud_probe' if cloud else 'video_probe')
    unsigned = workspace / 'unsigned.apk'
    with ZipFile(apk) as original:
        payload = restaged_payload(original, staged, probe_entrypoint(module), fixtures, fixture_root,
                                   decode_only=decode_only, inline_pre_seek=inline_pre_seek)
        write_unsigned_apk(original, payload, unsigned)
    return unsigned


def require_native_video_player(apk):
    """Reject APKs built without the native Video Player classes."""
    with ZipFile(apk) as archive:
        if not any(b'Lio/github/ispaure/logistics/video/VideoPlayer$Listener;' in archive.read(name)
                   for name in archive.namelist() if name.startswith('classes') and name.endswith('.dex')):
            raise ValueError('The supplied APK has no native Video Player. Choose a managed video-enabled build.')


def restaged_payload(original, staged, entrypoint, fixtures, fixture_root, *, decode_only, inline_pre_seek):
    """Return a new Chaquopy ``app.imy`` with current Python, the probe entrypoint and its fixtures."""
    payload = BytesIO()
    with ZipFile(BytesIO(original.read('assets/chaquopy/app.imy'))) as app, ZipFile(payload, 'w', ZIP_DEFLATED) as result:
        for entry in app.infolist():
            if not entry.filename.startswith(RESTAGED_PACKAGES) and not entry.filename.startswith('tests/logisticsmobile/'):
                result.writestr(entry, app.read(entry.filename))
        for path in sorted(staged.rglob('*')):
            if path.is_file():
                key = path.relative_to(staged).as_posix()
                if key != 'logisticsmobile/__main__.py':
                    result.writestr(key, path.read_bytes())
        result.writestr('logisticsmobile/__main__.py', entrypoint)
        native_tests = ROOT / 'mobile_build/native_tests/tests/logisticsmobile'
        for path in native_tests.rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.name != '__main__.py':
                result.writestr('tests/logisticsmobile/' + path.relative_to(native_tests).as_posix(), path.read_bytes())
        result.writestr('tests/logisticsmobile/__main__.py', entrypoint)
        if decode_only:
            result.writestr('tests/logisticsmobile/video-decode-only', 'Decoder/privacy coverage; no chrome assertions.\n')
        if inline_pre_seek:
            result.writestr('tests/logisticsmobile/video-inline-pre-seek', 'Independent Android placement and retirement checks.\n')
        for path in fixtures:
            result.writestr('tests/logisticsmobile/video-fixtures/' + path.name, path.read_bytes())
        if fixture_root is not None:
            for path in fixture_root.rglob('*'):
                if path.is_file():
                    result.writestr(f'tests/logisticsmobile/{CLOUD_FIXTURES}/' + path.relative_to(fixture_root).as_posix(),
                                    path.read_bytes())
    return payload.getvalue()


def write_unsigned_apk(original, payload, unsigned):
    """Copy the APK without its signature, replacing the Python payload and its build hash."""
    build = json.loads(original.read('assets/chaquopy/build.json'))
    build['assets']['app.imy'] = sha1(payload).hexdigest()
    with ZipFile(unsigned, 'w') as output:
        for entry in original.infolist():
            if entry.filename.startswith('META-INF/') or entry.filename in {'assets/chaquopy/app.imy', 'assets/chaquopy/build.json'}:
                continue
            output.writestr(entry, original.read(entry.filename))
        output.writestr('assets/chaquopy/app.imy', payload)
        output.writestr('assets/chaquopy/build.json', json.dumps(build))


def sign_debug_apk(unsigned, workspace, environment, tools, *, common_name, signed_name):
    """Align and sign an APK with a throwaway two-day debug key; return the signed path."""
    key = workspace / 'debug.jks'
    subprocess.run(['keytool', '-genkeypair', '-keystore', str(key), '-storepass', 'android', '-keypass', 'android',
        '-alias', 'androiddebugkey', '-dname', 'CN=' + common_name, '-keyalg', 'RSA', '-validity', '2'],
        env=environment, check=True, capture_output=True)
    aligned, signed = workspace / 'aligned.apk', workspace / signed_name
    subprocess.run([str(tools / 'zipalign'), '-f', '-P', '16', '4', str(unsigned), str(aligned)], env=environment, check=True)
    subprocess.run([str(tools / 'apksigner'), 'sign', '--ks', str(key), '--ks-pass', 'pass:android',
        '--out', str(signed), str(aligned)], env=environment, check=True)
    return signed


# Owned Android emulator

def ca_store_name(ca):
    """Return the legacy subject-hash file name Android uses for a PEM certificate."""
    return subprocess.check_output(['openssl', 'x509', '-subject_hash_old', '-noout', '-in', str(ca)], text=True).strip() + '.0'


def mount_disposable_ca_store(adb, ca, name):
    """Overlay a rooted emulator's system CA store with a tmpfs copy that also trusts ``ca``."""
    adb('shell', 'mkdir', '-p', '/data/local/tmp/video-ca-store')
    adb('shell', 'cp /system/etc/security/cacerts/* /data/local/tmp/video-ca-store/')
    adb('push', str(ca), '/data/local/tmp/video-ca-store/' + name)
    adb('shell', 'mount -t tmpfs -o mode=0755 tmpfs /system/etc/security/cacerts')
    adb('shell', 'cp /data/local/tmp/video-ca-store/* /system/etc/security/cacerts/')
    adb('shell', 'chcon -R u:object_r:system_file:s0 /system/etc/security/cacerts')


def require_debuggable_apk(apk, tools, environment):
    """Reject Release APKs, whose reports cannot be collected through ``run-as``."""
    metadata = subprocess.check_output([str(tools / 'aapt2'), 'dump', 'badging', str(apk)], env=environment)
    if b'application-debuggable' not in metadata.splitlines():
        raise ValueError('A managed Debug APK is required: Release APKs disallow run-as report collection.')


def standalone_probe_options(*, idle_counters, audio_routes, authored, inline_pre_seek):
    """Return ``prepare`` options: inline subtitles win over audio routes, which win over idle counters."""
    if authored is not None:
        return {'probe': 'video_inline_subtitle_probe', 'authored': authored, 'inline_pre_seek': inline_pre_seek}
    if audio_routes:
        return {'probe': 'audio_route_probe'}
    return {'probe': 'video_idle_probe'} if idle_counters else {}


def print_probe_success(report):
    """Print the one-line success summary that callers parse."""
    print(json.dumps(dict(success=True, cases=len(report['cases']))))


def run_android_probe(apk, output, *, cloud=False, rclone=None, decode_only=False, idle_counters=False,
                      authored=None, audio_routes=False, inline_pre_seek=False):
    """Restage the probe into a managed Debug APK, run it on an owned emulator and save its evidence."""
    output.mkdir(parents=True, exist_ok=False)
    environment, _ = tools_environment(deployment_environment())
    tools = build_tools(environment)
    require_debuggable_apk(apk, tools, environment)
    with scratch() as workspace:
        options = standalone_probe_options(idle_counters=idle_counters, audio_routes=audio_routes,
                                           authored=authored, inline_pre_seek=inline_pre_seek)
        unsigned = prepare(apk, workspace, cloud=cloud, rclone=rclone, decode_only=decode_only, **options)
        provenance = workspace / CLOUD_FIXTURES / 'fixture-tool.json'
        if provenance.is_file():
            shutil.copyfile(provenance, output / 'fixture-tool.json')
        shutil.copyfile(workspace / 'payload/source.json', output / 'source.json')
        signed = sign_debug_apk(unsigned, workspace, environment, tools,
                                common_name='Disposable Video QA', signed_name='video.apk')
        video_counters = idle_counters or authored is not None
        emulator = AndroidEmulator(environment['ANDROID_HOME'], workspace / 'device', environment=environment,
                                   gpu='host' if video_counters else 'auto')
        record = None
        try:
            record = emulator.start(EMULATOR_IMAGE, EMULATOR_MODEL)
            adb = partial(emulator.invoke, '-s', record['serial'])
            if video_counters:
                adb('shell', 'settings', 'put', 'system', 'screen_off_timeout', '600000')
                adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
                adb('shell', 'wm', 'dismiss-keyguard')
            adb('install', str(signed), timeout=180)
            if cloud:
                # Mount a disposable CA store inside this owned emulator. The SDK image
                # and other devices are untouched; deleting the AVD retires the trust.
                ca = workspace / CLOUD_FIXTURES / 'tls/ca.pem'
                name = ca_store_name(ca)
                adb('root')
                adb('wait-for-device')
                mount_disposable_ca_store(adb, ca, name)
            adb('shell', 'am', 'start', '-W', '-n', BUNDLE + MAIN_ACTIVITY)
            wait_for_android_report(adb, apk, output)
        finally:
            if record is not None:
                try:
                    save_android_evidence(emulator, record['serial'], output, decode_only=decode_only)
                finally:
                    emulator.cleanup()
                    (output / 'cleanup.json').write_text(json.dumps(dict(emulator_removed=True)))
            else:
                emulator.cleanup()


def wait_for_android_report(adb, apk, output):
    """Poll the app cache for the probe report for six minutes; raise unless it passed."""
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        try:
            report = json.loads(adb('shell', 'run-as', BUNDLE, 'cat', 'cache/' + REPORT))
        except (RuntimeError, ValueError):
            time.sleep(.5)
            continue
        report.update(apk_sha256=sha256(apk.read_bytes()).hexdigest(), restaged_python_probe=True,
                      native_binary_source='provided managed APK')
        (output / 'result.json').write_text(json.dumps(report, indent=2))
        if not report['success']:
            raise RuntimeError(report.get('error', 'Native video probe failed'))
        print_probe_success(report)
        return
    raise TimeoutError('Focused native video probe did not finish within six minutes')


def save_android_evidence(emulator, serial, output, *, decode_only):
    """Save the probe's UI screenshots (unless decode-only) and the emulator logcat."""
    captured = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
        'run-as', BUNDLE, 'tar', '-C', 'cache', '-cf', '-', 'video-ui'],
        env=emulator.environment, capture_output=True, timeout=30)
    if captured.returncode == 0 and not decode_only:
        extract_screens(captured.stdout, output)
    (output / 'logcat.txt').write_text(emulator.invoke('-s', serial, 'logcat', '-d', timeout=30))


def extract_screens(tar_bytes, output):
    """Unpack PNG and JSON screen evidence from a ``video-ui`` tar stream into ``screens/``."""
    screens = output / 'screens'
    screens.mkdir(exist_ok=True)
    try:
        with tarfile.open(fileobj=BytesIO(tar_bytes)) as archive:
            for member in archive.getmembers():
                if member.isfile() and Path(member.name).suffix in {'.png', '.json'}:
                    with archive.extractfile(member) as stream:
                        (screens / Path(member.name).name).write_bytes(stream.read())
    except tarfile.TarError as error:
        # Preserve the original probe failure and still save logcat.
        (output / 'screenshot-capture-error.txt').write_text(str(error))


# Owned iOS simulator

def available_simulator(client, model_name):
    """Return (runtime, device type) of the first available simulator matching the model name."""
    return next((runtime, row['deviceTypeIdentifier']) for runtime, rows in client.devices()['devices'].items()
                for row in rows if row.get('isAvailable') and model_name in row['name']
                and (model_name != 'iPhone' or 'Duo' not in row['name']))


def ios_probe_module(*, cloud, ui, idle_counters, authored):
    """Return the native test module the restaged iOS app starts."""
    if authored is not None:
        return 'video_inline_subtitle_probe'
    return 'video_idle_probe' if idle_counters else 'video_ui_probe' if ui else 'video_cloud_probe' if cloud else 'video_probe'


def stage_ios_probe_app(source, workspace, output, *, cloud, ui, idle_counters, authored, rclone):
    """Restage a scratch copy of the iOS app to start the probe with its fixtures; return the app."""
    from mobile_build.validation.app_shell.duo_pose import prepare as prepare_app
    app = prepare_app(source, workspace / 'build')
    shutil.copyfile(app / 'app/fold-source.json', output / 'source.json')
    entrypoint = probe_entrypoint(ios_probe_module(cloud=cloud, ui=ui, idle_counters=idle_counters, authored=authored))
    (app / 'app/logisticsmobile/__main__.py').write_text(entrypoint)
    tests = app / 'app/tests/logisticsmobile'
    (tests / '__main__.py').write_text(entrypoint)
    for bytecode in (tests / '__pycache__').glob('__main__*.pyc'):
        bytecode.unlink()
    write_ios_fixtures(tests, workspace, output, cloud=cloud, ui=ui, idle_counters=idle_counters,
                       authored=authored, rclone=rclone)
    retarget_ios_bundle(app, IOS_BUNDLE)
    return app


def write_ios_fixtures(tests, workspace, output, *, cloud, ui, idle_counters, authored, rclone):
    """Write the media fixtures the selected iOS probe reads from its test folder."""
    if cloud:
        shutil.copytree(cloud_fixtures(workspace, rclone=rclone), tests / CLOUD_FIXTURES)
        shutil.copyfile(tests / CLOUD_FIXTURES / 'fixture-tool.json', output / 'fixture-tool.json')
    elif idle_counters:
        idle_fixtures(tests / 'video-fixtures')
    elif authored is not None:
        inline_subtitle_fixtures(tests / 'video-fixtures', authored)
    else:
        # Speed changes and pause/resume must not run into fixture EOF.
        codec_matrix(tests / 'video-fixtures', duration=60)
        if ui:
            multitrack_movie(tests / 'video-fixtures', tests / 'video-fixtures/h264-aac.mp4')
            orientation_fixtures(tests / 'image-orientation-fixtures')


def retarget_ios_bundle(app, bundle):
    """Give the scratch app the QA bundle identifier and an ad-hoc signature."""
    # Video QA does not exercise app extensions. Remove only this scratch copy's
    # extensions, whose signed identities belong to the containing production app.
    for extension_directory in ('PlugIns', 'Extensions'):
        shutil.rmtree(app / extension_directory, ignore_errors=True)
    info = app / 'Info.plist'
    value = plistlib.loads(info.read_bytes())
    value['CFBundleIdentifier'] = bundle
    info.write_bytes(plistlib.dumps(value))
    subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True, capture_output=True)


def duo_command(duoctl, device):
    """Return the argv prefix of the reviewed Duo pose helper for one simulator."""
    return [sys.executable, str(duoctl), '-d', device]


def set_hinge(tool, pose):
    """Move the simulated Duo hinge to a named pose."""
    subprocess.run([*tool, 'hinge', str(HINGE_ANGLES[pose])], check=True, timeout=60)


def configure_simulator(client, device, output, *, model_name, appearance, content_size, pose, duoctl):
    """Apply appearance, content size and an initial Duo pose to the booted simulator."""
    if appearance:
        client.invoke('ui', device, 'appearance', appearance)
    if content_size:
        client.invoke('ui', device, 'content_size', content_size)
    if pose is not None:
        if duoctl is None or 'Duo' not in model_name:
            raise ValueError('A pose requires an explicit reviewed tool and a Duo simulator.')
        tool = duo_command(duoctl, device)
        set_hinge(tool, pose)
        (output / 'simulator-pose.json').write_text(subprocess.check_output([*tool, 'state'], text=True, timeout=30))


def run_ios_probe(source, output, *, cloud=False, model_name='iPad', ui=False, duoctl=None, pose=None,
                  appearance=None, content_size=None, pose_sweep=False, rclone=None, idle_counters=False,
                  authored=None):
    """Restage the probe into a scratch iOS app, run it on an owned simulator and save its evidence."""
    from uuid import uuid4
    from build_manager.apple_simulators import AppleSimulators
    output.mkdir(parents=True, exist_ok=False)
    client = AppleSimulators()
    runtime, model = available_simulator(client, model_name)
    from logistics_build.simulator_leases import Simulator
    name, bundle = 'Build Manager Video QA ' + uuid4().hex, IOS_BUNDLE
    # Appearance, content size and poses change the device: a borrowed one is erased before and after.
    changes_device = appearance is not None or content_size is not None or pose is not None or pose_sweep
    simulator = Simulator(client, name, model, runtime, purpose='Logistics video probe', fresh=changes_device)
    device = None
    cache = None
    with scratch() as workspace:
        app = stage_ios_probe_app(source, workspace, output, cloud=cloud, ui=ui, idle_counters=idle_counters,
                                  authored=authored, rclone=rclone)
        try:
            device = simulator.acquire()
            name = simulator.name
            (output / 'owned-device.json').write_text(json.dumps(simulator.record(runtime=runtime, model=model)))
            simulator.boot()
            configure_simulator(client, device, output, model_name=model_name, appearance=appearance,
                                content_size=content_size, pose=pose, duoctl=duoctl)
            if cloud:
                client.invoke('keychain', device, 'add-root-cert', str(workspace / CLOUD_FIXTURES / 'tls/ca.pem'))
            client.invoke('install', device, str(app))
            if pose_sweep and (not ui or duoctl is None or 'Duo' not in model_name):
                raise ValueError('Pose transitions require the Duo UI probe and an explicit reviewed helper.')
            launch = ['--pose-transitions'] if pose_sweep else []
            if authored is not None and pose == 'partial':
                launch.append('--split-subtitles')
            client.invoke('launch', device, bundle, *launch)
            cache = Path(client.invoke('get_app_container', device, bundle, 'data').strip()) / 'Library/Caches'
            wait_for_ios_report(client, device, cache, output, source, cloud=cloud,
                                pose_sweep=pose_sweep, duoctl=duoctl)
        finally:
            try:
                if cache is not None:
                    save_ios_cache_evidence(cache, output)
            finally:
                if device is not None:
                    simulator.release()
                    (output / 'cleanup.json').write_text(json.dumps(dict(
                        device=device, simulator_removed=not simulator.shared, simulator_returned=simulator.shared)))


def wait_for_ios_report(client, device, cache, output, source, *, cloud, pose_sweep, duoctl):
    """Answer pose-sweep requests until the probe reports, for six minutes; raise unless it passed."""
    deadline = time.monotonic() + 360
    completed_pose = None
    while time.monotonic() < deadline:
        if pose_sweep:
            completed_pose = answer_pose_request(cache, duoctl, device, completed_pose)
        paths = list(cache.rglob(REPORT))
        if not paths:
            time.sleep(.5)
            continue
        report = json.loads(paths[0].read_text())
        check_ios_screens_and_frames(report, cache, output, cloud=cloud)
        report.update(restaged_python_probe=True, native_binary_source=str(source))
        (output / 'result.json').write_text(json.dumps(report, indent=2))
        if not report['success']:
            save_presentation_log(client, device, output)
            raise RuntimeError(report.get('error', 'Native iOS video probe failed'))
        print_probe_success(report)
        return
    raise TimeoutError('Focused iOS video probe did not finish within six minutes')


def answer_pose_request(cache, duoctl, device, completed_pose):
    """Perform a new tap or hinge request from the UI probe; return the last completed sequence."""
    request = cache / 'video-ui-pose-request.json'
    if not request.exists():
        return completed_pose
    action = json.loads(request.read_text())
    if action['sequence'] == completed_pose:
        return completed_pose
    tool = duo_command(duoctl, device)
    if 'tap' in action:
        subprocess.run([*tool, 'tap', *map(str, action['tap'])], check=True, timeout=60)
    else:
        set_hinge(tool, action['pose'])
    state = json.loads(subprocess.check_output([*tool, 'state'], text=True, timeout=30))
    completed_pose = action['sequence']
    (cache / 'video-ui-pose-done.json').write_text(json.dumps(dict(sequence=completed_pose, state=state)))
    return completed_pose


def check_ios_screens_and_frames(report, cache, output, *, cloud):
    """Copy screens and decoded frames; mark the report failed when their pixels are wrong."""
    if (cache / 'video-ui').exists():
        shutil.copytree(cache / 'video-ui', output / 'screens', dirs_exist_ok=True)
        check_orientation_screens(output / 'screens/orientation', report)
    frames = output / 'frames'
    frames.mkdir(exist_ok=True)
    for frame in cache.rglob('video-cloud-frames/*.png'):
        shutil.copyfile(frame, frames / frame.name)
    if cloud and report['success']:
        check_cloud_frames(frames, report)


def check_orientation_screens(orientation, report):
    """Compare each native image screenshot's size and corner colours with its manifest row."""
    if not (orientation / 'manifest.json').exists():
        return
    from PIL import Image
    for row in json.loads((orientation / 'manifest.json').read_text()):
        with Image.open(orientation / (row['name'] + '.png')) as decoded:
            pixels = decoded.convert('RGB')
            if list(pixels.size) != row['size']:
                report.update(success=False, error='Incorrect native image dimensions: ' + row['name'])
            width, height = pixels.size
            corners = ((2, 2), (width - 3, 2), (2, height - 3), (width - 3, height - 3))
            if any(max(abs(actual - wanted) for actual, wanted in zip(pixels.getpixel(point), expected)) >= 25
                   for point, expected in zip(corners, row['corners'])):
                report.update(success=False, error='Incorrect native image orientation: ' + row['name'])


def check_cloud_frames(frames, report):
    """Require every saved cloud frame to show a decoded test pattern (more than five colours)."""
    from PIL import Image
    counts = {}
    for frame in frames.glob('*.png'):
        with Image.open(frame) as pixels:
            counts[frame.name] = len(set(pixels.convert('RGB').getdata()))
    if not counts or min(counts.values()) <= 5:
        report.update(success=False, error='Native cloud frames did not contain a decoded test pattern.')
    report['decoded_frame_colors'] = counts


def save_presentation_log(client, device, output):
    """Save recent presentation and player log lines after a failed iOS probe."""
    try:
        (output / 'presentation.log').write_text(client.invoke('spawn', device, 'log', 'show',
            '--last', '3m', '--style', 'compact', '--predicate',
            'eventMessage CONTAINS "resent" OR eventMessage CONTAINS "LGVideo"'))
    except Exception as error:
        (output / 'presentation-log-error.txt').write_text(str(error))


def save_ios_cache_evidence(cache, output):
    """Copy the latest screens and the raw device report out of the app cache."""
    if (cache / 'video-ui').exists():
        shutil.copytree(cache / 'video-ui', output / 'screens', dirs_exist_ok=True)
    for path in cache.rglob(REPORT):
        shutil.copyfile(path, output / 'device-result.json')


# Command line

def build_parser():
    """Return the command-line parser for Android and iOS focused video probes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', type=Path)
    parser.add_argument('--ios-app', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cloud', action='store_true', help='Exercise real native WebDAV and crypt network ranges.')
    parser.add_argument('--decode-only', action='store_true', help='Android decoder/render/privacy checks without chrome assertions.')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--idle-counters', action='store_true', help='Check settled playback and presentation counters with a generated clip.')
    modes.add_argument('--audio-route-counters', action='store_true',
                       help='Count Android route queries through idle, playback, pause and retirement.')
    modes.add_argument('--inline-subtitles', type=Path, metavar='AUTHORED_FIXTURES',
                        help='Count inline sampling using generated text and the provided positioned.ass and bitmap.sup.')
    parser.add_argument('--inline-pre-seek', action='store_true',
                        help='Check Android placement, disable and retirement before paused seek.')
    parser.add_argument('--rclone', type=Path, help='Explicit host fixture tool for cloud probes in frozen source snapshots.')
    parser.add_argument('--ios-model', choices=('iPad', 'iPhone', 'iPhone Duo'), default='iPad')
    parser.add_argument('--ui', action='store_true', help='Inspect native iOS video buttons and rotate the retained player.')
    parser.add_argument('--duoctl', type=Path, help='Explicit reviewed simulator-only pose helper.')
    parser.add_argument('--pose', choices=('closed', 'partial', 'open'))
    parser.add_argument('--pose-sweep', action='store_true', help='Fold/unfold the same retained native video player during the UI check.')
    parser.add_argument('--appearance', choices=('light', 'dark'))
    parser.add_argument('--content-size', help='Native simctl content-size category for the owned simulator.')
    return parser


def reject_invalid_combinations(parser, arguments):
    """Exit through ``parser.error`` for option combinations no probe supports."""
    if bool(arguments.apk) == bool(arguments.ios_app):
        parser.error('Choose exactly one managed Android APK or iOS app.')
    if arguments.inline_pre_seek and not (arguments.apk and arguments.inline_subtitles):
        parser.error('--inline-pre-seek requires --apk and --inline-subtitles.')
    if arguments.decode_only and (not arguments.apk or arguments.cloud):
        parser.error('--decode-only requires an APK and cannot combine with cloud checks.')
    if (arguments.idle_counters or arguments.inline_subtitles or arguments.audio_route_counters) and (
            arguments.cloud or arguments.decode_only or arguments.ui):
        parser.error('Counter diagnostics select standalone probes.')
    if arguments.audio_route_counters and not arguments.apk:
        parser.error('--audio-route-counters requires a managed Android APK.')
    if ((arguments.ui and (arguments.cloud or arguments.apk)) or
            (arguments.pose and (arguments.apk or not (arguments.ui or arguments.inline_subtitles)))):
        parser.error('UI/pose checks require an iOS app and cannot combine with cloud checks.')
    if arguments.pose and (arguments.ios_model != 'iPhone Duo' or not arguments.duoctl):
        parser.error('A pose requires --ios-model "iPhone Duo" and --duoctl.')
    if arguments.pose_sweep and (not arguments.ui or not arguments.duoctl or arguments.ios_model != 'iPhone Duo'):
        parser.error('Pose transitions require --ui, --ios-model "iPhone Duo" and --duoctl.')


def main():
    """Run one focused Android or iOS video probe from the command line."""
    parser = build_parser()
    arguments = parser.parse_args()
    reject_invalid_combinations(parser, arguments)
    if arguments.apk:
        run_android_probe(arguments.apk.resolve(), arguments.output.resolve(), cloud=arguments.cloud,
                          rclone=arguments.rclone, decode_only=arguments.decode_only,
                          idle_counters=arguments.idle_counters, authored=arguments.inline_subtitles,
                          audio_routes=arguments.audio_route_counters, inline_pre_seek=arguments.inline_pre_seek)
    else:
        run_ios_probe(arguments.ios_app.resolve(), arguments.output.resolve(), cloud=arguments.cloud,
                      model_name=arguments.ios_model, ui=arguments.ui, duoctl=arguments.duoctl, pose=arguments.pose,
                      appearance=arguments.appearance, content_size=arguments.content_size,
                      pose_sweep=arguments.pose_sweep, rclone=arguments.rclone,
                      idle_counters=arguments.idle_counters, authored=arguments.inline_subtitles)


if __name__ == '__main__':
    main()
