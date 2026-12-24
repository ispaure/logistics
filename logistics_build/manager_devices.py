"""Project-owned saved recipients and exact-artifact, reviewed device installation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from dataclasses import replace
import hashlib
from ipaddress import IPv6Address
import json
import os
import plistlib
import re
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

from build_manager import Phase, Plan
from build_manager.profiles import save_json
from build_manager.run_fields import selection_ids
from commonUtils.runtime.streams import file_sha256
from logistics_build.locations import go_bin, release_wheels, snapshot_path

BUNDLE = 'io.github.ispaure.logisticsmobile'
RETRY_CONNECTION = 'BUILD_MANAGER_DEVICE_RETRY_CONNECTION'
# The Manager's resolved Apple development signing for this request (manager_bridge).
APPLE_SIGNING = 'LOGISTICS_APPLE_SIGNING'
SIGNING_SETTING = 'Build Manager › Project settings › Apple signing'
# Run choice retired with the Manager's signing helper. Saved presets may still carry it; it is ignored.
RETIRED_CHOICES = frozenset({'devices.ios_provisioning'})


def apple_signing():
    """The Manager's Apple signing for this request, or None outside the Manager."""
    value = os.environ.get(APPLE_SIGNING)
    if not value:
        return None
    data = json.loads(value)
    if not isinstance(data, dict) or data.get('bundle_id') != BUNDLE:
        raise ValueError("The Manager's Apple signing names another app.")
    return data


def ios_signing(config):
    """The Manager's Apple signing values a device build signs with, as its signing helper reads them.

    They come with the Manager's request, or outside a Manager run from the Manager's own
    settings. Problems the Manager reports stop the build, naming where to fix them. A team that
    differs from the one the installed app was signed with is refused: the app keeps its identity.
    """
    from build_manager.buildkit import signing as apple
    mapping = apple_signing()
    values = apple.values(mapping) if mapping is not None else apple.values()
    if values['problems']:
        raise ValueError('Apple signing (' + SIGNING_SETTING + '): ' + ' '.join(values['problems']))
    if not values['team']:
        raise ValueError('Enter the Apple development team in the ' + SIGNING_SETTING + '.')
    if values['bundle_id'] != BUNDLE:
        raise ValueError("The Manager's Apple signing names another app.")
    saved = config.get('team_id', '')
    if saved and saved != values['team']:
        raise ValueError("The Build Manager's Apple team differs from the team this app was installed with; "
                         'refusing to change the app identity.')
    return values


def recipe_signing(data):
    """The recipe's signing values; recipes from before the Manager's signing helper are refused."""
    values = data.get('apple')
    if not isinstance(values, dict) or values.get('bundle_id') != BUNDLE or not values.get('team'):
        raise ValueError("This device plan predates the Manager's signing helper; review a new plan.")
    return values


def development_export(values):
    """xcodebuild -exportArchive flags that let Xcode update profiles and register the selected devices."""
    return ['-allowProvisioningUpdates', '-allowProvisioningDeviceRegistration', *values['authentication']]


def verify_signed(app, values, targets, record=None):
    """The helper's check of the app and every nested bundle, beside Logistics' own validate_app.

    Xcode signs device builds automatically and may refresh a development profile while it builds
    or exports, so the helper accepts a profile the Manager had not resolved when it passes every
    other check: team, app ID, devices, certificate, entitlements and App Groups. Every bundle,
    framework and library must also be signed with the one Apple Development certificate the
    Manager signs with (the team's newest), so a build signed with an older one never installs.
    Returns a short summary; with ``record``, the whole report is saved there.
    """
    from build_manager.buildkit import signing as apple
    certificate = apple.identity(purpose='development', team=values['team'])[0]
    report = apple.verify(app, values, automatic=True, devices=[target['id'] for target in targets],
                          certificate=certificate)
    if record is not None:
        save_json(record, dict(report, certificate=certificate))
    problems = list(report['problems']) + ['Missing signed target ' + bundle for bundle in report['missing_targets']]
    if problems:
        raise ValueError('Signed iOS app does not match the Manager signing: ' + '; '.join(problems))
    return dict(certificate=certificate, bundles=[dict(bundle_id=row['bundle_id'], profile=row['profile'],
                                                       kind=row['kind']) for row in report['bundles']])


def read_json(path, default=None):
    path = Path(path)
    if not path.exists() and default is not None:
        return default
    if not path.is_file() or path.stat().st_size > 262144:
        raise ValueError('Device configuration is missing or too large: ' + str(path))
    return json.loads(path.read_text())


def android_signing_policy(value):
    if (not isinstance(value, dict) or set(value) != {'mode', 'certificate'}
            or not isinstance(value['mode'], str) or value['mode'] not in {'debug', 'beta'}
            or not isinstance(value['certificate'], str)
            or re.fullmatch(r'[0-9a-f]{64}', value['certificate']) is None):
        raise ValueError('Saved Android signing policy needs an existing mode and SHA-256 certificate.')
    return dict(value)


def save_android_signing(root, device, mode, certificate):
    """Persist explicit public identity metadata; never create or move a key."""
    policy = android_signing_policy(dict(mode=mode, certificate=certificate))
    update_saved_android(Path(root) / 'mobile_build/.tools/test-devices.json', device,
                         android_signing=policy)


def update_saved_android(path, device, **metadata):
    rows = read_json(path)
    if not isinstance(rows, list):
        raise ValueError('Saved device inventory must be a list.')
    selected = [row for row in rows if row.get('platform') == 'Android' and row.get('id') == device]
    if len(selected) != 1:
        raise ValueError('Choose one existing saved Android device.')
    if any(selected[0].get(key) != value for key, value in metadata.items()):
        selected[0].update(metadata)
        save_json(path, rows)


def validate_android_identity(data):
    certificate = data.get('identity', {}).get('certificate')
    for target in data['targets']:
        if 'android_signing' in target:
            policy = android_signing_policy(target['android_signing'])
            if certificate != policy['certificate']:
                raise ValueError('Prepared Android certificate differs from saved signing policy for ' + target['name'])


def saved_devices(root, only=None):
    """Read only local saved metadata. Never discover, connect, wake or pair devices."""
    mobile = Path(root) / 'mobile_build'
    rows = read_json(mobile / '.tools/test-devices.json', [])
    if not isinstance(rows, list):
        raise ValueError('Saved device inventory must be a list.')
    config = read_json(mobile / '.device.json', {}) if only != 'android' else {}
    if not isinstance(config, dict):raise ValueError('Saved iOS device configuration must be an object.')
    ios_ids = config.get('device_ids') or ([config['device_id']] if config.get('device_id') else [])
    selection_ids(json.dumps(ios_ids))
    result = {'android': {}, 'ios': {}}
    for row in rows:
        if not isinstance(row, dict):continue
        platform = {'Android': 'android', 'iOS': 'ios'}.get(row.get('platform'))
        if not platform or (platform == 'ios' and row.get('id') not in ios_ids):continue
        key = row.get('id'); selection_ids(json.dumps([key]))
        connection = row.get('connection', key)
        if platform == 'android':
            validate_android_serial(connection)
        else:
            selection_ids(json.dumps([connection]))
        result[platform][key] = dict(id=key, name=str(row.get('name') or key), connection=connection)
        if platform == 'android' and 'android_signing' in row:
            result[platform][key]['android_signing'] = android_signing_policy(row['android_signing'])
    for key in ios_ids:
        selection_ids(json.dumps([key]))
        result['ios'].setdefault(key, dict(id=key, name=key, connection=key))
    return result


def choices(root):
    return {'devices.' + platform: [dict(id=row['id'], label=row['name'] + ' · saved') for row in rows.values()]
            for platform, rows in saved_devices(root).items()}


def selected_devices(root, platform, overrides):
    ids = selection_ids(overrides.get('devices.' + platform, '[]'))
    if not ids:
        raise ValueError('Choose at least one ' + ('Android test device' if platform == 'android' else 'iPhone / iPad') + ' under Delivery → Mobile dev devices.')
    known = saved_devices(root, platform)[platform]
    targets = [dict(known.get(key, dict(id=key, name=key, connection=key))) for key in ids]
    if platform == 'android':
        connections = android_connections(overrides.get('devices.android_connections', '{}'))
        if set(connections) - set(ids):
            raise ValueError('Android connection overrides must name selected device IDs.')
        for target in targets:
            original = target['connection']
            target['connection'] = connections.get(target['id'], original)
            if original != target['connection']:
                target['fallback_connections'] = [original]
    return targets


def android_connections(value):
    """Validate explicit per-run transports; installation still checks hardware identity."""
    try:
        connections = json.loads(value)
    except (TypeError, ValueError) as error:
        raise ValueError('Android connections must be a JSON object of device ID to ADB serial.') from error
    if not isinstance(connections, dict):
        raise ValueError('Android connections must be a JSON object of device ID to ADB serial.')
    selection_ids(json.dumps(list(connections)))
    for serial in connections.values():
        validate_android_serial(serial)
    return connections


def validate_android_serial(serial):
    if isinstance(serial, str) and (match := re.fullmatch(r'\[([0-9a-fA-F:]+)\]:([0-9]{1,5})', serial)):
        IPv6Address(match[1])
        if 1 <= int(match[2]) <= 65535:
            return
    selection_ids(json.dumps([serial]))


def availability_policy(choice='bounded'):
    """A failed availability check never reports a successful installation."""
    if choice == 'bounded':
        return dict(timeout=90, retry_exit_codes=(), description='Try once for up to 90 seconds; unreachable recipients remain not installed.')
    if choice == 'wait':
        return dict(timeout=120, retry_exit_codes=(75,), retry_delay=30,
                    description='Wait until this saved recipient is reachable; unrelated deliveries continue.')
    raise ValueError('Choose Try once or Wait until reachable for device availability.')


def make_plan(project, platform, targets, context, revision, *, shared=None, retained_snapshot=None,
              skip_tests=False, _mixed_signing=False):
    from logistics_build.build_snapshots import materialize, PRIVATE_RUNTIME_NAMES
    source = context.source(project, revision)
    independent = shared is None and retained_snapshot is None and not _mixed_signing
    signing_mode = None
    if platform == 'android':
        if not targets:
            raise ValueError('Choose at least one saved Android recipient.')
        fallback = 'beta' if shared is not None else source.get('run_overrides', {}).get('devices.android_signing', 'debug')
        groups = {}
        for target in targets:
            policy = android_signing_policy(target['android_signing']) if 'android_signing' in target else None
            mode = policy['mode'] if policy else fallback
            if mode not in {'debug', 'beta'}:
                raise ValueError('Unknown Android device signing mode.')
            groups.setdefault(mode, []).append(target)
        if len(groups) > 1:
            plans = []
            for mode, recipients in groups.items():
                plan = make_plan(project, platform, recipients, context, revision, shared=shared,
                                 retained_snapshot=retained_snapshot, skip_tests=skip_tests, _mixed_signing=True)
                names = {phase.id: 'signing-' + mode + '.' + phase.id for phase in plan.phases}
                plans.append(replace(plan, phases=tuple(replace(phase, id=names[phase.id],
                    dependencies=tuple(names[dep] for dep in phase.dependencies)) for phase in plan.phases)))
            locks = dict.fromkeys(lock for plan in plans for lock in plan.resource_locks)
            # The executor locks the primary workspace itself. Enclosing
            # journeys add that lock when they adopt this plan as a branch.
            locks.update(dict.fromkeys(str(Path(plan.workspace) / 'operation.lock') for plan in plans[1:]))
            return replace(plans[0], phases=tuple(phase for plan in plans for phase in plan.phases),
                resource_locks=tuple(locks))
        signing_mode = next(iter(groups))
        # A saved Debug recipient cannot consume the Beta-signed Firebase APK.
        # Prepare its own development package; never silently replace a key.
        if signing_mode == 'debug':
            shared = None
    from build_manager.retention import linked
    from logistics_build.device_workspace_paths import DEVICE_WORKSPACES
    # Every new recipe uses tmp/build; the legacy root is only read and retired.
    parent = project.root / DEVICE_WORKSPACES / platform
    if any(linked(part) for part in (parent, *parent.parents)):
        raise ValueError('Device workspaces require an unlinked build directory.')
    snapshot = snapshot_path(project.root, source['fingerprint'])
    if retained_snapshot is None:
        materialize(project.root, snapshot, revision, expected=source)
        for name in PRIVATE_RUNTIME_NAMES:
            original, link = project.mobile / name, snapshot / 'mobile_build' / name
            if original.exists() and not link.exists():
                link.symlink_to(original, target_is_directory=original.is_dir())
    else:
        if Path(retained_snapshot).resolve() != snapshot.resolve():
            raise ValueError('Retained source must be the project-owned captured snapshot.')
        # Planning-only import: copied runners remain compatible with captured
        # older source that does not contain this new project adapter module.
        from logistics_build.retained_devices import verify_snapshot
        verify_snapshot(snapshot, source)
    options = source['effective_settings']['values']
    workspace = parent / uuid4().hex
    workspace.mkdir(parents=True, exist_ok=True)
    recipe = dict(schema=1, platform=platform, source=source, root=str(snapshot), workspace=str(workspace), targets=targets)
    if platform == 'android':
        recipe['device_catalog'] = str(project.mobile / '.tools/test-devices.json')
    if skip_tests:
        recipe['skip_tests'] = True
    if signing_mode is not None:
        recipe['android_signing_mode'] = signing_mode
    if shared is not None:
        recipe['shared_report'] = shared.artifacts[0]
    if platform == 'ios':
        config = project.mobile / '.device.json'
        data = read_json(config)
        if data.get('bundle_id') != BUNDLE:
            raise ValueError('Saved iOS device configuration names another app.')
        # The config file stays the reviewed recipient list and signing baseline.
        recipe.update(config=str(config), config_sha256=file_sha256(config), apple=ios_signing(data))
    path, report = workspace / 'recipe.json', workspace / 'prepared.json'
    save_json(path, recipe)
    package = workspace / ('app.apk' if platform == 'android' else 'app.zip')
    env = dict(PYTHONPATH=os.pathsep.join((str(snapshot), str(snapshot / 'Python'))),
               LOGISTICS_DEPLOY_WORKSPACE=str(workspace), PYTHONUNBUFFERED='1',
               PIP_FIND_LINKS=str(release_wheels()),
               PATH=str(go_bin()) + os.pathsep + os.environ.get('PATH', ''))
    for key, name in [('tools.android_sdk', 'ANDROID_HOME'), ('tools.java', 'JAVA_HOME'), ('tools.xcode', 'DEVELOPER_DIR')]:
        if options.get(key):env[name] = options[key]
    if env.get('ANDROID_HOME'):env['ANDROID_SDK_ROOT'] = env['ANDROID_HOME']
    command = (options['tools.mobile_python'], '-m', 'logistics_build.manager_devices')
    prepare = Phase('prepare-device-app', (*command, 'prepare', '--recipe', str(path), '--sha256', file_sha256(path)),
        str(snapshot), timeout=14400, environment=env, effect='build', kind='build',
        artifacts=(str(report), str(package)), resources={'host.mobile-build': 1, 'host.signing-keychain': 1},
        label=('Use shared Android Release APK' if platform == 'android' else 'Export & sign iOS Release for devices') if shared else
              ('Build Android Debug APK' if platform == 'android' else 'Build & sign iOS Debug app'),
        description='Reuse the selected Release build; no compilation' if shared else
            'Development variant · separate from Release')
    if signing_mode is not None:
        prepare = replace(prepare, description=prepare.description + ' · signing: ' + signing_mode)
    phases = [prepare]
    install_env = dict(env, **{RETRY_CONNECTION: ''}) if platform == 'android' else env
    for index, target in enumerate(targets):
        receipt = workspace / ('device-' + str(index) + '.json')
        label = re.sub(r'[^A-Za-z0-9]+', '-', target['name']).strip('-')[:40] or 'device'
        ready_id = 'ready-' + str(index + 1) + '-' + label
        phases.append(Phase(ready_id, (*command, 'ready', '--recipe', str(path), '--sha256', file_sha256(path),
            '--device', target['id']), str(snapshot), dependencies=(prepare.id,), environment=env,
            effect='inspect', kind='connection', label='Connect to ' + target['name'],
            **availability_policy(source.get('run_overrides', {}).get('devices.availability', 'bounded'))))
        phases.append(Phase('install-' + str(index + 1) + '-' + label, (*command, 'install', '--report', str(report),
            '--device', target['id'], '--receipt', str(receipt)), str(snapshot), dependencies=(prepare.id, ready_id),
            environment=install_env, effect='deploy', kind='distribution', approval_required=False, timeout=600, artifacts=(str(receipt),),
            resources={'device:' + platform + ':' + target['id']: 1, 'host.device-install': 1},
            label='Install on ' + target['name'], description='Install the prepared app on this selected device.' +
                (' Signing: ' + signing_mode + ' · ' + target.get('android_signing', {}).get('certificate', 'certificate checked before install') if signing_mode else '')))
    return Plan('Logistics', 'Prepare and install device app', source, tuple(phases), str(workspace),
        backend='This Mac', resource_locks=(str(project.mobile / '.deploy-workspaces/deploy.lock'),))


def check_source(recipe):
    from logistics_build.build_snapshots import identity
    root = Path(recipe['root']); metadata = read_json(root / '.manager-source.json')
    if (any(metadata['source'].get(key) != recipe['source'].get(key)
            for key in ('fingerprint', 'logistics_commit', 'commonUtils_commit', 'dirty'))
            or identity(root)['fingerprint'] != metadata['snapshot_fingerprint']):
        raise ValueError('Captured source changed. Prepare a new device plan.')


def prepare(path, digest):
    path = Path(path)
    if file_sha256(path) != digest:
        raise ValueError('Device preparation recipe changed; review a new plan.')
    data = read_json(path); check_source(data)
    workspace = Path(data['workspace']); platform = data['platform']
    if data.get('shared_report'):
        prepare_shared(data)
        package = Path(data['package'])
    elif platform == 'android':
        from mobile_build.deployment import android_deploy as android
        # No device queries or wireless connections while building.
        android.deploy(build_only=True, devices=[], discover=False, skip_tests=data.get('skip_tests', False))
        package = workspace / 'app.apk'
        shutil.copy2(android.PROJECT / 'app/build/outputs/apk/debug/app-debug.apk', package)
        data['identity'] = dict(bundle_id=BUNDLE, certificate=sign_android_debug(data, package))
    elif platform == 'ios':
        from mobile_build.deployment import device_tools as ios
        if file_sha256(data['config']) != data['config_sha256']:
            raise ValueError('Device signing configuration changed; review a new plan.')
        config = read_json(data['config'])
        from build_manager.buildkit import signing as apple
        values = recipe_signing(data); team = values['team']
        developer, _ = ios.choose(ios.installed()); env = dict(os.environ, DEVELOPER_DIR=developer)
        ios.refresh_sources(env, skip_tests=data.get('skip_tests', False))
        ios.prepare_project(team)
        # The helper's automatic development signing: profiles update and the selected devices register.
        ios.run(['xcodebuild', '-project', str(ios.PBX.parent), '-scheme', 'Logistics Mobile',
            '-configuration', 'Debug', '-sdk', 'iphoneos', '-destination', 'generic/platform=iOS',
            '-derivedDataPath', str(ios.DERIVED), *apple.xcodebuild_arguments(values),
            'build'], env=env, log=workspace / 'logs/device-build.log')
        identities = [ios.validate_app(ios.APP, team, target['id']) for target in data['targets']]
        if config.get('signing_identity') and any(row != config['signing_identity'] for row in identities):
            raise ValueError('Existing device signing identity differs; installation is blocked.')
        data['signing'] = verify_signed(ios.APP, values, data['targets'], workspace / 'signing-verified.json')
        data['identity'] = identities[0]
        package = workspace / 'app.zip'
        subprocess.run(['/usr/bin/ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', str(ios.APP), str(package)], check=True)
    else:raise ValueError('Unsupported device platform.')
    if platform == 'android':
        validate_android_identity(data)
    data.update(package=str(package), package_sha256=file_sha256(package), bundle_id=BUNDLE)
    if not data.get('shared_report'):
        # Installation and retry consume the signed package and receipt.
        data['compiler_output_disposable'] = True
    check_source(data); save_json(workspace / 'prepared.json', data)
    return data


def sign_android_debug(data, package):
    """Choose the declared key before review, without contacting any device."""
    from mobile_build.deployment import android_deploy as android
    env, _ = android.tools_environment(android.deployment_environment())
    tools = android.build_tools(env)
    mode = data.get('android_signing_mode', data['source'].get('run_overrides', {}).get('devices.android_signing', 'debug'))
    if mode == 'debug':
        return android.apk_certificate(package, tools, env)
    if mode != 'beta':
        raise ValueError('Unknown Android Debug signing mode.')
    private = Path(data['root']) / 'mobile_build/.android-beta'
    key, record = private / 'signing.p12', private / 'signing.json'
    if not key.is_file() or not record.is_file():
        raise ValueError('Existing Logistics Beta signing key is missing; no key is created.')
    signing_env = dict(env, LOGISTICS_BETA_STORE_PASSWORD=read_json(record)['password'])
    public = subprocess.check_output([str(Path(env['JAVA_HOME']) / 'bin/keytool'), '-exportcert',
        '-keystore', str(key), '-alias', 'logistics-beta', '-storepass:env',
        'LOGISTICS_BETA_STORE_PASSWORD'], env=signing_env, stderr=subprocess.PIPE)
    certificate = hashlib.sha256(public).hexdigest()
    signed = Path(data['workspace']) / 'signed.apk'
    android.run([str(tools / 'apksigner'), 'sign', '--ks', str(key), '--ks-key-alias', 'logistics-beta',
        '--ks-pass', 'env:LOGISTICS_BETA_STORE_PASSWORD', '--out', str(signed), str(package)], signing_env)
    if android.apk_certificate(signed, tools, env) != certificate:
        raise ValueError('Prepared Android signature does not match the selected Beta key.')
    os.replace(signed, package)
    return certificate


def android_signature_preflight(data, target, adb, env):
    """Reject incompatible prepared bytes before recording an install attempt."""
    from mobile_build.deployment import android_deploy as android
    certificate = data.get('identity', {}).get('certificate')
    if not certificate:
        return  # Compatibility for retained reports prepared before this field.
    prefix = [str(adb), '-s', target['connection']]
    paths = android.run([*prefix, 'shell', 'pm', 'path', BUNDLE], env)
    installed = next((line.removeprefix('package:') for line in paths.splitlines()
                      if line.startswith('package:') and line.endswith('/base.apk')), None)
    if installed is None:
        return
    previous = Path(data['workspace']) / ('signature-check-' + uuid4().hex + '.apk')
    try:
        # The installed APK can be hundreds of MB over a physical Wi-Fi link.
        android.run([*prefix, 'pull', installed, str(previous)], env, timeout=240)
        if android.apk_certificate(previous, android.build_tools(env), env) != certificate:
            raise ValueError('Installed Android signing identity differs. Prepare a new package with its existing key; app data is preserved.')
    finally:
        previous.unlink(missing_ok=True)


def prepare_shared(data):
    """Consume project-declared Release output without compiling or contacting devices."""
    workspace = Path(data['workspace'])
    if data['platform'] == 'android':
        report = read_json(data['shared_report'])
        if report.get('provider') != 'Firebase' or report.get('bundle_id') != BUNDLE:
            raise ValueError('Expected the shared verified Firebase APK.')
        apk = Path(report['apk'])
        if file_sha256(apk) != report['apk_sha256']:raise ValueError('Shared Release APK changed.')
        package = workspace / 'app.apk'
        shutil.copy2(apk, package)
        data['identity'] = dict(bundle_id=BUNDLE, certificate=report['certificate'])
    else:
        from logistics_build.manager_packages import checked_archive
        from mobile_build.deployment import device_tools as ios
        state, record = checked_archive(data['shared_report'])
        config = read_json(data['config'])
        if file_sha256(data['config']) != data['config_sha256']:
            raise ValueError('Device signing configuration changed; review a new plan.')
        data['build_number'] = record['build']['build_number']
        from build_manager.buildkit import signing as apple
        values = recipe_signing(data); team = values['team']
        if record['identity']['team_id'] != team:
            raise ValueError('Release and device signing teams differ.')
        options = workspace / 'DeviceExportOptions.plist'
        # The archive's build number stays; Xcode provisions the selected devices for this export.
        options.write_bytes(plistlib.dumps(dict(apple.export_options(values, automatic=True, method='debugging'),
                                                manageAppVersionAndBuildNumber=False)))
        developer, _ = ios.choose(ios.installed()); env = dict(os.environ, DEVELOPER_DIR=developer)
        exported = workspace / 'device-export'
        ios.run(['xcodebuild', '-exportArchive', '-archivePath', str(Path(state['workspace']) / 'Logistics.xcarchive'),
            '-exportOptionsPlist', str(options), '-exportPath', str(exported), *development_export(values)], env=env,
            log=workspace / 'logs/device-export.log')
        ipas = list(exported.glob('*.ipa'))
        if len(ipas) != 1:raise ValueError('Expected one provisioned device export.')
        extracted = workspace / 'exported-app'; extracted.mkdir()
        try:
            subprocess.run(['/usr/bin/ditto', '-x', '-k', str(ipas[0]), str(extracted)], check=True)
            apps = list((extracted / 'Payload').glob('*.app'))
            if len(apps) != 1:raise ValueError('Unexpected device IPA layout.')
            identities = [ios.validate_app(apps[0], team, target['id'], build_number=data['build_number']) for target in data['targets']]
            if config.get('signing_identity') and any(row != config['signing_identity'] for row in identities):
                raise ValueError('Existing device signing identity differs.')
            # Every nested extension and watch bundle must also provision every selected device.
            data['signing'] = verify_signed(apps[0], values, data['targets'], workspace / 'signing-verified.json')
            data['identity'] = identities[0]
            package = workspace / 'app.zip'
            subprocess.run(['/usr/bin/ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', str(apps[0]), str(package)], check=True)
        finally:shutil.rmtree(extracted)
    data.update(package=str(package), variant='release')


class DeviceUnavailable(ValueError):
    """A pre-install availability check may be retried without an uncertain effect."""


def android_connection(target, adb, env, *, endpoint=None):
    """Use an available transport for this exact hardware ID; never change pairing."""
    from mobile_build.deployment import android_deploy as android
    tried = set()
    def check(serial):
        if serial in tried:
            return None
        tried.add(serial)
        try:
            if ':' in serial:
                android.run([str(adb), 'connect', serial], env, timeout=3)
            if android.run([str(adb), '-s', serial, 'get-state'], env).strip() != 'device':
                return None
            actual = android.run([str(adb), '-s', serial, 'shell', 'getprop', 'ro.serialno'], env).strip()
        except (subprocess.SubprocessError, RuntimeError):
            return None
        if actual != target['id']:
            raise ValueError('Selected Android device identity changed; reload saved devices.')
        return serial
    if endpoint:
        if connected := check(endpoint):
            return connected
        raise DeviceUnavailable('Waiting for the selected Android device at ' + endpoint)
    for serial in (target['connection'], target['id'], *target.get('fallback_connections', ())):
        if connected := check(serial):
            return connected
    from mobile_build.deployment.wireless_adb import device_endpoints
    for serial in device_endpoints(adb, env, android.run, target['id']):
        if connected := check(serial):
            return connected
    raise DeviceUnavailable('Waiting for selected Android device over USB or paired Wi-Fi: ' + target['id'])


def ready(recipe, digest, device):
    if file_sha256(recipe) != digest:
        raise ValueError('Device recipe changed; prepare a fresh plan.')
    data = read_json(recipe)
    targets = [row for row in data['targets'] if row['id'] == device]
    if len(targets) != 1:
        raise ValueError('Device is not a selected recipient.')
    target = targets[0]
    if data['platform'] == 'android':
        from mobile_build.deployment import android_deploy as android
        env, adb = android.tools_environment(android.deployment_environment())
        serial = android_connection(target, adb, env)
        print('Verified selected Android transport: ' + serial, flush=True)
    elif data['platform'] == 'ios':
        from mobile_build.deployment import device_tools as ios
        developer, _ = ios.choose(ios.installed())
        env = dict(os.environ, DEVELOPER_DIR=developer)
        try:
            devices = ios.device_json(['list', 'devices'], env)['devices']
        except (subprocess.SubprocessError, RuntimeError) as error:
            raise DeviceUnavailable('Waiting for iOS connection service: ' + device) from error
        matches = [row for row in devices if device in (row.get('identifier'), ios.properties(row)[0].get('udid'))]
        if not matches:
            raise DeviceUnavailable('Waiting for selected paired iOS device: ' + device)
        _, udid, connection = ios.select_device(matches, device)
        if udid != device:
            raise ValueError('Selected iOS device identity changed.')
        if connection.get('tunnelState') not in ('connected', None):
            raise DeviceUnavailable('Waiting for selected iOS device connection: ' + device)
    else:
        raise ValueError('Unsupported device platform.')
    print('Selected device is available: ' + device, flush=True)


def ios_install_readback(ios, env, device, expected):
    """Read the exact selected device after installation; never alter app data."""
    result = ios.device_json(['device', 'info', 'apps', '--device', device], env)
    apps = result.get('apps') if isinstance(result, dict) else None
    if not isinstance(apps, list) or any(not isinstance(row, dict) for row in apps):
        raise RuntimeError('Installed iOS app inventory is malformed; installation is unverified.')
    matches = [row for row in apps if row.get('bundleIdentifier') == BUNDLE]
    if len(matches) != 1 or any(matches[0].get(key) != value for key, value in expected.items()):
        raise RuntimeError('Installed iOS bundle/version/build differs from the reviewed package; installation is unverified.')
    return dict(device=device, **{key: matches[0][key] for key in expected})


def install(report, device, receipt):
    from logistics_build.distribute_prepared import reviewed
    data = reviewed(report)
    targets = [row for row in data['targets'] if row['id'] == device]
    if len(targets) != 1:raise ValueError('Device is not a reviewed recipient.')
    target = targets[0]; receipt = Path(receipt); attempt = receipt.with_suffix('.attempt.json')
    if receipt.exists() or attempt.exists():
        raise ValueError('Reconcile the recorded device installation before retrying.')
    package = Path(data['package'])
    if data['bundle_id'] != BUNDLE or file_sha256(package) != data['package_sha256']:
        raise ValueError('Reviewed device app changed.')
    # Do every read-only identity/availability check before recording an attempt.
    if data['platform'] == 'android':
        from mobile_build.deployment import android_deploy as android
        env, adb = android.tools_environment(android.deployment_environment())
        endpoint = os.environ.get(RETRY_CONNECTION)
        if endpoint:
            validate_android_serial(endpoint)
            serial = android_connection(target, adb, env, endpoint=endpoint)
        else:
            serial = android_connection(target, adb, env)
        target = dict(target, connection=serial)
        android_signature_preflight(data, target, adb, env)
        if endpoint:
            update_saved_android(Path(data['device_catalog']), device, connection=serial)
        # Exact reviewed bytes, no compatibility re-sign, downgrade or uninstall.
        command = [str(adb), '-s', serial, 'install', '-r', str(package)]
        perform = lambda: android.run(command, env, timeout=300)
    elif data['platform'] == 'ios':
        from mobile_build.deployment import device_tools as ios
        if file_sha256(data['config']) != data['config_sha256']:
            raise ValueError('Device signing configuration changed; prepare a fresh plan.')
        developer, _ = ios.choose(ios.installed()); env = dict(os.environ, DEVELOPER_DIR=developer)
        _, udid, _ = ios.select_device(ios.device_json(['list', 'devices'], env)['devices'], device)
        extracted = Path(data['workspace']) / ('install-' + uuid4().hex)
        extracted.mkdir()
        try:
            subprocess.run(['/usr/bin/ditto', '-x', '-k', str(package), str(extracted)], check=True)
            app = extracted / 'Logistics Mobile.app'
            if ios.validate_app(app, data['identity']['team_id'], udid, build_number=data.get('build_number')) != data['identity']:
                raise ValueError('Reviewed iOS signing identity changed.')
            info = plistlib.loads((app / 'Info.plist').read_bytes())
            expected_installed = dict(bundleIdentifier=info.get('CFBundleIdentifier'),
                version=info.get('CFBundleShortVersionString'), bundleVersion=info.get('CFBundleVersion'))
            if expected_installed['bundleIdentifier'] != BUNDLE or any(
                    not isinstance(value, str) or not value for value in expected_installed.values()):
                raise ValueError('Reviewed iOS app has incomplete bundle/version/build metadata.')
        except BaseException:
            shutil.rmtree(extracted); raise
        perform = lambda: ios.device_json(['device', 'install', 'app', '--device', device, str(app)], env)
    else:raise ValueError('Unsupported device platform.')
    receipt.parent.mkdir(parents=True, exist_ok=True)
    save_json(attempt, dict(schema=1, operation=os.environ.get('BUILD_MANAGER_OPERATION_ID'),
        plan=os.environ['BUILD_MANAGER_APPROVED_PLAN'], device=device, package_sha256=data['package_sha256'], status='unknown'))
    try:
        perform()
        result = dict(schema=1, status='installed', device=device, name=target['name'],
            platform=data['platform'], bundle_id=BUNDLE, package_sha256=data['package_sha256'],
            source=data['source'], operation=os.environ.get('BUILD_MANAGER_OPERATION_ID'))
        if data['platform'] == 'ios':
            result['installed_identity'] = ios_install_readback(ios, env, udid, expected_installed)
        save_json(receipt, result); return result
    finally:
        if data['platform'] == 'ios':shutil.rmtree(extracted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'ready', 'install', 'save-signing'])
    for name in ('recipe', 'report', 'receipt'):parser.add_argument('--' + name, type=Path)
    parser.add_argument('--sha256'); parser.add_argument('--device')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--mode', choices=['debug', 'beta'])
    parser.add_argument('--certificate')
    args = parser.parse_args()
    if args.action == 'save-signing':
        if not args.root or not args.device or not args.mode or not args.certificate:
            parser.error('Saving signing policy needs root, saved device, mode and public certificate.')
        save_android_signing(args.root, args.device, args.mode, args.certificate)
    elif args.action == 'prepare':
        if not args.recipe or not args.sha256:parser.error('Preparation needs a recipe and its hash.')
        prepare(args.recipe, args.sha256)
    elif args.action == 'ready':
        if not args.recipe or not args.sha256 or not args.device:parser.error('Connection needs a recipe, hash and selected device.')
        ready(args.recipe, args.sha256, args.device)
    else:
        if not args.report or not args.device or not args.receipt:parser.error('Installation needs a report, device and receipt.')
        install(args.report, args.device, args.receipt)
    return 0


if __name__ == '__main__':
    try:raise SystemExit(main())
    except DeviceUnavailable as error:
        print(str(error), file=sys.stderr); raise SystemExit(75)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        from build_manager.redaction import Redactor
        print(Redactor()(str(error)), file=sys.stderr); raise SystemExit(1)
