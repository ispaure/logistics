"""Build a signed Android beta and distribute it to a verified Firebase group."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import tomllib
from urllib.request import urlopen

from commonUtils.runtime.streams import file_sha256

from build_manager.firebase import FirebaseCLI, FirebaseError
from logistics_build import locations

from . import android_deploy as android
from .deployment_confirmation import gui_input

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / '.android-beta'


def private_json(path, value):
    with open(path, 'w', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        json.dump(value, stream, indent=2)
    path.chmod(0o600)


def firebase_cli():
    local = locations.firebase_cli()
    local.parent.mkdir(parents=True, exist_ok=True)
    if local.is_file():
        return str(local)
    installed = shutil.which('firebase')
    if installed:
        return installed
    if sys.platform != 'darwin':
        raise ValueError('Install the Firebase CLI first: https://firebase.google.com/docs/cli')
    print('Downloading the official standalone Firebase CLI (no Node.js required)…', flush=True)
    local.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=local.parent) as temporary:
        download = Path(temporary) / 'firebase'
        with urlopen('https://firebase.tools/bin/macos/latest', timeout=120) as response, download.open('wb') as output:
            shutil.copyfileobj(response, output)
        download.chmod(0o755)
        subprocess.run([str(download), '--version'], check=True, cwd=locations.tools_directory())
        download.replace(local)
    return str(local)


def firebase_json(cli, *args):
    try:
        return FirebaseCLI(cli, locations.tools_directory()).query(*args)
    except FirebaseError:
        raise ValueError('Firebase access failed. Run mobile_build/.venv/bin/python -m mobile_build.deployment.firebase_deploy --login '
                         'and use the Google account that owns the Firebase project. '
                         'Also check App Distribution is enabled in the console.') from None


def resolve_group(groups, requested):
    matches = [g for g in groups if requested.casefold() in
               (g['name'].rsplit('/', 1)[-1].casefold(), g.get('displayName', '').casefold())]
    if len(matches) != 1:
        raise ValueError('Cannot uniquely find group ' + requested + '. Available groups: ' +
                         ', '.join(g.get('displayName', g['name']) for g in groups))
    return matches[0]['name'].rsplit('/', 1)[-1]


def preflight_destination():
    config = json.loads((ROOT / 'firebase-distribution.json').read_text())
    from .manager_settings import distribution
    config = distribution(ROOT, 'firebase', config)
    if (re.fullmatch(r'1:\d+:android:[a-f0-9]+', config['app_id']) is None
            or config['bundle_id'] != android.BUNDLE):
        raise ValueError('Invalid Firebase app/package configuration.')
    return config


def preflight(cli, *, login=False, allow_login=True):
    config = preflight_destination()
    project_number = config['app_id'].split(':')[1]
    if login:
        FirebaseCLI(cli, locations.tools_directory()).login(reauth=True)
    else:
        accounts = firebase_json(cli, 'login:list')
        if not accounts:
            if not allow_login:
                raise ValueError('Firebase sign-in is needed. Run mobile_build/.venv/bin/python -m mobile_build.deployment.firebase_deploy --login once, then retry.')
            print('Sign in with the Google account that owns your Firebase project.', flush=True)
            FirebaseCLI(cli, locations.tools_directory()).login()
    projects = firebase_json(cli, 'projects:list')
    project = next((p['projectId'] for p in projects if str(p['projectNumber']) == project_number), None)
    if not project:
        raise ValueError('This Google account cannot access the configured Firebase project.')
    apps = firebase_json(cli, 'apps:list', 'ANDROID', '--project', project)
    app = next((a for a in apps if a['appId'] == config['app_id']), None)
    if not app or app.get('packageName') != android.BUNDLE:
        raise ValueError('Firebase app does not have package ' + android.BUNDLE + '. Check Project settings → Your apps.')
    groups = firebase_json(cli, 'appdistribution:groups:list', '--project', project)['groups']
    alias = resolve_group(groups, config['group'])
    print('Verified Firebase app and tester group: ' + alias, flush=True)
    return config, alias


def signing(env):
    key = PRIVATE / 'signing.p12'
    record = PRIVATE / 'signing.json'
    if record.exists():
        saved = json.loads(record.read_text())
        if not key.is_file():
            raise ValueError('Android beta signing key is missing. Restore .android-beta from backup; do not replace it.')
        return key, saved['password']
    if key.exists() or (ROOT / 'build/firebase').exists():
        raise ValueError('Signing record is missing. Restore .android-beta from backup before continuing.')
    password = secrets.token_urlsafe(32)
    # Persist before generating so interruption cannot silently replace an existing key.
    private_json(record, dict(password=password))
    key_env = dict(env, LOGISTICS_BETA_STORE_PASSWORD=password)
    subprocess.run([str(Path(env['JAVA_HOME']) / 'bin/keytool'), '-genkeypair', '-noprompt',
                    '-keystore', str(key), '-storetype', 'PKCS12', '-alias', 'logistics-beta',
                    '-storepass:env', 'LOGISTICS_BETA_STORE_PASSWORD', '-keyalg', 'RSA',
                    '-keysize', '3072', '-validity', '10000', '-dname', 'CN=Logistics Android Beta'],
                   env=key_env, check=True)
    key.chmod(0o600)
    print('Created private signing key. Back up mobile_build/.android-beta securely.', flush=True)
    return key, password


def reserve_build(override=None):
    from build_manager.locking import workspace_lock
    with workspace_lock(PRIVATE / 'build-counter.lock'):
        return _reserve_build(override)


def _allocation_inputs(root, private):
    """Keep Android history/date policy outside the generic number allocator."""
    record = private / 'build.json'
    previous = json.loads(record.read_text())['last_build'] if record.exists() else 0
    # Firebase and Google Play share one counter; standalone Play builds land in build/play.
    existing = [previous, *(int(p.name) for provider in ('firebase', 'play')
                            for p in (root / 'build' / provider).glob('*') if p.name.isdigit())]
    local = root / '.tools/android-deployment-build.json'
    if local.exists():
        existing.append(int(json.loads(local.read_text())['last_build']))
    history = Path(os.environ.get('LOGISTICS_BUILD_HISTORY', root / 'build'))
    existing.extend(int(p.name) for provider in ('firebase', 'play')
                    for p in (history / provider).glob('*') if p.name.isdigit())
    return dict(existing=existing, minimum=int(datetime.now(timezone.utc).strftime('%Y%m%d')) * 10 + 1)


def next_build(root=None, private=None):
    from build_manager.versions import next_number
    root = Path(root) if root is not None else ROOT
    private = Path(private) if private is not None else PRIVATE
    return next_number(private / 'build-manager-counter.json', **_allocation_inputs(root, private))


def _reserve_build(override=None):
    from build_manager.versions import reserve_number
    counter = PRIVATE / 'build-manager-counter.json'
    number = reserve_number(counter, **_allocation_inputs(ROOT, PRIVATE), maximum=2100000000, override=override)
    counter.chmod(0o600)
    # Older deployers still read/write last_build. Keep their record and lock;
    # the allocator ledger prevents reuse if mirroring is interrupted. Replacing
    # atomically also leaves the previous compatibility record intact on failure.
    with tempfile.TemporaryDirectory(prefix='.build-counter-', dir=PRIVATE) as temporary:
        record = Path(temporary) / 'build.json'
        private_json(record, dict(last_build=number))
        record.replace(PRIVATE / 'build.json')
    return number


def build(version_code=None):
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text())['tool']['briefcase']
    if config['bundle'] + '.logisticsmobile' != android.BUNDLE:
        raise ValueError('Android bundle identity changed.')
    env = android.deployment_environment()
    android.refresh_sources(env)
    env, _ = android.tools_environment(env)
    if not env.get('JAVA_HOME'):
        raise ValueError('Set JAVA_HOME to the JDK used by Briefcase.')
    key, password = signing(env)
    number = reserve_build(version_code)
    output = ROOT / 'build/firebase' / str(number)
    from build_manager.retention import lease
    from logistics_build.build_retention import clean_builds
    clean_builds(ROOT)
    with lease(output):
        android.run([sys.executable, 'cloud_build.py', 'android'], env,
                    log=output / 'bridge.log')
        # Use a Gradle init script so device/debug configuration is never rewritten.
        init = output / 'version.gradle'
        init.write_text('gradle.beforeProject { p ->\n'
                        '  p.pluginManager.withPlugin("com.android.application") {\n'
                        '    p.androidComponents.finalizeDsl { dsl ->\n'
                        f'      dsl.defaultConfig.versionCode = {number}\n'
                        f'      dsl.defaultConfig.versionName = {json.dumps(config["version"])}\n'
                        '    }\n  }\n}\n')
        with (output / 'build.log').open('w') as log:
            subprocess.run([str(android.PROJECT / 'gradlew'), '--no-daemon', '-I', str(init),
                            'clean', ':app:assembleRelease'], cwd=android.PROJECT,
                           env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        sdk = Path(env['ANDROID_HOME'])
        candidates = [p for p in (sdk / 'build-tools').iterdir()
                      if re.fullmatch(r'\d+(\.\d+)+', p.name) and (p / 'apksigner').is_file()]
        tools = max(candidates, key=lambda p: tuple(map(int, p.name.split('.'))))
        unsigned = android.PROJECT / 'app/build/outputs/apk/release/app-release-unsigned.apk'
        apk = output / 'Logistics-android-beta.apk'
        key_env = dict(env, LOGISTICS_BETA_STORE_PASSWORD=password)
        with tempfile.TemporaryDirectory(prefix='.signing-', dir=output) as staging:
            aligned = Path(staging) / 'aligned.apk'
            subprocess.run([str(tools / 'zipalign'), '-f', '-p', '4', str(unsigned), str(aligned)], check=True, env=env)
            subprocess.run([str(tools / 'apksigner'), 'sign', '--ks', str(key),
                            '--ks-key-alias', 'logistics-beta', '--ks-pass', 'env:LOGISTICS_BETA_STORE_PASSWORD',
                            '--out', str(apk), str(aligned)], env=key_env, check=True)
        subprocess.run([str(tools / 'apksigner'), 'verify', '--verbose', str(apk)], env=env, check=True)
        metadata = subprocess.check_output([str(tools / 'aapt'), 'dump', 'badging', str(apk)], env=env, text=True)
        package = metadata.splitlines()[0]
        if (f"name='{android.BUNDLE}'" not in package or f"versionCode='{number}'" not in package
                or f"versionName='{config['version']}'" not in package):
            raise ValueError('Built APK identity/version verification failed.')
        if os.environ.get('LOGISTICS_MANAGER_ARTIFACT_REPORT'):
            from .manager_settings import record_prepared_artifact
            source = json.loads((ROOT / 'payload/source.json').read_text())
            record_prepared_artifact(dict(provider='Firebase', bundle_id=android.BUNDLE,
                version=config['version'], build=number, source=source, apk=str(apk),
                apk_sha256=file_sha256(apk),
                destination=preflight_destination(),
                certificate=android.apk_certificate(apk, tools, env)))
        notes = output / 'release-notes.txt'
        from .manager_settings import distribution
        configured_notes = distribution(ROOT, 'firebase', {'release_notes': ''})['release_notes']
        notes.write_text(f'Logistics Android beta {config["version"]}, build {number}.\n'
                         'Built from the selected source; consult the verified source manifest for exact identity.\n'
                         + configured_notes + '\n')
        return apk, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--login', action='store_true', help='Sign in and verify Firebase setup only')
    parser.add_argument('--check', action='store_true', help='Verify Firebase app/group without building')
    parser.add_argument('--build-only', action='store_true', help='Build/sign without uploading')
    parser.add_argument('--gui', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--version-code', help='Explicit unused increasing Android version code')
    args = parser.parse_args()
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    PRIVATE.chmod(0o700)
    try:
        from build_manager.locking import workspace_lock
        with workspace_lock(PRIVATE / 'deploy.lock'):
            if args.build_only and not (args.login or args.check):
                preflight_destination()
            else:
                cli = firebase_cli()
                config, group = preflight(cli, login=args.login, allow_login=not args.gui)
                if args.login or args.check:
                    return
            apk, notes = build(args.version_code) if args.version_code else build()
            print('\nVerified APK: ' + str(apk), flush=True)
            if args.build_only:
                return
            if args.gui:
                ask = gui_input
            else:
                ask = input
            answer = ask('Upload this build to Firebase and notify ' + group + '? [y/N] ')
            if answer.strip().lower() not in ('y', 'yes'):
                print('Build saved. Nothing uploaded.')
                return
            FirebaseCLI(cli, locations.tools_directory()).distribute(apk, app_id=config['app_id'],
                group=group, release_notes=notes)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, EOFError) as error:
        print('Android beta stopped: ' + str(error), file=sys.stderr)
        print('Build logs: mobile_build/build/firebase/<build>/. No app is uninstalled.', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
