"""Restage a focused Python video probe into a built APK; use an owned emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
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

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = 'io.github.ispaure.logisticsmobile'


def cloud_fixtures(workspace, *, rclone=None):
    from features.rclone.remote import executable
    tool = Path(rclone or executable.get_rclone_path()).resolve()
    if not tool.is_file():
        raise FileNotFoundError('Cloud fixtures require the pinned rclone tool; supply --rclone when running a source snapshot.')
    root = workspace / 'video-cloud-fixtures'
    fixtures = codec_matrix(root / 'remote/plain')
    for _, _, _, path in fixtures:
        extended = workspace / ('extended-' + path.name)
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-stream_loop', '2',
            '-i', str(path), '-t', '6', '-c', 'copy', str(extended)],
            check=True, capture_output=True, timeout=45)
        shutil.move(extended, path)
    (root / 'remote/encrypted').mkdir()
    (root / 'remote/plain/h264-aac.srt').write_text('1\n00:00:00,000 --> 00:00:01,900\nCloud fixture caption\n')
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-stream_loop', '5',
        '-i', str(root / 'remote/plain/h264-aac.mp4'), '-t', '12', '-c', 'copy', str(root / 'remote/plain/long.mp4')],
        check=True, capture_output=True, timeout=45)
    config = workspace / 'synthetic-video.conf'
    config.write_text('[Secret]\ntype=crypt\nremote=' + str(root / 'remote/encrypted') + '\n'
        'password=E7Tt68UUDf297fEq6fQq6vjnnyj003Lrpf5FuniO2qlBJqGXXm5tIg\n')
    subprocess.run([str(tool), '--config', str(config), 'copy',
        str(root / 'remote/plain'), 'Secret:'], check=True, capture_output=True, timeout=90)
    (root / 'fixture-tool.json').write_text(json.dumps(dict(
        name='rclone', sha256=sha256(tool.read_bytes()).hexdigest(),
        scope='Synthetic fixture encryption only; not application playback'), indent=2))
    tls = root / 'tls'
    tls.mkdir()
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Disposable Video QA CA')])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=2)).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .sign(key, hashes.SHA256()))
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    certificate = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')]))
        .issuer_name(name).public_key(server_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1')), x509.DNSName('localhost')]), False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False).sign(key, hashes.SHA256()))
    (tls / 'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tls / 'server.pem').write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (tls / 'server.key').write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return root


def idle_fixtures(root, *, android=False):
    root.mkdir(parents=True, exist_ok=True)
    if android:
        from mobile_build.validation.video_android_audio_tail import make_fixture

        source = root / 'tracks.mkv'
        make_fixture(source, 25, 25, vp8_aac=True)
        return source
    source = root / 'tracks.mp4'
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=128x72:rate=12',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-f', 'lavfi', '-i', 'sine=frequency=660:sample_rate=48000',
        '-t', '25', '-map', '0:v', '-map', '1:a', '-map', '2:a',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '24',
        '-c:a', 'aac', '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra',
        '-movflags', '+faststart', str(source)], check=True, capture_output=True, timeout=45)
    return source


def inline_subtitle_fixtures(root, authored, *, android=False):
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
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x102040:size=640x360:rate=24',
            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '18',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', '-c:a', 'aac', str(external)],
            check=True, capture_output=True, timeout=45)
    for name, subtitle in (('embedded', captions), ('positioned', authored / 'positioned.ass'),
                           ('bitmap', authored / 'bitmap.sup')):
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(external), '-i', str(subtitle),
            '-map', '0:v', '-map', '0:a', '-map', '1:s', '-disposition:s:0', 'default',
            '-c', 'copy', str(root / (name + '.mkv'))], check=True, capture_output=True, timeout=45)
    return sorted(root.iterdir())


def audio_route_fixture(root):
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'route.webm'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x96:rate=12',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '24', '-c:v', 'libvpx', '-deadline', 'realtime', '-c:a', 'libopus', str(path)],
        check=True, capture_output=True, timeout=45)
    return path


def prepare(apk, workspace, *, cloud=False, rclone=None, decode_only=False, probe=None, authored=None,
            inline_pre_seek=False):
    fixtures = codec_matrix(workspace / 'fixtures', duration=30) if not cloud and probe is None else []
    if not cloud and probe is None:
        fixtures += hdr_movies(workspace / 'fixtures')
    if probe == 'video_idle_probe':
        fixtures = [(None, None, None, idle_fixtures(workspace / 'fixtures', android=True))]
    elif probe == 'audio_route_probe':
        fixtures = [(None, None, None, audio_route_fixture(workspace / 'fixtures'))]
    elif probe == 'video_inline_subtitle_probe':
        fixtures = [(None, None, None, path)
                    for path in inline_subtitle_fixtures(workspace / 'fixtures', authored, android=True)]
    fixture_root = cloud_fixtures(workspace, rclone=rclone) if cloud else None
    with ZipFile(apk) as archive:
        if not any(b'Lio/github/ispaure/logistics/video/VideoPlayer$Listener;' in archive.read(name)
                   for name in archive.namelist() if name.startswith('classes') and name.endswith('.dex')):
            raise ValueError('The supplied APK has no native Video Player. Choose a managed video-enabled build.')
    stage(ROOT, workspace / 'payload', allow_dirty=True)
    staged = workspace / 'payload'
    module = probe or ('video_cloud_probe' if cloud else 'video_probe')
    payload = BytesIO()
    with ZipFile(apk) as original:
        with ZipFile(BytesIO(original.read('assets/chaquopy/app.imy'))) as app, ZipFile(payload, 'w', ZIP_DEFLATED) as result:
            replaced = ('mobile/', 'features/', 'services/', 'commonUtils/', 'logisticsmobile/')
            for entry in app.infolist():
                if not entry.filename.startswith(replaced) and not entry.filename.startswith('tests/logisticsmobile/'):
                    result.writestr(entry, app.read(entry.filename))
            for path in sorted(staged.rglob('*')):
                if path.is_file():
                    key = path.relative_to(staged).as_posix()
                    if key != 'logisticsmobile/__main__.py':
                        result.writestr(key, path.read_bytes())
            entrypoint = f'from tests.logisticsmobile.{module} import main\nmain().main_loop()\n'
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
            for _, _, _, path in fixtures:
                result.writestr('tests/logisticsmobile/video-fixtures/' + path.name, path.read_bytes())
            if fixture_root is not None:
                for path in fixture_root.rglob('*'):
                    if path.is_file():
                        result.writestr('tests/logisticsmobile/video-cloud-fixtures/' + path.relative_to(fixture_root).as_posix(), path.read_bytes())
        build = json.loads(original.read('assets/chaquopy/build.json'))
        build['assets']['app.imy'] = sha1(payload.getvalue()).hexdigest()
        unsigned = workspace / 'unsigned.apk'
        with ZipFile(unsigned, 'w') as output:
            for entry in original.infolist():
                if entry.filename.startswith('META-INF/') or entry.filename in {'assets/chaquopy/app.imy', 'assets/chaquopy/build.json'}:
                    continue
                output.writestr(entry, original.read(entry.filename))
            output.writestr('assets/chaquopy/app.imy', payload.getvalue())
            output.writestr('assets/chaquopy/build.json', json.dumps(build))
    return unsigned


def run(apk, output, *, cloud=False, rclone=None, decode_only=False, idle_counters=False,
        authored=None, audio_routes=False, inline_pre_seek=False):
    output.mkdir(parents=True, exist_ok=False)
    environment, _ = tools_environment(deployment_environment())
    tools = build_tools(environment)
    metadata = subprocess.check_output([str(tools / 'aapt2'), 'dump', 'badging', str(apk)], env=environment)
    if b'application-debuggable' not in metadata.splitlines():
        raise ValueError('A managed Debug APK is required: Release APKs disallow run-as report collection.')
    with scratch() as workspace:
        options = {'probe': 'video_idle_probe'} if idle_counters else {}
        if audio_routes:
            options = {'probe': 'audio_route_probe'}
        if authored is not None:
            options = {'probe': 'video_inline_subtitle_probe', 'authored': authored, 'inline_pre_seek': inline_pre_seek}
        unsigned = prepare(apk, workspace, cloud=cloud, rclone=rclone, decode_only=decode_only, **options)
        provenance = workspace / 'video-cloud-fixtures/fixture-tool.json'
        if provenance.is_file():
            shutil.copyfile(provenance, output / 'fixture-tool.json')
        shutil.copyfile(workspace / 'payload/source.json', output / 'source.json')
        key = workspace / 'debug.jks'
        subprocess.run(['keytool', '-genkeypair', '-keystore', str(key), '-storepass', 'android', '-keypass', 'android',
            '-alias', 'androiddebugkey', '-dname', 'CN=Disposable Video QA', '-keyalg', 'RSA', '-validity', '2'],
            env=environment, check=True, capture_output=True)
        aligned, signed = workspace / 'aligned.apk', workspace / 'video.apk'
        subprocess.run([str(tools / 'zipalign'), '-f', '-P', '16', '4', str(unsigned), str(aligned)], env=environment, check=True)
        subprocess.run([str(tools / 'apksigner'), 'sign', '--ks', str(key), '--ks-pass', 'pass:android',
            '--out', str(signed), str(aligned)], env=environment, check=True)
        video_counters = idle_counters or authored is not None
        emulator = AndroidEmulator(environment['ANDROID_HOME'], workspace / 'device', environment=environment,
                                   gpu='host' if video_counters else 'auto')
        record = None
        try:
            record = emulator.start('system-images;android-36;google_apis;arm64-v8a', 'pixel_9')
            prefix = ('-s', record['serial'])
            if video_counters:
                emulator.invoke(*prefix, 'shell', 'settings', 'put', 'system', 'screen_off_timeout', '600000')
                emulator.invoke(*prefix, 'shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
                emulator.invoke(*prefix, 'shell', 'wm', 'dismiss-keyguard')
            emulator.invoke(*prefix, 'install', str(signed), timeout=180)
            if cloud:
                # Mount a disposable CA store inside this owned emulator. The SDK image
                # and other devices are untouched; deleting the AVD retires the trust.
                ca = workspace / 'video-cloud-fixtures/tls/ca.pem'
                name = subprocess.check_output(['openssl', 'x509', '-subject_hash_old', '-noout', '-in', str(ca)], text=True).strip() + '.0'
                emulator.invoke(*prefix, 'root')
                emulator.invoke(*prefix, 'wait-for-device')
                emulator.invoke(*prefix, 'shell', 'mkdir', '-p', '/data/local/tmp/video-ca-store')
                emulator.invoke(*prefix, 'shell', 'cp /system/etc/security/cacerts/* /data/local/tmp/video-ca-store/')
                emulator.invoke(*prefix, 'push', str(ca), '/data/local/tmp/video-ca-store/' + name)
                emulator.invoke(*prefix, 'shell', 'mount -t tmpfs -o mode=0755 tmpfs /system/etc/security/cacerts')
                emulator.invoke(*prefix, 'shell', 'cp /data/local/tmp/video-ca-store/* /system/etc/security/cacerts/')
                emulator.invoke(*prefix, 'shell', 'chcon -R u:object_r:system_file:s0 /system/etc/security/cacerts')
            emulator.invoke(*prefix, 'shell', 'am', 'start', '-W', '-n', BUNDLE + '/org.beeware.android.MainActivity')
            deadline = time.monotonic() + 360
            while time.monotonic() < deadline:
                try:
                    report = json.loads(emulator.invoke(*prefix, 'shell', 'run-as', BUNDLE, 'cat', 'cache/video-probe-result.json'))
                except (RuntimeError, ValueError):
                    time.sleep(.5)
                    continue
                report.update(apk_sha256=sha256(apk.read_bytes()).hexdigest(), restaged_python_probe=True,
                              native_binary_source='provided managed APK')
                (output / 'result.json').write_text(json.dumps(report, indent=2))
                if not report['success']:
                    raise RuntimeError(report.get('error', 'Native video probe failed'))
                print(json.dumps(dict(success=True, cases=len(report['cases']))))
                return
            raise TimeoutError('Focused native video probe did not finish within six minutes')
        finally:
            if record is not None:
                try:
                    captured = subprocess.run([str(emulator.adb), '-s', record['serial'], 'exec-out',
                        'run-as', BUNDLE, 'tar', '-C', 'cache', '-cf', '-', 'video-ui'],
                        env=emulator.environment, capture_output=True, timeout=30)
                    if captured.returncode == 0 and not decode_only:
                        screens = output / 'screens'
                        screens.mkdir(exist_ok=True)
                        try:
                            with tarfile.open(fileobj=BytesIO(captured.stdout)) as archive:
                                for member in archive.getmembers():
                                    if member.isfile() and Path(member.name).suffix in {'.png', '.json'}:
                                        with archive.extractfile(member) as stream:
                                            (screens / Path(member.name).name).write_bytes(stream.read())
                        except tarfile.TarError as error:
                            # Preserve the original probe failure and still save logcat.
                            (output / 'screenshot-capture-error.txt').write_text(str(error))
                    (output / 'logcat.txt').write_text(emulator.invoke('-s', record['serial'], 'logcat', '-d', timeout=30))
                finally:
                    emulator.cleanup()
                    (output / 'cleanup.json').write_text(json.dumps(dict(emulator_removed=True)))
            else:
                emulator.cleanup()


def run_ios(source, output, *, cloud=False, model_name='iPad', ui=False, duoctl=None, pose=None,
            appearance=None, content_size=None, pose_sweep=False, rclone=None, idle_counters=False, authored=None):
    from uuid import uuid4
    from build_manager.apple_simulators import AppleSimulators
    from .duo_pose_tools import prepare as prepare_app
    output.mkdir(parents=True, exist_ok=False)
    client = AppleSimulators()
    runtime, model = next((runtime, row['deviceTypeIdentifier']) for runtime, rows in client.devices()['devices'].items()
                          for row in rows if row.get('isAvailable') and model_name in row['name']
                          and (model_name != 'iPhone' or 'Duo' not in row['name']))
    name, bundle = 'Build Manager Video QA ' + uuid4().hex, 'io.github.ispaure.logisticsvideoqa'
    device = None
    cache = None
    with scratch() as workspace:
        app = prepare_app(source, workspace / 'build')
        shutil.copyfile(app / 'app/fold-source.json', output / 'source.json')
        module = 'video_idle_probe' if idle_counters else 'video_ui_probe' if ui else 'video_cloud_probe' if cloud else 'video_probe'
        if authored is not None:
            module = 'video_inline_subtitle_probe'
        entrypoint = f'from tests.logisticsmobile.{module} import main\nmain().main_loop()\n'
        (app / 'app/logisticsmobile/__main__.py').write_text(entrypoint)
        tests = app / 'app/tests/logisticsmobile'
        (tests / '__main__.py').write_text(entrypoint)
        for bytecode in (tests / '__pycache__').glob('__main__*.pyc'):
            bytecode.unlink()
        if cloud:
            shutil.copytree(cloud_fixtures(workspace, rclone=rclone), tests / 'video-cloud-fixtures')
            shutil.copyfile(tests / 'video-cloud-fixtures/fixture-tool.json', output / 'fixture-tool.json')
        elif idle_counters:
            idle_fixtures(tests / 'video-fixtures')
        elif authored is not None:
            inline_subtitle_fixtures(tests / 'video-fixtures', authored)
        else:
            # Speed changes and pause/resume must not run into fixture EOF.
            codec_matrix(tests / 'video-fixtures', duration=60)
            if ui:
                multitrack_movie(tests / 'video-fixtures', tests / 'video-fixtures/h264-aac.mp4')
            if ui:
                orientation_fixtures(tests / 'image-orientation-fixtures')
        # Video QA does not exercise app extensions. Remove only this scratch copy's
        # extensions, whose signed identities belong to the containing production app.
        for extension_directory in ('PlugIns', 'Extensions'):
            shutil.rmtree(app / extension_directory, ignore_errors=True)
        for info in [app / 'Info.plist']:
            value = plistlib.loads(info.read_bytes())
            value['CFBundleIdentifier'] = bundle if info == app / 'Info.plist' else value['CFBundleIdentifier'].replace('io.github.ispaure.logisticsmobile', bundle)
            info.write_bytes(plistlib.dumps(value))
        subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True, capture_output=True)
        try:
            device = client.create(name, model, runtime)
            (output / 'owned-device.json').write_text(json.dumps(dict(device=device, name=name, runtime=runtime, model=model)))
            client.boot(device, name=name)
            if appearance:
                client.invoke('ui', device, 'appearance', appearance)
            if content_size:
                client.invoke('ui', device, 'content_size', content_size)
            if pose is not None:
                if duoctl is None or 'Duo' not in model_name:
                    raise ValueError('A pose requires an explicit reviewed tool and a Duo simulator.')
                tool = [sys.executable, str(duoctl), '-d', device]
                subprocess.run([*tool, 'hinge', str({'closed': 0, 'partial': 127, 'open': 180}[pose])], check=True, timeout=60)
                (output / 'simulator-pose.json').write_text(subprocess.check_output([*tool, 'state'], text=True, timeout=30))
            if cloud:
                client.invoke('keychain', device, 'add-root-cert', str(workspace / 'video-cloud-fixtures/tls/ca.pem'))
            client.invoke('install', device, str(app))
            if pose_sweep and (not ui or duoctl is None or 'Duo' not in model_name):
                raise ValueError('Pose transitions require the Duo UI probe and an explicit reviewed helper.')
            launch = ['--pose-transitions'] if pose_sweep else []
            if authored is not None and pose == 'partial':
                launch.append('--split-subtitles')
            client.invoke('launch', device, bundle, *launch)
            container = Path(client.invoke('get_app_container', device, bundle, 'data').strip())
            cache = container / 'Library/Caches'
            deadline = time.monotonic() + 360
            completed_pose = None
            while time.monotonic() < deadline:
                request = cache / 'video-ui-pose-request.json'
                if pose_sweep and request.exists():
                    action = json.loads(request.read_text())
                    if action['sequence'] != completed_pose:
                        tool = [sys.executable, str(duoctl), '-d', device]
                        if 'tap' in action:
                            subprocess.run([*tool, 'tap', *map(str, action['tap'])], check=True, timeout=60)
                        else:
                            subprocess.run([*tool, 'hinge', str({'closed': 0, 'partial': 127, 'open': 180}[action['pose']])], check=True, timeout=60)
                        state = json.loads(subprocess.check_output([*tool, 'state'], text=True, timeout=30))
                        completed_pose = action['sequence']
                        (cache / 'video-ui-pose-done.json').write_text(json.dumps(dict(sequence=completed_pose, state=state)))
                paths = list(cache.rglob('video-probe-result.json'))
                if not paths:
                    time.sleep(.5)
                    continue
                report = json.loads(paths[0].read_text())
                if (cache / 'video-ui').exists():
                    shutil.copytree(cache / 'video-ui', output / 'screens', dirs_exist_ok=True)
                    orientation = output / 'screens/orientation'
                    if (orientation / 'manifest.json').exists():
                        from PIL import Image
                        for row in json.loads((orientation / 'manifest.json').read_text()):
                            with Image.open(orientation / (row['name'] + '.png')) as decoded:
                                pixels = decoded.convert('RGB')
                                if list(pixels.size) != row['size']:
                                    report.update(success=False, error='Incorrect native image dimensions: ' + row['name'])
                                w, h = pixels.size
                                points = ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3))
                                if any(max(abs(a - b) for a, b in zip(pixels.getpixel(point), expected)) >= 25
                                       for point, expected in zip(points, row['corners'])):
                                    report.update(success=False, error='Incorrect native image orientation: ' + row['name'])
                frames = output / 'frames'
                frames.mkdir(exist_ok=True)
                for frame in cache.rglob('video-cloud-frames/*.png'):
                    shutil.copyfile(frame, frames / frame.name)
                if cloud and report['success']:
                    from PIL import Image
                    counts = {}
                    for frame in frames.glob('*.png'):
                        with Image.open(frame) as pixels:
                            counts[frame.name] = len(set(pixels.convert('RGB').getdata()))
                    if not counts or min(counts.values()) <= 5:
                        report.update(success=False, error='Native cloud frames did not contain a decoded test pattern.')
                    report['decoded_frame_colors'] = counts
                report.update(restaged_python_probe=True, native_binary_source=str(source))
                (output / 'result.json').write_text(json.dumps(report, indent=2))
                if not report['success']:
                    try:
                        (output / 'presentation.log').write_text(client.invoke('spawn', device, 'log', 'show',
                            '--last', '3m', '--style', 'compact', '--predicate',
                            'eventMessage CONTAINS "resent" OR eventMessage CONTAINS "LGVideo"'))
                    except Exception as error:
                        (output / 'presentation-log-error.txt').write_text(str(error))
                    raise RuntimeError(report.get('error', 'Native iOS video probe failed'))
                print(json.dumps(dict(success=True, cases=len(report['cases']))))
                return
            raise TimeoutError('Focused iOS video probe did not finish within six minutes')
        finally:
            try:
                if cache is not None:
                    if (cache / 'video-ui').exists():
                        shutil.copytree(cache / 'video-ui', output / 'screens', dirs_exist_ok=True)
                    for path in cache.rglob('video-probe-result.json'):
                        shutil.copyfile(path, output / 'device-result.json')
            finally:
                if device is not None:
                    client.remove(device, name)
                    (output / 'cleanup.json').write_text(json.dumps(dict(device=device, simulator_removed=True)))


if __name__ == '__main__':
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
    arguments = parser.parse_args()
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
    if arguments.apk:
        run(arguments.apk.resolve(), arguments.output.resolve(), cloud=arguments.cloud, rclone=arguments.rclone,
            decode_only=arguments.decode_only, idle_counters=arguments.idle_counters,
            authored=arguments.inline_subtitles, audio_routes=arguments.audio_route_counters,
            inline_pre_seek=arguments.inline_pre_seek)
    else:
        run_ios(arguments.ios_app.resolve(), arguments.output.resolve(), cloud=arguments.cloud, model_name=arguments.ios_model,
                ui=arguments.ui, duoctl=arguments.duoctl, pose=arguments.pose,
                appearance=arguments.appearance, content_size=arguments.content_size, pose_sweep=arguments.pose_sweep,
                rclone=arguments.rclone, idle_counters=arguments.idle_counters, authored=arguments.inline_subtitles)
