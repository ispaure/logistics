"""Build or restage an iOS QA app and run one probe on a newly created, owned simulator."""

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
import shutil
import subprocess
import sys
import time

# Import the app build first: build_manager puts its own pinned commonUtils on the path,
# which lacks the integrations the Logistics build helpers need.
from mobile_build.cloud_build import ios as prepare_ios_project
from build_manager.apple_simulators import AppleSimulators

from . import REPO
from .comic_guidance import (DONE as COMIC_DONE, REQUEST as COMIC_REQUEST, comic_guidance_action,
                             ios_scope_environment, prepare_comic_ios, validate_comic_scope)
from .evidence import expected_evidence
from .payload import run_logged, stage_probe_app
from .probe_requests import (creation_keyboard_pose, failure_message, is_unfinished, lockscreen_capture_name,
                             progress_capture_name, progress_report_pid, screen_capture_name,
                             verify_notebook_restart)
from .probes import (DEFAULT_ENTRY, DEFAULT_RESULT, NATIVE_SUITE_RESULT, NOTEBOOK_RESULT,
                     RESTARTING_PROGRESS_ENTRIES, STORAGE_QA_BUNDLE, UNIFIED_PROGRESS_ENTRY,
                     WORKSPACE_MOVE_ENTRY, is_probe, require_qa_bundle)

MAIN_APP_BUNDLE = 'io.github.ispaure.logisticsmobile'
PREFERENCES = 'com.apple.Preferences'
DUO = 'iPhone Duo'
DUO_HINGE_DEGREES = {'closed': 0, 'open': 180, 'partial': 127}
# Every device family and Duo pose of ``--family all``, with its evidence folder.
FAMILY_MATRIX = (('iphone', 'iPhone', None), ('ipad', 'iPad', None),
                 ('duo-closed', DUO, 'closed'), ('duo-open', DUO, 'open'), ('duo-partial', DUO, 'partial'))
_NATIVE_VIDEO_ADAPTERS = {'VideoPlayer.m', 'PlaybackControls.m'}


def run_ios(workspace, payload, output, env, *, bundle=STORAGE_QA_BUNDLE, entry_point=DEFAULT_ENTRY,
            result_name=DEFAULT_RESULT, family='iPhone', increase_contrast=False, duoctl=None, source_app=None,
            pose=None, runtime_id=None, comic_scope=None, exercise=None, source_root=REPO,
            extra_payload_files=None):
    """Build a QA app (or restage ``source_app``) and run the probe on one family or the whole matrix."""
    validate_comic_scope(entry_point, comic_scope, platform='ios', family=family, pose=pose)
    require_qa_bundle(bundle)
    staging = dict(entry=entry_point, source_root=source_root, extra_files=extra_payload_files)
    if source_app is None:
        app = _build_qa_app(workspace, payload, output, env, bundle, source_root, staging)
    else:
        app = _restage_qa_app(source_app, workspace, payload, output, bundle, entry_point, source_root, staging)
    exercise_options = dict(bundle=bundle, entry_point=entry_point, result_name=result_name,
                            increase_contrast=increase_contrast, duoctl=duoctl, runtime_id=runtime_id,
                            comic_scope=comic_scope)
    if family == 'all':
        return _run_family_matrix(app, output, env, exercise_options)
    return (exercise or exercise_ios_app)(app, output, env, family=family, pose=pose, **exercise_options)


def _build_qa_app(workspace, payload, output, env, bundle, source_root, staging):
    project = workspace / 'build/logisticsmobile/ios/xcode'
    template = REPO / 'mobile_build/build/logisticsmobile/ios/xcode'
    if template.is_dir():
        shutil.copytree(template, project, ignore=lambda directory, names: [
            name for name in names if name == '__pycache__' or (Path(directory) == template and name == 'build')])
    else:
        from mobile_build.deployment.deployment_paths import prepare_workspace
        prepare_workspace(source_root / 'mobile_build')
        run_logged([sys.executable, '-m', 'briefcase', 'create', 'iOS', '--no-input'],
                   output / 'ios-create.log', cwd=workspace, env=env)
    prepare_ios_project(project)
    if staging['entry'] in RESTARTING_PROGRESS_ENTRIES:
        _copy_native_progress_adapters(payload, project, output)
    stage_probe_app(payload, project / 'LogisticsMobile/app', **staging)
    _rebrand_project(project, bundle)
    run_logged(['xcodebuild', '-project', project / 'Logistics Mobile.xcodeproj', '-scheme', 'Logistics Mobile',
                '-sdk', 'iphonesimulator', '-configuration', 'Debug', '-derivedDataPath', workspace / 'derived',
                'CODE_SIGNING_ALLOWED=YES', 'CODE_SIGN_IDENTITY=-', 'CODE_SIGN_STYLE=Manual', 'DEVELOPMENT_TEAM=',
                'ARCHS=arm64', 'ONLY_ACTIVE_ARCH=YES', 'build'], output / 'ios-build.log', env=env)
    return workspace / 'derived/Build/Products/Debug-iphonesimulator/Logistics Mobile.app'


def _copy_native_progress_adapters(payload, project, output):
    """Compile the captured native video adapters, recording their hashes."""
    sources = sorted((payload / 'features/video/mobile/ios').glob('*.m'))
    if not _NATIVE_VIDEO_ADAPTERS <= {path.name for path in sources}:
        raise ValueError('Captured payload is missing the native video progress adapters.')
    sources.append(payload / 'mobile/platform/ios/native/ScreenAwake.m')
    for source in sources:
        shutil.copyfile(source, project / 'Support' / source.name)
    (output / 'ios-video-source.json').write_text(json.dumps(
        {path.name: sha256(path.read_bytes()).hexdigest() for path in sources}, indent=2))


def _rebrand_project(project, bundle):
    """Replace the main app identifier with the QA bundle in the project, plists and entitlements."""
    for path in [project / 'Logistics Mobile.xcodeproj/project.pbxproj',
                 *project.rglob('*Info.plist'), *project.rglob('*.entitlements')]:
        try:
            text = path.read_text()
        except UnicodeError:
            text = plistlib.dumps(plistlib.loads(path.read_bytes())).decode()
        path.write_text(text.replace(MAIN_APP_BUNDLE, bundle))


def _restage_qa_app(source_app, workspace, payload, output, bundle, entry, source_root, staging):
    """Copy a reusable simulator shell, restage only Python and fixtures, and re-sign it."""
    if entry in RESTARTING_PROGRESS_ENTRIES:
        # Retry against the exact byte-checked native build produced by the
        # first acceptance pass, restaging only captured Python and fixtures.
        parents = source_app.resolve().parents
        if len(parents) < 5 or not all((parents[4] / name).is_file() for name in ('.manager-scratch', '.keep')):
            raise ValueError('Use a freshly built, retained manager progress QA shell.')
    hashes = _verify_reusable_native_sources(source_app, source_root)
    app = workspace / 'Viewer Layout QA.app'
    shutil.copytree(source_app, app, symlinks=True)
    stage_probe_app(payload, app / 'app', **staging)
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
    return app


def _verify_reusable_native_sources(source_app, source_root):
    """Reuse only an exact native source build: a stale compiled adapter must never pass as current."""
    native_sources = source_app.parents[2] / 'Support'
    # Focused builds put DerivedData beside their generated project inside
    # a leased scratch workspace. Reuse that exact project's native inputs.
    if not native_sources.is_dir() and (source_app.parents[4] / '.manager-scratch').is_file():
        native_sources = source_app.parents[4] / 'build/logisticsmobile/ios/xcode/Support'
    hashes = {}
    for source in [*(source_root / 'Python/features/video/mobile/ios').glob('*.m'),
                   source_root / 'Python/mobile/platform/ios/native/ScreenAwake.m']:
        compiled = native_sources / source.name
        if not compiled.is_file() or compiled.read_bytes() != source.read_bytes():
            raise ValueError('Reusable shell has stale native video source: ' + source.name)
        hashes[source.name] = sha256(source.read_bytes()).hexdigest()
    return hashes


def _run_family_matrix(app, output, env, exercise_options):
    """Run every family and pose in turn, keeping a running ``matrix.json`` of outcomes."""
    reports = []
    for label, family, pose in FAMILY_MATRIX:
        destination = output / label
        destination.mkdir(exist_ok=True)
        try:
            reports.append(exercise_ios_app(app, destination, env, family=family, pose=pose, **exercise_options))
        except Exception as error:
            reports.append(dict(success=False, family=label, error=str(error)))
        (output / 'matrix.json').write_text(json.dumps(reports, indent=2))
        print(json.dumps(dict(family=label, success=reports[-1]['success'],
                              error=reports[-1].get('error'))), flush=True)
    (output / 'matrix.json').write_text(json.dumps(reports, indent=2))
    if not all(row['success'] for row in reports):
        raise RuntimeError('Viewer matrix has failures; inspect matrix.json')
    return reports


def select_simulator_model(inventory, family, runtime_id=None):
    """Pick a runtime and device type for a new simulator; existing devices stay read-only."""
    for runtime, rows in inventory.items():
        if runtime_id is not None and runtime != runtime_id:
            continue
        for row in rows:
            if (row.get('isAvailable') and family in row['name']
                    and (family != 'iPhone' or 'Duo' not in row['name'])):
                return runtime, row['deviceTypeIdentifier']
    raise ValueError('No available simulator model for ' + family
                     + (' in runtime ' + runtime_id if runtime_id else ''))


def exercise_ios_app(app, output, env, *, bundle=STORAGE_QA_BUNDLE, entry_point=DEFAULT_ENTRY,
                     result_name=DEFAULT_RESULT, family='iPhone', increase_contrast=False, duoctl=None, pose=None,
                     keyboard_intro=None, runtime_id=None, comic_scope=None):
    """Run a QA app on a newly created, owned iOS simulator and return its probe report."""
    validate_comic_scope(entry_point, comic_scope, platform='ios', family=family, pose=pose)
    if comic_scope is not None:
        env = ios_scope_environment(env, comic_scope)
    output.mkdir(parents=True, exist_ok=True)
    client = AppleSimulators(env)
    runtime, model = select_simulator_model(client.devices()['devices'], family, runtime_id)
    from logistics_build.simulator_leases import Simulator
    # Poses, contrast, keyboard defaults and comic fixtures change the device: a
    # borrowed one is then erased before and after.
    changes_device = (comic_scope is not None or pose is not None or increase_contrast
                      or is_probe(entry_point, 'document_creation_probe', 'lockscreen_probe'))
    simulator = Simulator(client, 'Build Manager Focused QA ' + str(time.time_ns()), model, runtime,
                          purpose='Logistics focused QA', fresh=changes_device, environment=env)
    device = simulator.acquire()
    name = simulator.name
    (output / 'ios-lease.json').write_text(json.dumps(simulator.record(runtime=runtime, model=model)))
    console = _AppConsole(device, bundle, output, env)
    cache = None
    try:
        _prepare_simulator(client, device, output, env, entry_point, comic_scope=comic_scope, duoctl=duoctl,
                           pose=pose, increase_contrast=increase_contrast, booted=simulator.shared)
        client.invoke('install', device, str(app), timeout=180)
        cache = Path(client.invoke('get_app_container', device, bundle, 'data')) / 'Library/Caches'
        fold_request, drive_notes = _write_probe_markers(cache, entry_point, family, pose, duoctl)
        console.launch('ios-console.log')

        def restart():
            client.invoke('terminate', device, bundle, timeout=20)
            console.close(timeout=20)
            # Keep launch and restart output in separate receipts.
            console.launch('ios-restart-console.log')

        session = _ProbeSession(client, device, bundle, cache, output, env, entry_point, result_name,
                                family=family, pose=pose, duoctl=duoctl, keyboard_intro=keyboard_intro,
                                fold_request=fold_request, drive_notes=drive_notes,
                                poll_console=console.poll, restart=restart)
        return session.wait_for_result()
    finally:
        try:
            if cache is not None:
                _collect_evidence(cache, output, entry_point, result_name)
        finally:
            cleanup_ios_probe(client, device, name, bundle, output, installed=cache is not None,
                              console=console.process, console_stream=console.stream, simulator=simulator)


class _AppConsole:
    """The ``simctl launch --console-pty`` process that runs the QA app and records its output."""

    def __init__(self, device, bundle, output, env):
        self.device, self.bundle, self.output, self.env = device, bundle, output, env
        self.process = self.stream = None

    def launch(self, log_name):
        self.stream = (self.output / log_name).open('w')
        self.process = subprocess.Popen(['xcrun', 'simctl', 'launch', '--console-pty', self.device, self.bundle],
                                        env=self.env, stdout=self.stream, stderr=subprocess.STDOUT)

    def poll(self):
        return self.process.poll()

    def close(self, *, timeout):
        self.process.wait(timeout=timeout)
        self.stream.close()


def _prepare_simulator(client, device, output, env, entry, *, comic_scope, duoctl, pose, increase_contrast,
                       booted=False):
    if not booted:  # a borrowed simulator arrives booted
        client.boot(device)
    if comic_scope is not None:
        prepare_comic_ios(client, device, output, comic_scope)
    if is_probe(entry, 'document_creation_probe', 'lockscreen_probe'):
        # Dismiss only the fresh QA simulator's first-use keyboard lesson.
        client.invoke('spawn', device, 'defaults', 'write', 'com.apple.keyboard.preferences',
                      'DidShowContinuousPathIntroduction', '-bool', 'true')
    if pose is not None:
        if duoctl is None:
            raise ValueError('Duo pose matrix requires --duoctl with the reviewed simulator helper.')
        _set_duo_pose(duoctl, device, pose, output, env)
    if increase_contrast:
        client.invoke('ui', device, 'increase_contrast', 'enabled')
        contrast = client.invoke('ui', device, 'increase_contrast')
        (output / 'ios-contrast.json').write_text(json.dumps(dict(increase_contrast=contrast)))
        if contrast != 'enabled':
            raise RuntimeError('iOS Increase Contrast could not be enabled.')


def _set_duo_pose(duoctl, device, pose, output, env):
    """Move the Duo hinge to ``pose`` (three attempts) and record the resulting display state."""
    tool = [sys.executable, str(duoctl), '-d', device]
    if pose != 'closed':
        # A freshly booted Duo can report an open hinge while its cover
        # display is still active. Establish a real closed-to-open change.
        subprocess.run([*tool, 'hinge', '0'], timeout=60, env=env, check=True, capture_output=True)
    for attempt in range(3):
        changed = subprocess.run([*tool, 'hinge', str(DUO_HINGE_DEGREES[pose])],
                                 timeout=60, env=env, capture_output=True)
        if changed.returncode == 0:
            break
        (output / f'pose-attempt-{attempt}.log').write_bytes(changed.stdout + changed.stderr)
        if attempt == 2:
            changed.check_returncode()
        time.sleep(1)
    (output / 'pose.json').write_bytes(subprocess.check_output([*tool, 'state'], env=env, timeout=30))


def _write_probe_markers(cache, entry, family, pose, duoctl):
    """Tell the probe which host gestures this run can drive; return (fold request, drive Notes touches)."""
    fold_request = None
    if duoctl is not None and pose == 'partial' and is_probe(entry, 'document_creation_probe'):
        fold_request = cache / 'document-creation-evidence/fold-request.json'
    elif duoctl is not None and family == DUO and is_probe(entry, 'reader_title_probe'):
        fold_request = cache / 'viewer-layout/fold-request.json'
    if fold_request is not None:
        (cache / 'drive-folds').touch()
    if is_probe(entry, 'notes_library_probe'):
        (cache / 'notes-keyboard').touch()
    # duoctl rejects non-Duo models even when passed an explicit UUID.
    drive_notes = (duoctl is not None and family == DUO and is_probe(
        entry, 'notes_drawers_probe', 'notes_header_probe', 'notebook_link_probe', 'notebook_native_pen_probe'))
    if drive_notes:
        (cache / 'drive-notes-touches').touch()
        if is_probe(entry, 'notebook_link_probe'):
            (cache / 'drive-link-touches').touch()
    if family == DUO and pose == 'partial' and is_probe(entry, 'notes_library_probe'):
        (cache / 'notes-laptop-keyboard').touch()
    return fold_request, drive_notes


def _result_timeout(entry, result_name):
    if result_name == NATIVE_SUITE_RESULT:
        return 1800
    if (is_probe(entry, 'notes_drawers_probe', 'links_images_voices_probe', 'folder_feedback_probe')
            or entry in RESTARTING_PROGRESS_ENTRIES):
        return 600
    return 240


class _ProbeSession:
    """Answer one running iOS probe's cache requests until it writes its result.

    Each poll serves pending requests in a fixed order, then reads the report.
    A request is a file in the app cache; its answer is a ``-done`` marker.
    """

    def __init__(self, client, device, bundle, cache, output, env, entry, result_name, *, family, pose, duoctl,
                 keyboard_intro, fold_request, drive_notes, poll_console, restart):
        self.client, self.device, self.bundle, self.cache = client, device, bundle, cache
        self.output, self.env, self.entry, self.result_name = output, env, entry, result_name
        self.family, self.pose, self.duoctl, self.keyboard_intro = family, pose, duoctl, keyboard_intro
        self.fold_request, self.drive_notes = fold_request, drive_notes
        self.poll_console, self.restart = poll_console, restart
        self.restarts_for_progress = entry in (*RESTARTING_PROGRESS_ENTRIES, WORKSPACE_MOVE_ENTRY)
        self.checkpoint_pid = None
        self.next_progress_print = 0

    def wait_for_result(self):
        deadline = time.monotonic() + _result_timeout(self.entry, self.result_name)
        while time.monotonic() < deadline:
            self._serve_comic_guidance()
            self._serve_background_requests()
            self._serve_notes_touch()
            self._serve_screen_capture()
            self._print_native_suite_progress()
            self._serve_fold_change()
            self._serve_keyboard_capture()
            if not self._serve_lockscreen_capture():
                time.sleep(.1)
                continue
            self._serve_progress_capture()
            self._serve_creation_keyboard()
            report = self.cache / self.result_name
            if report.exists():
                result = json.loads(report.read_text())
                if is_unfinished(result) and is_probe(self.entry, 'drawer_privacy_probe'):
                    time.sleep(.1)
                    continue
                if is_unfinished(result) and is_probe(self.entry, 'lockscreen_probe'):
                    time.sleep(.2)
                    continue
                if self._accept_checkpoint(result, report):
                    deadline = time.monotonic() + 600
                    continue
                return self._finish(result)
            self._raise_if_console_failed()
            time.sleep(.3)
        raise TimeoutError('iOS focused QA probe timed out')

    # Host actions

    def _cycle_through_preferences(self):
        """Send the QA app to the background and bring it back."""
        self.client.invoke('launch', self.device, PREFERENCES)
        time.sleep(1)
        self.client.invoke('launch', self.device, self.bundle)

    def _duoctl(self, *arguments, **options):
        return subprocess.run([sys.executable, str(self.duoctl), '-d', self.device, *arguments], env=self.env,
                              **options)

    def _screenshot(self, path, *options, **invoke_options):
        self.client.invoke('io', self.device, 'screenshot', *options, str(path), **invoke_options)

    # Requests

    def _serve_comic_guidance(self):
        request = self.cache / COMIC_REQUEST
        if not (is_probe(self.entry, 'comic_guidance_probe') and request.exists()):
            return
        raw = request.read_bytes()
        action = comic_guidance_action(raw)
        if action is None:
            return
        request.unlink()
        if action == 'background':
            self._cycle_through_preferences()
            (self.output / 'ios-comic-lifecycle.json').write_text(json.dumps(dict(background_resume=True)))
        else:
            self._perform_comic_touch(action, json.loads(raw)['points'])
        (self.cache / COMIC_DONE).touch()

    def _perform_comic_touch(self, action, points):
        if self.duoctl is None or self.family != DUO:
            raise ValueError('Native comic touch requires the reviewed helper and owned Duo simulator.')
        gesture = 'tap' if action == 'native-tap' else 'swipe'
        arguments = [gesture, *map(str, points)]
        if gesture == 'swipe':
            arguments += ['--duration', '.25']
        self._duoctl(*arguments, timeout=30, check=True, capture_output=True)
        receipt = self.output / 'ios-comic-native-touches.json'
        rows = json.loads(receipt.read_text()) if receipt.exists() else []
        rows.append(dict(action=action, points=points, device=self.device, completed=True))
        receipt.write_text(json.dumps(rows, indent=2))

    def _serve_background_requests(self):
        file_transfer = self.cache / 'file-transfer-background'
        if is_probe(self.entry, 'file_transfer_probe', 'drawer_privacy_probe') and file_transfer.exists():
            file_transfer.unlink()
            self._cycle_through_preferences()
        rclone_transfer = self.cache / 'transfer-background'
        if is_probe(self.entry, 'rclone_transfer_probe') and rclone_transfer.exists():
            rclone_transfer.unlink()
            self._cycle_through_preferences()
            (self.cache / 'transfer-resumed').touch()

    def _serve_notes_touch(self):
        request = self.cache / 'notes-touch-request.json'
        if not (self.drive_notes and request.exists()):
            return
        touch = json.loads(request.read_text())
        action = touch.get('action', 'swipe')
        if action == 'capture-menu':
            arguments = ['screenshot', str(self.output / 'notes-native-menu.png')]
        elif action == 'tap':
            arguments = ['tap', *map(str, touch['points'])]
        elif action in ('swipe', 'long-press'):
            arguments = [action, *map(str, touch['points']), '--duration', '.7' if action == 'long-press' else '.25']
        else:
            raise ValueError('Unexpected Notes touch action')
        completed = self._duoctl(*arguments, timeout=60, capture_output=True)
        if completed.returncode:
            raise RuntimeError(completed.stderr.decode(errors='replace')[-2000:])
        request.unlink()
        (self.cache / 'notes-touch-done').touch()

    def _serve_screen_capture(self):
        # Any probe may ask for a simulator screenshot: in-app window captures
        # omit WKWebView content. The request names the PNG, letters and dashes only.
        request = self.cache / 'viewer-layout/screen-capture-request'
        if not request.exists():
            return
        self._screenshot(self.output / (screen_capture_name(request.read_text()) + '.png'))
        request.unlink()
        (self.cache / 'viewer-layout/screen-capture-done').touch()

    def _print_native_suite_progress(self):
        if self.result_name != NATIVE_SUITE_RESULT or time.monotonic() < self.next_progress_print:
            return
        self.next_progress_print = time.monotonic() + 30
        timings = self.cache / 'logistics-native-ui-timings.json'
        if not timings.exists():
            return
        value = json.loads(timings.read_text())
        summary = value['summary']
        checkpoints = summary['checkpoints']
        print(json.dumps(dict(native_elapsed_s=round(summary['elapsed_s'], 1),
                              last_case=checkpoints[-1]['case'] if checkpoints else None,
                              active=[row['name'] for row in value['records'] if row['status'] == 'running'])),
              flush=True)

    def _serve_fold_change(self):
        if self.fold_request is None:
            return
        done = self.fold_request.with_name('fold-done.json')
        if self.fold_request.exists() and not done.exists():
            change = json.loads(self.fold_request.read_text())
            self._duoctl('hinge', str(change['angle']), timeout=60, check=True, capture_output=True)
            pending = done.with_suffix('.tmp')
            pending.write_text(json.dumps(change))
            pending.replace(done)

    def _serve_keyboard_capture(self):
        request = self.cache / 'viewer-layout/keyboard-capture-request'
        if not request.exists():
            return
        if self.keyboard_intro is not None:
            # Record and dismiss the one-time keyboard introduction first.
            self._screenshot(self.output / 'keyboard-introduction.png')
            self._duoctl('tap', *map(str, self.keyboard_intro), timeout=60, check=True, capture_output=True)
            self.keyboard_intro = None
            time.sleep(.5)
        self._screenshot(self.output / 'duo-keyboard-screen.png')
        request.unlink()
        (self.cache / 'viewer-layout/keyboard-capture-done').touch()

    def _serve_lockscreen_capture(self):
        """Capture a requested lock-screen screenshot; False while the request is still being written."""
        request = self.cache / 'lockscreen-capture.json'
        if not (is_probe(self.entry, 'lockscreen_probe') and request.exists()):
            return True
        capture_name = lockscreen_capture_name(request.read_bytes())
        if capture_name is None:
            return False
        self._screenshot(self.output / ('screen-' + capture_name + '.png'))
        request.unlink()
        (self.cache / 'lockscreen-capture-done').touch()
        return True

    def _serve_progress_capture(self):
        request = self.cache / 'unified-progress-capture.json'
        if not (self.entry == UNIFIED_PROGRESS_ENTRY and request.exists()):
            return
        capture_name = progress_capture_name(json.loads(request.read_text()))
        # A visible DOM range can precede the separate WebKit render
        # process drawing the frame into the simulated display.
        request.unlink()
        time.sleep(.5)
        self._screenshot(self.output / (capture_name + '.png'), timeout=40)
        (self.cache / (capture_name + '.captured')).touch()

    def _serve_creation_keyboard(self):
        if not is_probe(self.entry, 'document_creation_probe'):
            return
        request = self.cache / 'document-creation-evidence/keyboard-request.json'
        if not request.exists():
            return
        keyboard_pose = creation_keyboard_pose(json.loads(request.read_text()))
        self._screenshot(self.output / f'keyboard-{keyboard_pose}.png')
        request.unlink()
        request.with_name('keyboard-done').touch()

    # Result

    def _accept_checkpoint(self, result, report):
        """Record a progress checkpoint and restart the app; True when the probe must report again."""
        checkpoint = (self.restarts_for_progress and self.checkpoint_pid is None
                      and result.get('success') and result.get('phase') == 'checkpoint')
        if not checkpoint:
            (self.output / 'ios-result.json').write_text(json.dumps(result, indent=2))
        self._capture_final_screen('ios-before-restart.png' if checkpoint else 'ios-final.png')
        if not result['success']:
            raise RuntimeError(failure_message(result))
        if not self.restarts_for_progress:
            return False
        expected_scope = self.env.get('SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE')
        if expected_scope and result.get('scope') != expected_scope:
            raise ValueError('Native progress probe ran a different case scope.')
        pid = progress_report_pid(result, self.checkpoint_pid)
        if self.checkpoint_pid is not None:
            return False
        self.checkpoint_pid = pid
        shutil.copyfile(report, self.output / 'ios-progress-before-restart.json')
        report.unlink()
        self.restart()
        return True

    def _capture_final_screen(self, name):
        display = ()
        if self.pose is not None:
            display_id = json.loads((self.output / 'pose.json').read_text())['displayId']
            display = (f'--display={display_id}',)
        try:
            self._screenshot(self.output / name, *display)
        except RuntimeError as error:
            if self.family != DUO or display or 'Cannot choose between' not in str(error):
                raise
            # Both Duo displays can be powered without an explicit pose.
            self._screenshot(self.output / name, '--display=primary')

    def _finish(self, result):
        if self.result_name != NOTEBOOK_RESULT:
            return result
        cache, client, device, bundle = self.cache, self.client, self.device, self.bundle
        result = verify_notebook_restart(
            lambda name: (cache / name).read_bytes() if (cache / name).exists() else None,
            lambda name, data: (cache / name).write_bytes(data),
            lambda: client.invoke('launch', device, PREFERENCES),
            lambda: client.invoke('launch', device, bundle),
            lambda: client.invoke('terminate', device, bundle))
        (self.output / 'ios-result.json').write_text(json.dumps(result, indent=2))
        return result

    def _raise_if_console_failed(self):
        # A failed simctl launch cannot later produce an app result. Keep
        # result handling first: an app may finish before console teardown.
        # A zero exit status can mean the console detached.
        exit_code = self.poll_console()
        if exit_code in (None, 0):
            return
        failure = dict(stage='simctl-launch-before-result', exit_code=exit_code,
                       device=self.device, bundle=self.bundle, console_log='ios-console.log')
        try:
            (self.output / 'ios-launch-failure.json').write_text(json.dumps(failure, indent=2))
        except OSError:
            pass  # Optional evidence must not replace the launch error.
        raise RuntimeError('simctl launch console exited with status ' + str(exit_code)
                           + ' before the probe result; see ' + str(self.output / 'ios-console.log'))


def _collect_evidence(cache, output, entry, result_name):
    """Copy the probe's evidence files and folders out of the app cache."""
    names = list(expected_evidence(entry))
    if is_probe(entry, 'notebook_apple_memory_probe'):
        names += ['notebook-memory-progress.json', 'notebook-memory.rmdoc', 'notebook-memory.png']
    for name in names:
        if (cache / name).exists():
            shutil.copyfile(cache / name, output / name)
    for folder in ('notebook-ui', 'viewer-layout', 'editor-keyboard-evidence'):
        if (cache / folder).is_dir():
            shutil.copytree(cache / folder, output / folder, dirs_exist_ok=True)
    if (cache / result_name).exists():
        shutil.copyfile(cache / result_name, output / 'ios-result.json')


def cleanup_ios_probe(client, device, name, bundle, output, *, installed=False, console=None, console_stream=None,
                      simulator=None):
    """Always remove the leased simulator (or give a shared one back), including after failed boot/termination."""
    if simulator is not None and simulator.shared:
        _return_shared(simulator, device, bundle, output, installed=installed, console=console,
                       console_stream=console_stream)
        return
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
        (output / 'ios-cleanup.json').write_text(json.dumps(dict(
            device=device, removed=client.matching(device, name) is None, app_cleanup_errors=errors)))


def _return_shared(simulator, device, bundle, output, *, installed, console, console_stream):
    """Stop the QA app's console, then give the shared simulator back; the Manager uninstalls and resets it."""
    errors = []
    try:
        if installed:
            try:
                simulator.client.invoke('terminate', device, bundle, timeout=10)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                errors.append(type(error).__name__ + ': terminate')
        if console is not None:
            try:
                console.wait(timeout=10)
            except subprocess.TimeoutExpired:
                console.terminate()
        if console_stream is not None:
            console_stream.close()
    finally:
        simulator.release()
        (output / 'ios-cleanup.json').write_text(json.dumps(dict(
            device=device, removed=True, returned=True, app_cleanup_errors=errors)))

