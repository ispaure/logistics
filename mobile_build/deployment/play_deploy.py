"""Build a signed Android release bundle for Google Play testing, alongside Firebase.

Build Deployment Manager's "Prepare Google Play" and "Reviewed Google Play
workflow" run this with --build-only and upload the reviewed bundle through
logistics_build.distribute_prepared. When a journey also sends to Firebase,
--from-firebase packages the bundle from that same build: same version code,
no second compile. For diagnostics from the root:

    PYTHONPATH=Python mobile_build/.venv/bin/python -m mobile_build.deployment.play_deploy --check
    PYTHONPATH=Python mobile_build/.venv/bin/python -m mobile_build.deployment.play_deploy --build-only

Play Console must receive an app's first bundle by hand. The upload key and the
service account key live outside this repository, under the manager's
credentials folder. Version codes come from the same counter as Firebase builds,
so the two never reuse a number.
"""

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
import subprocess
import sys
import tomllib

from commonUtils.runtime.streams import file_sha256

from . import android_deploy as android
from .firebase_deploy import PRIVATE, ROOT, reserve_build
from .play_client import google_play


def destination():
    """The reviewed Play destination: package and track after settings overrides."""
    from .manager_settings import distribution
    config = json.loads((ROOT / 'play-distribution.json').read_text())
    values = distribution(ROOT, 'google_play', dict(config, release_notes=''))
    if values['package_name'] != android.BUNDLE:
        raise ValueError('Google Play package does not match the Android build.')
    return {'package_name': values['package_name'], 'track': values['track']}, values['release_notes']


def service_account():
    from .manager_settings import authentication_references
    reference = authentication_references(ROOT).get('auth.google_play_reference')
    play = google_play()
    return play.load_service_account(reference or play.SERVICE_ACCOUNT)


def check():
    play = google_play()
    target, _ = destination()
    tracks = play.PlayClient(service_account(), target['package_name']).tracks()
    print('Verified Google Play API access for ' + target['package_name'] + '; tracks: '
          + ', '.join(track['track'] for track in tracks), flush=True)


def gradle_version(output, number, version):
    # Use a Gradle init script so device/debug configuration is never rewritten.
    init = output / 'version.gradle'
    init.write_text('gradle.beforeProject { p ->\n'
                    '  p.pluginManager.withPlugin("com.android.application") {\n'
                    '    p.androidComponents.finalizeDsl { dsl ->\n'
                    f'      dsl.defaultConfig.versionCode = {number}\n'
                    f'      dsl.defaultConfig.versionName = {json.dumps(version)}\n'
                    '    }\n  }\n}\n')
    return init


def package(env, output, number, version, source, target, configured_notes, *, clean):
    """Bundle the generated project, sign it with the upload key and record the prepared artifact."""
    with (output / 'build.log').open('a') as log:
        subprocess.run([str(android.PROJECT / 'gradlew'), '--no-daemon', '-I', str(gradle_version(output, number, version)),
                        *(('clean',) if clean else ()), ':app:bundleRelease'], cwd=android.PROJECT,
                       env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    unsigned = android.PROJECT / 'app/build/outputs/bundle/release/app-release.aab'
    bundle = output / 'Logistics-play.aab'
    google_play().sign(target['package_name'], unsigned, bundle, java=env['JAVA_HOME'])
    notes = output / 'release-notes.txt'
    notes.write_text(f'Logistics Android beta {version}, build {number}.\n' + configured_notes + '\n')
    if os.environ.get('LOGISTICS_MANAGER_ARTIFACT_REPORT'):
        from .manager_settings import record_prepared_artifact
        record_prepared_artifact(dict(provider='Google Play', bundle_id=android.BUNDLE, version=version,
            build=number, source=source, aab=str(bundle), aab_sha256=file_sha256(bundle), destination=target))
    return bundle


def from_firebase(report):
    """Package the bundle from the Firebase preparation that just built this source."""
    prepared = json.loads(Path(report).read_text())
    if prepared.get('provider') != 'Firebase' or prepared.get('bundle_id') != android.BUNDLE:
        raise ValueError('Expected the verified Firebase preparation of this Android app.')
    source = json.loads((ROOT / 'payload/source.json').read_text())
    if prepared['source'] != source:
        raise ValueError('The Firebase build is from different source; build the bundle on its own.')
    target, configured_notes = destination()
    env, _ = android.tools_environment(android.deployment_environment())
    if not env.get('JAVA_HOME'):
        raise ValueError('Set JAVA_HOME to the JDK used by Briefcase.')
    number, version = int(prepared['build']), prepared['version']
    output = ROOT / 'build/play' / str(number)
    from build_manager.retention import lease
    with lease(output):
        # The Firebase step compiled this generated project; only the bundle packaging runs here.
        return package(env, output, number, version, source, target, configured_notes, clean=False), number


def build(version_code=None):
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text())['tool']['briefcase']
    if config['bundle'] + '.logisticsmobile' != android.BUNDLE:
        raise ValueError('Android bundle identity changed.')
    target, configured_notes = destination()
    env = android.deployment_environment()
    android.refresh_sources(env)
    env, _ = android.tools_environment(env)
    if not env.get('JAVA_HOME'):
        raise ValueError('Set JAVA_HOME to the JDK used by Briefcase.')
    number = reserve_build(version_code)
    output = ROOT / 'build/play' / str(number)
    from build_manager.retention import lease
    with lease(output):
        android.run([sys.executable, 'cloud_build.py', 'android'], env, log=output / 'bridge.log')
        source = json.loads((ROOT / 'payload/source.json').read_text())
        bundle = package(env, output, number, config['version'], source, target, configured_notes, clean=True)
        return bundle, number


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='Verify Play API access without building')
    parser.add_argument('--build-only', action='store_true', help='Build and sign without uploading')
    parser.add_argument('--version-code', help='Explicit unused increasing Android version code')
    parser.add_argument('--from-firebase', type=Path, help='Package from this Firebase preparation report instead of building')
    args = parser.parse_args()
    if not (args.check or args.build_only):
        parser.error('Choose --check or --build-only; uploads run through the reviewed manager workflow.')
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    try:
        if args.check:
            check()
            return
        from build_manager.locking import workspace_lock
        with workspace_lock(PRIVATE / 'deploy.lock'):
            bundle, number = from_firebase(args.from_firebase) if args.from_firebase else build(args.version_code)
        print(f'\nSigned bundle {number}: {bundle}', flush=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print('Google Play preparation stopped: ' + str(error), file=sys.stderr)
        print('Build logs: mobile_build/build/play/<build>/.', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
