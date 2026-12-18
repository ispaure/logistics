"""Build and run one focused document, notebook or reader probe with owned disposable devices."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

from logistics_build.build_retention import scratch
from logistics_build.locations import go_bin
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage

from . import REPO
from .android import run_android
from .boox_sd import boox_sd_error_observer
from .comic_guidance import COMIC_SCOPES, validate_comic_scope
from .duoctl import download_reviewed_duoctl
from .ios import run_ios
from .probes import DOWNLOAD_RECOVERY_PROBE, PROBE_NAMES, Probe, entry_point, probe_for

# Probes that need a disposable device: an explicit --device is refused.
_DISPOSABLE_DEVICE_PROBES = ('unified-progress', 'unified-progress-video', 'video-chapters')
_FEEDBACK_PROBES = ('comic-guidance', 'mobile-feedback', 'reader-appearance', 'hardware-input')


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('ios', 'android'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-root', type=Path, default=REPO,
                        help='Validate a manager-owned source snapshot using this checkout’s native templates.')
    parser.add_argument('--probe', choices=PROBE_NAMES, default='storage')
    parser.add_argument('--retain-build', action='store_true',
                        help='Pin this managed QA build for reruns; caller must remove the pin and workspace afterward.')
    parser.add_argument('--device', help='Explicit connected Android serial; QA app is removed afterward')
    parser.add_argument('--sd-recovery', action='store_true', help='Verify safe SD replacement and restart recovery.')
    parser.add_argument('--android-gpu', choices=('host', 'swiftshader'), default='swiftshader',
                        help='GPU renderer for a disposable Android emulator')
    parser.add_argument('--family', choices=('iPhone', 'iPhone 17e', 'iPad', 'iPhone Duo', 'all'), default='iPhone')
    parser.add_argument('--ios-runtime',
                        help='Explicit installed CoreSimulator runtime identifier for a disposable iOS probe.')
    parser.add_argument('--external-subtitle-only', action='store_true',
                        help='With iOS unified-progress, run only the external subtitle restart case.')
    parser.add_argument('--ios-app', type=Path,
                        help='Reuse a managed simulator shell only when native video source bytes match')
    parser.add_argument('--pose', choices=('closed', 'open', 'partial'), help='Explicit Duo simulator posture')
    parser.add_argument('--duoctl', type=Path, help='Reviewed external simulator-only Duo pose helper')
    parser.add_argument('--increase-contrast', action='store_true')
    parser.add_argument('--android-tablet', action='store_true',
                        help='Use a tablet viewport on the disposable Android emulator.')
    parser.add_argument('--comic-scope', choices=COMIC_SCOPES,
                        help='Run one comic-guidance acceptance scope (default: matrix).')
    return parser


def _comic_scope_error(args):
    try:
        validate_comic_scope(entry_point(args.probe.replace('-', '_') + '_probe'), args.comic_scope,
                             platform=args.platform, family=args.family, pose=args.pose)
    except ValueError as error:
        return str(error)
    return None


def usage_error(args):
    """The first reason these arguments cannot run, or None; checked before anything is staged."""
    ios, android, device = args.platform == 'ios', args.platform == 'android', args.device
    probe = args.probe
    if probe == 'rotation-crash' and not ios:
        return 'The rotation lifetime trace requires an owned iOS simulator.'
    comic_error = _comic_scope_error(args)
    if comic_error:
        return comic_error
    rules = (
        (args.external_subtitle_only and (not ios or probe != 'unified-progress'),
         '--external-subtitle-only requires the iOS unified-progress probe.'),
        (probe in _DISPOSABLE_DEVICE_PROBES and device, 'This probe requires a disposable device.'),
        (args.ios_runtime and not ios, '--ios-runtime requires iOS.'),
        (probe == 'download-recovery' and (not android or device),
         'Download recovery requires an owned disposable Android emulator.'),
        (probe == 'file-drag' and (not android or device),
         'Use an owned Android emulator for file-drag, or mobile_build.validation.documents.drag_ios on iOS.'),
        (probe == 'android-header' and not android, 'The android-header probe requires Android.'),
        (args.android_tablet and (not android or device), '--android-tablet requires the disposable Android emulator.'),
        (args.pose and (not ios or args.family != 'iPhone Duo'), '--pose requires an iOS iPhone Duo run'),
        (probe in _FEEDBACK_PROBES and device, 'Feedback acceptance uses disposable devices; omit --device.'),
        (device and probe == 'filename-search', 'Filename search acceptance requires a disposable emulator.'),
        (device and not android, '--device requires Android.'),
        (args.android_gpu == 'host' and (not android or device),
         '--android-gpu host requires a disposable Android emulator.'),
        (probe == 'notebook-rapid-ink' and device, 'Rapid ink acceptance uses a disposable target.'),
        (probe == 'notebook-input' and not android, 'The notebook-input native probe requires Android.'),
        (probe in ('notebook-soak', 'notebook-load') and (not android or not device),
         'The notebook soak/load probe requires an explicit physical Android --device.'),
        (probe == 'recent-deletion' and not android, 'The recent-deletion native probe requires Android.'),
        (probe in ('boox-raw-ink', 'boox-preview') and (not android or not device),
         'The raw ink probe requires an explicit physical Android --device.'),
        (probe == 'boox-sd-write' and (not android or not device),
         'The SD write probe requires an explicit physical Android --device.'),
        (args.sd_recovery and probe != 'boox-sd-write', '--sd-recovery requires the boox-sd-write probe.'),
        (probe == 'markdown-typography' and not ios,
         'The Markdown typography probe measures UIKit fonts and requires iOS.'),
        (probe == 'file-transfer' and not ios,
         'The file-transfer probe measures the shared UIKit idle policy and requires iOS.'),
    )
    return next((message for failed, message in rules if failed), None)


def tool_environment(options, *, external_subtitle_only):
    """The process environment for Xcode, the Android SDK, Java and Go, without stale progress scopes."""
    env = dict(os.environ, DEVELOPER_DIR=options['tools.xcode'], ANDROID_HOME=options['tools.android_sdk'],
               ANDROID_SDK_ROOT=options['tools.android_sdk'], JAVA_HOME=options['tools.java'])
    env['PATH'] = os.pathsep.join((str(Path(sys.executable).parent), str(go_bin()), env['PATH']))
    env.pop('SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE', None)
    if external_subtitle_only:
        env['SIMCTL_CHILD_LOGISTICS_PROGRESS_CASE'] = 'external-subtitle'
    return env


def _use_workspace(workspace, env, args):
    """Point deployment helpers and tool caches at the leased scratch workspace."""
    if args.retain_build:
        (workspace / '.keep').touch()
        (args.output / 'retained-build.json').write_text(json.dumps(dict(workspace=str(workspace))))
    os.environ['LOGISTICS_DEPLOY_WORKSPACE'] = env['LOGISTICS_DEPLOY_WORKSPACE'] = str(workspace)
    if args.probe == 'comic-guidance':
        os.environ['COMMONUTILS_STORAGE_ROOT'] = env['COMMONUTILS_STORAGE_ROOT'] = str(workspace / 'storage')
    env['XDG_CACHE_HOME'] = str(workspace / 'probe-tools')
    os.environ['GOCACHE'] = env['GOCACHE'] = str(workspace / 'go-cache')


def _stage_payload(source_root, workspace, args):
    shutil.copyfile(source_root / 'mobile_build/pyproject.toml', workspace / 'pyproject.toml')
    payload = workspace / 'payload'
    # stage() verifies the manager fingerprint before and after a focused
    # development snapshot. Other out-of-tree probes retain their policy.
    captured_progress = (args.probe in ('unified-progress', 'unified-progress-video')
                         and (source_root / '.manager-source.json').is_file())
    manifest = stage(source_root, payload, allow_dirty=source_root == REPO or captured_progress)
    (args.output / 'source.json').write_text(json.dumps(manifest, indent=2))
    return payload


def _probe_extras(args):
    """Run options beyond bundle, entry point and result file that a probe needs."""
    if args.probe == 'comic-guidance':
        return dict(comic_scope=args.comic_scope or 'matrix')
    if args.probe == 'unified-progress-video' and args.platform == 'android':
        return dict(probe_timeout=480)
    if args.probe == 'boox-sd-write':
        return dict(observe=boox_sd_error_observer(recovery=args.sd_recovery), probe_timeout=420)
    return {}


def _run_android_probe(args, workspace, payload, env, options, source_root):
    common = dict(gpu=args.android_gpu, source_root=source_root)
    if args.probe == 'file-drag':
        from mobile_build.validation.documents.drag_android import BUNDLE as drag_bundle, observe_touch
        probe = Probe(entry_point('file_drag_gesture_probe'), 'file-drag-android-result.json', drag_bundle)
        run_android(workspace, payload, args.output, env, options, observe=observe_touch, probe_timeout=330,
                    **probe.run_options(**common))
    elif args.probe == 'download-recovery':
        from mobile_build.validation.documents.download_recovery_android import android_fixture
        with android_fixture(workspace, args.output) as observe:
            run_android(workspace, payload, args.output, env, options, observe=observe, probe_timeout=360,
                        **DOWNLOAD_RECOVERY_PROBE.run_options(**common))
    else:
        probe = probe_for(args.probe, 'android')
        run_android(workspace, payload, args.output, env, options, device=args.device, tablet=args.android_tablet,
                    **probe.run_options(**common, **_probe_extras(args)))


def main():
    parser = build_parser()
    args = parser.parse_args()
    error = usage_error(args)
    if error:
        parser.error(error)
    source_root = args.source_root.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    options, _ = manager_settings.settings(REPO / 'mobile_build')
    env = tool_environment(options, external_subtitle_only=args.external_subtitle_only)
    os.environ.update(env)
    with scratch(REPO) as workspace:
        _use_workspace(workspace, env, args)
        payload = _stage_payload(source_root, workspace, args)
        if args.platform == 'ios' and (args.family == 'all' or args.pose) and args.duoctl is None:
            args.duoctl = download_reviewed_duoctl(workspace, args.output)
            env['XDG_CACHE_HOME'] = str(workspace / 'duo-tool-cache')
        if args.platform == 'ios':
            probe = probe_for(args.probe, 'ios')
            run_ios(workspace, payload, args.output, env, family=args.family,
                    increase_contrast=args.increase_contrast, duoctl=args.duoctl, source_app=args.ios_app,
                    pose=args.pose, runtime_id=args.ios_runtime,
                    **probe.run_options(source_root=source_root, **_probe_extras(args)))
        else:
            _run_android_probe(args, workspace, payload, env, options, source_root)
    if not args.device:
        from logistics_build.standalone_evidence import register_mobile_probe
        register_mobile_probe(REPO, args.output, args.platform)
