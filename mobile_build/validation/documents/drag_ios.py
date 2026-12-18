"""Verify a held iOS drag opens a folder and preserves moved bytes in List and Tiles."""

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from functools import partial
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from uuid import uuid4

from build_manager.apple_simulators import AppleSimulators
from build_manager.native_commands import interrupt
from logistics_build.locations import go_bin
from logistics_build.build_retention import scratch
from logistics_build.native_tooling import wheel_status
from logistics_build.environment_matrix import load, runtime_id
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage
from mobile_build.validation.probe_runner.ios import cleanup_ios_probe, run_ios, select_simulator_model
from mobile_build.validation.file_sharing.incoming import ios_sender_project as fixture


ROOT = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
RESULT_NAME = 'file-drag-result.json'
UI_TEST = 'IntakeTests/FileDragUITests/testLongPressMovesFolderInListAndFileInTiles'
EXPECTED_RESULT = dict(list_spring_opened=True, tiles_spring_opened=True, destination_bytes_match=True,
                       batch_move_verified=True)


def copy_drag_evidence(cache, output, result_name, *, wait_seconds):
    """Wait briefly for the probe result, copy the result, events and screenshots; return the cache paths."""
    result = cache / result_name
    deadline = time.monotonic() + wait_seconds
    while not result.exists() and time.monotonic() < deadline:
        time.sleep(.1)
    if result.is_file():
        shutil.copyfile(result, output / result_name)
    events = cache / 'file-drag-events.jsonl'
    if events.is_file():
        shutil.copyfile(events, output / events.name)
    screenshots = [cache / f'file-drag-{layout}-active.png' for layout in ('list', 'tiles')]
    for screenshot in screenshots:
        if screenshot.is_file():
            shutil.copyfile(screenshot, output / screenshot.name)
    return result, screenshots


def save_app_log(udid, env, output):
    """Keep the last six minutes of the app's unified log after a failed XCTest."""
    with (output / 'app-errors.log').open('w') as diagnostics:
        subprocess.run(['xcrun', 'simctl', 'spawn', udid, 'log', 'show', '--last', '6m',
                        '--predicate', 'process == "Logistics Mobile"'], env=env,
                       stdout=diagnostics, stderr=subprocess.STDOUT, timeout=30, check=False)


def exercise_file_drag_on_simulator(app, output, env, *, project, bundle, runtime_id, result_name, **_options):
    """Run the drag XCTest against ``app`` on a disposable simulator and verify its result."""
    client = AppleSimulators(env)
    runtime, model = select_simulator_model(client.devices()['devices'], 'iPhone', runtime_id)
    from logistics_build.simulator_leases import Simulator
    simulator = Simulator(client, 'Build Manager File Drag QA ' + uuid4().hex, model, runtime,
                          purpose='Logistics file drag', environment=env)
    udid = simulator.acquire()
    name = simulator.name
    installed = False
    try:
        (output / 'ios-lease.json').write_text(json.dumps(simulator.record(runtime=runtime, model=model)))
        simulator.boot()
        if not client.matching(udid, name):
            raise RuntimeError('File drag simulator lease identity changed.')
        client.invoke('install', udid, str(app), timeout=180)
        installed = True
        command = fixture.xcodebuild_command(project, f'platform=iOS Simulator,id={udid}')
        code = fixture.run_logged([*command, '-collect-test-diagnostics', 'never',
            '-resultBundlePath', str(output / 'file-drag.xcresult'),
            '-only-testing:' + UI_TEST,
            'test-without-building'], env, output / 'xctest.log', timeout=360)
        cache = Path(client.invoke('get_app_container', udid, bundle, 'data')) / 'Library/Caches'
        result, screenshots = copy_drag_evidence(cache, output, result_name, wait_seconds=8 if code == 0 else 0)
        if code:
            save_app_log(udid, env, output)
        if code or not result.is_file() or not all(screenshot.is_file() for screenshot in screenshots):
            raise RuntimeError(f'File drag XCTest or byte verification failed (XCTest exit {code}).')
        if json.loads(result.read_text()) != EXPECTED_RESULT:
            raise RuntimeError('File drag fixture did not verify both layouts and moved bytes.')
    finally:
        cleanup_ios_probe(client, udid, name, bundle, output, installed=installed, simulator=simulator)


def probe_environment(work, options, wheels):
    """Build tool environment for the staged probe, rooted in the scratch workspace."""
    env = dict(os.environ, LOGISTICS_DEPLOY_WORKSPACE=str(work),
        PATH=os.pathsep.join((str(Path(sys.executable).parent),
            str(go_bin()), os.environ['PATH'])),
        GOCACHE=str(work / 'go-cache'), DEVELOPER_DIR=options['tools.xcode'],
        GOTOOLCHAIN='local', GOTELEMETRY='off')
    if wheels['ready']:
        env['PIP_FIND_LINKS'] = wheels['directory']
    return env


def build_drag_xctest(work, env, output):
    """Generate and build the disposable drag XCTest project; return the project files."""
    project = fixture.write_sender_project(work)
    shutil.copyfile(fixture.SOURCES / 'FileDragUITests.swift', work / 'IncomingFilesUITests.swift')
    command = fixture.xcodebuild_command(project, 'generic/platform=iOS Simulator')
    if fixture.run_logged([*command, 'build-for-testing'], env, output / 'xctest-build.log', timeout=300):
        raise RuntimeError('Could not build the disposable file drag XCTest.')
    return project


def run_file_drag_probe(output, source_app=None):
    """Stage the drag probe, build its XCTest and verify it on a disposable simulator."""
    output.mkdir(parents=True)
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    wheels = wheel_status(ROOT)
    if source_app is None and not wheels['ready']:
        raise RuntimeError(wheels['message'])
    with scratch(ROOT) as work:
        env = probe_environment(work, options, wheels)
        os.environ.update(env)
        payload = work / 'payload'
        (output / 'source.json').write_text(json.dumps(stage(ROOT, payload, allow_dirty=True), indent=2))
        project = build_drag_xctest(work, env, output)
        shutil.copyfile(ROOT / 'mobile_build/pyproject.toml', work / 'pyproject.toml')
        run_ios(work, payload, output, env, bundle=BUNDLE,
            entry_point='tests.logisticsmobile.file_drag_gesture_probe', result_name=RESULT_NAME,
            runtime_id=runtime_id(load(ROOT), 'iphone'), source_app=source_app,
            exercise=partial(exercise_file_drag_on_simulator, project=project))
    from logistics_build.standalone_evidence import register_probe
    register_probe(ROOT, output / RESULT_NAME,
                   ('xctest.log', 'xctest-build.log', 'file-drag-events.jsonl',
                    'file-drag-list-active.png', 'file-drag-tiles-active.png'))


def main():
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, interrupt)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--ios-app', type=Path, help='Reuse a managed simulator app with matching native sources.')
    args = parser.parse_args()
    run_file_drag_probe(args.output.resolve(), args.ios_app.resolve() if args.ios_app else None)


if __name__ == '__main__':
    main()
