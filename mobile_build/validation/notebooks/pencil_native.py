"""Compile exact native Pencil producer + synthetic UIKit fixtures, owned Simulator only.

This is transport/ABI evidence, never a physical Pencil or Logistics release pass.
No existing simulator is selected, no personal device is queried, no package is
installed outside the newly created SDK-owned disposable Simulator.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import time
from uuid import uuid4

from build_manager.apple_simulators import AppleSimulators
from logistics_build.build_retention import scratch

BUNDLE = 'io.github.ispaure.logisticsnotebooknativeqa'
MAIN = r'''
#import "producer.m"
#import "checks.m"
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
static void LGStage(const char *stage) {
    fprintf(stderr,"LG_NATIVE_QA_STAGE=%s\n",stage); fflush(stderr);
    const char *path=getenv("LOGISTICS_NATIVE_QA_STAGE_PATH");
    if(path){int fd=open(path,O_WRONLY|O_CREAT|O_APPEND,0600);if(fd>=0){write(fd,stage,strlen(stage));write(fd,"\n",1);close(fd);}}
}
static void LGException(NSException *exception) {
    fprintf(stderr,"LG_NATIVE_QA_EXCEPTION=%s: %s\n",exception.name.UTF8String,exception.reason.UTF8String);fflush(stderr);
}
@interface LGNotebookNativeQAScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation LGNotebookNativeQAScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    LGStage("scene-connect-enter");
    self.window=[[LogisticsNotebookInputWindow alloc] initWithFrame:((UIWindowScene *)scene).coordinateSpace.bounds];
    self.window.windowScene=(UIWindowScene *)scene;
    LGNotebookRequire([self.window isKindOfClass:LogisticsNotebookInputWindow.class] &&
        ((LogisticsNotebookInputWindow *)self.window).notebookBindings!=nil,@"Producer initializer did not create binding registry");
    LGStage("native-window-created");
    self.window.rootViewController=[UIViewController new];
    [self.window makeKeyAndVisible];
    LGStage("native-window-visible");
    dispatch_async(dispatch_get_main_queue(), ^{
        LGStage("fixture-enter");
        NSDictionary *result=[LogisticsNotebookNativeChecks runOnWindow:self.window];
        LGStage("fixture-returned");
        NSString *cache=NSSearchPathForDirectoriesInDomains(NSCachesDirectory,NSUserDomainMask,YES).firstObject;
        NSData *data=[NSJSONSerialization dataWithJSONObject:result options:0 error:NULL];
        BOOL written=[data writeToFile:[cache stringByAppendingPathComponent:@"native-pencil-result.json"] atomically:YES];
        LGStage(written ? "result-published" : "result-write-failed");
    });
}
@end
@interface LGNotebookNativeQADelegate : UIResponder <UIApplicationDelegate>
@end
@implementation LGNotebookNativeQADelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    LGStage("application-finished-launching"); return YES;
}
@end
int main(int argc,char **argv) {
    @autoreleasepool {
        LGStage("main-enter");NSSetUncaughtExceptionHandler(LGException);
        return UIApplicationMain(argc,argv,nil,NSStringFromClass(LGNotebookNativeQADelegate.class));
    }
}
'''
FIXTURE = Path(__file__).with_name('native_checks') / 'notebook_native_pen_checks.m'
EXECUTABLE = 'NativePencilQA'
STAGE_LOG = 'Library/Caches/native-pencil-stages.log'
RESULT_FILE = 'Library/Caches/native-pencil-result.json'
STAGE_LOG_READ_LIMIT = 16384
RESULT_SIZE_LIMIT = 65536
RESULT_TIMEOUT = 120
CRASH_REPORT_SCAN_LIMIT = 12
CRASH_REPORT_SIZE_LIMIT = 4 * 1024 * 1024
SIMULATOR_ARCHITECTURES = {'arm64': 'arm64', 'x86_64': 'x86_64'}


def file_sha256(path):
    """Hex SHA-256 of the file at ``path``."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def app_info_plist():
    """Info.plist bytes for the single-scene QA app hosting the native producer."""
    return plistlib.dumps(dict(CFBundleIdentifier=BUNDLE,
        CFBundleExecutable=EXECUTABLE, CFBundleName=EXECUTABLE,
        CFBundlePackageType='APPL', CFBundleVersion='1', CFBundleShortVersionString='1.0',
        LSRequiresIPhoneOS=True, UIDeviceFamily=[1, 2], UILaunchScreen={},
        UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False,
            UISceneConfigurations={'UIWindowSceneSessionRoleApplication': [dict(
                UISceneConfigurationName='Native Pencil QA',
                UISceneDelegateClassName='LGNotebookNativeQAScene')]})))


def parse_arguments():
    """Parse the reviewed source hashes, toolchain and simulator selection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--producer', type=Path, required=True)
    parser.add_argument('--producer-sha256', required=True)
    parser.add_argument('--fixture-sha256', required=True)
    parser.add_argument('--developer-dir', type=Path, required=True)
    parser.add_argument('--device-type', required=True)
    parser.add_argument('--runtime', required=True)
    parser.add_argument('--output', type=Path, required=True)
    return parser.parse_args()


class NativePencilRun:
    """One compile/install/launch/observe/cleanup pass on a newly created owned Simulator."""

    def __init__(self, args, output):
        self.args = args
        self.output = output
        self.env = dict(os.environ, DEVELOPER_DIR=str(args.developer_dir.resolve()))
        self.result = dict(success=False, diagnostic_only=True, physical_pencil_tested=False,
                           native_transport_only=True, source_sha256=args.producer_sha256,
                           fixture_sha256=args.fixture_sha256, bundle=BUNDLE)
        self.simulators = AppleSimulators(self.env)
        self.simulator = None
        self.device = None
        self.name = 'Build Manager Native Pencil QA ' + uuid4().hex

    def run_logged(self, argv, timeout=120):
        """Run a toolchain command, append its output to native-build.log and return its stdout."""
        completed = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=timeout)
        with (self.output / 'native-build.log').open('a') as log:
            log.write(completed.stdout)
            log.write(completed.stderr)
        completed.check_returncode()
        return completed.stdout.strip()

    def record_stage(self, stage):
        """Append a host driver stage with its monotonic time to driver-stages.jsonl."""
        with (self.output / 'driver-stages.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(stage=stage, monotonic=time.monotonic())) + '\n')

    def execute(self):
        """Run the whole pass; always remove the owned Simulator and write native-pencil-proof.json."""
        try:
            self.record_stage('scratch-enter')
            with scratch(self.args.project_root.resolve()) as work:
                app = self.compile_signed_app(work)
                self.create_and_boot_simulator()
                self.simulators.invoke('install', self.device, str(app), timeout=120)
                self.record_stage('app-installed')
                self.launch_and_await_result()
                if not self.result['success']:
                    raise RuntimeError('Native Pencil fixture reported failure')
        except Exception as error:
            self.result['error'] = str(error)
            self.record_stage('failed-before-cleanup')
            self.capture_matching_crash_reports()
            raise
        finally:
            try:
                self.remove_owned_simulator()
            finally:
                (self.output / 'native-pencil-proof.json').write_text(json.dumps(self.result, indent=2) + '\n')

    def compile_signed_app(self, work):
        """Copy the reviewed sources into ``work``, compile them for the Simulator and ad-hoc sign the app."""
        shutil.copyfile(self.args.producer, work / 'producer.m')
        shutil.copyfile(FIXTURE, work / 'checks.m')
        if file_sha256(work / 'producer.m') != self.args.producer_sha256 or file_sha256(work / 'checks.m') != self.args.fixture_sha256:
            raise ValueError('Native source copy changed')
        (work / 'main.m').write_text(MAIN)
        app = work / (EXECUTABLE + '.app')
        app.mkdir()
        sdk = self.run_logged(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], timeout=30)
        architecture = SIMULATOR_ARCHITECTURES.get(platform.machine())
        if architecture is None:
            raise ValueError('Unsupported host Simulator architecture')
        self.run_logged(['xcrun', '--sdk', 'iphonesimulator', 'clang', '-fobjc-arc', '-arch', architecture,
             '-isysroot', sdk, '-mios-simulator-version-min=15.0', str(work / 'main.m'),
             '-framework', 'Foundation', '-framework', 'UIKit', '-framework', 'WebKit',
             '-framework', 'JavaScriptCore', '-o', str(app / EXECUTABLE)])
        (app / 'Info.plist').write_bytes(app_info_plist())
        self.run_logged(['codesign', '--force', '--sign', '-', str(app)], timeout=30)
        self.result.update(binary_sha256=file_sha256(app / EXECUTABLE), architecture=architecture,
                           toolchain=self.simulators.toolchain())
        self.record_stage('compile-codesign-complete')
        return app

    def create_and_boot_simulator(self):
        """Borrow a shared Simulator (or create a uniquely named owned one), record it and boot it."""
        from logistics_build.simulator_leases import Simulator
        self.simulator = Simulator(self.simulators, self.name, self.args.device_type, self.args.runtime,
                                   purpose='Logistics native pencil', environment=self.env)
        self.device = self.simulator.acquire()
        self.name = self.simulator.name
        (self.output / 'owned-simulator.json').write_text(json.dumps(self.simulator.record(
            runtime=self.args.runtime, model=self.args.device_type, owned=not self.simulator.shared), indent=2) + '\n')
        self.record_stage('simulator-created')
        self.simulator.boot()
        self.record_stage('simulator-booted')

    def launch_and_await_result(self):
        """Launch the QA app with console capture, then wait for its bounded result."""
        container = Path(self.simulators.invoke('get_app_container', self.device, BUNDLE, 'data', timeout=30))
        self.simulators.environment['SIMCTL_CHILD_LOGISTICS_NATIVE_QA_STAGE_PATH'] = str(container / STAGE_LOG)
        launched = self.simulators.invoke('launch', '--stdout=' + str(self.output / 'app-stdout.log'),
            '--stderr=' + str(self.output / 'app-stderr.log'), self.device, BUNDLE, timeout=60)
        (self.output / 'launch-receipt.txt').write_text(launched + '\n')
        self.record_stage('app-launched')
        self.result['launch_receipt'] = launched
        pid_text = launched.rsplit(':', 1)[-1].strip()
        pid = int(pid_text) if pid_text.isdecimal() else None
        self.result['original_pid'] = pid
        self.await_native_result(container, pid)

    def await_native_result(self, container, pid):
        """Mirror the app's stage log and return once it publishes its result; fail if the process dies first."""
        stage_path = container / STAGE_LOG
        report = container / RESULT_FILE
        deadline = time.monotonic() + RESULT_TIMEOUT
        while time.monotonic() < deadline:
            if stage_path.is_file():
                observed_stages = stage_path.read_bytes()[:STAGE_LOG_READ_LIMIT].decode('utf-8', errors='replace')
                (self.output / 'app-stages.log').write_text(observed_stages)
            if report.is_file():
                raw = report.read_bytes()
                if len(raw) > RESULT_SIZE_LIMIT:
                    raise ValueError('Native QA report exceeds bounded contract')
                try:
                    native = json.loads(raw)
                except json.JSONDecodeError:
                    time.sleep(.1)  # Partially written; reread without the process check.
                    continue
                self.result['native'] = native
                self.result['success'] = native.get('success') is True and native.get('native_transport_only') is True
                return
            if pid is not None:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    self.result['original_process_dead'] = True
                    raise RuntimeError('Original QA process exited before result; inspect launch console/stages and matching IPS')
            time.sleep(.2)
        raise TimeoutError('Native QA app did not publish its bounded result; inspect app-stages.log and launch console')

    def capture_matching_crash_reports(self):
        """Copy recent NativePencilQA crash reports for the launched pid; never mask the original error."""
        pid = self.result.get('original_pid')
        self.result['matching_crash_reports'] = []
        try:
            if type(pid) is int:
                reports = sorted((Path.home() / 'Library/Logs/DiagnosticReports').glob(EXECUTABLE + '-*.ips'),
                                 reverse=True)[:CRASH_REPORT_SCAN_LIMIT]
                for path in reports:
                    if path.stat().st_size > CRASH_REPORT_SIZE_LIMIT:
                        continue
                    raw = path.read_bytes()
                    if re.search(rb'"pid"\s*:\s*' + str(pid).encode() + rb'\b', raw):
                        target = self.output / path.name
                        target.write_bytes(raw)
                        self.result['matching_crash_reports'].append(target.name)
        except Exception as diagnostic_error:
            self.result['crash_capture_error'] = str(diagnostic_error)

    def remove_owned_simulator(self):
        """Delete the Simulator this run created, or give a borrowed one back, and verify it."""
        if self.device is None:
            self.result['cleanup_verified'] = True
            return
        self.record_stage('cleanup-enter')
        self.simulator.release()
        if self.simulator.shared:
            # The Manager reset it: the app is gone and the device is shut down.
            row = self.simulators.matching(self.device, self.name, timeout=5)
            self.result['cleanup_verified'] = row is not None and row['state'] == 'Shutdown'
            self.result['simulator_returned'] = True
        else:
            self.result['cleanup_verified'] = self.simulators.matching(self.device, self.name, timeout=5) is None
        if not self.result['cleanup_verified']:
            raise RuntimeError('Owned native QA simulator remained')


def main():
    """Verify the reviewed native bytes, run one owned-Simulator pass and print its summary."""
    args = parse_arguments()
    if file_sha256(args.producer) != args.producer_sha256 or file_sha256(FIXTURE) != args.fixture_sha256:
        raise ValueError('Reviewed native source/fixture bytes changed before preparation')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    pencil_run = NativePencilRun(args, output)
    pencil_run.execute()
    result = pencil_run.result
    print(json.dumps(dict(success=result['success'], cleanup_verified=result['cleanup_verified'],
                          cases=result['native']['cases'], diagnostic_only=True)))


if __name__ == '__main__':
    main()
