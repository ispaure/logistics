"""Build an Android QA APK and run one probe on an owned emulator or an explicit device."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import file_digest
import inspect
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time
import traceback

# Import the app build first: build_manager puts its own pinned commonUtils on the path,
# which lacks the integrations the Logistics build helpers need.
from mobile_build.cloud_build import android as prepare_android_project
from build_manager.android_emulators import AndroidEmulator

from . import REPO
from .comic_guidance import (DONE as COMIC_DONE, REQUEST as COMIC_REQUEST, comic_guidance_action,
                             prepare_comic_android, validate_comic_scope)
from .evidence import expected_evidence
from .payload import run_logged, stage_probe_app
from .probe_requests import (creation_keyboard_pose, failure_message, is_unfinished, lockscreen_capture_name,
                             progress_report_pid, verify_notebook_restart)
from .probes import (DEFAULT_ENTRY, DEFAULT_RESULT, NATIVE_SUITE_RESULT, NOTEBOOK_RESULT, READER_APPEARANCE_ENTRY,
                     STORAGE_QA_BUNDLE, UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY, is_probe,
                     require_qa_bundle)

MAIN_ACTIVITY = '/org.beeware.android.MainActivity'
_MEMORY_PROBES = ('notebook_memory_probe', 'notebook_soak_probe', 'notebook_load_probe')
_PROGRESS_RESTART_ENTRIES = (UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY)
_ORIENTATION_PROBES = ('comic_guidance_probe', 'workspace_edges_probe', 'document_creation_probe',
                       'documentation_header_probe', 'android_header_probe', 'lockscreen_probe',
                       'chat_settings_probe', 'notes_search_probe', 'chat_notes_feedback_probe')
_USER_ROTATION = {b'landscape-left': '1', b'landscape-right': '3', b'portrait': '0'}
_VIEWER_LAYOUT_PROBES = ('dataview_probe', 'kanban_probe', 'viewer_layout_probe', 'control_center_probe',
                         'rclone_transfer_probe', 'notes_library_probe', 'notes_workspace_probe',
                         'notes_audit_probe', 'notes_markdown_feedback_probe', 'documentation_header_probe',
                         'android_header_probe')


def _require_probe_timeout(probe_timeout):
    if probe_timeout is not None and (type(probe_timeout) is not int or not 1 <= probe_timeout <= 3600):
        raise ValueError('Probe timeout must be 1 to 3600 seconds.')


def _require_owned_reader_emulator(entry, device):
    if (entry == READER_APPEARANCE_ENTRY or is_probe(entry, 'comic_guidance_probe')) and device is not None:
        raise ValueError('Native reader input probes require an owned disposable emulator.')


def run_android(workspace, payload, output, env, options, *, bundle=STORAGE_QA_BUNDLE, entry_point=DEFAULT_ENTRY,
                result_name=DEFAULT_RESULT, device=None, tablet=False, reuse_project=False, observe=None,
                probe_timeout=None, comic_scope=None, gpu='swiftshader', source_root=REPO,
                extra_payload_files=None):
    """Build a debug QA APK for the probe, then run it with :func:`exercise_android_app`."""
    validate_comic_scope(entry_point, comic_scope, platform='android')
    require_qa_bundle(bundle)
    _require_owned_reader_emulator(entry_point, device)
    if entry_point in _PROGRESS_RESTART_ENTRIES and device is not None:
        raise ValueError('Unified progress restart acceptance requires an owned emulator.')
    _require_probe_timeout(probe_timeout)
    project = workspace / 'build/logisticsmobile/android/gradle'
    if reuse_project:
        if not (workspace / '.manager-scratch').is_file() or not project.is_dir():
            raise ValueError('Reuse requires the original manager-owned scratch project.')
    else:
        _create_gradle_project(workspace, project, output, env, source_root)
    stage_probe_app(payload, project / 'app/src/main/python', entry=entry_point, android=True,
                    source_root=source_root, extra_files=extra_payload_files)
    _rebrand_project(project, bundle)
    raw_ink = is_probe(entry_point, 'boox_raw_ink_probe')
    _add_native_probe_sources(project, entry_point, raw_ink=raw_ink)
    run_logged([project / 'gradlew', *([] if raw_ink else ['--offline']), '--no-daemon', 'assembleDebug'],
               output / 'android-build.log', cwd=project, env=env)
    return exercise_android_app(project / 'app/build/outputs/apk/debug/app-debug.apk',
                                workspace, output, env, options, bundle=bundle, entry_point=entry_point,
                                result_name=result_name, device=device, tablet=tablet, reuse_project=reuse_project,
                                observe=observe, probe_timeout=probe_timeout, comic_scope=comic_scope, gpu=gpu)


def _create_gradle_project(workspace, project, output, env, source_root):
    template = REPO / 'mobile_build/build/logisticsmobile/android/gradle'
    if template.is_dir():
        shutil.copytree(template, project, ignore=shutil.ignore_patterns('build', '.gradle', '__pycache__'))
    else:
        from mobile_build.deployment.deployment_paths import prepare_workspace
        prepare_workspace(source_root / 'mobile_build')
        run_logged([sys.executable, '-m', 'briefcase', 'create', 'android', '--no-input'],
                   output / 'android-create.log', cwd=workspace, env=env)
    prepare_android_project()


def _rebrand_project(project, bundle):
    gradle = project / 'app/build.gradle'
    gradle.write_text(re.sub(r'applicationId "[^"]+"', 'applicationId "' + bundle + '"', gradle.read_text()))
    manifest = project / 'app/src/main/AndroidManifest.xml'
    manifest.write_text(manifest.read_text().replace(
        'io.github.ispaure.logisticsmobile.fileprovider', bundle + '.fileprovider'))


def _add_native_probe_sources(project, entry, *, raw_ink):
    """Compile the Java helpers that notebook and Boox raw-ink probes drive."""
    gradle = project / 'app/build.gradle'
    native_tests = REPO / 'mobile_build/native_tests/android'
    if is_probe(entry, 'notebook_input_probe', 'notebook_rapid_ink_probe', *_MEMORY_PROBES):
        with gradle.open('a') as stream:
            stream.write('\nandroid.sourceSets.main.java.srcDir(' + json.dumps(str(native_tests / 'notebooks')) + ')\n')
    if raw_ink:
        with gradle.open('a') as stream:
            stream.write('\nandroid.sourceSets.main.java.srcDir(' + json.dumps(str(native_tests / 'boox_raw')) + ')\n')
            stream.write('dependencies { implementation("com.onyx.android.sdk:onyxsdk-pen:1.5.8") '
                         '{ exclude group: "com.android.support" } }\n')
            stream.write('android { packagingOptions { pickFirst "lib/*/libc++_shared.so" } }\n')
        with (project / 'gradle.properties').open('a') as stream:
            stream.write('\nandroid.enableJetifier=true\n')


def _verify_qa_apk(apk, bundle, output, env, *, startup_timeout, install_timeout):
    """Refuse anything but a Debug build of the selected QA package, and record its digest."""
    from mobile_build.deployment.android_deploy import build_tools
    metadata = subprocess.check_output([str(build_tools(env) / 'aapt2'), 'dump', 'badging', str(apk)],
                                       env=env, text=True, timeout=30)
    identity = re.search(r"package: name='([^']+)'", metadata)
    if identity is None or identity[1] != bundle or 'application-debuggable' not in metadata.splitlines():
        raise ValueError('The APK must be a Debug build of the selected isolated QA package.')
    with Path(apk).open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    (output / 'android-apk.json').write_text(json.dumps(dict(
        apk=str(apk), sha256=digest, bundle=bundle, startup_timeout=startup_timeout,
        install_timeout=install_timeout)))


def _create_emulator(options, workspace, env, *, device, reuse_project, startup_timeout, gpu):
    emulator_workspace = workspace / ('emulator-' + str(time.time_ns()) if reuse_project else 'emulator')
    # Keep the published manager pin compatible while local reviewed backends
    # expose additional probe controls. The lease records the actual selection.
    emulator_options = dict(environment=env)
    parameters = inspect.signature(AndroidEmulator).parameters
    if gpu != 'swiftshader' and (device is not None or 'gpu' not in parameters):
        raise ValueError('The selected GPU mode requires a supported disposable Android emulator.')
    for key, value in (('startup_timeout', startup_timeout), ('gpu', gpu)):
        if key in parameters:
            emulator_options[key] = value
    return AndroidEmulator(options['tools.android_sdk'], emulator_workspace, **emulator_options)


def exercise_android_app(apk, workspace, output, env, options, *, bundle=STORAGE_QA_BUNDLE,
                         entry_point=DEFAULT_ENTRY, result_name=DEFAULT_RESULT, device=None, tablet=False,
                         startup_timeout=600, install_timeout=180, reuse_project=False, observe=None,
                         probe_timeout=None, comic_scope=None, gpu='swiftshader'):
    """Run a verified QA APK on an owned device, independently of its build phase.

    ``observe(phase, emulator, record, output)``, when given, is called at
    ``ready``, ``installed``, every ``poll`` and ``result``.
    """
    validate_comic_scope(entry_point, comic_scope, platform='android')
    require_qa_bundle(bundle)
    if is_probe(entry_point, 'download_recovery_probe') and device is not None:
        raise ValueError('Download recovery requires an owned disposable emulator.')
    _require_owned_reader_emulator(entry_point, device)
    _require_probe_timeout(probe_timeout)
    output.mkdir(parents=True, exist_ok=True)
    _verify_qa_apk(apk, bundle, output, env, startup_timeout=startup_timeout, install_timeout=install_timeout)
    memory_probe = is_probe(entry_point, *_MEMORY_PROBES)
    raw_ink = is_probe(entry_point, 'boox_raw_ink_probe')
    hands_on = is_probe(entry_point, 'boox_preview_probe')
    emulator = _create_emulator(options, workspace, env, device=device, reuse_project=reuse_project,
                                startup_timeout=startup_timeout, gpu=gpu)
    record = app = None
    try:
        if device is not None:
            if emulator.invoke('-s', device, 'get-state').strip() != 'device':
                raise RuntimeError('The selected Android device is unavailable.')
            record = dict(serial=device)
        else:
            record = emulator.start(options['android.image'], options['android.model'])
        app = AndroidQaApp(emulator, record['serial'], bundle, env)
        if observe is not None:
            observe('ready', emulator, record, output)
        _install(app, apk, output, entry_point, device=device, tablet=tablet, install_timeout=install_timeout,
                 comic_scope=comic_scope)
        if observe is not None:
            observe('installed', emulator, record, output)
        app.launch()
        session = _ProbeSession(app, record, output, entry_point, result_name, device=device, tablet=tablet,
                                probe_timeout=probe_timeout, observe=observe, memory_probe=memory_probe,
                                ink_stage=raw_ink or hands_on, timeout=_result_timeout(
                                    entry_point, result_name, probe_timeout=probe_timeout, hands_on=hands_on,
                                    long_running=raw_ink or memory_probe))
        return session.wait_for_result()
    except BaseException:
        (output / 'android-run-error.txt').write_text(traceback.format_exc())
        raise
    finally:
        try:
            if app is not None:
                _collect_evidence(app, output, entry_point, result_name, memory_probe=memory_probe,
                                  ink_probe=raw_ink or hands_on)
        finally:
            _cleanup_android_probe(emulator, record, device, bundle, output)


class AndroidQaApp:
    """adb access to one installed QA package on one device: its cache files, screen and process."""

    def __init__(self, emulator, serial, bundle, env):
        self.emulator, self.serial, self.bundle, self.env = emulator, serial, bundle, env

    def adb(self, *arguments, **options):
        return self.emulator.invoke('-s', self.serial, *arguments, **options)

    def shell(self, *arguments, **options):
        return self.adb('shell', *arguments, **options)

    def adb_command(self, *arguments):
        return [str(self.emulator.adb), '-s', self.serial, *arguments]

    def read(self, path, *, timeout=15):
        """``cat`` a file inside the app sandbox; the caller checks ``returncode``."""
        return subprocess.run(self.adb_command('exec-out', 'run-as', self.bundle, 'cat', path),
                              env=self.env, capture_output=True, timeout=timeout)

    def read_json(self, path, errors=(ValueError, UnicodeError)):
        """The parsed file, or None while it is absent or still being written."""
        found = self.read(path)
        try:
            return json.loads(found.stdout) if found.returncode == 0 else None
        except errors:
            return None

    def has_file(self, path):
        found = subprocess.run(self.adb_command('shell', 'run-as', self.bundle, 'test', '-f', path),
                               env=self.env, capture_output=True, timeout=15)
        return found.returncode == 0

    def write(self, path, data):
        subprocess.run(self.adb_command('shell', 'run-as', self.bundle, 'tee', path), input=data,
                       env=self.env, capture_output=True, check=True, timeout=15)

    def remove(self, path):
        self.shell('run-as', self.bundle, 'rm', path)

    def touch(self, path):
        self.shell('run-as', self.bundle, 'touch', path)

    def screenshot(self, *, timeout=15):
        return subprocess.check_output(self.adb_command('exec-out', 'screencap', '-p'), env=self.env,
                                       timeout=timeout)

    def launch(self):
        self.shell('am', 'start', '-n', self.bundle + MAIN_ACTIVITY)

    def force_stop(self):
        self.shell('am', 'force-stop', self.bundle)

    def press_home(self):
        self.shell('input', 'keyevent', 'KEYCODE_HOME')

    def set_viewport(self, size, density='320'):
        self.shell('wm', 'size', size)
        self.shell('wm', 'density', density)


def disable_bluetooth(app, output):
    """Keep unrelated Bluetooth first-boot crashes outside the Chat/Notes UI scenarios."""
    app.shell('svc', 'bluetooth', 'disable')
    deadline = time.monotonic() + 10
    while app.shell('settings', 'get', 'global', 'bluetooth_on') != '0':
        if time.monotonic() >= deadline:
            raise RuntimeError('The disposable Chat/Notes emulator could not disable Bluetooth.')
        time.sleep(.2)
    windows = app.shell('dumpsys', 'window', 'windows')
    dismissed = any('mCurrentFocus' in line and 'bluetooth' in line.lower() for line in windows.splitlines())
    if dismissed:
        app.shell('input', 'keyevent', 'KEYCODE_BACK')
    (output / 'android-environment.json').write_text(json.dumps(dict(
        bluetooth_disabled=True, bluetooth_dialog_dismissed=dismissed), indent=2))


def _install(app, apk, output, entry, *, device, tablet, install_timeout, comic_scope):
    """Shape the owned emulator for the probe, install the APK and finish probe-specific setup."""
    owned = device is None
    if owned and not tablet and is_probe(entry, 'android_header_probe'):
        app.set_viewport('720x1600')
    if owned and is_probe(entry, 'document_creation_probe', 'lockscreen_probe'):
        app.shell('settings', 'put', 'secure', 'show_ime_with_hard_keyboard', '1')
    if entry == READER_APPEARANCE_ENTRY:
        app.shell('settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
    if tablet:
        app.set_viewport('1600x2400')
    if owned and is_probe(entry, 'sync_status_probe'):
        app.set_viewport('640x1136')
    if owned and is_probe(entry, 'lockscreen_probe'):
        # A fresh Pixel Launcher's first-boot ANR can steal the QA window's
        # input focus. Stop only that unrelated launcher on our disposable
        # emulator before installing the foreground form; retain app errors.
        app.shell('am', 'force-stop', 'com.google.android.apps.nexuslauncher')
        app.set_viewport('720x1600')
    app.adb('install', str(apk), timeout=install_timeout)
    if not owned:
        # Boox's launcher can auto-freeze a newly installed QA identity.
        # Only this disposable package is enabled, then removed in finally.
        time.sleep(2)
        app.shell('pm', 'enable', app.bundle)
    if owned and is_probe(entry, 'chat_notes_feedback_probe'):
        disable_bluetooth(app, output)
    if comic_scope is not None:
        prepare_comic_android(app.emulator, app.serial, app.bundle, output, app.env, comic_scope)


def _result_timeout(entry, result_name, *, probe_timeout, hands_on, long_running):
    if probe_timeout is not None:
        return probe_timeout
    if hands_on or result_name == NATIVE_SUITE_RESULT:
        return 2400
    if long_running:
        return 900
    if is_probe(entry, 'lockscreen_probe', 'notes_drawers_probe', 'links_images_voices_probe',
                'folder_feedback_probe', 'documentation_header_probe', 'android_header_probe'):
        return 600
    return 240


class _ProbeSession:
    """Answer one running Android probe's cache requests until it writes its result.

    Each poll serves pending requests in a fixed order, then reads the report.
    """

    def __init__(self, app, record, output, entry, result_name, *, device, tablet, probe_timeout, observe,
                 memory_probe, ink_stage, timeout):
        self.app, self.record, self.output, self.entry, self.result_name = app, record, output, entry, result_name
        self.device, self.tablet, self.probe_timeout, self.observe = device, tablet, probe_timeout, observe
        self.memory_probe, self.ink_stage, self.timeout = memory_probe, ink_stage, timeout
        self.last_stage = self.last_orientation = self.checkpoint_pid = None

    def wait_for_result(self):
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.observe is not None:
                self.observe('poll', self.app.emulator, self.record, self.output)
            self._serve_reader_swipe()
            self._serve_transfer_background()
            self._serve_comic_guidance()
            self._serve_header_capture()
            self._follow_requested_orientation()
            self._serve_lockscreen_capture()
            self._record_memory_progress()
            self._record_ink_stage()
            report = self.app.read('cache/' + self.result_name)
            self._serve_creation_keyboard()
            if report.returncode == 0:
                try:
                    result = json.loads(report.stdout)
                except json.JSONDecodeError:
                    time.sleep(.1)
                    continue
                if is_unfinished(result) and is_probe(self.entry, 'lockscreen_probe'):
                    time.sleep(.2)
                    continue
                if self._accept_checkpoint(result):
                    deadline = time.monotonic() + (self.probe_timeout or 240)
                    continue
                return self._finish(result)
            time.sleep(.3)
        raise TimeoutError('Android document storage probe timed out')

    # Requests

    def _serve_reader_swipe(self):
        if self.entry != READER_APPEARANCE_ENTRY:
            return
        request = 'cache/reader-appearance-swipe.json'
        swipe = self.app.read_json(request)
        if swipe is None:
            return
        points = swipe.get('points') if isinstance(swipe, dict) else None
        if (not isinstance(points, list) or len(points) != 4
                or any(type(point) is not int or point < 0 for point in points)):
            raise ValueError('Expected four nonnegative reader swipe coordinates.')
        self.app.remove(request)
        self.app.shell('input', 'swipe', *map(str, points), '250')
        with (self.output / 'android-reader-swipes.jsonl').open('a') as log:
            log.write(json.dumps(dict(serial=self.app.serial, points=points)) + '\n')
        self.app.touch('cache/reader-appearance-swipe-done')

    def _serve_transfer_background(self):
        if not is_probe(self.entry, 'rclone_transfer_probe') or not self.app.has_file('cache/transfer-background'):
            return
        self.app.remove('cache/transfer-background')
        self.app.press_home()
        time.sleep(1)
        self.app.launch()
        self.app.touch('cache/transfer-resumed')

    def _serve_comic_guidance(self):
        if not is_probe(self.entry, 'comic_guidance_probe'):
            return
        request = self.app.read('cache/' + COMIC_REQUEST)
        action = comic_guidance_action(request.stdout, android=True) if request.returncode == 0 else None
        if action is None:
            return
        self.app.remove('cache/' + COMIC_REQUEST)
        if action == 'background':
            self.app.press_home()
            time.sleep(1)
            self.app.launch()
        else:
            self.app.shell('settings', 'put', 'global', 'animator_duration_scale',
                           '0' if action == 'reduce-motion-on' else '1')
        self.app.touch('cache/' + COMIC_DONE)
        (self.output / ('android-comic-' + action + '.json')).write_text(json.dumps(dict(action=action,
                                                                                         completed=True)))

    def _serve_header_capture(self):
        if not is_probe(self.entry, 'documentation_header_probe', 'android_header_probe'):
            return
        request = self.app.read_json('cache/header-capture.json') or {}  # Retry a marker seen mid-write.
        name = request.get('name') if isinstance(request, dict) else None
        if name is None:
            return
        if not isinstance(name, str) or not re.fullmatch(r'(?:help|notes)-[a-z-]+', name):
            raise ValueError('Unexpected header screenshot name')
        screen = self.app.screenshot(timeout=45)
        if not screen.startswith(b'\x89PNG'):
            raise RuntimeError('Android header screenshot was not a PNG')
        directory = self.output / 'cache/viewer-layout'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / (name + '.png')).write_bytes(screen)
        self.app.remove('cache/header-capture.json')
        self.app.touch('cache/header-capture-done')

    def _follow_requested_orientation(self):
        if not (self.tablet or (self.device is None and is_probe(self.entry, *_ORIENTATION_PROBES))):
            return
        requested = self.app.read('cache/creation-orientation')
        orientation = requested.stdout.strip()
        if requested.returncode == 0 and orientation in _USER_ROTATION and orientation != self.last_orientation:
            self.app.shell('wm', 'user-rotation', 'lock', _USER_ROTATION[orientation])
            self.last_orientation = orientation

    def _serve_lockscreen_capture(self):
        if not is_probe(self.entry, 'lockscreen_probe'):
            return
        request = self.app.read('cache/lockscreen-capture.json')
        capture_name = lockscreen_capture_name(request.stdout) if request.returncode == 0 else None
        if capture_name is None:
            return
        (self.output / ('screen-' + capture_name + '.png')).write_bytes(self.app.screenshot())
        self.app.remove('cache/lockscreen-capture.json')
        self.app.touch('cache/lockscreen-capture-done')

    def _record_memory_progress(self):
        if not self.memory_probe:
            return
        progress = self.app.read('cache/notebook-memory-progress.json')
        if progress.returncode != 0 or progress.stdout == self.last_stage:
            return
        self.last_stage = progress.stdout
        (self.output / 'memory-progress.json').write_bytes(progress.stdout)
        try:
            samples = json.loads(progress.stdout)['samples']
            print('Memory QA: ' + json.dumps(samples[-1]), flush=True)
            (self.output / f'android-memory-{len(samples):02d}.txt').write_text(
                self.app.shell('dumpsys', 'meminfo', '--package', self.app.bundle))
        except (ValueError, KeyError, IndexError):
            pass

    def _record_ink_stage(self):
        if not self.ink_stage:
            return
        ready = self.app.read('cache/boox-raw-ink/stage.json')
        try:
            stage = json.loads(ready.stdout) if ready.returncode == 0 else None
        except json.JSONDecodeError:
            stage = None
        if isinstance(stage, dict) and 'stage' in stage and ready.stdout != self.last_stage:
            self.last_stage = ready.stdout
            (self.output / 'stage.json').write_bytes(ready.stdout)
            print('Raw ink QA: ' + ready.stdout.decode().strip(), flush=True)

    def _serve_creation_keyboard(self):
        if not is_probe(self.entry, 'document_creation_probe'):
            return
        request = 'cache/document-creation-evidence/keyboard-request.json'
        keyboard_request = self.app.read_json(request, errors=json.JSONDecodeError)
        if keyboard_request is None:
            return
        keyboard_pose = creation_keyboard_pose(keyboard_request)
        (self.output / f'keyboard-{keyboard_pose}.png').write_bytes(self.app.screenshot())
        self.app.remove(request)
        self.app.touch('cache/document-creation-evidence/keyboard-done')

    # Result

    def _accept_checkpoint(self, result):
        """Record a progress checkpoint and restart the app; True when the probe must report again."""
        (self.output / 'android-result.json').write_text(json.dumps(result, indent=2))
        if self.observe is not None:
            self.observe('result', self.app.emulator, self.record, self.output)
        if not result['success']:
            raise RuntimeError(failure_message(result))
        if self.entry not in _PROGRESS_RESTART_ENTRIES:
            return False
        pid = progress_report_pid(result, self.checkpoint_pid)
        if self.checkpoint_pid is not None:
            return False
        self.checkpoint_pid = pid
        (self.output / 'android-progress-before-restart.json').write_text(json.dumps(result, indent=2))
        self.app.force_stop()
        self.app.remove('cache/' + self.result_name)
        self.app.launch()
        return True

    def _finish(self, result):
        if self.result_name != NOTEBOOK_RESULT:
            return result
        app = self.app

        def read(name):
            found = app.read('cache/' + name)
            return found.stdout if found.returncode == 0 else None

        result = verify_notebook_restart(read, lambda name, data: app.write('cache/' + name, data),
                                         app.press_home, app.launch, app.force_stop)
        (self.output / 'android-result.json').write_text(json.dumps(result, indent=2))
        for name in ('acceptance.rmdoc', 'modern.rmdoc'):
            archive = subprocess.run(app.adb_command('exec-out', 'run-as', app.bundle, 'cat',
                                                      'cache/notebook-ui/acceptance/' + name),
                                     env=app.env, capture_output=True, check=True, timeout=15)
            (self.output / name).write_bytes(archive.stdout)
        return result


def _copy_app_files(app, output, folder, names):
    for name in names:
        artifact = app.read(folder + name)
        if artifact.returncode == 0:
            (output / name).write_bytes(artifact.stdout)


def _extract_viewer_layout(app, output):
    archive = subprocess.run(app.adb_command('exec-out', 'run-as', app.bundle, 'tar', '-cf', '-',
                                              'cache/viewer-layout'), env=app.env, capture_output=True, timeout=45)
    if archive.returncode != 0:
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as evidence:
            evidence.extractall(output, filter='data')
    except (tarfile.TarError, EOFError):
        # A startup failure can leave no evidence directory; Android's shell
        # may still return status zero. Keep the original run failure and
        # continue cleanup.
        (output / 'android-evidence-archive-error.txt').write_text(archive.stdout[:4096].decode(errors='replace'))


def _collect_evidence(app, output, entry, result_name, *, memory_probe, ink_probe):
    """Copy the probe's evidence, final screen, report and device logs out of the device."""
    if is_probe(entry, *_VIEWER_LAYOUT_PROBES):
        _extract_viewer_layout(app, output)
    if ink_probe:
        for name in ('baseline.png', 'raw-final.png', 'comparison.rmdoc', 'stage.json', 'observations.json'):
            artifact = app.read('cache/boox-raw-ink/' + name)
            if artifact.returncode == 0 and not artifact.stdout.startswith(b'cat: '):
                (output / name).write_bytes(artifact.stdout)
    if is_probe(entry, 'notebook_input_probe'):
        _copy_app_files(app, output, 'cache/notebook-input/', ('canvas.png', 'dropdown.png', 'overview.png'))
    if memory_probe:
        _copy_app_files(app, output, 'cache/', ('notebook-memory-progress.json', 'notebook-memory.rmdoc',
                                                'notebook-memory.png',
                                                *[f'notebook-soak-{index:02d}.png' for index in range(8)]))
    try:
        screen = subprocess.run(app.adb_command('exec-out', 'screencap', '-p'), env=app.env, capture_output=True,
                                timeout=15)
        if screen.returncode == 0:
            (output / 'android-final.png').write_bytes(screen.stdout)
    except (OSError, subprocess.SubprocessError):
        pass  # A missing screenshot must not prevent owned cleanup.
    report = app.read('cache/' + result_name)
    if report.returncode == 0 and report.stdout:
        try:
            json.loads(report.stdout)
        except (ValueError, UnicodeDecodeError):
            (output / 'android-result-read-error.txt').write_bytes(report.stdout)
        else:
            (output / 'android-result.json').write_bytes(report.stdout)
    for name in expected_evidence(entry):
        artifact = app.read('cache/' + name)
        if (artifact.returncode == 0 and not artifact.stdout.startswith((b'cat:', b'run-as:'))
                and (not name.endswith('.png') or artifact.stdout.startswith(b'\x89PNG'))):
            (output / name).write_bytes(artifact.stdout)
    (output / 'android-logcat.txt').write_text(app.adb('logcat', '-d', '-t', '2000'))
    try:
        (output / 'android-exit-info.txt').write_text(app.shell('dumpsys', 'activity', 'exit-info', app.bundle))
    except RuntimeError:
        pass


def _cleanup_android_probe(emulator, record, device, bundle, output):
    """Remove the QA package and the owned emulator, keeping their logs and lease receipts."""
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
