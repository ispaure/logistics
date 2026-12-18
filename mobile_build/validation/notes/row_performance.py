"""Controlled paired Notes row benchmarks on manager-owned disposable Android devices."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import statistics
import subprocess
import sys
import time

from build_manager.locking import workspace_lock
from build_manager.registry import config_directory
from logistics_build.locations import go_bin
from logistics_build.build_retention import scratch, remove_tree
from logistics_build.build_snapshots import materialize
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage
from mobile_build.validation import probe_runner
from mobile_build.validation.probe_runner.android import exercise_android_app, run_android
from mobile_build.validation.notes import android_load_sampling as load
from mobile_build.validation.native_suite.report_verification import verify_native_diagnostics

BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
# Host drivers whose working and committed bytes the benchmark records.
HOST_SOURCES = ('mobile_build/validation/notes/row_performance.py',
                'mobile_build/validation/notes/android_load_sampling.py', *probe_runner.source_files())
GRADLE_SHELL = 'build/logisticsmobile/android/gradle'
DEBUG_APK = 'app/build/outputs/apk/debug/app-debug.apk'
NATIVE_CLASS_PATTERNS = ('**/FileListView*.class', '**/ViewDrawProbe*.class', '**/Boox*.class')
ANIMATION_SCALES = ('window_animation_scale', 'transition_animation_scale', 'animator_duration_scale')
# Successive load samples at least this many seconds apart while polling.
SAMPLE_INTERVAL = .75
STABLE_INTERVALS = load.POLICY['stable_intervals']
VARIANTS = ('legacy', 'recycled')


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LoadObserver:
    """Probe observer that samples host and guest load and grants only quiet measurement windows.

    The probe writes a waiting request with a nonce; once enough stable samples
    precede it the host writes a ``go`` grant, and when the probe reports the
    finished window the host writes an accept/reject decision for it.
    """

    def __init__(self, order, *, apk=None):
        self.order = order
        self.apk = apk
        self.previous = None
        self.samples = []
        self.stable = 0
        self.grants = {}
        self.decisions = {}
        self.emulator = self.record = self.output = None

    def adb_command(self, *args):
        return [str(self.emulator.adb), '-s', self.record['serial'], *args]

    def read_app_json(self, name):
        """Return the probe's ``cache/name`` JSON, or None while it is missing or unreadable."""
        process = subprocess.run(self.adb_command('exec-out', 'run-as', BUNDLE, 'cat', 'cache/' + name),
                                 env=self.emulator.environment, capture_output=True, timeout=15)
        try:
            return json.loads(process.stdout) if process.returncode == 0 else None
        except (ValueError, UnicodeError):
            return None

    def write_app_json(self, name, value):
        """Atomically replace the probe's ``cache/name`` with ``value`` as JSON."""
        if not re.fullmatch(r'[a-z0-9.-]+', name):
            raise ValueError('Unsafe performance protocol filename')
        serial = self.record['serial']
        self.emulator.invoke('-s', serial, 'shell', 'run-as', BUNDLE, 'mkdir', '-p', 'cache')
        subprocess.run(self.adb_command('shell', 'run-as', BUNDLE, 'tee', 'cache/' + name + '.tmp'),
                       input=json.dumps(value).encode(),
                       env=self.emulator.environment, capture_output=True, check=True, timeout=15)
        self.emulator.invoke('-s', serial, 'shell', 'run-as', BUNDLE,
                             'mv', 'cache/' + name + '.tmp', 'cache/' + name)

    def owned_emulator_cpu_seconds(self, processes):
        """CPU seconds of the owned emulator's processes, after confirming its identity."""
        own = [p for p in processes if p['pid'] == self.record['pid'] and p['avd'] == self.record['name']]
        if len(own) != 1:
            raise RuntimeError('Owned emulator process identity is unavailable for controlled load capture')
        own_processes = [p for p in processes if p['avd'] == self.record['name']]
        return sum(load.process_seconds(p['pid']) for p in own_processes)

    def record_load_sample(self):
        """Measure load since the previous sample, append it to load-samples.jsonl and return it."""
        memory = load.host_memory()
        guest = load.guest_stats(self.emulator.invoke('-s', self.record['serial'], 'shell', 'cat',
                                                      '/proc/stat', '/proc/meminfo', timeout=15))
        processes = load.emulator_processes()
        process_cpu = self.owned_emulator_cpu_seconds(processes)
        cpu, idle, bits = load.host_cpu()
        now = time.monotonic()
        previous = self.previous
        interval = now - previous['time'] if previous else 0
        host_idle = load.cpu_idle(previous['cpu'], cpu, idle_index=idle, bits=bits) if previous else None
        guest_idle = load.cpu_idle(previous['guest'], guest['cpu'], idle_index=3) if previous else None
        cpu_delta = max(0, process_cpu - previous['process_cpu']) if previous else 0
        sample = dict(time=now, utc=datetime.now(timezone.utc).isoformat(), interval=interval,
            host_idle=host_idle, guest_idle=guest_idle,
            guest_iowait=load.cpu_idle(previous['guest'], guest['cpu'], idle_index=4) if previous else None,
            external_busy=load.normalized_external_busy(host_idle, cpu_delta, interval),
            host_available_bytes=memory['available_bytes'], guest_available_bytes=guest['available_bytes'],
            swapout_delta=max(0, memory['swapouts'] - previous['swapouts']) if previous else 0,
            owned_present=True, other_emulators=len({p['avd'] for p in processes if p['avd'] != self.record['name']}),
            emulator_pids=[p['pid'] for p in processes])
        self.previous = dict(time=now, cpu=cpu, guest=guest['cpu'], process_cpu=process_cpu,
                             swapouts=memory['swapouts'])
        self.samples.append(sample)
        self.stable = self.stable + 1 if load.eligible(sample) else 0
        with (self.output / 'load-samples.jsonl').open('a') as stream:
            stream.write(json.dumps(sample) + '\n')
        return sample

    def save_window_log(self):
        (self.output / 'load-windows.json').write_text(json.dumps(dict(grants=self.grants,
            decisions=self.decisions, policy=load.POLICY), indent=2))

    def __call__(self, phase, emulator, record, output):
        self.emulator, self.record, self.output = emulator, record, output
        if phase == 'ready':
            self.prepare_owned_emulator()
        elif phase == 'installed':
            self.write_app_json('notes-performance-config.json', dict(order=self.order))
        elif phase == 'poll':
            self.poll_window_protocol()
        elif phase == 'result':
            self.save_window_log()

    def prepare_owned_emulator(self):
        """Verify the lease, retain the APK and make the emulator offline with no animations."""
        if not self.record.get('token'):
            raise ValueError('Controlled benchmarks require an owned disposable emulator')
        self.emulator.verify(self.record)
        if self.apk is not None:
            self.retain_benchmark_apk()
        serial = self.record['serial']
        emulator = self.emulator
        emulator.invoke('-s', serial, 'shell', 'cmd', 'connectivity', 'airplane-mode', 'enable')
        if emulator.invoke('-s', serial, 'shell', 'cmd', 'connectivity', 'airplane-mode').strip() != 'enabled':
            raise RuntimeError('Owned benchmark emulator did not enter airplane mode')
        emulator.invoke('-s', serial, 'shell', 'svc', 'wifi', 'disable')
        emulator.invoke('-s', serial, 'shell', 'svc', 'data', 'disable')
        for key in ANIMATION_SCALES:
            emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'global', key, '0')
        (self.output / 'controlled-environment.json').write_text(json.dumps(dict(offline=True,
            animations=False, order=self.order), indent=2))

    def retain_benchmark_apk(self):
        """Keep one read-only APK copy for all runs and record its native class hashes."""
        retained = self.output.parent / 'notes-performance.apk'
        if not retained.exists():
            shutil.copyfile(self.apk, retained)
            retained.chmod(0o444)
        digest = file_sha256(self.apk)
        if file_sha256(retained) != digest:
            raise ValueError('Retained benchmark APK differs from the current build')
        classes = self.apk.parents[3] / 'intermediates/javac/debug/compileDebugJavaWithJavac/classes'
        native = {str(path.relative_to(classes)): file_sha256(path)
                  for pattern in NATIVE_CLASS_PATTERNS for path in classes.glob(pattern)}
        (self.output.parent / 'artifact.json').write_text(json.dumps(dict(apk=str(retained),
            sha256=digest, native_class_hashes=native, read_only=True), indent=2))

    def poll_window_protocol(self):
        """Sample load, then decide a finished window or grant a waiting one."""
        if self.previous is None or time.monotonic() - self.previous['time'] >= SAMPLE_INTERVAL:
            self.record_load_sample()
        request = self.read_app_json('notes-performance-progress.json')
        if not request or request.get('phase') != 'waiting':
            return
        nonce = request.get('nonce', '')
        if not re.fullmatch(r'[0-9a-f]{32}', nonce):
            raise ValueError('Unexpected performance window nonce')
        completed = self.read_app_json('notes-performance-window.json')
        if nonce in self.grants and nonce not in self.decisions and completed and completed.get('nonce') == nonce:
            self.decide_window(nonce, completed)
        elif nonce not in self.grants and self.stable >= STABLE_INTERVALS:
            self.grant_window(nonce, request)

    def decide_window(self, nonce, completed):
        """Judge the samples taken since the grant and tell the probe whether its window counts."""
        self.record_load_sample()
        samples = self.samples[self.grants[nonce]['sample_index']:]
        accepted, reason = load.window_verdict(samples)
        decision = dict(nonce=nonce, accepted=accepted, reason=reason, measurement=completed,
                        sample_end_index=len(self.samples))
        self.decisions[nonce] = decision
        self.write_app_json('notes-performance-decision-' + nonce + '.json', decision)
        self.stable = 0
        self.save_window_log()

    def grant_window(self, nonce, request):
        """Let the probe start a measurement window after enough stable samples."""
        grant = dict(nonce=nonce, eligible=True, label=request['label'], sample_index=len(self.samples),
                     stable_samples=self.samples[-STABLE_INTERVALS:])
        self.grants[nonce] = grant
        self.write_app_json('notes-performance-go-' + nonce + '.json', grant)
        self.save_window_log()


def compare_row_latencies(results):
    """Summarise paired first-draw medians per storage and cache state; raise if a target is missed."""
    summary = {}
    for storage in ('local', 'localcrypt'):
        for cold in (True, False):
            seconds = {variant: [row['first_draw_seconds'] for run in results for row in run['measurements']
                                 if row['storage'] == storage and row['cold'] == cold and row['variant'] == variant]
                       for variant in VARIANTS}
            assert len(seconds['legacy']) == len(seconds['recycled']) == len(results)
            assert all(math.isfinite(value) and value > 0 for group in seconds.values() for value in group)
            baseline, optimized = (statistics.median(seconds[variant]) for variant in VARIANTS)
            limit = 1.0 if cold else .5
            summary[storage + ('_cold' if cold else '_repeated')] = dict(samples=seconds,
                baseline_median=baseline, optimized_median=optimized,
                speedup=baseline / optimized, limit_seconds=limit)
            if max(seconds['recycled']) > limit or optimized > baseline / 4:
                raise AssertionError('Notes row performance target missed: ' + json.dumps(summary))
    return summary


def wait_for_emulator_isolation(timeout):
    """Wait until no other emulator runs, so no device outside this benchmark is touched."""
    deadline = time.monotonic() + timeout
    while load.emulator_processes():
        if time.monotonic() >= deadline:
            raise TimeoutError('No isolated Android emulator window became available; no other device was altered')
        print('Waiting for other emulator owners to finish before creating a disposable device', flush=True)
        time.sleep(30)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--isolation-timeout', type=int, default=1800)
    parser.add_argument('--source-revision', default='HEAD',
                        help='Committed source revision to freeze; working-tree changes are excluded.')
    args = parser.parse_args()
    if not 1 <= args.runs <= 6 or not 1 <= args.isolation_timeout <= 3600:
        parser.error('Use 1–6 runs and a bounded isolation timeout up to 3600 seconds')
    return args


def record_host_source_hashes(root, output):
    """Record working and committed hashes of the host drivers that run the benchmark."""
    host_sources = {}
    for name in HOST_SOURCES:
        committed = subprocess.check_output(['git', '-C', str(root), 'show', 'HEAD:' + name])
        host_sources[name] = dict(working_sha256=file_sha256(root / name),
                                  committed_sha256=hashlib.sha256(committed).hexdigest())
    (output / 'host-source-hashes.json').write_text(json.dumps(host_sources, indent=2))


def benchmark_environment(options, workspace):
    env = dict(os.environ, ANDROID_HOME=options['tools.android_sdk'], ANDROID_SDK_ROOT=options['tools.android_sdk'],
        JAVA_HOME=options['tools.java'], LOGISTICS_DEPLOY_WORKSPACE=str(workspace),
        XDG_CACHE_HOME=str(workspace / 'probe-tools'))
    env['PATH'] = str(go_bin()) + os.pathsep + env['PATH']
    return env


def stop_process_group(process):
    """Terminate, then kill, a process group started with ``start_new_session``."""
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def prepare_frozen_native_build(source, env, output):
    """Run the frozen snapshot's Android native preparation with a 600 second limit."""
    # Import build helpers from the frozen snapshot so their ROOT/default cwd
    # cannot accidentally read concurrent working-tree edits.
    build_env = dict(env, PYTHONPATH=os.pathsep.join((str(source / 'Python'), str(source))))
    with (output / 'android-native-build.log').open('w') as stream:
        build = subprocess.Popen([sys.executable, '-c',
            'from mobile_build.cloud_build import android; android()'],
            cwd=source, env=build_env, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True)
        try:
            code = build.wait(timeout=600)
        except subprocess.TimeoutExpired:
            stop_process_group(build)
            raise TimeoutError('Frozen Android native preparation exceeded 600 seconds') from None
        if code:
            raise RuntimeError('Frozen Android native preparation failed; see android-native-build.log')


def prepare_gradle_shell(root, source, workspace, env, output):
    """Copy the Android Gradle shell, configure it from the snapshot and add the row benchmark sources."""
    project = workspace / GRADLE_SHELL
    shutil.copytree(root / 'mobile_build' / GRADLE_SHELL, project,
                    ignore=shutil.ignore_patterns('build', '.gradle', '__pycache__'))
    # Configure the copied shell only after it exists.
    prepare_frozen_native_build(source, env, output)
    with (project / 'app/build.gradle').open('a') as stream:
        stream.write('\nandroid.sourceSets.main.java.srcDir(' + json.dumps(str(
            source / 'mobile_build/native_tests/android/notes_rows')) + ')\n')
    return project


def run_paired_benchmark(index, *, workspace, payload, output, env, options, source, project):
    """Run one benchmark on a fresh disposable emulator, alternating which variant goes first."""
    run_output = output / f'run-{index + 1}'
    run_output.mkdir()
    observer = LoadObserver(list(VARIANTS) if index % 2 == 0 else list(reversed(VARIANTS)),
        apk=project / DEBUG_APK)
    arguments = dict(bundle=BUNDLE, entry_point='tests.logisticsmobile.notes_rows_performance_probe',
        result_name='notes-rows-performance-result.json', reuse_project=True,
        observe=observer, probe_timeout=1800)
    if index == 0:
        result = run_android(workspace, payload, run_output, env, options, source_root=source, **arguments)
    else:
        result = exercise_android_app(project / DEBUG_APK, workspace, run_output, env, options, **arguments)
    verify_native_diagnostics(run_output / 'android-logcat.txt')
    assert json.loads((run_output / 'android-cleanup.json').read_text())['removed']
    assert all(observer.decisions[measurement['nonce']]['accepted'] for measurement in result['measurements'])
    return result


def identical_apk_sha256(output, runs):
    """Return the single APK hash every run installed."""
    apk_hashes = {json.loads((output / f'run-{index + 1}/android-apk.json').read_text())['sha256']
                  for index in range(runs)}
    assert len(apk_hashes) == 1, 'Paired devices did not execute identical APK bytes'
    return next(iter(apk_hashes))


def benchmark_frozen_source(args, root, commit, output, options, workspace):
    """Build ``commit`` once, run the paired benchmarks and write summary.json."""
    source = workspace / 'source'
    materialize(root, source, commit)
    payload = workspace / 'payload'
    manifest = stage(source, payload)
    (output / 'source.json').write_text(json.dumps(manifest, indent=2))
    env = benchmark_environment(options, workspace)
    os.environ.update(env)
    project = prepare_gradle_shell(root, source, workspace, env, output)
    results = []
    for index in range(args.runs):
        wait_for_emulator_isolation(args.isolation_timeout)
        results.append(run_paired_benchmark(index, workspace=workspace, payload=payload, output=output,
                                            env=env, options=options, source=source, project=project))
        print('Controlled Notes row run completed: ' + str(index + 1), flush=True)
    apk_sha256 = identical_apk_sha256(output, args.runs)
    summary = compare_row_latencies(results)
    (output / 'summary.json').write_text(json.dumps(dict(success=True, source=manifest,
        runs=args.runs, apk_sha256=apk_sha256, comparison=summary), indent=2))
    remove_tree(payload, ownership_files=())


def main():
    args = parse_arguments()
    root = Path(__file__).resolve().parents[3]
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify',
                                     args.source_revision + '^{commit}'], text=True).strip()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    record_host_source_hashes(root, output)
    options, _ = manager_settings.settings(root / 'mobile_build')
    workspace = None
    try:
        with workspace_lock(config_directory() / 'locks/android-performance.lock', timeout=3600):
            wait_for_emulator_isolation(args.isolation_timeout)
            with scratch(root) as workspace:
                benchmark_frozen_source(args, root, commit, output, options, workspace)
    finally:
        (output / 'workspace-cleanup.json').write_text(json.dumps(dict(workspace=str(workspace),
            removed=workspace is not None and not workspace.exists())))


if __name__ == '__main__':
    main()
