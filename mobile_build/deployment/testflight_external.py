"""Distribute a specific uploaded iOS build to the configured TestFlight groups."""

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
import re
import sys
import time
from uuid import UUID

from build_manager.app_store_connect import (
    API as API, NoRedirect as NoRedirect, AppStoreConnectClient, SigningDependencyError,
    token as signing_token, wait_for_processed_build,
)

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / 'testflight-distribution.json'
AUTH = ROOT / '.testflight-auth.json'
BUNDLE = 'io.github.ispaure.logisticsmobile'


def settings():
    value = json.loads(SETTINGS.read_text())
    from .manager_settings import distribution
    value = distribution(ROOT, 'testflight', value)
    if value['bundle_id'] != BUNDLE or not str(value['app_id']).isdigit():
        raise ValueError('External distribution must use the existing Logistics app.')
    if not value['external_group'].strip() or not value['what_to_test'].strip():
        raise ValueError('Configure an external group and What to Test information.')
    if not 1 <= value['poll_interval_seconds'] <= 60 or not 1 <= value['processing_timeout_seconds'] <= 3600:
        raise ValueError('Invalid processing wait limits.')
    return value


KEY_ARGUMENTS = {'-authenticationKeyPath': 'key_path', '-authenticationKeyID': 'key_id',
                 '-authenticationKeyIssuerID': 'issuer_id'}


def manager_key():
    """The Manager's App Store Connect key in a Manager run, from its Apple signing; None outside one.

    Inside a Manager run Logistics uses only this key, so the Manager's one key serves signing,
    export, upload and the TestFlight API. Its saved reference is for runs outside the Manager.
    """
    from logistics_build.manager_devices import APPLE_SIGNING, SIGNING_SETTING
    value = os.environ.get(APPLE_SIGNING)
    if not value:
        return None
    arguments = json.loads(value).get('xcodebuild_authentication') or []
    pairs = dict(zip(arguments[::2], arguments[1::2]))
    key = {name: pairs[flag] for flag, name in KEY_ARGUMENTS.items() if pairs.get(flag)}
    if len(key) != len(KEY_ARGUMENTS):
        raise ValueError('Add the App Store Connect key in ' + SIGNING_SETTING + '; Manager runs use only that key.')
    return key


def check_key_pair(key_path, key_id):
    """Refuse a private key whose Apple file name (AuthKey_<ID>.p8) names another key ID.

    Apple rejects a key signed under another key's ID only as an opaque authentication failure.
    """
    named = re.fullmatch(r'AuthKey_([A-Z0-9]{10})\.p8', Path(key_path).name)
    if named and named.group(1) != key_id:
        raise ValueError(f'The App Store Connect key file is for key {named.group(1)}, but the key ID is {key_id}. '
                         'Point the key path and the key ID at the same key.')


def credentials():
    key = manager_key()
    reference = auth_reference()
    saved = key if key is not None else json.loads(reference.read_text()) if reference.exists() else {}
    if key is None and AUTH == ROOT / '.testflight-auth.json':
        from .manager_settings import authentication_references
        profile = authentication_references(ROOT)
        if profile.get('auth.key_reference'):
            saved['key_path'] = profile['auth.key_reference']
    value = {name: os.environ.get(env) or saved.get(name)
             for name, env in [('key_path', 'ASC_KEY_PATH'), ('key_id', 'ASC_KEY_ID'), ('issuer_id', 'ASC_ISSUER_ID')]}
    if not all(value.values()):
        raise ValueError('External TestFlight distribution needs an App Store Connect team API key. '
                         'Configure mobile_build/deployment/testflight_external.py or set ASC_KEY_PATH, ASC_KEY_ID and ASC_ISSUER_ID.')
    if not re.fullmatch(r'[A-Z0-9]{10}', value['key_id']):
        raise ValueError('Invalid App Store Connect key ID.')
    check_key_pair(value['key_path'], value['key_id'])
    UUID(value['issuer_id'])
    if not Path(value['key_path']).is_file():
        raise ValueError('App Store Connect private key file is missing.')
    return value


def auth_reference():
    if AUTH != ROOT / '.testflight-auth.json':
        return AUTH
    from .manager_settings import authentication_references
    return Path(authentication_references(ROOT).get('auth.testflight_reference') or AUTH)


def token(auth, now=None):
    try:
        return signing_token(auth, now=now)
    except SigningDependencyError:
        raise ValueError('Install mobile_build/requirements-testflight.txt in the build environment.') from None


class Client(AppStoreConnectClient):
    """Keep the established project import while using the reusable transport."""
    def __init__(self, auth):
        super().__init__(auth, token_factory=token)


def targets(client, config):
    app = client.request('GET', '/v1/apps/' + config['app_id'])['data']
    if app['attributes']['bundleId'] != BUNDLE:
        raise ValueError('Configured App Store Connect app has a different bundle ID.')
    groups = client.list('/v1/apps/' + app['id'] + '/betaGroups', limit=200)
    recipients = []
    for name, internal in ((config['external_group'], False), (config.get('internal_group', '').strip(), True)):
        if not name:
            continue
        matches = [group for group in groups if group['attributes']['name'] == name
                   and group['attributes']['isInternalGroup'] is internal]
        if len(matches) != 1:
            kind = 'internal' if internal else 'external'
            raise ValueError(f'Expected exactly one existing {kind} TestFlight group named {name}.')
        recipients.append(matches[0])
    return recipients


def prepare():
    config = settings()
    if not config['enabled']:
        return None
    client = Client(credentials())
    return client, config, targets(client, config)


def wait_for_build(client, config, number, version, *, sleep=time.sleep, clock=time.monotonic):
    def validate(build):
        attrs = build['attributes']
        if attrs.get('expired') or attrs.get('buildAudienceType') == 'INTERNAL_ONLY':
            raise ValueError('Expired or internal-only build cannot be distributed externally.')
    return wait_for_processed_build(client, app_id=config['app_id'], number=number, version=version,
        platform='IOS', timeout=config['processing_timeout_seconds'], interval=config['poll_interval_seconds'],
        validate=validate, progress=lambda: print('Waiting for Apple to process iOS ' + version + ' (' + number + ')…', flush=True),
        sleep=sleep, clock=clock)


def beta_detail(client, config, build_id, *, enable_notifications=False,
                sleep=time.sleep, clock=time.monotonic):
    """Wait for this processed build's separately published beta metadata.

    A definitive 404 can follow a successful processing lookup or even the
    relationship GET. Only that known rejection is retried, never an uncertain
    write, upload, group assignment or review submission.
    """
    deadline = clock() + config['processing_timeout_seconds']
    allowed = {'READY_FOR_BETA_SUBMISSION', 'WAITING_FOR_BETA_REVIEW', 'IN_BETA_REVIEW',
               'BETA_APPROVED', 'READY_FOR_BETA_TESTING', 'IN_BETA_TESTING'}
    while True:
        try:
            detail = client.request('GET', '/v1/builds/' + build_id + '/buildBetaDetail')['data']
            state = detail['attributes']['externalBuildState']
            if state not in allowed:
                raise ValueError('External testing needs attention in App Store Connect: ' + state +
                                 '. Complete encryption/review requirements there, then run distribute again.')
            if enable_notifications:
                client.request('PATCH', '/v1/buildBetaDetails/' + detail['id'], body={'data': {
                    'type': 'buildBetaDetails', 'id': detail['id'], 'attributes': {'autoNotifyEnabled': True}}})
            return detail
        except RuntimeError as error:
            if not str(error).startswith('App Store Connect HTTP 404:'):
                raise
            remaining = deadline - clock()
            if remaining <= 0:
                raise RuntimeError('Apple beta distribution metadata is still unavailable. '
                    'Distribute this same uploaded build after it becomes available; do not re-upload.') from error
            print('Waiting for Apple beta distribution metadata…', flush=True)
            sleep(min(config['poll_interval_seconds'], remaining))


def distribute(workspace, prepared=None):
    prepared = prepared or prepare()
    if prepared is None:
        return
    client, config, groups = prepared
    record = json.loads((workspace / 'release.json').read_text())
    if record['identity']['bundle_id'] != BUNDLE:
        raise ValueError('Release metadata belongs to another app.')
    build = record['build']
    report = dict(app_id=config['app_id'], group_name=config['external_group'], group_id=groups[0]['id'],
                  confirmed_groups=[], version=build['version'], build_number=build['build_number'], status='pending')
    def save():
        (workspace / 'external-distribution.json').write_text(json.dumps(report, indent=2) + '\n')
    try:
        save()
        found = wait_for_build(client, config, build['build_number'], build['version'])
        build_id = found['id']
        report['build_id'] = build_id
        detail = beta_detail(client, config, build_id)
        state = detail['attributes']['externalBuildState']
        report['external_state'] = state
        localizations = client.list('/v1/builds/' + build_id + '/betaBuildLocalizations', limit=200)
        existing = [v for v in localizations if v['attributes']['locale'] == config['locale']]
        if len(existing) > 1:
            raise ValueError('Ambiguous beta build localization.')
        if existing:
            # Preserve per-build notes entered by the owner.
            if not (existing[0]['attributes'].get('whatsNew') or '').strip():
                client.request('PATCH', '/v1/betaBuildLocalizations/' + existing[0]['id'], body={'data': {
                    'type': 'betaBuildLocalizations', 'id': existing[0]['id'],
                    'attributes': {'whatsNew': config['what_to_test']}}})
        else:
            client.request('POST', '/v1/betaBuildLocalizations', body={'data': {
                'type': 'betaBuildLocalizations', 'attributes': {'locale': config['locale'], 'whatsNew': config['what_to_test']},
                'relationships': {'build': {'data': {'type': 'builds', 'id': build_id}}}}})
        detail = beta_detail(client, config, build_id, enable_notifications=True)
        state = detail['attributes']['externalBuildState']
        report['external_state'] = state
        # Relationship POST is additive; never remove the group's earlier builds.
        for group in groups:
            path = '/v1/betaGroups/' + group['id'] + '/relationships/builds'
            name = group['attributes']['name']
            if group['attributes'].get('isInternalGroup') and group['attributes'].get('hasAccessToAllBuilds'):
                # Apple gives an all-builds internal group every processed build and
                # refuses to add one: "Cannot add internal group to a build."
                report['confirmed_groups'].append(name)
                save()
                continue
            linked = client.list(path, limit=200)
            if not any(item['id'] == build_id for item in linked):
                client.request('POST', path, body={'data': [{'type': 'builds', 'id': build_id}]})
                linked = client.list(path, limit=200)
                if not any(item['id'] == build_id for item in linked):
                    raise RuntimeError(f'Apple has not confirmed the build in {name}. Retry distribute.')
            report['confirmed_groups'].append(name)
            save()
        report['group_assignment_confirmed'] = True
        report['review_submitted'] = False
        save()  # Keep a confirmed relationship even if a later review write fails.
        if state == 'READY_FOR_BETA_SUBMISSION':
            try:
                client.request('POST', '/v1/betaAppReviewSubmissions', body={'data': {
                    'type': 'betaAppReviewSubmissions', 'relationships': {'build': {'data': {'type': 'builds', 'id': build_id}}}}})
                report['review_submitted'] = True
            except RuntimeError as error:
                conflict = ('App Store Connect HTTP 422: Another build in the same train is already in beta review. '
                            'Please submit it again once it gets completed.')
                if str(error) != conflict:
                    raise
                # This is a known rejection, not an uncertain write or approval.
                report['review_status'] = 'blocked_by_existing_review'
                report['review_error'] = str(error)
        report['status'] = 'assigned'
        save()
        print('Assigned ' + build['version'] + ' (' + build['build_number'] + ') to ' + ' and '.join(report['confirmed_groups']) +
              '; automatic tester notification enabled. Apple beta review may still be pending.')
        if report.get('review_status') == 'blocked_by_existing_review':
            print('Beta review submission is deferred while another build is in review. '
                  'Run distribute for this same build after that review completes; do not re-upload.')
    except (ValueError, RuntimeError) as error:
        report.update(status='needs_attention', error=str(error))
        save()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('configure', 'check'))
    parser.add_argument('--key-path', type=Path)
    parser.add_argument('--key-id')
    parser.add_argument('--issuer-id')
    args = parser.parse_args()
    if args.command == 'configure':
        if not args.key_path or not args.key_id or not args.issuer_id:
            parser.error('configure needs --key-path, --key-id and --issuer-id; never paste the private key.')
        key = args.key_path.expanduser().resolve()
        if not key.is_file() or not re.fullmatch(r'[A-Z0-9]{10}', args.key_id):
            raise ValueError('Missing key file or invalid key ID.')
        UUID(args.issuer_id)
        value = dict(key_path=str(key), key_id=args.key_id, issuer_id=args.issuer_id)
        token(value)
        with open(AUTH, 'w', opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            json.dump(value, output, indent=2)
        AUTH.chmod(0o600)
        print('Saved local API key reference. Run check to verify app and external group access.')
    else:
        prepared = prepare()
        print('TestFlight distribution is disabled.' if prepared is None else
              'Verified API access to Logistics and tester groups ' +
              ' and '.join(group['attributes']['name'] for group in prepared[2]) + '.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(str(error))
