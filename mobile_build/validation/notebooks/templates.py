"""Focused notebook acceptance through existing managed mobile build/device runners."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
import importlib.util
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

from logistics_build.locations import go_bin
from logistics_build.build_retention import scratch
from mobile_build.validation.notebooks.frozen_workspace import (
    REPO, adopt_deploy_workspace, copy_mobile_pyproject, extract_report_artifacts, manager_options,
    materialize_committed_source, mobile_tool_environment, record_owned_workspace, stage_recorded_payload)
from mobile_build.validation.probe_runner.frozen import load_frozen_probe_runner

NOTEBOOK_QA_BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
# Probe choice -> (native test entry point, result file it publishes).
PROBE_ENTRY_POINTS = {
    'templates': ('tests.logisticsmobile.notebook_template_probe', 'notebook-template-result.json'),
    'calibration': ('tests.logisticsmobile.notebook_calibration_probe', 'notebook-calibration-result.json'),
    'palm': ('tests.logisticsmobile.notebook_palm_probe', 'notebook-palm-result.json'),
    'links': ('tests.logisticsmobile.notebook_link_probe', 'notebook-link-result.json'),
}
# Compiled classes whose hashes identify a freshly built palm/link QA package.
RETAINED_NATIVE_CLASSES = {'NotebookInput', 'BooxBallpoint', 'BooxInk', 'BooxRefresh', 'ImageCanvasView'}
# Compiled-source suffixes that a Python-only restage cannot carry into an existing shell.
COMPILED_SOURCE_SUFFIXES = {'.java', '.kt', '.c', '.h'}


def file_sha256(path):
    """Hex SHA-256 of the file at ``path``."""
    return sha256(Path(path).read_bytes()).hexdigest()


def compiled_payload_hashes(apk):
    """Identify DEX and native libraries which Python-only restaging must preserve."""
    with ZipFile(apk) as archive:
        return {name: sha256(archive.read(name)).hexdigest() for name in archive.namelist()
                if name.endswith('.dex') or name.startswith('lib/')}


def _native_class_hashes(work):
    """Hash the compiled notebook/shared canvas classes in the disposable build tree."""
    return {str(path.relative_to(work)): file_sha256(path)
            for path in (work / 'build').rglob('*.class') if path.stem.split('$')[0] in RETAINED_NATIVE_CLASSES}


def _native_source_hashes(work):
    """Hash the staged notebook and commonUtils Android Java sources."""
    native = work / 'payload/features/notebooks/mobile/android'
    hashes = {str(path.relative_to(native)): file_sha256(path) for path in native.rglob('*.java')}
    shared = work / 'payload/commonUtils/ui/native/android'
    hashes.update({'commonUtils/' + str(path.relative_to(shared)): file_sha256(path)
                   for path in shared.rglob('*.java')})
    return hashes


def retain_fresh_qa_package(work, output, *, name='palm'):
    """Keep the new QA package and provenance before disposable build cleanup."""
    manifest = output / 'android-apk.json'
    if not manifest.exists():
        return  # Compilation never reached a runnable package.
    built = json.loads(manifest.read_text())
    original = Path(built['apk'])
    if file_sha256(original) != built['sha256']:
        raise ValueError('Built palm QA package changed before evidence capture')
    target = output / f'notebook-{name}.apk'
    shutil.copyfile(original, target)
    target.chmod(0o444)
    classes = _native_class_hashes(work)
    sources = _native_source_hashes(work)
    (output / 'android-shell.json').write_text(json.dumps(dict(
        apk=str(target), sha256=built['sha256'], source=json.loads((output / 'source.json').read_text()),
        native_class_hashes=classes, native_source_hashes=sources,
        compiled_payload=compiled_payload_hashes(target), read_only=True), indent=2))


def _load_verified_shell_receipt(receipt_path):
    """Read an Android shell receipt and return ``(receipt, apk)`` once the APK matches its hash."""
    receipt = json.loads(receipt_path.read_text())
    apk = Path(receipt['apk'])
    if file_sha256(apk) != receipt['sha256']:
        raise ValueError('Android shell hash differs from its receipt')
    return receipt, apk


def _require_compiled_sources_unchanged(compiled, source, output):
    """Reject a shell whose compiled Java/Kotlin/C differs from the frozen source being staged."""
    current = json.loads((output / 'source.json').read_text())
    if compiled['dirty'] or compiled['commonUtils_dirty'] or compiled['commonUtils_commit'] != current['commonUtils_commit']:
        raise ValueError('Android shell requires clean matching commonUtils source')
    changed = subprocess.check_output(['git', '-C', str(source), 'diff', '--name-only',
        compiled['logistics_commit'], current['logistics_commit'], '--', 'Python'], text=True).splitlines()
    if any('/android/' in name and Path(name).suffix in COMPILED_SOURCE_SUFFIXES for name in changed):
        raise ValueError('Android compiled source changed since the shell build')


def _load_frozen_repacker(source):
    """Load the APK repacker from the frozen revision, as a module rooted at ``source``."""
    # Revisions before the validation folder was grouped by area keep the repacker at its old path.
    repacker_path = source / 'mobile_build/validation/video/probe.py'
    if not repacker_path.is_file():
        repacker_path = source / 'mobile_build/validation/video_probe_tools.py'
    spec = importlib.util.spec_from_file_location('notebook_apk_restage', repacker_path)
    repacker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(repacker)
    # The existing repacker stages from its explicit source root and preserves
    # compiled classes/libraries. Never mutate the source APK or its workspace.
    repacker.ROOT = source
    return repacker


def _sign_with_disposable_key(unsigned, work, env):
    """Align and sign ``unsigned`` with a throwaway debug key; return the signed APK path."""
    from mobile_build.deployment.android_deploy import build_tools
    tools = build_tools(env)
    key, aligned, signed = work / 'debug.jks', work / 'aligned.apk', work / 'notebook.apk'
    subprocess.run(['keytool', '-genkeypair', '-keystore', str(key), '-storepass', 'android',
        '-keypass', 'android', '-alias', 'androiddebugkey', '-dname', 'CN=Disposable Notebook QA',
        '-keyalg', 'RSA', '-validity', '2'], env=env, check=True, capture_output=True)
    subprocess.run([str(tools / 'zipalign'), '-f', '-P', '16', '4', str(unsigned), str(aligned)], env=env, check=True, capture_output=True)
    subprocess.run([str(tools / 'apksigner'), 'sign', '--ks', str(key), '--ks-pass', 'pass:android',
        '--out', str(signed), str(aligned)], env=env, check=True, capture_output=True)
    return signed


def restage_android_shell(receipt_path, source, work, output, env, *, probe='notebook_template_probe'):
    """Restage only Python into an immutable, source-verified isolated QA APK."""
    receipt, apk = _load_verified_shell_receipt(receipt_path)
    _require_compiled_sources_unchanged(receipt['source'], source, output)
    unsigned = _load_frozen_repacker(source).prepare(apk, work / 'repack', probe=probe)
    signed = _sign_with_disposable_key(unsigned, work, env)
    before, after = compiled_payload_hashes(apk), compiled_payload_hashes(signed)
    if not before or before != after:
        raise ValueError('Python restaging changed the compiled Android payload')
    (output / 'compiled-payload.json').write_text(json.dumps(dict(
        unchanged=True, entries=before, original_sha256=receipt['sha256'],
        restaged_sha256=file_sha256(signed), probe=probe), indent=2))
    (output / 'compiled-shell.json').write_text(json.dumps(receipt, indent=2))
    return signed


def parse_arguments():
    """Parse and cross-check the platform, probe and shell options."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('android', 'ios'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--revision', default='HEAD', help='Committed Logistics revision; excludes concurrent working edits')
    parser.add_argument('--ios-shell-receipt', type=Path, help='Verified simulator shell receipt; iOS never compiles implicitly')
    parser.add_argument('--build-ios-shell', action='store_true', help='Compile a disposable iOS Simulator QA shell for this run')
    parser.add_argument('--android-shell-receipt', type=Path, help='Copy/repackage a verified QA APK instead of compiling')
    parser.add_argument('--probe', choices=tuple(PROBE_ENTRY_POINTS), default='templates')
    parser.add_argument('--ios-family', choices=('iPhone', 'iPad', 'iPhone Duo'), default='iPhone')
    parser.add_argument('--duoctl', type=Path, help='Reviewed simulator-only touch helper for iOS link acceptance')
    args = parser.parse_args()
    if args.platform == 'ios' and (args.ios_shell_receipt is not None) == args.build_ios_shell:
        parser.error('iOS requires exactly one of --ios-shell-receipt or --build-ios-shell')
    if args.probe == 'calibration' and (args.platform != 'android' or args.android_shell_receipt is None):
        parser.error('Calibration requires Android and an explicit source-verified QA shell receipt')
    if args.probe == 'palm' and args.platform == 'ios' and args.ios_family != 'iPad':
        parser.error('Pencil hover observer acceptance requires --ios-family iPad')
    if args.probe == 'links' and args.platform == 'ios' and (args.ios_family != 'iPhone Duo' or args.duoctl is None):
        parser.error('iOS link acceptance requires --ios-family \'iPhone Duo\' and --duoctl for genuine simulator touches')
    return args


def probe_profile(probe):
    """Bundle, entry point and result file for the selected notebook probe."""
    entry_point, result_name = PROBE_ENTRY_POINTS[probe]
    return dict(bundle=NOTEBOOK_QA_BUNDLE, entry_point=entry_point, result_name=result_name)


def _verified_ios_shell_app(receipt_path, probe, source_identity, output):
    """Return the compiled simulator app of a verified shell receipt, recording the receipt."""
    receipt = json.loads(receipt_path.read_text())
    if probe == 'links':
        from mobile_build.validation.app_shell.drawer_privacy import verify_shell
        verified = verify_shell(receipt, source_identity['logistics_commit'])
        verified['scope'] = 'PDF/notebook link simulator acceptance; no physical device input'
        (output / 'verified-ios-shell.json').write_text(json.dumps(verified, indent=2))
    source_app = Path(receipt['app'])
    if not source_app.is_dir():
        raise ValueError('Verified simulator shell no longer exists')
    (output / 'compiled-shell.json').write_text(json.dumps(receipt, indent=2))
    return source_app


def run_ios_probe(args, driver, work, payload, output, env, source_identity, profile):
    """Run the probe on a verified (or freshly compiled) disposable iOS Simulator shell."""
    source_app = None
    if args.ios_shell_receipt is not None:
        source_app = _verified_ios_shell_app(args.ios_shell_receipt, args.probe, source_identity, output)
    driver.run_ios(work, payload, output, env, family=args.ios_family, source_app=source_app, duoctl=args.duoctl, **profile)


def run_android_probe(args, driver, source, work, payload, output, env, options, profile):
    """Run the probe in a restaged verified QA APK, or in a fresh isolated QA build."""
    if args.android_shell_receipt is not None:
        (work / 'repack').mkdir()
        apk = restage_android_shell(args.android_shell_receipt, source, work, output, env,
                                    probe=profile['entry_point'].rsplit('.', 1)[1])
        driver.exercise_android_app(apk, work, output, env, options,
            startup_timeout=240, install_timeout=90, probe_timeout=180, **profile)
    else:
        driver.run_android(work, payload, output, env, options,
                           probe_timeout=420 if args.probe == 'templates' else None, **profile)


def main():
    """Run one notebook probe from a committed revision in an owned scratch workspace."""
    args = parse_arguments()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    options = manager_options(REPO)
    env = mobile_tool_environment(options)
    env['PATH'] = str(go_bin()) + os.pathsep + env['PATH']
    os.environ.update(env)
    with scratch(REPO) as work:
        adopt_deploy_workspace(env, work)
        env['XDG_CACHE_HOME'] = str(work / 'probe-tools')
        copy_mobile_pyproject(REPO, work)
        record_owned_workspace(output, work)
        source, captured = materialize_committed_source(REPO, work, output, args.revision)
        driver = load_frozen_probe_runner(source, 'notebook_native_driver')
        payload = stage_recorded_payload(source, work, output)
        profile = probe_profile(args.probe)
        try:
            if args.platform == 'ios':
                run_ios_probe(args, driver, work, payload, output, env, captured, profile)
            else:
                run_android_probe(args, driver, source, work, payload, output, env, options, profile)
        finally:
            if args.platform == 'android' and args.probe in ('palm', 'links') and args.android_shell_receipt is None:
                retain_fresh_qa_package(work, output, name=args.probe)
            extract_report_artifacts(output, args.platform, 'template-evidence', 'Unexpected template evidence name')


if __name__ == '__main__':
    main()
