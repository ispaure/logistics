"""Run a shared-runner probe from freshly staged current sources on a leased simulator or emulator."""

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

from logistics_build.locations import go_bin
from logistics_build.build_retention import scratch
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage
from mobile_build.validation.probe_runner import REPO
from mobile_build.validation.probe_runner.android import run_android
from mobile_build.validation.probe_runner.ios import run_ios


def probe_argument_parser(description, *, retain_on_failure_option=False):
    """Return the shared ``PLATFORM --output ...`` parser, optionally with ``--retain-on-failure``."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('platform', choices=('ios', 'android'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--android-image', help='Explicit installed system-image identifier; uses the manager profile by default.')
    parser.add_argument('--ios-app', type=Path, help='Reuse an exact-native-source managed shell; restage current Python and tests.')
    if retain_on_failure_option:
        parser.add_argument('--retain-on-failure', action='store_true', help='Pin the owned build for diagnosis; remove the pin and workspace after retrying.')
    parser.add_argument('--family', choices=('iPhone', 'iPad'), default='iPhone')
    return parser


def manager_toolchain(android_image=None):
    """Return the manager options and an environment with its Xcode, Android SDK, Java and Go tools.

    The environment is also applied to this process, which the deployment helpers read.
    """
    options, _ = manager_settings.settings(REPO / 'mobile_build')
    if android_image:
        options['android.image'] = android_image
    env = dict(os.environ, DEVELOPER_DIR=options['tools.xcode'], ANDROID_HOME=options['tools.android_sdk'],
               ANDROID_SDK_ROOT=options['tools.android_sdk'], JAVA_HOME=options['tools.java'])
    env['PATH'] = str(go_bin()) + os.pathsep + env['PATH']
    os.environ.update(env)
    return options, env


def use_scratch_storage(env, workspace):
    """Point the deployment workspace and commonUtils storage at ``workspace``, here and in ``env``."""
    os.environ['LOGISTICS_DEPLOY_WORKSPACE'] = env['LOGISTICS_DEPLOY_WORKSPACE'] = str(workspace)
    os.environ['COMMONUTILS_STORAGE_ROOT'] = env['COMMONUTILS_STORAGE_ROOT'] = str(workspace / 'storage')


def run_staged_probe(args, *, bundle, entry_point, result_name, retain_on_failure=False):
    """Stage current sources in owned scratch and run the probe on the chosen platform.

    ``args`` comes from :func:`probe_argument_parser`. With ``retain_on_failure``, a
    failed run pins the scratch workspace and records where it is.
    """
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    options, env = manager_toolchain(args.android_image)
    with scratch(REPO) as workspace:
        use_scratch_storage(env, workspace)
        env['XDG_CACHE_HOME'] = str(workspace / 'probe-tools')
        shutil.copyfile(REPO / 'mobile_build/pyproject.toml', workspace / 'pyproject.toml')
        payload = workspace / 'payload'
        (output / 'source.json').write_text(json.dumps(stage(REPO, payload, allow_dirty=True), indent=2))
        profile = dict(bundle=bundle, entry_point=entry_point, result_name=result_name)
        try:
            if args.platform == 'ios':
                run_ios(workspace, payload, output, env, family=args.family, source_app=args.ios_app, **profile)
            else:
                run_android(workspace, payload, output, env, options, **profile)
        except BaseException:
            if retain_on_failure:
                (workspace / '.keep').touch()
                (output / 'retained-build.json').write_text(json.dumps(dict(workspace=str(workspace))))
            raise
