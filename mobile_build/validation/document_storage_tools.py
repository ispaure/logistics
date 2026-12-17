"""Build and run focused document/notebook probes with owned disposable devices."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from math import isfinite
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import time

from logistics_build.locations import go_bin
from logistics_build.build_retention import scratch
from mobile_build.tools import stage
from mobile_build.deployment import manager_settings
from mobile_build.cloud_build import ios, android
from build_manager.apple_simulators import AppleSimulators
from build_manager.android_emulators import AndroidEmulator

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO
BUNDLE = 'io.github.ispaure.logisticsstorageqa'
UNIFIED_PROGRESS_BUNDLE = 'io.github.ispaure.logisticsunifiedprogressqa'
UNIFIED_PROGRESS_ENTRY = 'tests.logisticsmobile.unified_progress_probe'
UNIFIED_PROGRESS_RESULT = 'unified-progress-result.json'
UNIFIED_PROGRESS_ANDROID_ENTRY = 'tests.logisticsmobile.unified_progress_android_probe'
UNIFIED_PROGRESS_VIDEO_ENTRY = 'tests.logisticsmobile.unified_progress_video_probe'
WORKSPACE_MOVE_ENTRY = 'tests.logisticsmobile.workspace_move_probe'
READER_APPEARANCE_ENTRY = 'tests.logisticsmobile.reader_appearance_probe'
BOOX_SD_WRITE_ENTRY = 'tests.logisticsmobile.boox_sd_write_probe'
BOOX_SD_WRITE_BUNDLE = 'io.github.ispaure.logisticssdqa'
RAPID_INK_PROFILE = dict(bundle='io.github.ispaure.logisticsnotebookqa',
    entry_point='tests.logisticsmobile.notebook_rapid_ink_probe', result_name='notebook-rapid-ink-result.json')
COMIC_SCOPES = ('matrix', 'basic', 'lifecycle', 'library', 'readers', 'windows', 'fold', 'reduced-motion')
QA_BUNDLES = {UNIFIED_PROGRESS_BUNDLE, BOOX_SD_WRITE_BUNDLE, BUNDLE, 'io.github.ispaure.logisticsloadingcancelqa', 'io.github.ispaure.logisticsnotesauditqa', 'io.github.ispaure.logisticscreationqa', 'io.github.ispaure.logisticsrawinkqa',
              'io.github.ispaure.logisticscomicqa', 'io.github.ispaure.logisticsclipboardqa',
              'io.github.ispaure.logisticsnotebookqa', 'io.github.ispaure.logisticsfeaturesqa',
              'io.github.ispaure.logisticsreaderspaceqa', 'io.github.ispaure.logisticsviewerlayoutqa'}
NATIVE_DIAGNOSTICS = ('pdf-edge-left.png', 'pdf-edge-right.png', 'logistics-native-ui-timings.json', 'logistics-native-ui-error.txt', 'logistics-native-ui-webview-counts.json', 'notes-discovery.png', 'notes-file-hold.png', 'notes-compact-files.png',
                      'logistics-native-ui-fault.log', 'chat-laptop.png', 'reader-space.png', 'notes-landing.png', 'notes-fullscreen.png', 'notes-reading-portrait.png', 'notes-reading-landscape-left.png', 'notes-links-landscape-left.png', 'notes-links-portrait.png', 'notes-files-landscape-left.png', 'notes-files-portrait.png', 'sync-portrait.png', 'sync-landscape-left.png')

SYNC_SCREENSHOTS = tuple(f'sync-{orientation}-{destination}.png'
    for orientation in ('portrait', 'landscape-left')
    for destination in ('files-rclone', 'files-Network-shares', 'files-Local', 'progress')) + (
        'sync-landscape-right-progress.png',)


def diagnostics(entry_point):
    if entry_point == BOOX_SD_WRITE_ENTRY:
        return ('boox-sd-progress.json',)
    if entry_point.endswith('.video_chapters_probe'):
        return ('chapter-timeline.png',)
    if entry_point == READER_APPEARANCE_ENTRY:
        return ('reader-appearance-progress.json', *(f'appearance-{provider}-{kind}.png'
                 for provider in ('local', 'localcrypt') for kind in ('comic', 'epub', 'pdf')))
    if entry_point.endswith('.rotation_crash_probe'):
        return NATIVE_DIAGNOSTICS + ('logistics-native-ui-rotation-trace.jsonl',)
    if entry_point.endswith('.comic_guidance_probe'):
        return NATIVE_DIAGNOSTICS + ('comic-guidance-progress.json', 'comic-guidance-failure.png',
            'comic-guidance-reduced-motion.png', 'comic-guidance-eink.png') + tuple(
            f'comic-guidance-{direction}-{theme}-{orientation}-{mode}.png'
            for direction in ('ltr', 'rtl') for theme in ('light', 'dark')
            for orientation in ('portrait', 'landscape-left') for mode in ('normal', 'full')) + tuple(
            f'comic-guidance-{direction}-frame-{frame}.png'
            for direction in ('ltr', 'rtl') for frame in ('start', 'end')) + tuple(
            f'comic-guidance-bitmap-{direction}-{mask}-{boundary}{suffix}.png'
            for direction in ('ltr', 'rtl') for mask in ('00', '10', '01', '11')
            for boundary in (-1, 1) for suffix in ('', '-thumbnail')) + tuple(
            f'comic-guidance-layout-{direction}-{part}{suffix}.png'
            for direction in ('ltr', 'rtl') for part in ('half-0', 'half-1', 'spread-0')
            for suffix in ('', '-thumbnail')) + tuple(
            f'comic-guidance-external-{direction}-{phase}.png'
            for direction in ('ltr', 'rtl') for phase in ('before', 'during')) + (
            'comic-guidance-os-static-ltr.png', 'comic-guidance-os-static-rtl.png',
            'comic-guidance-scene-return.png', 'comic-guidance-fold-portrait.png',
            'comic-guidance-fold-landscape-left.png')
    if entry_point == UNIFIED_PROGRESS_ANDROID_ENTRY:
        return ('progress-fixture-epub-before.png', 'progress-fixture-epub-after.png')
    if entry_point == UNIFIED_PROGRESS_ENTRY:
        return tuple(f'progress-{document}-{phase}.png' for phase in ('before', 'after')
                     for document in ('fixture-cbz', 'fixture-zip', 'fixture-pdf'))
    if entry_point.endswith('.drawer_privacy_probe'):
        return tuple(f'drawer-privacy-{side}-{phase}.png' for side in ('files', 'links')
                     for phase in ('open', 'returned', 'wrong', 'reopened'))
    if entry_point.endswith('.notes_rows_performance_probe'):
        return NATIVE_DIAGNOSTICS + ('notes-performance-progress.json', 'notes-performance-window.json')
    if entry_point.endswith('.speech_playback_probe'):
        return NATIVE_DIAGNOSTICS + ('feedback-progress.json', 'speech-initialization.jsonl',
            'feedback-speech-complete.png', 'feedback-speech-failure.png')
    if entry_point.endswith('.android_header_probe'):
        return NATIVE_DIAGNOSTICS + ('android-header-startup.json',)
    if entry_point.endswith('.notes_markdown_feedback_probe'):
        return NATIVE_DIAGNOSTICS + ('notes-markdown-progress.json', 'notes-markdown-tasks.json', 'notes-markdown-startup.log')
    if entry_point.endswith('.folder_feedback_probe'):
        return NATIVE_DIAGNOSTICS + ('folder-feedback-startup.json', 'folder-feedback-tasks.txt')
    if entry_point.endswith('.chat_notes_feedback_probe'):
        return tuple(dict.fromkeys((*diagnostics('.chat_settings_probe'),
            *diagnostics('.notes_search_probe'), 'chat-settings-result.json', 'notes-search-result.json')))
    if entry_point.endswith('.lockscreen_probe'):
        return tuple('lock-' + name + '.png' for name in
            [*(f'{i}-{pose}{suffix}' for i, pose in enumerate(('portrait', 'landscape-left', 'landscape-right', 'portrait'))
               for suffix in ('', '-keyboard')), 'unlock-keyboard'])
    if entry_point.endswith('.links_images_voices_probe'):
        return NATIVE_DIAGNOSTICS + ('feedback-progress.json',) + tuple(
            'feedback-' + name + '.png' for name in ('15-outgoing', '15-loading', '15-backlinks',
            '15-landscape-left', '15-portrait', '16-list', '16-tiles', '16-information',
            '16-landscape-left', '17-settings', 'failure'))
    if entry_point.endswith('.notes_search_probe'):
        return NATIVE_DIAGNOSTICS + tuple(f'notes-search-{pose}-{scope}.png'
            for pose in ('portrait', 'landscape-left') for scope in ('names', 'documents'))
    if entry_point.endswith('.chat_settings_probe'):
        return NATIVE_DIAGNOSTICS + ('chat-settings-hidden.png',) + tuple(
            f'chat-settings-{pose}-{panel}.png' for pose in ('portrait', 'landscape-left')
            for panel in ('server', 'limits', 'device'))
    if entry_point.endswith('.mobile_feedback_probe'):
        return NATIVE_DIAGNOSTICS + tuple(f'feedback-{name}.png' for name in ('notes-portrait', 'notes-landscape-left', 'help', 'more', 'about-loading', 'about-ready', 'licenses', 'licenses-landscape'))
    if entry_point.endswith('.documents_search_probe'):
        return NATIVE_DIAGNOSTICS + tuple(f'documents-search-{pose}.png'
            for pose in ('portrait', 'landscape-left'))
    if entry_point.endswith('.documents_hub_probe'):
        return NATIVE_DIAGNOSTICS + ('documents-hub-header-collision.png',
            'documents-hub-library-browser.png', 'documents-hub-explorer-completion-list.png',
            'documents-hub-explorer-completion-tiles.png', 'documents-folder-portrait.png',
            'documents-folder-landscape-left.png', 'workspaces-folder-heading.png', 'documents-notes-library.png',
            'workspaces-notebook-open.png') + tuple(
            f'documents-browser-search-{embedded}-{orientation}.png'
            for embedded in (True, False) for orientation in ('portrait', 'landscape-left', 'landscape-right')) + tuple(f'documents-hub-{orientation}-{panel}.png'
            for orientation in ('portrait', 'landscape-left')
            for panel in ('home', 'files', 'documents', 'libraries', 'search', 'settings'))
    if entry_point.endswith('.file_transfer_probe'):
        return NATIVE_DIAGNOSTICS + ('file-transfer-progress.png',)
    if entry_point.endswith('.document_creation_probe'):
        return NATIVE_DIAGNOSTICS + ('creation-landscape-left.png', 'creation-portrait.png') + tuple(
            f'creation-{panel}-{pose}.png' for panel in ('formats', 'name', 'change-format', 'locations', 'location', 'folders')
            for pose in ('portrait', 'landscape-left', 'landscape-right'))
    return NATIVE_DIAGNOSTICS + (SYNC_SCREENSHOTS if entry_point.endswith('.sync_status_probe') else ())


def lockscreen_capture_name(raw):
    """Missing adb marker files are startup/polling state, not JSON requests."""
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    name = value.get('name') if isinstance(value, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9-]+', name):
        raise ValueError('Unexpected lock-screen screenshot name')
    return name


def comic_guidance_action(raw, *, android=False):
    """Absent adb files and incomplete writes mean the next request is pending."""
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    action = value.get('action') if isinstance(value, dict) else None
    allowed = ('background', 'reduce-motion-on', 'reduce-motion-off') if android else ('background', 'native-tap', 'native-swipe')
    if action not in allowed:
        raise ValueError('Unexpected comic guidance driver action')
    if action in ('native-tap', 'native-swipe'):
        points = value.get('points')
        count = 2 if action == 'native-tap' else 4
        if (not isinstance(points, list) or len(points) != count
                or any(type(point) not in (int, float) or point < 0
                       or (isinstance(point, float) and not isfinite(point)) for point in points)):
            raise ValueError('Native comic touch requires flat finite nonnegative points.')
    return action


def validate_comic_scope(entry_point, scope, *, platform, family=None, pose=None):
    if scope is None:
        return
    if not entry_point.endswith('.comic_guidance_probe') or scope not in COMIC_SCOPES:
        raise ValueError('--comic-scope requires the comic-guidance probe and a supported scope.')
    if scope == 'windows' and (platform != 'ios' or family != 'iPad'):
        raise ValueError('The windows comic scope requires iOS --family iPad.')
    if scope == 'fold' and (platform != 'ios' or family != 'iPhone Duo' or pose != 'partial'):
        raise ValueError('The fold comic scope requires iOS --family "iPhone Duo" --pose partial.')


def prepare_comic_ios(client, device, output, scope):
    # A cold Preferences launch can outlast the short guidance cue.
    if scope in ('matrix', 'lifecycle', 'reduced-motion'):
        client.invoke('launch', device, 'com.apple.Preferences')
    if scope == 'reduced-motion':
        client.invoke('spawn', device, 'defaults', 'write', 'com.apple.Accessibility',
                      'ReduceMotionEnabled', '-int', '1')
        value = client.invoke('spawn', device, 'defaults', 'read',
                              'com.apple.Accessibility', 'ReduceMotionEnabled')
        (output / 'ios-os-reduced-motion.json').write_text(json.dumps(dict(value=value, device=device)))
        if value.strip() != '1':
            raise RuntimeError('iOS Reduce Motion could not be enabled.')


def prepare_comic_android(emulator, serial, bundle, output, env, scope):
    emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'mkdir', '-p', 'cache')
    # adb shell forwards stdin to tee; quoting shell redirection is unnecessary.
    subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', bundle,
        'tee', 'cache/comic-guidance-scope'], input=('matrix' if scope == 'basic' else scope).encode(),
        env=env, capture_output=True, check=True, timeout=15)
    if scope == 'basic':
        emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/comic-guidance-basic')
    if scope == 'reduced-motion':
        emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'global', 'animator_duration_scale', '0')
        value = emulator.invoke('-s', serial, 'shell', 'settings', 'get', 'global', 'animator_duration_scale')
        (output / 'android-os-reduced-motion.json').write_text(json.dumps(dict(value=value, device=serial)))
        if value.strip() not in ('0', '0.0'):
            raise RuntimeError('Android reduced motion could not be enabled.')


def command(args, output, *, cwd=None, env=None, timeout=1200):
    print('Running ' + str(args[0]) + '; log: ' + str(output), flush=True)
    with output.open('w') as stream:
        result = subprocess.run(list(map(str, args)), cwd=cwd, env=env, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(str(output) + '\n' + '\n'.join(output.read_text(errors='replace').splitlines()[-20:]))


def stage_progress_credentials(folder):
    # The desktop environment owns the project's WinZip AES dependency.
    from importlib.util import find_spec
    python = sys.executable if find_spec('pyzipper') else REPO / '.venv/bin/python'
    source = folder / 'localcrypt_fixture.json'
    target = folder / 'unified-progress-credentials.b64'
    subprocess.run([python, '-c',
                    'import sys; from mobile_build.validation.make_localcrypt_fixture import stage_encrypted_package; '
                    'stage_encrypted_package(*sys.argv[1:])',
                    str(source), str(target), 'synthetic-session-password'],
                   cwd=SOURCE, env=dict(os.environ, PYTHONPATH=os.pathsep.join((str(SOURCE / 'Python'), str(SOURCE)))),
                   check=True, capture_output=True, timeout=30)


def copy_payload(payload, target, *, entry_point='tests.logisticsmobile.document_storage_probe', android=False):
    for name in ('features', 'services', 'commonUtils', 'mobile', 'logisticsmobile'):
        shutil.rmtree(target / name, ignore_errors=True)
        shutil.copytree(payload / name, target / name)
    shutil.copytree(SOURCE / 'mobile_build/native_tests/tests', target / 'tests', dirs_exist_ok=True)
    if entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_ANDROID_ENTRY,
                       UNIFIED_PROGRESS_VIDEO_ENTRY, READER_APPEARANCE_ENTRY):
        stage_progress_credentials(target / 'tests/logisticsmobile')
    # Cached native shells predate notebooks. Supply the exact declared pure
    # Python dependency from the configured test environment.
    from importlib.metadata import distribution
    dependency = distribution('packaging')
    if dependency.version != '26.3':
        raise ValueError('The probe requires the declared packaging==26.3 dependency.')
    shutil.copytree(dependency.locate_file('packaging'), target / 'packaging', dirs_exist_ok=True)
    if entry_point.endswith(('.notes_library_probe', '.notes_workspace_probe')):
        # The cached test shell may predate the Bases YAML dependency.
        yaml = distribution('ruamel.yaml')
        if yaml.version != '0.19.1':
            raise ValueError('The Notes probe requires ruamel.yaml==0.19.1.')
        shutil.copytree(yaml.locate_file('ruamel/yaml'), target / 'ruamel/yaml',
                        ignore=shutil.ignore_patterns('__pycache__'), dirs_exist_ok=True)
    if entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY):
        from features.video.tests.desktop.video_fixtures import bundled_movie, multitrack_movie
        fixtures = target / 'tests/logisticsmobile/video-fixtures'
        source = bundled_movie('h264-aac.mp4', fixtures)
        long_source = fixtures / 'long.mp4'
        # Extend only the synthetic movie used by this probe. A short clip
        # would immediately qualify for the normal completion reset.
        codec = ['-c', 'copy']
        if android and entry_point == UNIFIED_PROGRESS_VIDEO_ENTRY:
            # The goldfish H.264 decoder has stalled on cold input in the
            # disposable emulator. Keep the real VLC acceptance independent
            # from that codec-specific emulator failure.
            codec = ['-c:v', 'mpeg4', '-threads', '1', '-q:v', '4', '-c:a', 'copy']
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                        '-stream_loop', '14', '-i', str(source), *codec, str(long_source)],
                       check=True, capture_output=True, timeout=30)
        multitrack_movie(fixtures, long_source)
        for temporary in (source, long_source, fixtures / 'tracks.srt'):
            temporary.unlink()
    if entry_point.endswith('.video_chapters_probe'):
        from features.video.tests.desktop.video_fixtures import chapter_playback_fixtures
        chapter_playback_fixtures(target / 'tests/logisticsmobile/chapter-fixtures', android_emulator=android)
    if entry_point.endswith(('.viewer_layout_probe', '.control_center_probe')):
        from features.video.tests.desktop.video_fixtures import codec_matrix
        codec_matrix(target / 'tests/logisticsmobile/video-fixtures', duration=60)
    (target / 'logisticsmobile/__main__.py').write_text(
        f'from {entry_point} import main\nmain().main_loop()\n')


def notebook_lifecycle(read, write, background, launch, stop):
    """Background/resume, then terminate/relaunch only the isolated notebook QA app."""
    background()
    time.sleep(1)
    launch()
    time.sleep(1)
    write('notebook-ui/acceptance/resume', b'resume')
    def wait(name):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            value = read(name)
            if value:
                try:
                    result = json.loads(value)
                except json.JSONDecodeError:
                    time.sleep(.1)
                    continue
                if not result['success']:
                    raise RuntimeError(result.get('error', 'Notebook lifecycle failed'))
                return result
            time.sleep(.2)
        raise TimeoutError('Notebook lifecycle acknowledgement missing: ' + name)
    wait('notebook-ui/acceptance/resumed.json')
    write('notebook-result.json', b'')
    stop()
    launch()
    result = wait('notebook-result.json')
    if not result.get('process_restart') or not result.get('background_resume'):
        raise RuntimeError('Notebook process restart/resume was not verified')
    return result


def check_progress_report(result, initial_pid):
    """Accept one checkpoint followed by a report from a distinct process."""
    phase, pid = result.get('phase'), result.get('pid')
    if type(pid) is not int or pid <= 0:
        raise ValueError('Progress probe did not report a valid process ID')
    if initial_pid is None and phase == 'checkpoint':
        return pid
    if initial_pid is not None and phase == 'restarted' and pid != initial_pid:
        return pid
    raise ValueError(f'Unexpected progress probe phase/process: {phase!r}, {pid!r}')


def run_ios(workspace, payload, output, env, *, bundle=BUNDLE,
            entry_point='tests.logisticsmobile.document_storage_probe',
            result_name='document-storage-result.json', family='iPhone', increase_contrast=False, duoctl=None, source_app=None, pose=None, runtime_id=None,
            comic_scope=None, exercise=None):
    validate_comic_scope(entry_point, comic_scope, platform='ios', family=family, pose=pose)
    if bundle not in QA_BUNDLES:
        raise ValueError('Use an isolated QA bundle; the main app is not a probe target.')
    if source_app is None:
        project = workspace / 'build/logisticsmobile/ios/xcode'
        template = REPO / 'mobile_build/build/logisticsmobile/ios/xcode'
        if template.is_dir():
            shutil.copytree(template, project, ignore=lambda directory, names:
                [name for name in names if name == '__pycache__' or (Path(directory) == template and name == 'build')])
        else:
            from mobile_build.deployment.deployment_paths import prepare_workspace
            prepare_workspace(SOURCE / 'mobile_build')
            command([sys.executable, '-m', 'briefcase', 'create', 'iOS', '--no-input'],
                    output / 'ios-create.log', cwd=workspace, env=env)
        ios(project)
        if entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY):
            from hashlib import sha256
            sources = sorted((payload / 'features/video/mobile/ios').glob('*.m'))
            if not {'VideoPlayer.m', 'PlaybackControls.m'} <= {path.name for path in sources}:
                raise ValueError('Captured payload is missing the native video progress adapters.')
            sources.append(payload / 'mobile/platform/ios/native/ScreenAwake.m')
            for source in sources:
                shutil.copyfile(source, project / 'Support' / source.name)
            (output / 'ios-video-source.json').write_text(json.dumps(
                {path.name: sha256(path.read_bytes()).hexdigest() for path in sources}, indent=2))
        copy_payload(payload, project / 'LogisticsMobile/app', entry_point=entry_point)
        for path in [project / 'Logistics Mobile.xcodeproj/project.pbxproj',
                     *project.rglob('*Info.plist'), *project.rglob('*.entitlements')]:
            try:
                text = path.read_text()
            except UnicodeError:
                value = plistlib.loads(path.read_bytes())
                text = plistlib.dumps(value).decode()
            path.write_text(text.replace('io.github.ispaure.logisticsmobile', bundle))
        command(['xcodebuild', '-project', project / 'Logistics Mobile.xcodeproj', '-scheme', 'Logistics Mobile',
                 '-sdk', 'iphonesimulator', '-configuration', 'Debug', '-derivedDataPath', workspace / 'derived',
                 'CODE_SIGNING_ALLOWED=YES', 'CODE_SIGN_IDENTITY=-', 'CODE_SIGN_STYLE=Manual', 'DEVELOPMENT_TEAM=', 'ARCHS=arm64', 'ONLY_ACTIVE_ARCH=YES', 'build'], output / 'ios-build.log', env=env)
        app = workspace / 'derived/Build/Products/Debug-iphonesimulator/Logistics Mobile.app'
    else:
        if entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY):
            # Retry against the exact byte-checked native build produced by the
            # first acceptance pass, restaging only captured Python and fixtures.
            parents = source_app.resolve().parents
            if len(parents) < 5 or not all((parents[4] / name).is_file() for name in ('.manager-scratch', '.keep')):
                raise ValueError('Use a freshly built, retained manager progress QA shell.')
        # Reuse only an exact native source build. Python and tests are restaged;
        # a stale compiled adapter must never masquerade as current acceptance.
        from hashlib import sha256
        native_sources = source_app.parents[2] / 'Support'
        # Focused builds put DerivedData beside their generated project inside
        # a leased scratch workspace. Reuse that exact project's native inputs.
        if not native_sources.is_dir() and (source_app.parents[4] / '.manager-scratch').is_file():
            native_sources = source_app.parents[4] / 'build/logisticsmobile/ios/xcode/Support'
        hashes = {}
        for source in [*(SOURCE / 'Python/features/video/mobile/ios').glob('*.m'),
                       SOURCE / 'Python/mobile/platform/ios/native/ScreenAwake.m']:
            compiled = native_sources / source.name
            if not compiled.is_file() or compiled.read_bytes() != source.read_bytes():
                raise ValueError('Reusable shell has stale native video source: ' + source.name)
            hashes[source.name] = sha256(source.read_bytes()).hexdigest()
        app = workspace / 'Viewer Layout QA.app'
        shutil.copytree(source_app, app, symlinks=True)
        copy_payload(payload, app / 'app', entry_point=entry_point)
        info = app / 'Info.plist'
        metadata = plistlib.loads(info.read_bytes())
        metadata['CFBundleIdentifier'] = bundle
        # Managed test shells normally launch tests.logisticsmobile. Route
        # through the restaged application entry point for the selected probe.
        metadata['MainModule'] = 'logisticsmobile'
        info.write_bytes(plistlib.dumps(metadata))
        for directory in ('PlugIns', 'Extensions'):
            shutil.rmtree(app / directory, ignore_errors=True)
        subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True, capture_output=True)
        (output / 'native-reuse.json').write_text(json.dumps(dict(source=str(source_app), sources=hashes), indent=2))
    if family == 'all':
        reports = []
        for label, device_family, pose in (('iphone', 'iPhone', None), ('ipad', 'iPad', None),
                ('duo-closed', 'iPhone Duo', 'closed'), ('duo-open', 'iPhone Duo', 'open'),
                ('duo-partial', 'iPhone Duo', 'partial')):
            destination = output / label
            destination.mkdir(exist_ok=True)
            try:
                reports.append(exercise_ios_app(app, destination, env, bundle=bundle,
                    entry_point=entry_point, result_name=result_name, family=device_family,
                    increase_contrast=increase_contrast, duoctl=duoctl, pose=pose, runtime_id=runtime_id,
                    comic_scope=comic_scope))
            except Exception as error:
                reports.append(dict(success=False, family=label, error=str(error)))
            (output / 'matrix.json').write_text(json.dumps(reports, indent=2))
            print(json.dumps(dict(family=label, success=reports[-1]['success'],
                                  error=reports[-1].get('error'))), flush=True)
        (output / 'matrix.json').write_text(json.dumps(reports, indent=2))
        if not all(row['success'] for row in reports):
            raise RuntimeError('Viewer matrix has failures; inspect matrix.json')
        return reports
    return (exercise or exercise_ios_app)(app, output, env, bundle=bundle, entry_point=entry_point,
        result_name=result_name, family=family, increase_contrast=increase_contrast, duoctl=duoctl, pose=pose, runtime_id=runtime_id,
        comic_scope=comic_scope)


def simulator_selection(inventory, family, runtime_id=None):
    """Select a model/runtime for a new device; existing devices stay read-only."""
    for runtime, rows in inventory.items():
        if runtime_id is not None and runtime != runtime_id:
            continue
        for row in rows:
            if (row.get('isAvailable') and family in row['name']
                    and (family != 'iPhone' or 'Duo' not in row['name'])):
                return runtime, row['deviceTypeIdentifier']
    raise ValueError('No available simulator model for ' + family
                     + (' in runtime ' + runtime_id if runtime_id else ''))


def exercise_ios_app(app, output, env, *, bundle=BUNDLE,
        entry_point='tests.logisticsmobile.document_storage_probe',
        result_name='document-storage-result.json', family='iPhone', increase_contrast=False,
        duoctl=None, pose=None, keyboard_intro=None, runtime_id=None, comic_scope=None):
    """Run a QA app on a newly created, owned iOS simulator."""
    validate_comic_scope(entry_point, comic_scope, platform='ios', family=family, pose=pose)
    if comic_scope is not None:
        env = dict(env)
        env.pop('SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_BASIC', None)
        env['SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_SCOPE'] = 'matrix' if comic_scope == 'basic' else comic_scope
        if comic_scope == 'basic':
            env['SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_BASIC'] = '1'
    output.mkdir(parents=True, exist_ok=True)
    client = AppleSimulators(env)
    inventory = client.devices()['devices']
    runtime, model = simulator_selection(inventory, family, runtime_id)
    name = 'Build Manager Focused QA ' + str(time.time_ns())
    device = client.create(name, model, runtime)
    (output / 'ios-lease.json').write_text(json.dumps(dict(device=device, name=name, runtime=runtime, model=model)))
    cache = console = console_stream = None

    def launch(log_name):
        nonlocal console, console_stream
        console_stream = (output / log_name).open('w')
        console = subprocess.Popen(['xcrun', 'simctl', 'launch', '--console-pty', device, bundle],
            env=env, stdout=console_stream, stderr=subprocess.STDOUT)

    def restart():
        client.invoke('terminate', device, bundle, timeout=20)
        console.wait(timeout=20)
        console_stream.close()
        # Keep launch and restart output in separate receipts.
        launch('ios-restart-console.log')

    try:
        _prepare_ios_simulator(client, device, output, env, entry_point,
            comic_scope=comic_scope, duoctl=duoctl, pose=pose, increase_contrast=increase_contrast)
        client.invoke('install', device, str(app), timeout=180)
        cache = Path(client.invoke('get_app_container', device, bundle, 'data')) / 'Library/Caches'
        fold_request, drive_notes = _prepare_ios_probe_cache(cache, entry_point, family, pose, duoctl)
        launch('ios-console.log')
        return _observe_ios_probe(client, device, bundle, cache, output, env, entry_point, result_name,
            family=family, pose=pose, duoctl=duoctl, keyboard_intro=keyboard_intro,
            fold_request=fold_request, drive_notes=drive_notes, poll_console=lambda: console.poll(), restart=restart)
    finally:
        try:
            if cache is not None:
                _collect_ios_probe(cache, output, entry_point, result_name)
        finally:
            cleanup_ios_probe(client, device, name, bundle, output,
                              installed=cache is not None, console=console, console_stream=console_stream)


def _prepare_ios_simulator(client, device, output, env, entry_point, *, comic_scope, duoctl, pose,
                           increase_contrast):
    client.boot(device)
    if comic_scope is not None:
        prepare_comic_ios(client, device, output, comic_scope)
    if entry_point.endswith(('.document_creation_probe', '.lockscreen_probe')):
        # Dismiss only the fresh QA simulator's first-use keyboard lesson.
        client.invoke('spawn', device, 'defaults', 'write', 'com.apple.keyboard.preferences',
                      'DidShowContinuousPathIntroduction', '-bool', 'true')
    if pose is not None:
        if duoctl is None:
            raise ValueError('Duo pose matrix requires --duoctl with the reviewed simulator helper.')
        tool = [sys.executable, str(duoctl), '-d', device]
        if pose != 'closed':
            # A freshly booted Duo can report an open hinge while its cover
            # display is still active. Establish a real closed-to-open change.
            subprocess.run([*tool, 'hinge', '0'], timeout=60, env=env, check=True, capture_output=True)
        for attempt in range(3):
            changed = subprocess.run([*tool, 'hinge', str({'closed': 0, 'open': 180, 'partial': 127}[pose])],
                timeout=60, env=env, capture_output=True)
            if changed.returncode == 0:
                break
            (output / f'pose-attempt-{attempt}.log').write_bytes(changed.stdout + changed.stderr)
            if attempt == 2:
                changed.check_returncode()
            time.sleep(1)
        (output / 'pose.json').write_bytes(subprocess.check_output([*tool, 'state'], env=env, timeout=30))
    if increase_contrast:
        client.invoke('ui', device, 'increase_contrast', 'enabled')
        contrast = client.invoke('ui', device, 'increase_contrast')
        (output / 'ios-contrast.json').write_text(json.dumps(dict(increase_contrast=contrast)))
        if contrast != 'enabled':
            raise RuntimeError('iOS Increase Contrast could not be enabled.')


def _prepare_ios_probe_cache(cache, entry_point, family, pose, duoctl):
    fold_request = None
    if duoctl is not None and pose == 'partial' and entry_point.endswith('.document_creation_probe'):
        fold_request = cache / 'document-creation-evidence/fold-request.json'
    elif duoctl is not None and family == 'iPhone Duo' and entry_point.endswith('.reader_title_probe'):
        fold_request = cache / 'viewer-layout/fold-request.json'
    if fold_request is not None:
        (cache / 'drive-folds').touch()
    if entry_point.endswith('.notes_library_probe'):
        (cache / 'notes-keyboard').touch()
    # duoctl rejects non-Duo models even when passed an explicit UUID.
    drive_notes = (duoctl is not None and family == 'iPhone Duo'
                   and entry_point.endswith(('.notes_drawers_probe', '.notes_header_probe', '.notebook_link_probe', '.notebook_native_pen_probe')))
    if drive_notes:
        (cache / 'drive-notes-touches').touch()
        if entry_point.endswith('.notebook_link_probe'):
            (cache / 'drive-link-touches').touch()
    if family == 'iPhone Duo' and pose == 'partial' and entry_point.endswith('.notes_library_probe'):
        (cache / 'notes-laptop-keyboard').touch()
    return fold_request, drive_notes


def _observe_ios_probe(client, device, bundle, cache, output, env, entry_point, result_name, *,
                       family, pose, duoctl, keyboard_intro, fold_request, drive_notes, poll_console, restart):
    restart_probe = entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY, WORKSPACE_MOVE_ENTRY)
    if result_name == 'logistics-native-ui-result.json':
        timeout = 1800
    elif (entry_point.endswith(('.notes_drawers_probe', '.links_images_voices_probe', '.folder_feedback_probe'))
          or entry_point in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY)):
        timeout = 600
    else:
        timeout = 240
    deadline = time.monotonic() + timeout
    next_progress = 0
    initial_progress_pid = None
    while time.monotonic() < deadline:
        comic_request = cache / 'comic-guidance-request.json'
        if entry_point.endswith('.comic_guidance_probe') and comic_request.exists():
            raw = comic_request.read_bytes()
            action = comic_guidance_action(raw)
            if action is not None:
                comic_request.unlink()
                if action == 'background':
                    client.invoke('launch', device, 'com.apple.Preferences')
                    time.sleep(1)
                    client.invoke('launch', device, bundle)
                    (output / 'ios-comic-lifecycle.json').write_text(json.dumps(dict(background_resume=True)))
                else:
                    if duoctl is None or family != 'iPhone Duo':
                        raise ValueError('Native comic touch requires the reviewed helper and owned Duo simulator.')
                    points = json.loads(raw)['points']
                    gesture = 'tap' if action == 'native-tap' else 'swipe'
                    arguments = [sys.executable, str(duoctl), '-d', device, gesture, *map(str, points)]
                    if gesture == 'swipe':
                        arguments += ['--duration', '.25']
                    subprocess.run(arguments, env=env, timeout=30, check=True, capture_output=True)
                    receipt = output / 'ios-comic-native-touches.json'
                    rows = json.loads(receipt.read_text()) if receipt.exists() else []
                    rows.append(dict(action=action, points=points, device=device, completed=True))
                    receipt.write_text(json.dumps(rows, indent=2))
                (cache / 'comic-guidance-done').touch()
        background_request = cache / 'file-transfer-background'
        if entry_point.endswith(('.file_transfer_probe', '.drawer_privacy_probe')) and background_request.exists():
            background_request.unlink()
            client.invoke('launch', device, 'com.apple.Preferences')
            time.sleep(1)
            client.invoke('launch', device, bundle)
        transfer_background = cache / 'transfer-background'
        if entry_point.endswith('.rclone_transfer_probe') and transfer_background.exists():
            transfer_background.unlink()
            client.invoke('launch', device, 'com.apple.Preferences')
            time.sleep(1)
            client.invoke('launch', device, bundle)
            (cache / 'transfer-resumed').touch()
        request = cache / 'notes-touch-request.json'
        if drive_notes and request.exists():
            touch = json.loads(request.read_text())
            action = touch.get('action', 'swipe')
            if action == 'capture-menu':
                arguments = ['screenshot', str(output / 'notes-native-menu.png')]
            elif action == 'tap':
                arguments = ['tap', *map(str, touch['points'])]
            elif action in ('swipe', 'long-press'):
                arguments = [action, *map(str, touch['points']), '--duration', '.7' if action == 'long-press' else '.25']
            else:
                raise ValueError('Unexpected Notes touch action')
            result = subprocess.run([sys.executable, str(duoctl), '-d', device, *arguments],
                                    timeout=60, env=env, capture_output=True)
            if result.returncode:
                raise RuntimeError(result.stderr.decode(errors='replace')[-2000:])
            request.unlink()
            (cache / 'notes-touch-done').touch()
        # Any probe may ask for a simulator screenshot: in-app window captures
        # omit WKWebView content. The request names the PNG, letters and dashes only.
        screen_request = cache / 'viewer-layout/screen-capture-request'
        if screen_request.exists():
            name = re.sub(r'[^a-z0-9-]', '', screen_request.read_text().strip().lower())[:60] or 'screen'
            client.invoke('io', device, 'screenshot', str(output / (name + '.png')))
            screen_request.unlink()
            (cache / 'viewer-layout/screen-capture-done').touch()
        if result_name == 'logistics-native-ui-result.json' and time.monotonic() >= next_progress:
            next_progress = time.monotonic() + 30
            timings = cache / 'logistics-native-ui-timings.json'
            if timings.exists():
                value = json.loads(timings.read_text())
                summary = value['summary']
                checkpoints = summary['checkpoints']
                print(json.dumps(dict(native_elapsed_s=round(summary['elapsed_s'], 1),
                    last_case=checkpoints[-1]['case'] if checkpoints else None,
                    active=[row['name'] for row in value['records'] if row['status'] == 'running'])), flush=True)
        if fold_request is not None:
            done = fold_request.with_name('fold-done.json')
            if fold_request.exists() and not done.exists():
                change = json.loads(fold_request.read_text())
                subprocess.run([sys.executable, str(duoctl), '-d', device, 'hinge', str(change['angle'])],
                    timeout=60, env=env, check=True, capture_output=True)
                pending = done.with_suffix('.tmp')
                pending.write_text(json.dumps(change))
                pending.replace(done)
        keyboard_capture = cache / 'viewer-layout/keyboard-capture-request'
        if keyboard_capture.exists():
            if keyboard_intro is not None:
                client.invoke('io', device, 'screenshot', str(output / 'keyboard-introduction.png'))
                subprocess.run([sys.executable, str(duoctl), '-d', device, 'tap', *map(str, keyboard_intro)],
                               env=env, timeout=60, check=True, capture_output=True)
                keyboard_intro = None
                time.sleep(.5)
            client.invoke('io', device, 'screenshot', str(output / 'duo-keyboard-screen.png'))
            keyboard_capture.unlink()
            (cache / 'viewer-layout/keyboard-capture-done').touch()
        request = cache / 'lockscreen-capture.json'
        if entry_point.endswith('.lockscreen_probe') and request.exists():
            capture_name = lockscreen_capture_name(request.read_bytes())
            if capture_name is None:
                time.sleep(.1)
                continue
            client.invoke('io', device, 'screenshot', str(output / ('screen-' + capture_name + '.png')))
            request.unlink()
            (cache / 'lockscreen-capture-done').touch()
        report = cache / result_name
        capture = cache / 'unified-progress-capture.json'
        if entry_point == UNIFIED_PROGRESS_ENTRY and capture.exists():
            capture_name = json.loads(capture.read_text()).get('name')
            if not isinstance(capture_name, str) or not re.fullmatch(
                    r'progress-(?:fixture-epub(?:-home)?|secret-passage-epub)-(?:before|after)', capture_name):
                raise ValueError('Unexpected progress screenshot name')
            # A visible DOM range can precede the separate WebKit render
            # process drawing the frame into the simulated display.
            capture.unlink()
            time.sleep(.5)
            client.invoke('io', device, 'screenshot', str(output / (capture_name + '.png')), timeout=40)
            (cache / (capture_name + '.captured')).touch()
        if entry_point.endswith('.document_creation_probe'):
            request = cache / 'document-creation-evidence/keyboard-request.json'
            if request.exists():
                pose = json.loads(request.read_text())['pose']
                if pose not in ('portrait', 'landscape-left', 'landscape-right'):
                    raise ValueError('Unexpected creation keyboard pose')
                client.invoke('io', device, 'screenshot', str(output / f'keyboard-{pose}.png'))
                request.unlink()
                request.with_name('keyboard-done').touch()
        if report.exists():
            result = json.loads(report.read_text())
            if entry_point.endswith('.drawer_privacy_probe') and result.get('phase') not in ('complete', 'failed'):
                time.sleep(.1)
                continue
            if entry_point.endswith('.lockscreen_probe') and result.get('phase') not in ('complete', 'failed'):
                time.sleep(.2)
                continue
            checkpoint = (restart_probe
                          and initial_progress_pid is None and result.get('success') and result.get('phase') == 'checkpoint')
            if not checkpoint:
                (output / 'ios-result.json').write_text(json.dumps(result, indent=2))
            screenshot = 'ios-before-restart.png' if checkpoint else 'ios-final.png'
            display = ()
            if pose is not None:
                display_id = json.loads((output / 'pose.json').read_text())['displayId']
                display = (f'--display={display_id}',)
            try:
                client.invoke('io', device, 'screenshot', *display, str(output / screenshot))
            except RuntimeError as error:
                if family != 'iPhone Duo' or display or 'Cannot choose between' not in str(error):
                    raise
                # Both Duo displays can be powered without an explicit pose.
                client.invoke('io', device, 'screenshot', '--display=primary', str(output / screenshot))
            if not result['success']:
                raise RuntimeError(result.get('error') or result.get('errors') or 'Native layout assertions failed')
            if restart_probe:
                expected_scope = env.get('SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE')
                if expected_scope and result.get('scope') != expected_scope:
                    raise ValueError('Native progress probe ran a different case scope.')
                pid = check_progress_report(result, initial_progress_pid)
                if initial_progress_pid is None:
                    initial_progress_pid = pid
                    shutil.copyfile(report, output / 'ios-progress-before-restart.json')
                    report.unlink()
                    restart()
                    deadline = time.monotonic() + 600
                    continue
            if result_name == 'notebook-result.json':
                result = notebook_lifecycle(
                    lambda name: (cache / name).read_bytes() if (cache / name).exists() else None,
                    lambda name, data: (cache / name).write_bytes(data),
                    lambda: client.invoke('launch', device, 'com.apple.Preferences'),
                    lambda: client.invoke('launch', device, bundle),
                    lambda: client.invoke('terminate', device, bundle))
                (output / 'ios-result.json').write_text(json.dumps(result, indent=2))
            return result
        # A failed simctl launch cannot later produce an app result. Keep
        # result handling first: an app may finish before console teardown.
        # A zero exit status can mean the console detached.
        exit_code = poll_console()
        if exit_code not in (None, 0):
            failure = dict(stage='simctl-launch-before-result', exit_code=exit_code,
                           device=device, bundle=bundle, console_log='ios-console.log')
            try:
                (output / 'ios-launch-failure.json').write_text(json.dumps(failure, indent=2))
            except OSError:
                pass  # Optional evidence must not replace the launch error.
            raise RuntimeError('simctl launch console exited with status '
                               + str(exit_code) + ' before the probe result; see '
                               + str(output / 'ios-console.log'))
        time.sleep(.3)
    raise TimeoutError('iOS focused QA probe timed out')


def _collect_ios_probe(cache, output, entry_point, result_name):
    for artifact_name in diagnostics(entry_point):
        if (cache / artifact_name).exists():
            shutil.copyfile(cache / artifact_name, output / artifact_name)
    if entry_point.endswith('.notebook_apple_memory_probe'):
        for artifact_name in ('notebook-memory-progress.json', 'notebook-memory.rmdoc', 'notebook-memory.png'):
            if (cache / artifact_name).exists():
                shutil.copyfile(cache / artifact_name, output / artifact_name)
    if (cache / 'notebook-ui').is_dir():
        shutil.copytree(cache / 'notebook-ui', output / 'notebook-ui', dirs_exist_ok=True)
    if (cache / 'viewer-layout').is_dir():
        shutil.copytree(cache / 'viewer-layout', output / 'viewer-layout', dirs_exist_ok=True)
    if (cache / 'editor-keyboard-evidence').is_dir():
        shutil.copytree(cache / 'editor-keyboard-evidence', output / 'editor-keyboard-evidence', dirs_exist_ok=True)
    if (cache / result_name).exists():
        shutil.copyfile(cache / result_name, output / 'ios-result.json')


def cleanup_ios_probe(client, device, name, bundle, output, *, installed=False,
                      console=None, console_stream=None):
    """Always remove the leased simulator, including after failed boot/termination."""
    if client.matching(device, name) is None:
        (output / 'ios-cleanup.json').write_text(json.dumps(dict(device=device, removed=True)))
        return
    errors = []
    try:
        if installed:
            try:
                client.invoke('terminate', device, bundle, timeout=10)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                errors.append(type(error).__name__ + ': terminate')
        if console is not None:
            try:
                console.wait(timeout=10)
            except subprocess.TimeoutExpired:
                console.terminate()
        if console_stream is not None:
            console_stream.close()
        if installed:
            try:
                client.invoke('uninstall', device, bundle, timeout=10)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                errors.append(type(error).__name__ + ': uninstall')
    finally:
        client.remove(device, name)
        (output / 'ios-cleanup.json').write_text(json.dumps(dict(device=device,
            removed=client.matching(device, name) is None, app_cleanup_errors=errors)))


def prepare_chat_notes_emulator(emulator, serial, output):
    """Keep unrelated Bluetooth first-boot crashes outside these UI scenarios."""
    emulator.invoke('-s', serial, 'shell', 'svc', 'bluetooth', 'disable')
    deadline = time.monotonic() + 10
    while emulator.invoke('-s', serial, 'shell', 'settings', 'get', 'global', 'bluetooth_on') != '0':
        if time.monotonic() >= deadline:
            raise RuntimeError('The disposable Chat/Notes emulator could not disable Bluetooth.')
        time.sleep(.2)
    windows = emulator.invoke('-s', serial, 'shell', 'dumpsys', 'window', 'windows')
    dismissed = any('mCurrentFocus' in line and 'bluetooth' in line.lower() for line in windows.splitlines())
    if dismissed:
        emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', 'KEYCODE_BACK')
    (output / 'android-environment.json').write_text(json.dumps(dict(
        bluetooth_disabled=True, bluetooth_dialog_dismissed=dismissed), indent=2))


def run_android(workspace, payload, output, env, options, *, bundle=BUNDLE,
                entry_point='tests.logisticsmobile.document_storage_probe',
                result_name='document-storage-result.json', device=None, tablet=False, reuse_project=False,
                observe=None, probe_timeout=None, comic_scope=None, gpu='swiftshader'):
    validate_comic_scope(entry_point, comic_scope, platform='android')
    if bundle not in QA_BUNDLES:
        raise ValueError('Use an isolated QA bundle; the main app is not a probe target.')
    if (entry_point == READER_APPEARANCE_ENTRY or entry_point.endswith('.comic_guidance_probe')) and device is not None:
        raise ValueError('Native reader input probes require an owned disposable emulator.')
    if entry_point in (UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY) and device is not None:
        raise ValueError('Unified progress restart acceptance requires an owned emulator.')
    if probe_timeout is not None and (type(probe_timeout) is not int or not 1 <= probe_timeout <= 3600):
        raise ValueError('Probe timeout must be 1 to 3600 seconds.')
    memory_probe = entry_point.endswith(('.notebook_memory_probe', '.notebook_soak_probe', '.notebook_load_probe'))
    project = workspace / 'build/logisticsmobile/android/gradle'
    if reuse_project:
        if not (workspace / '.manager-scratch').is_file() or not project.is_dir():
            raise ValueError('Reuse requires the original manager-owned scratch project.')
    else:
        template = REPO / 'mobile_build/build/logisticsmobile/android/gradle'
        if template.is_dir():
            shutil.copytree(template, project, ignore=shutil.ignore_patterns('build', '.gradle', '__pycache__'))
        else:
            from mobile_build.deployment.deployment_paths import prepare_workspace
            prepare_workspace(SOURCE / 'mobile_build')
            command([sys.executable, '-m', 'briefcase', 'create', 'android', '--no-input'],
                    output / 'android-create.log', cwd=workspace, env=env)
        android()
    copy_payload(payload, project / 'app/src/main/python', entry_point=entry_point, android=True)
    gradle = project / 'app/build.gradle'
    gradle.write_text(re.sub(r'applicationId "[^"]+"', 'applicationId "' + bundle + '"', gradle.read_text()))
    manifest = project / 'app/src/main/AndroidManifest.xml'
    manifest.write_text(manifest.read_text().replace(
        'io.github.ispaure.logisticsmobile.fileprovider', bundle + '.fileprovider'))
    if entry_point.endswith(('.notebook_input_probe', '.notebook_rapid_ink_probe')) or memory_probe:
        with gradle.open('a') as stream:
            stream.write('\nandroid.sourceSets.main.java.srcDir(' + json.dumps(str(REPO / 'mobile_build/native_tests/android/notebooks')) + ')\n')
    raw_ink = entry_point.endswith('.boox_raw_ink_probe')
    if raw_ink:
        with gradle.open('a') as stream:
            stream.write('\nandroid.sourceSets.main.java.srcDir(' + json.dumps(str(REPO / 'mobile_build/native_tests/android/boox_raw')) + ')\n')
            stream.write('dependencies { implementation("com.onyx.android.sdk:onyxsdk-pen:1.5.8") { exclude group: "com.android.support" } }\n')
            stream.write('android { packagingOptions { pickFirst "lib/*/libc++_shared.so" } }\n')
        with (project / 'gradle.properties').open('a') as stream:
            stream.write('\nandroid.enableJetifier=true\n')
    command([project / 'gradlew', *([] if raw_ink else ['--offline']), '--no-daemon', 'assembleDebug'], output / 'android-build.log', cwd=project, env=env)
    return exercise_android_app(project / 'app/build/outputs/apk/debug/app-debug.apk',
        workspace, output, env, options, bundle=bundle, entry_point=entry_point,
        result_name=result_name, device=device, tablet=tablet, reuse_project=reuse_project,
        observe=observe, probe_timeout=probe_timeout, comic_scope=comic_scope, gpu=gpu)


def exercise_android_app(apk, workspace, output, env, options, *, bundle=BUNDLE,
        entry_point='tests.logisticsmobile.document_storage_probe',
        result_name='document-storage-result.json', device=None, tablet=False, startup_timeout=600, install_timeout=180, reuse_project=False,
        observe=None, probe_timeout=None, comic_scope=None, gpu='swiftshader'):
    """Run a verified QA APK on an owned device, independently of its build phase."""
    from hashlib import file_digest
    from mobile_build.deployment.android_deploy import build_tools
    validate_comic_scope(entry_point, comic_scope, platform='android')
    if bundle not in QA_BUNDLES:
        raise ValueError('Use an isolated QA bundle; the main app is not a probe target.')
    if entry_point.endswith('.download_recovery_probe') and device is not None:
        raise ValueError('Download recovery requires an owned disposable emulator.')
    if (entry_point == READER_APPEARANCE_ENTRY or entry_point.endswith('.comic_guidance_probe')) and device is not None:
        raise ValueError('Native reader input probes require an owned disposable emulator.')
    if probe_timeout is not None and (type(probe_timeout) is not int or not 1 <= probe_timeout <= 3600):
        raise ValueError('Probe timeout must be 1 to 3600 seconds.')
    output.mkdir(parents=True, exist_ok=True)
    metadata = subprocess.check_output([str(build_tools(env) / 'aapt2'), 'dump', 'badging', str(apk)],
                                      env=env, text=True, timeout=30)
    identity = re.search(r"package: name='([^']+)'", metadata)
    if identity is None or identity[1] != bundle or 'application-debuggable' not in metadata.splitlines():
        raise ValueError('The APK must be a Debug build of the selected isolated QA package.')
    with Path(apk).open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    (output / 'android-apk.json').write_text(json.dumps(dict(apk=str(apk),
        sha256=digest, bundle=bundle, startup_timeout=startup_timeout, install_timeout=install_timeout)))
    memory_probe = entry_point.endswith(('.notebook_memory_probe', '.notebook_soak_probe', '.notebook_load_probe'))
    raw_ink = entry_point.endswith('.boox_raw_ink_probe')
    hands_on = entry_point.endswith('.boox_preview_probe')
    emulator_workspace = workspace / ('emulator-' + str(time.time_ns()) if reuse_project else 'emulator')
    # Keep the published manager pin compatible while local reviewed backends
    # expose additional probe controls. The lease records the actual selection.
    import inspect
    emulator_options = dict(environment=env)
    parameters = inspect.signature(AndroidEmulator).parameters
    if gpu != 'swiftshader' and (device is not None or 'gpu' not in parameters):
        raise ValueError('The selected GPU mode requires a supported disposable Android emulator.')
    for key, value in (('startup_timeout', startup_timeout), ('gpu', gpu)):
        if key in parameters:
            emulator_options[key] = value
    emulator = AndroidEmulator(options['tools.android_sdk'], emulator_workspace, **emulator_options)
    record = None
    try:
        if device is not None:
            if emulator.invoke('-s', device, 'get-state').strip() != 'device':
                raise RuntimeError('The selected Android device is unavailable.')
            record = dict(serial=device)
        else:
            record = emulator.start(options['android.image'], options['android.model'])
        serial = record['serial']
        if observe is not None:
            observe('ready', emulator, record, output)
        _prepare_android_probe(apk, emulator, serial, bundle, output, env, entry_point,
            device=device, tablet=tablet, install_timeout=install_timeout, comic_scope=comic_scope)
        if observe is not None:
            observe('installed', emulator, record, output)
        _launch_android_probe(emulator, serial, bundle)
        return _observe_android_probe(emulator, record, serial, bundle, output, env, entry_point, result_name,
            device=device, tablet=tablet, probe_timeout=probe_timeout, observe=observe,
            memory_probe=memory_probe, raw_ink=raw_ink, hands_on=hands_on)
    except BaseException:
        import traceback
        (output / 'android-run-error.txt').write_text(traceback.format_exc())
        raise
    finally:
        try:
            if record is not None:
                _collect_android_probe(emulator, record['serial'], bundle, output, env, entry_point, result_name,
                    memory_probe=memory_probe, ink_probe=raw_ink or hands_on)
        finally:
            _cleanup_android_probe(emulator, record, device, bundle, output)


def _prepare_android_probe(apk, emulator, serial, bundle, output, env, entry_point, *,
                           device, tablet, install_timeout, comic_scope):
    if device is None and not tablet and entry_point.endswith('.android_header_probe'):
        emulator.invoke('-s', serial, 'shell', 'wm', 'size', '720x1600')
        emulator.invoke('-s', serial, 'shell', 'wm', 'density', '320')
    if device is None and entry_point.endswith(('.document_creation_probe', '.lockscreen_probe')):
        emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'secure', 'show_ime_with_hard_keyboard', '1')
    if entry_point == READER_APPEARANCE_ENTRY:
        emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'secure',
                        'immersive_mode_confirmations', 'confirmed')
    if tablet:
        emulator.invoke('-s', serial, 'shell', 'wm', 'size', '1600x2400')
        emulator.invoke('-s', serial, 'shell', 'wm', 'density', '320')
    if device is None and entry_point.endswith('.sync_status_probe'):
        emulator.invoke('-s', serial, 'shell', 'wm', 'size', '640x1136')
        emulator.invoke('-s', serial, 'shell', 'wm', 'density', '320')
    if device is None and entry_point.endswith('.lockscreen_probe'):
        # A fresh Pixel Launcher's first-boot ANR can steal the QA window's
        # input focus. Stop only that unrelated launcher on our disposable
        # emulator before installing the foreground form; retain app errors.
        emulator.invoke('-s', serial, 'shell', 'am', 'force-stop', 'com.google.android.apps.nexuslauncher')
        emulator.invoke('-s', serial, 'shell', 'wm', 'size', '720x1600')
        emulator.invoke('-s', serial, 'shell', 'wm', 'density', '320')
    emulator.invoke('-s', serial, 'install', str(apk), timeout=install_timeout)
    if device is not None:
        # Boox's launcher can auto-freeze a newly installed QA identity.
        # Only this disposable package is enabled, then removed in finally.
        time.sleep(2)
        emulator.invoke('-s', serial, 'shell', 'pm', 'enable', bundle)
    if device is None and entry_point.endswith('.chat_notes_feedback_probe'):
        prepare_chat_notes_emulator(emulator, serial, output)
    if comic_scope is not None:
        prepare_comic_android(emulator, serial, bundle, output, env, comic_scope)


def _launch_android_probe(emulator, serial, bundle):
    emulator.invoke('-s', serial, 'shell', 'am', 'start', '-n', bundle + '/org.beeware.android.MainActivity')


def _observe_android_probe(emulator, record, serial, bundle, output, env, entry_point, result_name, *,
                           device, tablet, probe_timeout, observe, memory_probe, raw_ink, hands_on):
    if probe_timeout is not None:
        timeout = probe_timeout
    elif hands_on or result_name == 'logistics-native-ui-result.json':
        timeout = 2400
    elif raw_ink or memory_probe:
        timeout = 900
    elif entry_point.endswith(('.lockscreen_probe', '.notes_drawers_probe', '.links_images_voices_probe',
                               '.folder_feedback_probe', '.documentation_header_probe', '.android_header_probe')):
        timeout = 600
    else:
        timeout = 240
    deadline = time.monotonic() + timeout
    last_stage = last_orientation = initial_progress_pid = None
    while time.monotonic() < deadline:
        if observe is not None:
            observe('poll', emulator, record, output)
        if entry_point == READER_APPEARANCE_ENTRY:
            request = 'cache/reader-appearance-swipe.json'
            pending = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', request], env=env, capture_output=True, timeout=15)
            try:
                swipe = json.loads(pending.stdout) if pending.returncode == 0 else None
            except (ValueError, UnicodeError):
                swipe = None
            if swipe is not None:
                points = swipe.get('points') if isinstance(swipe, dict) else None
                if (not isinstance(points, list) or len(points) != 4
                        or any(type(point) is not int or point < 0 for point in points)):
                    raise ValueError('Expected four nonnegative reader swipe coordinates.')
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', request)
                emulator.invoke('-s', serial, 'shell', 'input', 'swipe', *map(str, points), '250')
                with (output / 'android-reader-swipes.jsonl').open('a') as log:
                    log.write(json.dumps(dict(serial=serial, points=points)) + '\n')
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch',
                                'cache/reader-appearance-swipe-done')
        if entry_point.endswith('.rclone_transfer_probe'):
            request = subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', bundle,
                'test', '-f', 'cache/transfer-background'], env=env, capture_output=True, timeout=15)
            if request.returncode == 0:
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', 'cache/transfer-background')
                emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', 'KEYCODE_HOME')
                time.sleep(1)
                _launch_android_probe(emulator, serial, bundle)
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/transfer-resumed')
        if entry_point.endswith('.comic_guidance_probe'):
            request = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/comic-guidance-request.json'], env=env, capture_output=True, timeout=15)
            action = comic_guidance_action(request.stdout, android=True) if request.returncode == 0 else None
            if action is not None:
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', 'cache/comic-guidance-request.json')
                if action == 'background':
                    emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', 'KEYCODE_HOME')
                    time.sleep(1)
                    _launch_android_probe(emulator, serial, bundle)
                else:
                    emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'global',
                        'animator_duration_scale', '0' if action == 'reduce-motion-on' else '1')
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/comic-guidance-done')
                (output / ('android-comic-' + action + '.json')).write_text(json.dumps(dict(action=action, completed=True)))
        if entry_point.endswith(('.documentation_header_probe', '.android_header_probe')):
            capture = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/header-capture.json'], env=env, capture_output=True, timeout=15)
            try:
                request = json.loads(capture.stdout) if capture.returncode == 0 else {}
            except (ValueError, UnicodeError):
                request = {}  # Retry a marker observed during its write.
            name = request.get('name') if isinstance(request, dict) else None
            if name is not None:
                if not isinstance(name, str) or not re.fullmatch(r'(?:help|notes)-[a-z-]+', name):
                    raise ValueError('Unexpected header screenshot name')
                screen = subprocess.check_output([str(emulator.adb), '-s', serial,
                    'exec-out', 'screencap', '-p'], env=env, timeout=45)
                if not screen.startswith(b'\x89PNG'):
                    raise RuntimeError('Android header screenshot was not a PNG')
                directory = output / 'cache/viewer-layout'
                directory.mkdir(parents=True, exist_ok=True)
                (directory / (name + '.png')).write_bytes(screen)
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', 'cache/header-capture.json')
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/header-capture-done')
        if tablet or (device is None and entry_point.endswith(('.comic_guidance_probe', '.workspace_edges_probe', '.document_creation_probe', '.documentation_header_probe', '.android_header_probe', '.lockscreen_probe', '.chat_settings_probe', '.notes_search_probe', '.chat_notes_feedback_probe'))):
            result = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/creation-orientation'], env=env, capture_output=True, timeout=15)
            pose = result.stdout.strip()
            if result.returncode == 0 and pose in (b'portrait', b'landscape-left', b'landscape-right') and pose != last_orientation:
                emulator.invoke('-s', serial, 'shell', 'wm', 'user-rotation', 'lock',
                                {b'landscape-left': '1', b'landscape-right': '3', b'portrait': '0'}[pose])
                last_orientation = pose
        if entry_point.endswith('.lockscreen_probe'):
            request = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/lockscreen-capture.json'], env=env, capture_output=True, timeout=15)
            capture_name = lockscreen_capture_name(request.stdout) if request.returncode == 0 else None
            if capture_name is not None:
                screen = subprocess.check_output([str(emulator.adb), '-s', serial, 'exec-out', 'screencap', '-p'], env=env, timeout=15)
                (output / ('screen-' + capture_name + '.png')).write_bytes(screen)
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', 'cache/lockscreen-capture.json')
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/lockscreen-capture-done')
        if memory_probe:
            progress = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/notebook-memory-progress.json'], env=env, capture_output=True, timeout=15)
            if progress.returncode == 0 and progress.stdout != last_stage:
                last_stage = progress.stdout
                (output / 'memory-progress.json').write_bytes(progress.stdout)
                try:
                    print('Memory QA: ' + json.dumps(json.loads(progress.stdout)['samples'][-1]), flush=True)
                    ordinal = len(json.loads(progress.stdout)['samples'])
                    (output / f'android-memory-{ordinal:02d}.txt').write_text(
                        emulator.invoke('-s', serial, 'shell', 'dumpsys', 'meminfo', '--package', bundle))
                except (ValueError, KeyError, IndexError):
                    pass
        if raw_ink or hands_on:
            ready = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', 'cache/boox-raw-ink/stage.json'], env=env, capture_output=True, timeout=15)
            try:
                ready_stage = json.loads(ready.stdout) if ready.returncode == 0 else None
            except json.JSONDecodeError:
                ready_stage = None
            if isinstance(ready_stage, dict) and 'stage' in ready_stage and ready.stdout != last_stage:
                last_stage = ready.stdout
                (output / 'stage.json').write_bytes(ready.stdout)
                print('Raw ink QA: ' + ready.stdout.decode().strip(), flush=True)
        value = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
            'cat', 'cache/' + result_name], env=env, capture_output=True, timeout=15)
        if entry_point.endswith('.document_creation_probe'):
            request = 'cache/document-creation-evidence/keyboard-request.json'
            pending = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                'cat', request], env=env, capture_output=True, timeout=15)
            try:
                keyboard_request = json.loads(pending.stdout) if pending.returncode == 0 else None
            except json.JSONDecodeError:
                keyboard_request = None
            if keyboard_request is not None:
                pose = keyboard_request['pose']
                if pose not in ('portrait', 'landscape-left', 'landscape-right'):
                    raise ValueError('Unexpected creation keyboard pose')
                screen = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'screencap', '-p'],
                    env=env, capture_output=True, check=True, timeout=15)
                (output / f'keyboard-{pose}.png').write_bytes(screen.stdout)
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', request)
                emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch',
                                'cache/document-creation-evidence/keyboard-done')
        if value.returncode == 0:
            try:
                result = json.loads(value.stdout)
            except json.JSONDecodeError:
                time.sleep(.1)
                continue
            if entry_point.endswith('.lockscreen_probe') and result.get('phase') not in ('complete', 'failed'):
                time.sleep(.2)
                continue
            (output / 'android-result.json').write_text(json.dumps(result, indent=2))
            if observe is not None:
                observe('result', emulator, record, output)
            if not result['success']:
                raise RuntimeError(result.get('error') or result.get('errors') or 'Native layout assertions failed')
            if entry_point in (UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY):
                pid = check_progress_report(result, initial_progress_pid)
                if initial_progress_pid is None:
                    initial_progress_pid = pid
                    (output / 'android-progress-before-restart.json').write_text(json.dumps(result, indent=2))
                    emulator.invoke('-s', serial, 'shell', 'am', 'force-stop', bundle)
                    emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'rm', 'cache/' + result_name)
                    _launch_android_probe(emulator, serial, bundle)
                    deadline = time.monotonic() + (probe_timeout or 240)
                    continue
            if result_name == 'notebook-result.json':
                def read(name):
                    found = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                        'cat', 'cache/' + name], env=env, capture_output=True, timeout=15)
                    return found.stdout if found.returncode == 0 else None
                def write(name, data):
                    subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', bundle,
                        'tee', 'cache/' + name], input=data, env=env, capture_output=True, check=True, timeout=15)
                result = notebook_lifecycle(read, write,
                    lambda: emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', 'KEYCODE_HOME'),
                    lambda: _launch_android_probe(emulator, serial, bundle),
                    lambda: emulator.invoke('-s', serial, 'shell', 'am', 'force-stop', bundle))
                (output / 'android-result.json').write_text(json.dumps(result, indent=2))
                for name in ('acceptance.rmdoc', 'modern.rmdoc'):
                    archive = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', bundle,
                        'cat', 'cache/notebook-ui/acceptance/' + name], env=env, capture_output=True, check=True, timeout=15)
                    (output / name).write_bytes(archive.stdout)
            return result
        time.sleep(.3)
    raise TimeoutError('Android document storage probe timed out')


def _collect_android_probe(emulator, serial, bundle, output, env, entry_point, result_name, *,
                           memory_probe, ink_probe):
    if entry_point.endswith(('.dataview_probe', '.kanban_probe', '.viewer_layout_probe', '.control_center_probe', '.rclone_transfer_probe', '.notes_library_probe', '.notes_workspace_probe', '.notes_audit_probe', '.notes_markdown_feedback_probe', '.documentation_header_probe', '.android_header_probe')):
        import io
        import tarfile
        archive = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
            'run-as', bundle, 'tar', '-cf', '-', 'cache/viewer-layout'],
            env=env, capture_output=True, timeout=45)
        if archive.returncode == 0:
            try:
                with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as evidence:
                    evidence.extractall(output, filter='data')
            except (tarfile.TarError, EOFError):
                # A startup failure can leave no evidence directory;
                # Android's shell may still return status zero. Keep
                # the original run failure and continue cleanup.
                (output / 'android-evidence-archive-error.txt').write_text(
                    archive.stdout[:4096].decode(errors='replace'))
    if ink_probe:
        for name in ('baseline.png', 'raw-final.png', 'comparison.rmdoc', 'stage.json', 'observations.json'):
            artifact = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
                'run-as', bundle, 'cat', 'cache/boox-raw-ink/' + name], env=env, capture_output=True, timeout=15)
            if artifact.returncode == 0 and not artifact.stdout.startswith(b'cat: '):
                (output / name).write_bytes(artifact.stdout)
    if entry_point.endswith('.notebook_input_probe'):
        for name in ('canvas.png', 'dropdown.png', 'overview.png'):
            artifact = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
                'run-as', bundle, 'cat', 'cache/notebook-input/' + name], env=env, capture_output=True, timeout=15)
            if artifact.returncode == 0:
                (output / name).write_bytes(artifact.stdout)
    if memory_probe:
        for name in ('notebook-memory-progress.json', 'notebook-memory.rmdoc', 'notebook-memory.png',
                     *[f'notebook-soak-{index:02d}.png' for index in range(8)]):
            artifact = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
                'run-as', bundle, 'cat', 'cache/' + name], env=env, capture_output=True, timeout=15)
            if artifact.returncode == 0:
                (output / name).write_bytes(artifact.stdout)
    try:
        screen = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
            'screencap', '-p'], env=env, capture_output=True, timeout=15)
        if screen.returncode == 0:
            (output / 'android-final.png').write_bytes(screen.stdout)
    except (OSError, subprocess.SubprocessError):
        pass  # A missing screenshot must not prevent owned cleanup.
    report_data = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
        'run-as', bundle, 'cat', 'cache/' + result_name], env=env, capture_output=True, timeout=15)
    if report_data.returncode == 0 and report_data.stdout:
        try:
            json.loads(report_data.stdout)
        except (ValueError, UnicodeDecodeError):
            (output / 'android-result-read-error.txt').write_bytes(report_data.stdout)
        else:
            (output / 'android-result.json').write_bytes(report_data.stdout)
    for name in diagnostics(entry_point):
        artifact = subprocess.run([str(emulator.adb), '-s', serial, 'exec-out',
            'run-as', bundle, 'cat', 'cache/' + name], env=env, capture_output=True, timeout=15)
        if (artifact.returncode == 0 and not artifact.stdout.startswith((b'cat:', b'run-as:'))
                and (not name.endswith('.png') or artifact.stdout.startswith(b'\x89PNG'))):
            (output / name).write_bytes(artifact.stdout)
    (output / 'android-logcat.txt').write_text(emulator.invoke('-s', serial, 'logcat', '-d', '-t', '2000'))
    try:
        (output / 'android-exit-info.txt').write_text(emulator.invoke(
            '-s', serial, 'shell', 'dumpsys', 'activity', 'exit-info', bundle))
    except RuntimeError:
        pass


def _cleanup_android_probe(emulator, record, device, bundle, output):
    boot_log = emulator.workspace / 'emulator.log'
    try:
        if boot_log.is_file():
            shutil.copyfile(boot_log, output / 'android-emulator.log')
    except OSError:
        pass  # Evidence failure must not prevent owned cleanup.
    try:
        if record is not None:
            installed = emulator.invoke('-s', record['serial'], 'shell', 'pm', 'list', 'packages', bundle)
            if 'package:' + bundle in installed.splitlines():
                emulator.invoke('-s', record['serial'], 'uninstall', bundle)
            if device is not None:
                remaining = emulator.invoke('-s', device, 'shell', 'pm', 'list', 'packages', 'logistics')
                (output / 'remaining-packages.txt').write_text(remaining)
    finally:
        # An app install/uninstall error must not bypass owned-device cleanup.
        emulator.cleanup()
        for name in ('emulator.log', 'removed-lease.json'):
            evidence = emulator.workspace / name
            if evidence.is_file():
                shutil.copyfile(evidence, output / ('android-' + name))
        completed_lease = emulator.workspace / 'removed-lease.json'
        if completed_lease.is_file():
            shutil.copyfile(completed_lease, output / 'android-emulator-lease.json')
        (output / 'android-cleanup.json').write_text(json.dumps(dict(removed=not emulator.marker.exists())))


def boox_sd_observer(*, recovery=False):
    """Stop bounded test writes on the first new SD transport or filesystem error."""
    pattern = re.compile(r'(?:\bmmc\d+\b.*timeout waiting for hardware interrupt|'
                         r'(?:\bmmcblk\d+\b|\bexfat[-_]fs\b).*\b(?:error|timed out)\b)', re.I)
    baseline = set()
    last_poll = 0.0
    stop_sent = False
    restarted = False

    def observe(phase, emulator, record, output):
        nonlocal last_poll, stop_sent, restarted
        serial = record['serial']
        if recovery and phase == 'installed':
            emulator.invoke('-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE, 'mkdir', '-p', 'cache')
            emulator.invoke('-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE, 'touch', 'cache/boox-sd-recovery')
        if phase not in ('ready', 'poll', 'result') or (phase == 'poll' and time.monotonic() - last_poll < 2):
            return
        last_poll = time.monotonic()
        raw = emulator.invoke('-s', serial, 'logcat', '-d', '-b', 'kernel', '-v', 'epoch', '-t', '900')
        events = [line for line in raw.splitlines() if pattern.search(line)]
        if phase == 'ready':
            baseline.update(events)
            return
        new = [line for line in events if line not in baseline]
        if new:
            (output / 'boox-sd-kernel-errors.txt').write_text('\n'.join(new) + '\n')
            if not stop_sent and phase == 'poll':
                emulator.invoke('-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE,
                                'touch', 'cache/boox-sd-stop')
                stop_sent = True
        if recovery and phase == 'poll' and not stop_sent and not restarted:
            marker = subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', BOOX_SD_WRITE_BUNDLE,
                'test', '-f', 'cache/boox-sd-restart'], capture_output=True, timeout=15)
            if marker.returncode == 0:
                emulator.invoke('-s', serial, 'shell', 'am', 'force-stop', BOOX_SD_WRITE_BUNDLE)
                emulator.invoke('-s', serial, 'shell', 'am', 'start', '-n',
                                BOOX_SD_WRITE_BUNDLE + '/org.beeware.android.MainActivity')
                (output / 'qa-process-restarted.txt').write_text('Stopped after the previous file was moved aside.\n')
                restarted = True

    return observe


def main():
    global SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('ios', 'android'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-root', type=Path, default=REPO,
                        help='Validate a manager-owned source snapshot using this checkout’s native templates.')
    parser.add_argument('--probe', choices=('comic-guidance', 'workspace-edges', 'loading-cancel', 'mobile-feedback', 'documents-search', 'filename-search', 'documents-hub', 'file-transfer', 'notes-dataview', 'notes-kanban', 'notes-audit', 'notes-library', 'notes-workspace', 'rclone-transfer', 'download-recovery', 'file-drag', 'markdown-typography', 'chat-laptop', 'chat-settings', 'notes-search', 'chat-notes-feedback', 'notebook-laptop', 'notebook-geometry', 'editor-keyboard', 'hardware-input', 'storage', 'reader-space', 'reader-appearance', 'viewer-layout', 'reader-title', 'unified-progress', 'unified-progress-video', 'video-chapters', 'recent-deletion', 'notebook', 'documents', 'localcrypt', 'workspace-move', 'notes-folders', 'folder-feedback', 'notes-markdown-feedback', 'links-images-voices', 'speech-playback', 'playlist-speech', 'native-suite', 'rotation-crash', 'first-tap', 'storage-selector', 'notes-fullscreen', 'notes-drawers', 'notes-header', 'documentation-header', 'android-header', 'sync-status', 'control-center', 'creation', 'features', 'pdf-annotation', 'notebook-input', 'notebook-rapid-ink', 'notebook-memory', 'notebook-soak', 'notebook-load', 'boox-raw-ink', 'boox-preview', 'boox-sd-write'), default='storage')
    parser.add_argument('--retain-build', action='store_true', help='Pin this managed QA build for reruns; caller must remove the pin and workspace afterward.')
    parser.add_argument('--device', help='Explicit connected Android serial; QA app is removed afterward')
    parser.add_argument('--sd-recovery', action='store_true', help='Verify safe SD replacement and restart recovery.')
    parser.add_argument('--android-gpu', choices=('host', 'swiftshader'), default='swiftshader',
                        help='GPU renderer for a disposable Android emulator')
    parser.add_argument('--family', choices=('iPhone', 'iPhone 17e', 'iPad', 'iPhone Duo', 'all'), default='iPhone')
    parser.add_argument('--ios-runtime', help='Explicit installed CoreSimulator runtime identifier for a disposable iOS probe.')
    parser.add_argument('--external-subtitle-only', action='store_true',
                        help='With iOS unified-progress, run only the external subtitle restart case.')
    parser.add_argument('--ios-app', type=Path, help='Reuse a managed simulator shell only when native video source bytes match')
    parser.add_argument('--pose', choices=('closed', 'open', 'partial'), help='Explicit Duo simulator posture')
    parser.add_argument('--duoctl', type=Path, help='Reviewed external simulator-only Duo pose helper')
    parser.add_argument('--increase-contrast', action='store_true')
    parser.add_argument('--android-tablet', action='store_true', help='Use a tablet viewport on the disposable Android emulator.')
    parser.add_argument('--comic-scope', choices=COMIC_SCOPES,
                        help='Run one comic-guidance acceptance scope (default: matrix).')
    args = parser.parse_args()
    if args.probe == 'rotation-crash' and args.platform != 'ios':
        parser.error('The rotation lifetime trace requires an owned iOS simulator.')
    try:
        validate_comic_scope('tests.logisticsmobile.' + args.probe.replace('-', '_') + '_probe',
            args.comic_scope, platform=args.platform, family=args.family, pose=args.pose)
    except ValueError as error:
        parser.error(str(error))
    if args.external_subtitle_only and (args.platform != 'ios' or args.probe != 'unified-progress'):
        parser.error('--external-subtitle-only requires the iOS unified-progress probe.')
    if args.probe in ('unified-progress', 'unified-progress-video', 'video-chapters') and args.device:
        parser.error('This probe requires a disposable device.')
    if args.ios_runtime and args.platform != 'ios':
        parser.error('--ios-runtime requires iOS.')
    if args.probe == 'download-recovery' and (args.platform != 'android' or args.device):
        parser.error('Download recovery requires an owned disposable Android emulator.')
    if args.probe == 'file-drag' and (args.platform != 'android' or args.device):
        parser.error('Use an owned Android emulator for file-drag, or mobile_build.validation.file_drag_ios on iOS.')
    if args.probe == 'android-header' and args.platform != 'android':
        parser.error('The android-header probe requires Android.')
    if args.android_tablet and (args.platform != 'android' or args.device):
        parser.error('--android-tablet requires the disposable Android emulator.')
    if args.pose and (args.platform != 'ios' or args.family != 'iPhone Duo'):
        parser.error('--pose requires an iOS iPhone Duo run')
    if args.probe in ('comic-guidance', 'mobile-feedback', 'reader-appearance', 'hardware-input') and args.device:
        parser.error('Feedback acceptance uses disposable devices; omit --device.')
    if args.device and args.probe == 'filename-search':
        parser.error('Filename search acceptance requires a disposable emulator.')
    if args.device and args.platform != 'android':
        parser.error('--device requires Android.')
    if args.android_gpu == 'host' and (args.platform != 'android' or args.device):
        parser.error('--android-gpu host requires a disposable Android emulator.')
    if args.probe == 'notebook-rapid-ink' and args.device:
        parser.error('Rapid ink acceptance uses a disposable target.')
    if args.probe == 'notebook-input' and args.platform != 'android':
        parser.error('The notebook-input native probe requires Android.')
    if args.probe in ('notebook-soak', 'notebook-load') and (args.platform != 'android' or not args.device):
        parser.error('The notebook soak/load probe requires an explicit physical Android --device.')
    if args.probe == 'recent-deletion' and args.platform != 'android':
        parser.error('The recent-deletion native probe requires Android.')
    if args.probe in ('boox-raw-ink', 'boox-preview') and (args.platform != 'android' or not args.device):
        parser.error('The raw ink probe requires an explicit physical Android --device.')
    if args.probe == 'boox-sd-write' and (args.platform != 'android' or not args.device):
        parser.error('The SD write probe requires an explicit physical Android --device.')
    if args.sd_recovery and args.probe != 'boox-sd-write':
        parser.error('--sd-recovery requires the boox-sd-write probe.')
    if args.probe == 'markdown-typography' and args.platform != 'ios':
        parser.error('The Markdown typography probe measures UIKit fonts and requires iOS.')
    if args.probe == 'file-transfer' and args.platform != 'ios':
        parser.error('The file-transfer probe measures the shared UIKit idle policy and requires iOS.')
    SOURCE = args.source_root.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    options, _ = manager_settings.settings(REPO / 'mobile_build')
    env = dict(os.environ, DEVELOPER_DIR=options['tools.xcode'], ANDROID_HOME=options['tools.android_sdk'],
               ANDROID_SDK_ROOT=options['tools.android_sdk'], JAVA_HOME=options['tools.java'])
    env['PATH'] = os.pathsep.join((str(Path(sys.executable).parent),
        str(go_bin()), env['PATH']))
    env.pop('SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE', None)
    if args.external_subtitle_only:
        env['SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE'] = 'external-subtitle'
    os.environ.update(env)
    with scratch(REPO) as workspace:
        if args.retain_build:
            (workspace / '.keep').touch()
            (args.output / 'retained-build.json').write_text(json.dumps(dict(workspace=str(workspace))))
        os.environ['LOGISTICS_DEPLOY_WORKSPACE'] = str(workspace)
        env['LOGISTICS_DEPLOY_WORKSPACE'] = str(workspace)
        if args.probe == 'comic-guidance':
            os.environ['COMMONUTILS_STORAGE_ROOT'] = env['COMMONUTILS_STORAGE_ROOT'] = str(workspace / 'storage')
        env['XDG_CACHE_HOME'] = str(workspace / 'probe-tools')
        env['GOCACHE'] = str(workspace / 'go-cache')
        os.environ['GOCACHE'] = env['GOCACHE']
        shutil.copyfile(SOURCE / 'mobile_build/pyproject.toml', workspace / 'pyproject.toml')
        payload = workspace / 'payload'
        # stage() verifies the manager fingerprint before and after a focused
        # development snapshot. Other out-of-tree probes retain their policy.
        captured_progress = (args.probe in ('unified-progress', 'unified-progress-video')
                             and (SOURCE / '.manager-source.json').is_file())
        manifest = stage(SOURCE, payload, allow_dirty=SOURCE == REPO or captured_progress)
        (args.output / 'source.json').write_text(json.dumps(manifest, indent=2))
        creation_profile = dict(bundle='io.github.ispaure.logisticscreationqa',
            entry_point='tests.logisticsmobile.document_creation_probe',
            result_name='document-creation-evidence/result.json') if args.probe == 'creation' else {}
        if args.probe == 'filename-search':
            creation_profile = dict(bundle=BUNDLE, entry_point='tests.logisticsmobile.filename_search_probe',
                                    result_name='filename-search-result.json')
        if args.probe == 'comic-guidance':
            creation_profile = dict(bundle='io.github.ispaure.logisticscomicqa',
                entry_point='tests.logisticsmobile.comic_guidance_probe', result_name='comic-guidance-result.json',
                comic_scope=args.comic_scope or 'matrix')
        if args.probe == 'workspace-edges':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.workspace_edges_probe', result_name='workspace-edges-result.json')
        if args.probe == 'android-header':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.android_header_probe', result_name='android-header-result.json')
        if args.probe == 'documentation-header':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.documentation_header_probe', result_name='documentation-header-result.json')
        if args.probe == 'mobile-feedback':
            creation_profile = dict(bundle=BUNDLE, entry_point='tests.logisticsmobile.mobile_feedback_probe',
                                    result_name='mobile-feedback-result.json')
        if args.probe == 'notes-audit':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotesauditqa',
                entry_point='tests.logisticsmobile.notes_audit_probe', result_name='notes-audit-result.json')
        if args.probe == 'documents-search':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.documents_search_probe', result_name='documents-search-result.json')
        if args.probe == 'documents-hub':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.documents_hub_probe', result_name='documents-hub-result.json')
        if args.probe == 'notes-library':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_library_probe', result_name='notes-library-result.json')
        if args.probe == 'notes-workspace':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_workspace_probe', result_name='notes-workspace-result.json')
        if args.probe == 'loading-cancel':
            creation_profile = dict(bundle='io.github.ispaure.logisticsloadingcancelqa',
                entry_point='tests.logisticsmobile.loading_cancel_probe', result_name='loading-cancel-result.json')
        if args.probe == 'file-transfer':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.file_transfer_probe', result_name='file-transfer-result.json')
        if args.probe == 'notes-dataview':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.dataview_probe', result_name='dataview-result.json')
        if args.probe == 'notes-kanban':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.kanban_probe', result_name='kanban-result.json')
        if args.probe == 'rclone-transfer':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.rclone_transfer_probe', result_name='rclone-transfer-result.json')
        if args.probe == 'markdown-typography':
            creation_profile = dict(entry_point='tests.logisticsmobile.markdown_typography_probe',
                result_name='markdown-typography-result.json')
        if args.probe == 'unified-progress':
            entry = UNIFIED_PROGRESS_ENTRY if args.platform == 'ios' else UNIFIED_PROGRESS_ANDROID_ENTRY
            creation_profile = dict(bundle=UNIFIED_PROGRESS_BUNDLE, entry_point=entry,
                                    result_name=UNIFIED_PROGRESS_RESULT)
        if args.probe == 'unified-progress-video':
            creation_profile = dict(bundle=UNIFIED_PROGRESS_BUNDLE, entry_point=UNIFIED_PROGRESS_VIDEO_ENTRY,
                                    result_name=UNIFIED_PROGRESS_RESULT)
            if args.platform == 'android':
                creation_profile['probe_timeout'] = 480
        if args.probe == 'reader-appearance':
            creation_profile = dict(entry_point=READER_APPEARANCE_ENTRY,
                                    result_name='reader-appearance-result.json')
        if args.probe == 'reader-space':
            creation_profile = dict(bundle='io.github.ispaure.logisticsreaderspaceqa',
                entry_point='tests.logisticsmobile.reader_space_probe', result_name='reader-space-result.json')
        if args.probe in ('viewer-layout', 'reader-title'):
            module = 'reader_title_probe' if args.probe == 'reader-title' else 'viewer_layout_probe'
            creation_profile = dict(bundle='io.github.ispaure.logisticsviewerlayoutqa',
                entry_point=f'tests.logisticsmobile.{module}', result_name='viewer-layout-result.json')
        if args.probe == 'features':
            creation_profile = dict(bundle='io.github.ispaure.logisticsfeaturesqa',
                entry_point='tests.logisticsmobile.features_probe', result_name='features-result.json')
        if args.probe == 'video-chapters':
            creation_profile = dict(bundle=BUNDLE, entry_point='tests.logisticsmobile.video_chapters_probe',
                                    result_name='video-chapters-result.json')
        if args.probe == 'recent-deletion':
            creation_profile = dict(entry_point='tests.logisticsmobile.recent_deletion_probe',
                                    result_name='recent-deletion-result.json')
        if args.probe == 'pdf-annotation':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.pdf_annotation_probe', result_name='pdf-annotation-result.json')
        if args.probe == 'notes-search':
            creation_profile = dict(entry_point='tests.logisticsmobile.notes_search_probe',
                                    result_name='notes-search-result.json')
        if args.probe == 'chat-notes-feedback':
            creation_profile = dict(entry_point='tests.logisticsmobile.chat_notes_feedback_probe',
                                    result_name='chat-notes-feedback-result.json')
        if args.probe == 'chat-settings':
            creation_profile = dict(entry_point='tests.logisticsmobile.chat_settings_probe',
                                    result_name='chat-settings-result.json')
        if args.probe == 'chat-laptop':
            creation_profile = dict(entry_point='tests.logisticsmobile.chat_laptop_probe',
                                    result_name='chat-laptop-result.json')
        if args.probe == 'notebook-geometry':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                                    entry_point='tests.logisticsmobile.notebook_geometry_probe',
                                    result_name='notebook-geometry-result.json')
        if args.probe == 'notebook-laptop':
            creation_profile = dict(entry_point='tests.logisticsmobile.notebook_laptop_probe',
                                    result_name='notebook-laptop-result.json')
        if args.probe == 'editor-keyboard':
            creation_profile = dict(entry_point='tests.logisticsmobile.editor_keyboard_probe',
                                    result_name='editor-keyboard-evidence/result.json')
        if args.probe == 'hardware-input':
            creation_profile = dict(bundle='io.github.ispaure.logisticsclipboardqa',
                entry_point='tests.logisticsmobile.hardware_input_probe', result_name='hardware-input-result.json')
        if args.probe == 'documents':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.document_workspace_probe', result_name='document-workspace-result.json')
        if args.probe == 'localcrypt':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.localcrypt_probe', result_name='localcrypt-result.json')
        if args.probe == 'workspace-move':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point=WORKSPACE_MOVE_ENTRY, result_name='workspace-move-result.json')
        if args.probe == 'notes-markdown-feedback':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_markdown_feedback_probe', result_name='notes-markdown-feedback-result.json')
        if args.probe == 'playlist-speech':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.playlist_speech_probe', result_name='playlist-speech-result.json')
        if args.probe == 'speech-playback':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.speech_playback_probe', result_name='speech-playback-result.json')
        if args.probe == 'links-images-voices':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.links_images_voices_probe', result_name='links-images-voices-result.json')
        if args.probe == 'notes-folders':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_folders_probe', result_name='notes-folders-result.json')
        if args.probe == 'folder-feedback':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.folder_feedback_probe', result_name='folder-feedback-result.json')
        if args.probe == 'control-center':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.control_center_probe', result_name='control-center-result.json')
        if args.probe == 'sync-status':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.sync_status_probe', result_name='sync-status-result.json')
        if args.probe == 'notes-header':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_header_probe', result_name='notes-header-result.json')
        if args.probe == 'notes-drawers':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_drawers_probe', result_name='notes-drawers-result.json')
        if args.probe == 'notes-fullscreen':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.notes_fullscreen_probe', result_name='notes-fullscreen-result.json')
        if args.probe == 'storage-selector':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.storage_selector_probe', result_name='storage-selector-result.json')
        if args.probe == 'first-tap':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.first_tap_probe', result_name='first-tap-result.json')
        if args.probe == 'native-suite':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.native_suite_probe', result_name='logistics-native-ui-result.json')
        if args.probe == 'rotation-crash':
            creation_profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                entry_point='tests.logisticsmobile.rotation_crash_probe', result_name='logistics-native-ui-result.json')
        if args.platform == 'ios' and (args.family == 'all' or args.pose) and args.duoctl is None:
            from urllib.request import urlopen
            from hashlib import sha256
            # Simulator-only external helper; never copied into an app payload.
            approved = {'duoctl': '9d9d151afb303ddec426beffadb9bfb21309e8ca9ce52fdd6cc4dcc3fd1dbf45',
                'duoctl-helper.m': 'b2d8fb45b0abab1802316ac0c0fa953e9cf644ac54dfbf06281593d4bae28b1f'}
            folder = workspace / 'duo-pose-tool'
            folder.mkdir()
            for name, expected in approved.items():
                with urlopen('https://raw.githubusercontent.com/skarol/duoctl/caad72ec15cae2e6090a4ae2749c6fed721b275e/skills/duoctl/scripts/' + name, timeout=30) as stream:
                    data = stream.read(256 * 1024)
                if sha256(data).hexdigest() != expected:
                    raise ValueError('Simulator helper differs from the previously reviewed source: ' + name)
                (folder / name).write_bytes(data)
            args.duoctl = folder / 'duoctl'
            env['XDG_CACHE_HOME'] = str(workspace / 'duo-tool-cache')
            (args.output / 'pose-tool.json').write_text(json.dumps(approved, indent=2))
        if args.probe == 'notebook-rapid-ink':
            creation_profile = RAPID_INK_PROFILE
        if args.platform == 'ios':
            profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                           entry_point='tests.logisticsmobile.notebook_probe',
                           result_name='notebook-result.json') if args.probe == 'notebook' else creation_profile
            if args.probe == 'notebook-memory':
                profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                    entry_point='tests.logisticsmobile.notebook_apple_memory_probe', result_name='notebook-memory-result.json')
            run_ios(workspace, payload, args.output, env, family=args.family, increase_contrast=args.increase_contrast, duoctl=args.duoctl, source_app=args.ios_app, pose=args.pose, runtime_id=args.ios_runtime, **profile)
        else:
            profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                           entry_point='tests.logisticsmobile.notebook_probe',
                           result_name='notebook-result.json') if args.probe == 'notebook' else creation_profile
            if args.probe == 'notebook-input':
                profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                    entry_point='tests.logisticsmobile.notebook_input_probe', result_name='notebook-input-result.json')
            if args.probe == 'notebook-memory':
                profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                    entry_point='tests.logisticsmobile.notebook_memory_probe', result_name='notebook-memory-result.json')
            if args.probe == 'notebook-soak':
                profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                    entry_point='tests.logisticsmobile.notebook_soak_probe', result_name='notebook-memory-result.json')
            if args.probe == 'notebook-load':
                profile = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                    entry_point='tests.logisticsmobile.notebook_load_probe', result_name='notebook-memory-result.json')
            if args.probe == 'boox-raw-ink':
                profile = dict(bundle='io.github.ispaure.logisticsrawinkqa',
                    entry_point='tests.logisticsmobile.boox_raw_ink_probe', result_name='boox-raw-ink-result.json')
            if args.probe == 'boox-preview':
                profile = dict(bundle='io.github.ispaure.logisticsrawinkqa',
                    entry_point='tests.logisticsmobile.boox_preview_probe', result_name='boox-preview-result.json')
            if args.probe == 'boox-sd-write':
                profile = dict(bundle=BOOX_SD_WRITE_BUNDLE, entry_point=BOOX_SD_WRITE_ENTRY,
                    result_name='boox-sd-write-result.json', observe=boox_sd_observer(recovery=args.sd_recovery),
                    probe_timeout=420)
            if args.probe == 'file-drag':
                from .file_drag_android import BUNDLE as drag_bundle, observe_touch
                run_android(workspace, payload, args.output, env, options, bundle=drag_bundle,
                            entry_point='tests.logisticsmobile.file_drag_gesture_probe',
                            result_name='file-drag-android-result.json', observe=observe_touch,
                            gpu=args.android_gpu, probe_timeout=330)
            elif args.probe == 'download-recovery':
                from mobile_build.validation.android_download_recovery import android_fixture
                with android_fixture(workspace, args.output) as observe:
                    run_android(workspace, payload, args.output, env, options,
                        bundle='io.github.ispaure.logisticsnotebookqa', gpu=args.android_gpu,
                        entry_point='tests.logisticsmobile.download_recovery_probe',
                        result_name='download-recovery-result.json', observe=observe, probe_timeout=360)
            else:
                run_android(workspace, payload, args.output, env, options,
                            device=args.device, tablet=args.android_tablet, gpu=args.android_gpu, **profile)
    if not args.device:
        from logistics_build.standalone_evidence import register_mobile_probe
        register_mobile_probe(REPO, args.output, args.platform)


if __name__ == '__main__':
    main()
