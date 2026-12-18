"""Logistics native/runtime test policy over the disposable Android lifecycle."""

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
import signal
import subprocess
import sys
import time
from uuid import uuid4

from build_manager.android_emulators import AndroidEmulator
from build_manager.native_commands import command, interrupt
from logistics_build.mobile_runtime import checksum


def sdk_build_identity():
    sdk=Path(os.environ['ANDROID_HOME'])
    files=[]
    for group in ('build-tools','platforms','ndk'):
        files.extend((sdk/group).glob('*/source.properties'))
    files.extend(path for path in (sdk/'platform-tools/source.properties',sdk/'cmdline-tools/latest/source.properties') if path.is_file())
    return dict(root=str(sdk),packages={str(path.relative_to(sdk)):checksum(path) for path in sorted(files)})


def retain_test_apk(apk, destination, expected):
    """Publish exact validated bytes outside Gradle's replaceable outputs."""
    import shutil
    import tempfile
    from logistics_build.apk_storage import clone_file

    apk, destination = Path(apk), Path(destination)
    if destination.is_symlink():
        raise ValueError('Retained Android test APK must not be linked.')
    if destination.exists():
        if checksum(destination) != expected or checksum(apk) != expected:
            raise ValueError('Retained Android test APK differs from this build.')
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.test-apk-') as directory:
        temporary = Path(directory) / destination.name
        if sys.platform != 'darwin' or not clone_file(apk, temporary):
            with apk.open('rb') as source, temporary.open('xb') as stream:
                shutil.copyfileobj(source, stream)
                stream.flush()
                os.fsync(stream.fileno())
        temporary.chmod(0o600)
        if checksum(temporary) != expected or checksum(apk) != expected:
            raise ValueError('Android test APK changed while retaining validated bytes.')
        os.replace(temporary, destination)
        return destination


def verify_test_apk(root, report):
    """The native runner must consume the same bytes as the durable evidence."""
    mutable = Path(root)/'mobile_build/build/logisticsmobile/android/gradle/app/build/outputs/apk/debug/app-debug.apk'
    retained = Path(report['apk'])
    if (not retained.is_file() or not mutable.is_file()
            or checksum(retained) != report['apk_sha256'] or checksum(mutable) != report['apk_sha256']):
        raise ValueError('Native Android test APK differs from retained build evidence.')
    return report['apk_sha256']


def build(root, output):
    mobile=root/'mobile_build'
    apk=mobile/'build/logisticsmobile/android/gradle/app/build/outputs/apk/debug/app-debug.apk'
    record=mobile/'build/manager-android-cache.json'
    source=json.loads((root/'.manager-source.json').read_text())['source']
    key=dict(source=source,sdk=sdk_build_identity(),java=subprocess.check_output([str(Path(os.environ['JAVA_HOME'])/'bin/java'),'-version'],stderr=subprocess.STDOUT,text=True).strip(),
             briefcase=subprocess.check_output([sys.executable,'-m','briefcase','--version'],text=True).strip())
    started=time.monotonic();reused=False
    if record.exists():
        saved=json.loads(record.read_text())
        reused=saved['key']==key and apk.exists() and saved['apk_sha256']==checksum(apk)
    if not reused:
        from logistics_build.mobile_payload import stage_payload
        stage_payload(root, sys.executable, command)
        command([sys.executable,'cloud_build.py','licenses','--platform','android'],mobile)
        command([sys.executable,'-m','briefcase','create','android','--no-input'],mobile)
        command([sys.executable,'cloud_build.py','android'],mobile)
        command([sys.executable,'-m','briefcase','build','android','--test','--no-input'],mobile)
    from mobile_build.validation.native_suite.prebuilt_apps import verify_prebuilt_android
    os.chdir(mobile)
    verify_prebuilt_android(manager_source=source)
    key['sdk']=sdk_build_identity()
    digest=checksum(apk)
    retained=retain_test_apk(apk,output.parent/'validated-test.apk',digest)
    value=dict(key=key,apk=str(retained),built_apk=str(apk),apk_sha256=digest,reused=reused,seconds=time.monotonic()-started,status='passed')
    record.write_text(json.dumps(value,indent=2)+'\n');output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(value,indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['build','ready','native','runtime','cleanup'])
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--result',type=Path)
    parser.add_argument('--runtime-cache',type=Path)
    parser.add_argument('--image',default='system-images;android-36;google_apis;arm64-v8a')
    parser.add_argument('--model',default='pixel_9')
    args=parser.parse_args()
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,interrupt)
    emulator=AndroidEmulator(os.environ['ANDROID_HOME'],args.workspace)
    if args.action=='build':return build(args.root,args.result)
    if args.action=='cleanup':return emulator.cleanup()
    if args.action=='ready':
        try:
            started=time.monotonic();record=emulator.start(args.image,args.model)
            record.update(abi=emulator.invoke('-s',record['serial'],'shell','getprop','ro.product.cpu.abi'),
                          api_level=emulator.invoke('-s',record['serial'],'shell','getprop','ro.build.version.sdk'),
                          android_build=emulator.invoke('-s',record['serial'],'shell','getprop','ro.build.fingerprint'),
                          readiness_seconds=time.monotonic()-started,status='ready')
            if record['abi']!='arm64-v8a':raise ValueError('Selected Mac ARM plan requires an ARM64 Android runtime.')
            args.result.parent.mkdir(parents=True,exist_ok=True);args.result.write_text(json.dumps(record,indent=2)+'\n')
        except BaseException:
            emulator.cleanup();raise
        return
    record=json.loads(emulator.marker.read_text());emulator.verify(record)
    args.result.parent.mkdir(parents=True,exist_ok=True)
    if args.action=='runtime':
        from logistics_build.mobile_runtime import test
        return test(args.root, args.runtime_cache, record['serial'], args.result,
                    storage_root=os.environ.get('LOGISTICS_STORAGE_OWNER_ROOT'))
    from mobile_build.validation.native_suite.evidence_retention import collect_owned_android_evidence
    from mobile_build.validation.native_suite.runner import run
    logs = args.result.parent / ('native-attempt-' + uuid4().hex)
    logs.mkdir()
    print('Native Android evidence: ' + str(logs), flush=True)
    args.result.unlink(missing_ok=True)
    os.chdir(args.root/'mobile_build')
    try:
        binding = json.loads((args.result.parent / 'build.json').read_text())
        verify_test_apk(args.root, binding)
        report=run('android',record['serial'],local=True,no_update=True,logs=logs,
                   evidence_collector=lambda device, started_ns, logs: collect_owned_android_evidence(
                       emulator, record, device, started_ns, logs))
        report['tested_apk_sha256']=verify_test_apk(args.root,binding)
    except BaseException as error:
        report = dict(status='cancelled' if isinstance(error, KeyboardInterrupt) else 'failed', error=str(error))
        raise
    finally:
        report['diagnostics'] = str(logs)
        args.result.write_text(json.dumps(report, indent=2) + '\n')


if __name__=='__main__':main()
