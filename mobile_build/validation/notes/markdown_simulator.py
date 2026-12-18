"""Run isolated Markdown acceptance or keyboard checks on an Apple simulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time

from mobile_build.tools import stage

REPO = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsmarkdownqa'
CREATION_BUNDLE = 'io.github.ispaure.logisticscreationqa'
PYTHON_LOG = 'markdown-qa-python.log'
# Replacement app entry point: load the optional native helper, then start
# the probe selected by the launch argument.
PROBE_LAUNCHER = (
    'import sys\nfrom pathlib import Path\n'
    "support = Path(__file__).resolve().parents[2] / 'Frameworks/MarkdownQASupport.dylib'\n"
    'if support.exists():\n import ctypes\n ctypes.CDLL(str(support))\n'
    "if '--creation' in sys.argv:\n"
    ' from tests.logisticsmobile.document_creation_probe import main\n'
    "elif '--keyboard' in sys.argv:\n"
    ' from tests.logisticsmobile.editor_keyboard_probe import main\n'
    "elif '--adaptive' in sys.argv:\n"
    ' from tests.logisticsmobile.markdown_adaptive_probe import main\nelse:\n'
    ' from tests.logisticsmobile.markdown_rework_probe import main\nmain().main_loop()\n')
# Probe mode -> (bundle identifier, evidence folder in Library/Caches, launch arguments).
PROBE_MODES = {
    'creation': (CREATION_BUNDLE, 'document-creation-evidence', ['--creation']),
    'keyboard': (BUNDLE, 'editor-keyboard-evidence', ['--keyboard']),
    'adaptive': (BUNDLE, 'markdown-adaptive-evidence', ['--adaptive']),
    'rework': (BUNDLE, 'markdown-rework-evidence', []),
}
CONSOLE_ERROR_MARKERS = ('Error in handler:', 'Exception in callback',
                         'Task exception was never retrieved', 'Application startup failed')


def simctl(*arguments, check=True):
    """Run ``xcrun simctl`` and return its stripped standard output."""
    return subprocess.run(['xcrun', 'simctl', *arguments], check=check,
                          capture_output=True, text=True, timeout=40).stdout.strip()


def prepare_qa_app(source, directory, *, native_library=None, creation=False):
    """Copy ``source`` into a separately identified QA app with current Python sources and probes."""
    payload, app = directory / 'payload', directory / 'Markdown QA.app'
    stage(REPO, payload, allow_dirty=True)
    shutil.copytree(source, app, symlinks=True)
    for name in ('logisticsmobile', 'mobile', 'features', 'services', 'commonUtils'):
        target = app / 'app' / name
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(payload / name, target)
    shutil.copytree(REPO / 'mobile_build/native_tests/tests', app / 'app/tests', dirs_exist_ok=True)
    shutil.copyfile(payload / 'source.json', app / 'app/markdown-qa-source.json')
    (app / 'app/logisticsmobile/__main__.py').write_text(PROBE_LAUNCHER)
    path = app / 'Info.plist'
    info = plistlib.loads(path.read_bytes())
    info.update(CFBundleIdentifier=CREATION_BUNDLE if creation else BUNDLE,
                CFBundleDisplayName='Creation QA' if creation else 'Markdown QA', MainModule='logisticsmobile')
    path.write_bytes(plistlib.dumps(info))
    if native_library is not None:
        shutil.copyfile(native_library, app / 'Frameworks/MarkdownQASupport.dylib')
    subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)],
                   check=True, capture_output=True, timeout=40)
    return app


def probe_mode(*, keyboard, adaptive, creation):
    """Name the selected probe; creation wins over keyboard, which wins over adaptive."""
    return 'creation' if creation else 'keyboard' if keyboard else 'adaptive' if adaptive else 'rework'


def await_simulator_report(report, console, output, *, timeout, on_success):
    """Poll for a successful result.json while the QA app runs; fail fast on exits and errors."""
    cache = report.parent
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if report.is_file():
            try:
                result = json.loads(report.read_text())
            except json.JSONDecodeError:
                time.sleep(.1)
                continue
            if not result.get('success'):
                raise RuntimeError(result.get('error', 'Native Markdown acceptance failed.'))
            errors = (output / 'native-console.log').read_text(errors='replace')
            if any(marker in errors for marker in CONSOLE_ERROR_MARKERS):
                raise RuntimeError('Native callback errors; inspect native-console.log.')
            on_success()
            return result
        if console.poll() is not None:
            raise RuntimeError('QA application exited before producing evidence; inspect native-console.log.')
        startup = cache.parent / PYTHON_LOG
        if startup.is_file() and 'Application startup failed' in startup.read_text(errors='replace'):
            raise RuntimeError('QA startup failed; inspect markdown-qa-python.log.')
        time.sleep(.25)
    raise TimeoutError('Native Markdown acceptance timed out; inspect retained evidence.')


def retain_simulator_evidence(cache, output):
    if cache is not None and cache.exists():
        shutil.copytree(cache, output / 'evidence', dirs_exist_ok=True)
    if cache is not None and (cache.parent / PYTHON_LOG).exists():
        shutil.copyfile(cache.parent / PYTHON_LOG, output / PYTHON_LOG)


def remove_qa_app(device, bundle, console):
    """Stop and uninstall the QA app, then verify the simulator no longer lists it."""
    simctl('terminate', device, bundle, check=False)
    if console is not None:
        try:
            console.wait(timeout=10)
        except subprocess.TimeoutExpired:
            console.terminate()
    simctl('uninstall', device, bundle)
    if bundle in simctl('listapps', device):
        raise RuntimeError('Temporary Markdown QA app cleanup failed.')


def run_markdown_simulator_probe(source, device, output, *, keyboard=False, adaptive=False, creation=False,
                                 timeout=240, native_library=None):
    """Install a temporary QA copy of ``source`` on ``device``, run one probe and always remove it."""
    if output.exists():
        raise ValueError('Choose a fresh evidence output directory.')
    devices = json.loads(simctl('list', 'devices', 'available', '--json'))['devices']
    if not any(row['udid'] == device for rows in devices.values() for row in rows):
        raise ValueError('Choose an available Apple simulator UUID.')
    output.mkdir(parents=True)
    cache = None
    installed = False
    console = None
    bundle, folder, launch_arguments = PROBE_MODES[probe_mode(keyboard=keyboard, adaptive=adaptive, creation=creation)]
    with TemporaryDirectory(prefix='logistics-markdown-qa-') as build:
        app = prepare_qa_app(source, Path(build), native_library=native_library, creation=creation)
        shutil.copyfile(app / 'app/markdown-qa-source.json', output / 'source.json')
        try:
            simctl('terminate', device, bundle, check=False)
            simctl('install', device, str(app))
            installed = True
            cache = Path(simctl('get_app_container', device, bundle, 'data')) / 'Library/Caches' / folder
            report = cache / 'result.json'
            report.unlink(missing_ok=True)
            with (output / 'native-console.log').open('w') as stream:
                console = subprocess.Popen(['xcrun', 'simctl', 'launch', '--console-pty', device, bundle,
                    *launch_arguments], stdout=stream, stderr=subprocess.STDOUT)

            def after_success():
                if creation:
                    simctl('io', device, 'screenshot', str(output / 'choose-location.png'))

            return await_simulator_report(report, console, output, timeout=timeout, on_success=after_success)
        finally:
            try:
                retain_simulator_evidence(cache, output)
            finally:
                if installed:
                    remove_qa_app(device, bundle, console)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', required=True, type=Path, help='An existing Logistics simulator .app')
    parser.add_argument('--device', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--keyboard', action='store_true')
    parser.add_argument('--adaptive', action='store_true', help='Observe real window/fold/keyboard changes until a cache finish signal')
    parser.add_argument('--creation', action='store_true', help='Verify local and LocalCrypt document creation')
    parser.add_argument('--timeout', type=int, default=240)
    parser.add_argument('--native-library', type=Path, help='Optional current native helper library for an older cached simulator shell')
    args = parser.parse_args()
    if sum((args.keyboard, args.adaptive, args.creation)) > 1:
        parser.error('Choose one probe mode.')
    report = run_markdown_simulator_probe(args.app, args.device, args.output, keyboard=args.keyboard,
                                          adaptive=args.adaptive, creation=args.creation,
                                          timeout=args.timeout, native_library=args.native_library)
    print(json.dumps(dict(success=report['success'], keyboard=args.keyboard)))


if __name__ == '__main__':
    main()
