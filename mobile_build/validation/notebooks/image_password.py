"""Source-bound image/password acceptance via owning disposable mobile helpers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

from logistics_build.build_retention import scratch
from mobile_build.validation.notebooks.frozen_workspace import (
    REPO, adopt_deploy_workspace, copy_mobile_pyproject, extract_report_artifacts, manager_options,
    materialize_committed_source, mobile_tool_environment, record_owned_workspace, stage_recorded_payload)
from mobile_build.validation.probe_runner.frozen import load_frozen_probe_runner

NATIVE_TESTS = 'mobile_build/native_tests/tests/logisticsmobile'
IMAGE_RMDOC = NATIVE_TESTS + '/notebook-image-fixture.rmdoc'
# Where the probe reads the synthetic fixture bundle, relative to the staged app and the source tree.
FIXTURE_PAYLOAD_PATH = 'tests/logisticsmobile/notebook-image-fixture.json'
IMAGE_PROFILE = dict(bundle='io.github.ispaure.logisticsnotebookqa',
                     entry_point='tests.logisticsmobile.notebook_image_probe', result_name='notebook-image-result.json')


def synthetic_fixture_bundle(source, rclone):
    """Encode the committed image notebook and a synthetic memory/crypt rclone config as JSON bytes."""
    notebook = (source / IMAGE_RMDOC).read_bytes()
    password = subprocess.check_output([str(rclone), 'obscure', 'image-qa-crypt-password'], text=True, timeout=15).strip()
    credentials = BytesIO()
    with ZipFile(credentials, 'w') as archive:
        archive.writestr('Cloud.txt', '[Cloud]\ntype=memory\n')
        archive.writestr('Secret.txt', '[Secret]\ntype=crypt\nremote=Cloud:image-qa\npassword=' + password + '\n')
    return json.dumps(dict(rmdoc=base64.b64encode(notebook).decode(),
                           credentials=base64.b64encode(credentials.getvalue()).decode())).encode()


def parse_arguments():
    """Parse and cross-check the platform and shell options."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('ios', 'android'))
    parser.add_argument('--revision', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rclone', type=Path, required=True, help='Verified host fixture tool; never a user remote')
    parser.add_argument('--ios-shell-receipt', type=Path)
    android = parser.add_mutually_exclusive_group()
    android.add_argument('--android-build', action='store_true', help='Explicitly allow a fresh isolated QA build')
    android.add_argument('--android-shell-receipt', type=Path, help='Restage Python/assets in a verified immutable QA APK')
    args = parser.parse_args()
    if args.platform == 'ios' and args.ios_shell_receipt is None:
        parser.error('iOS is copy-only and requires an explicit compiled-shell receipt')
    if args.platform == 'android' and not (args.android_build or args.android_shell_receipt):
        parser.error('Android requires --android-build or --android-shell-receipt')
    return args


def run_on_verified_ios_shell(receipt_path, driver, work, payload, output, env, source_identity):
    """Verify the compiled iPad simulator shell against the frozen commit, then run the probe in it."""
    receipt = json.loads(receipt_path.read_text())
    from mobile_build.validation.app_shell.drawer_privacy import verify_shell
    verified = verify_shell(receipt, source_identity['logistics_commit'])
    verified['scope'] = 'Notebook image/password iPad simulator acceptance; synthetic pointer delivery'
    (output / 'verified-ios-shell.json').write_text(json.dumps(verified, indent=2))
    (output / 'compiled-shell.json').write_text(json.dumps(receipt, indent=2))
    driver.run_ios(work, payload, output, env, family='iPad', source_app=Path(receipt['app']), **IMAGE_PROFILE)


def run_on_restaged_android_shell(receipt_path, driver, source, work, output, env, options, fixture):
    """Restage the frozen Python, with the synthetic fixture, into a verified QA APK and run the probe."""
    from mobile_build.validation.notebooks.templates import restage_android_shell
    # Synthetic test data is injected only into this owned materialized
    # source, after recording its committed identity and fixture hash.
    (source / 'mobile_build/native_tests' / FIXTURE_PAYLOAD_PATH).write_bytes(fixture)
    (work / 'repack').mkdir()
    apk = restage_android_shell(receipt_path, source, work, output, env, probe='notebook_image_probe')
    driver.exercise_android_app(apk, work, output, env, options, probe_timeout=240, **IMAGE_PROFILE)


def main():
    """Run the image/password probe from a committed revision in an owned scratch workspace."""
    args = parse_arguments()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    options = manager_options(REPO)
    env = mobile_tool_environment(options)
    os.environ.update(env)
    with scratch(REPO) as work:
        adopt_deploy_workspace(env, work)
        env['XDG_CACHE_HOME'] = str(work / 'probe-tools')
        env['GRADLE_USER_HOME'] = str(work / 'gradle-cache')
        record_owned_workspace(output, work)
        copy_mobile_pyproject(REPO, work)
        source, captured = materialize_committed_source(REPO, work, output, args.revision)
        fixture = synthetic_fixture_bundle(source, args.rclone)
        (output / 'fixtures.json').write_text(json.dumps(dict(sha256=sha256(fixture).hexdigest(), synthetic=True)))
        payload = stage_recorded_payload(source, work, output)
        driver = load_frozen_probe_runner(source, 'image_qa_driver')
        driver.extra_payload_files[FIXTURE_PAYLOAD_PATH] = fixture
        try:
            if args.platform == 'ios':
                run_on_verified_ios_shell(args.ios_shell_receipt, driver, work, payload, output, env, captured)
            elif args.android_shell_receipt:
                run_on_restaged_android_shell(args.android_shell_receipt, driver, source, work, output, env,
                                              options, fixture)
            else:
                driver.run_android(work, payload, output, env, options, probe_timeout=240, **IMAGE_PROFILE)
        finally:
            extract_report_artifacts(output, args.platform, 'image-evidence', 'Unexpected image evidence filename')


if __name__ == '__main__':
    main()
