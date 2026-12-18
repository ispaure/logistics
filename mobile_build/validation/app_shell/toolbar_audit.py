"""Run the native toolbar audit in an owned scratch build and simulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from build_manager.apple_simulators import AppleSimulators
from logistics_build.build_retention import scratch
from mobile_build.validation.app_shell.duo_pose import prepare, REPO

BUNDLE = 'io.github.ispaure.logisticsconventionsqa'
TITLE_HELPER_SOURCE = 'app/commonUtils/ui/native/ios/ScrollingTitle.m'
TITLE_HELPER_LIBRARY = 'ToolbarTitleQA.dylib'
# Loads the freshly compiled title helper only when the cached shell lacks its native class.
TITLE_HELPER_LOADER = ('from ctypes import CDLL\nfrom rubicon.objc import ObjCClass\n'
    'try:\n    ObjCClass("CommonUtilsPanningTitle")\nexcept NameError:\n'
    '    bundle = ObjCClass("NSBundle").mainBundle\n'
    '    bundle = bundle() if callable(bundle) else bundle\n'
    f'    CDLL(str(bundle.bundlePath) + "/Frameworks/{TITLE_HELPER_LIBRARY}")\n')
TOOLBAR_CONVENTIONS_PROBE = 'from tests.logisticsmobile.toolbar_conventions_probe import main\nmain().main_loop()\n'
HINGE_DEGREES = {'closed': 0, 'partial': 127, 'open': 180}


def find_simulator_type(client, family):
    """Return ``(runtime, device type)`` of the first available simulator named ``family``."""
    return next((runtime, row['deviceTypeIdentifier'])
                for runtime, rows in client.devices()['devices'].items()
                for row in rows if row.get('isAvailable') and row['name'] == family)


def probe_entrypoint(*, workspace_occlusions, adaptive_shell, system_occlusions, reader_space):
    """Return the ``__main__`` source of the selected probe; the first enabled mode wins."""
    modes = (
        (workspace_occlusions, 'from tests.logisticsmobile.workspace_occlusion_probe import main\nmain().main_loop()\n'),
        (adaptive_shell, 'from tests.logisticsmobile.adaptive_shell_probe import main\nmain().main_loop()\n'),
        (system_occlusions, 'from tests.logisticsmobile.system_occlusion_probe import main\nmain().main_loop()\n'),
        (reader_space, 'from tests.logisticsmobile.reader_space_probe import ReaderSpaceProbe\n'
                       f'ReaderSpaceProbe("Reader Layout QA", "{BUNDLE}").main_loop()\n'))
    return next((source for enabled, source in modes if enabled), TOOLBAR_CONVENTIONS_PROBE)


def compile_title_helper(app, workspace, output):
    """Compile the bundle's production title helper into ``Frameworks``; return the helper source."""
    # The restaged Python title adapter can be newer than the cached shell.
    # Compile its actual production helper into this disposable QA bundle;
    # never substitute a test label or claim an older native class is current.
    helper = app / TITLE_HELPER_SOURCE
    framework = app / 'Frameworks'
    framework.mkdir(exist_ok=True)
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], text=True).strip()
    compiled = subprocess.run(['xcrun', 'clang', '-dynamiclib', '-fobjc-arc', '-fmodules',
        '-fmodules-cache-path=' + str(workspace / 'modules'), '-target', 'arm64-apple-ios15.0-simulator',
        '-isysroot', sdk, '-framework', 'UIKit', '-framework', 'QuartzCore', str(helper),
        '-o', str(framework / TITLE_HELPER_LIBRARY)], text=True, capture_output=True)
    (output / 'native-helper-compile.log').write_text(compiled.stdout + compiled.stderr)
    compiled.check_returncode()
    return helper


def install_entrypoint(app, entrypoint):
    """Write ``entrypoint`` as both packages' ``__main__`` and drop their stale bytecode."""
    for package in ('logisticsmobile', 'tests/logisticsmobile'):
        (app / 'app' / package / '__main__.py').write_text(entrypoint)
        for bytecode in (app / 'app' / package / '__pycache__').glob('__main__*.pyc'):
            bytecode.unlink()


def rebrand_qa_bundle(app, output, *, runtime, device_type, helper):
    """Record the native build, give the copy the QA bundle id, drop its extensions and re-sign it."""
    info = app / 'Info.plist'
    properties = plistlib.loads(info.read_bytes())
    (output / 'native-build.json').write_text(json.dumps(dict(
        sdk=properties.get('DTSDKName'), minimum_os=properties.get('MinimumOSVersion'),
        runtime=runtime, device_type=device_type, restaged_native_shell=True,
        native_title_helper_sha256=sha256(helper.read_bytes()).hexdigest()), indent=2))
    properties['CFBundleIdentifier'] = BUNDLE
    info.write_bytes(plistlib.dumps(properties))
    # This panel audit does not launch production app extensions. Their
    # containing-app identifiers must not leak into the disposable QA copy.
    for directory in ('PlugIns', 'Extensions'):
        shutil.rmtree(app / directory, ignore_errors=True)
    subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True,
                   capture_output=True)


def set_duo_pose(duoctl, device, pose, workspace, output):
    """Move the Duo simulator's hinge to ``pose`` and save the tool's reported state."""
    tool = [sys.executable, str(duoctl), '-d', device]
    pose_environment = dict(os.environ, XDG_CACHE_HOME=str(workspace / 'pose-cache'))
    for attempt in range(3):
        try:
            subprocess.run([*tool, 'hinge', str(HINGE_DEGREES[pose])],
                           check=True, timeout=60, env=pose_environment)
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(1)  # A fresh boot can publish displays before HID is ready.
    state = subprocess.check_output([*tool, 'state'], text=True, timeout=30, env=pose_environment)
    (output / 'simulator-pose.json').write_text(state)


class ToolbarAuditSimulator:
    """The simulator side of one audit: lease, overrides, QA install, report polling and cleanup."""

    def __init__(self, client, output, *, device, family, runtime, device_type, reader_space, adaptive_shell):
        self.client = client
        self.output = output
        self.device = device
        self.owned = device is None
        self.name = 'Build Manager Toolbar QA ' + uuid4().hex
        self.family = family
        self.runtime = runtime
        self.device_type = device_type
        self.reader_space = reader_space
        self.adaptive_shell = adaptive_shell
        self.cache = None
        self.installed = False
        self.simulator = None

    def lease(self):
        """Borrow (or create and boot) a simulator of our own, or adopt the explicit one; record the lease.

        A borrowed one is a fresh lease, erased before and after: the overrides and
        poses this audit applies never reach the next borrower.
        """
        if self.owned:
            from logistics_build.simulator_leases import Simulator
            self.simulator = Simulator(self.client, self.name, self.device_type, self.runtime,
                                       purpose='Logistics toolbar audit', fresh=True)
            self.device = self.simulator.acquire()
            self.name = self.simulator.name
        record = self.simulator.record() if self.simulator else dict(device=self.device, name=self.name)
        (self.output / 'lease.json').write_text(json.dumps(record))
        if self.owned:
            self.simulator.boot()

    def apply_display_overrides(self, appearance, content_size):
        """Apply appearance and content-size overrides, which only owned simulators accept."""
        if appearance is None and content_size is None:
            return
        if not self.owned:
            raise ValueError('Accessibility/appearance overrides require an owned simulator.')
        if appearance is not None:
            self.client.invoke('ui', self.device, 'appearance', appearance)
        if content_size is not None:
            self.client.invoke('ui', self.device, 'content_size', content_size)

    def apply_pose(self, duoctl, pose, workspace):
        """Set an automated hinge pose, which needs the explicit tool and an owned Duo."""
        if duoctl is None or not self.owned or 'Duo' not in self.family:
            raise ValueError('Automated poses require an explicit simulator tool and an owned Duo.')
        set_duo_pose(duoctl, self.device, pose, workspace, self.output)

    def install(self, app, media_app):
        """Install the QA app (and the external media app, if any) and locate the probe cache."""
        self.client.invoke('install', self.device, str(app))
        self.installed = True
        if media_app is not None:
            self.client.invoke('install', self.device, str(media_app))
        cache = Path(self.client.invoke('get_app_container', self.device, BUNDLE, 'data')) / 'Library/Caches/toolbar-qa'
        if self.adaptive_shell:
            cache = cache.parent / 'shell-qa'
        if self.reader_space:
            cache = cache.parent
        self.cache = cache

    def launch(self, arguments):
        """Launch the QA app with probe ``arguments``, logging its output."""
        self.client.invoke('launch', '--stdout=' + str(self.output / 'app-stdout.log'),
                           '--stderr=' + str(self.output / 'app-stderr.log'), self.device, BUNDLE, *arguments)

    def wait_for_report(self, timeout, media_stimulus):
        """Advance external media at each probe phase and return the probe's successful report."""
        deadline = time.monotonic() + timeout
        media_phase = None
        while time.monotonic() < deadline:
            if self.adaptive_shell and (self.cache / 'ready').exists():
                phase = (self.cache / 'ready').read_text()
                if phase != media_phase:
                    media_stimulus.advance(self.client, self.device, self.cache, self.output, phase, BUNDLE)
                    media_phase = phase
            result = self.cache / ('reader-space-result.json' if self.reader_space else 'result.json')
            if result.exists():
                report = json.loads(result.read_text())
                if not report['success']:
                    raise RuntimeError(report.get('error', 'Toolbar audit failed'))
                print(json.dumps(dict(success=True, screens=len(report.get('screens', [])), device=self.device)), flush=True)
                return report
            time.sleep(.5)
        raise TimeoutError('Native toolbar audit timed out')

    def save_evidence(self):
        """Copy the probe's cache (only the reader-space files for that audit) into ``evidence``."""
        if self.cache is None or not self.cache.exists():
            return
        if self.reader_space:
            (self.output / 'evidence').mkdir(exist_ok=True)
            for artifact_name in ('reader-space.png', 'reader-space-result.json'):
                if (self.cache / artifact_name).exists():
                    shutil.copyfile(self.cache / artifact_name, self.output / 'evidence' / artifact_name)
        else:
            shutil.copytree(self.cache, self.output / 'evidence', dirs_exist_ok=True)

    def release(self):
        """Remove an owned simulator, or only the QA app from an explicit one, and record the cleanup."""
        if self.device is None:
            return
        if self.owned:
            self.simulator.release()
        elif self.installed:
            try:
                self.client.invoke('terminate', self.device, BUNDLE)
            except RuntimeError:
                pass  # An already exited QA app still needs uninstalling.
            self.client.invoke('uninstall', self.device, BUNDLE)
            if BUNDLE in self.client.invoke('listapps', self.device):
                raise RuntimeError('QA app cleanup failed: ' + BUNDLE)
        (self.output / 'cleanup.json').write_text(json.dumps(dict(device=self.device,
            simulator_removed=self.owned, qa_app_removed=True)))


def run_toolbar_audit(source, output, *, family='iPhone Duo', timeout=240, device=None, sweep=False,
                      duoctl=None, pose=None, extended=False, appearance=None, content_size=None,
                      extended_only=False, reader_space=False, system_occlusions=False, adaptive_shell=False,
                      static_shell=False, workspace_occlusions=False):
    """Restage ``source`` as a disposable QA app, run the selected audit and return its report."""
    adaptive_shell = adaptive_shell or workspace_occlusions
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    client = AppleSimulators()
    runtime, device_type = find_simulator_type(client, family)
    simulator = ToolbarAuditSimulator(client, output, device=device, family=family, runtime=runtime,
                                      device_type=device_type, reader_space=reader_space, adaptive_shell=adaptive_shell)
    if adaptive_shell and not simulator.owned:
        raise ValueError('External audio QA requires an owned disposable simulator.')
    if static_shell and not adaptive_shell:
        raise ValueError('--static-shell requires --adaptive-shell.')
    with scratch(REPO) as workspace:
        app = prepare(source, workspace / 'build')
        entrypoint = probe_entrypoint(workspace_occlusions=workspace_occlusions, adaptive_shell=adaptive_shell,
                                      system_occlusions=system_occlusions, reader_space=reader_space)
        helper = compile_title_helper(app, workspace, output)
        install_entrypoint(app, TITLE_HELPER_LOADER + entrypoint)
        rebrand_qa_bundle(app, output, runtime=runtime, device_type=device_type, helper=helper)
        shutil.copyfile(app / 'app/fold-source.json', output / 'source.json')
        # A static adaptive shell runs without the external media app, so its probe must not
        # publish media phases: wait_for_report has no stimulus to advance then.
        media_stimulus = media_app = None
        if adaptive_shell and not static_shell:
            from mobile_build.validation.video import media_stimulus
            media_app = media_stimulus.prepare(workspace, output)
        try:
            simulator.lease()
            simulator.apply_display_overrides(appearance, content_size)
            if pose is not None:
                simulator.apply_pose(duoctl, pose, workspace)
            simulator.install(app, media_app)
            simulator.launch([flag for flag, enabled in (
                ('--sweep', sweep), ('--extended', extended or extended_only),
                ('--extended-only', extended_only), ('--static-shell', static_shell)) if enabled])
            return simulator.wait_for_report(timeout, media_stimulus)
        finally:
            try:
                simulator.save_evidence()
            finally:
                simulator.release()


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--family', default='iPhone Duo')
    parser.add_argument('--timeout', type=int, default=240)
    parser.add_argument('--device', help='Existing booted simulator; remove only the QA app afterward')
    parser.add_argument('--sweep', action='store_true', help='Rotate each panel through both landscape directions and back')
    parser.add_argument('--duoctl', type=Path, help='Reviewed external simulator-only tool; never bundled in the app')
    parser.add_argument('--pose', choices=('closed', 'partial', 'open'))
    parser.add_argument('--extended', action='store_true', help='Also audit forms, settings categories, paired documents and notebooks')
    parser.add_argument('--appearance', choices=('light', 'dark'))
    parser.add_argument('--content-size', help='Native simctl content-size category, on owned simulators only')
    parser.add_argument('--extended-only', action='store_true', help='Run only the additional panel inventory')
    parser.add_argument('--system-occlusions', action='store_true', help='Focus on Markdown Close/Save, workspace roots and destination confirmation.')
    parser.add_argument('--adaptive-shell', action='store_true', help='Repeat destination/reader transitions with real external audio activity.')
    parser.add_argument('--static-shell', action='store_true', help='Run the adaptive shell inventory without external activity on other devices.')
    parser.add_argument('--workspace-occlusions', action='store_true', help='Check retained folder bars through external media and library dismissal.')
    parser.add_argument('--reader-space', action='store_true', help='Check the portrait comic title and footer layout')
    args = parser.parse_args()
    if not os.environ.get('DEVELOPER_DIR'):
        from mobile_build.select_ios_sdk import choose, installed
        os.environ['DEVELOPER_DIR'] = choose(installed())[0]
    run_toolbar_audit(args.app, args.output, family=args.family, timeout=args.timeout, device=args.device,
                      sweep=args.sweep, duoctl=args.duoctl, pose=args.pose, extended=args.extended,
                      appearance=args.appearance, content_size=args.content_size,
                      extended_only=args.extended_only, reader_space=args.reader_space,
                      system_occlusions=args.system_occlusions, adaptive_shell=args.adaptive_shell,
                      static_shell=args.static_shell, workspace_occlusions=args.workspace_occlusions)


if __name__ == '__main__':
    main()
