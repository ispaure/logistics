"""Generate the disposable iOS sender's Xcode project and run xcodebuild with a logged, killable process group."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import time
from typing import NamedTuple
from xml.etree import ElementTree as ET

SENDER_BUNDLE = 'io.github.ispaure.logisticsincomingsender'
TEST_BUNDLE = f'{SENDER_BUNDLE}.uitests'
RUNNER_BUNDLE = f'{TEST_BUNDLE}.xctrunner'
SOURCES = Path(__file__).resolve().parents[3] / 'native_tests' / 'ios'
SENDER_SOURCE_FILES = ('IncomingSender.m', 'IncomingFilesUITests.swift')
BUILD_PHASE_MASK = '2147483647'


class _Target(NamedTuple):
    name: str
    source: str
    file_type: str
    product_type: str
    product: str
    bundle: str


SENDER_TARGET = _Target('Sender', 'IncomingSender.m', 'sourcecode.c.objc', 'application', 'Sender.app', SENDER_BUNDLE)
TEST_TARGET = _Target('IntakeTests', 'IncomingFilesUITests.swift', 'sourcecode.swift', 'bundle.ui-testing',
                      'IntakeTests.xctest', TEST_BUNDLE)


class _ProjectObjects:
    """pbxproj objects keyed by stable identifiers derived from their labels."""

    def __init__(self):
        self.objects = {}

    def add(self, label, kind, **properties):
        identifier = sha256(label.encode()).hexdigest()[:24].upper()
        self.objects[identifier] = dict(isa=kind, **properties)
        return identifier

    def configuration_list(self, name, settings):
        """Add a Debug-only configuration list for name and return its identifier."""
        config = self.add(f'{name} Debug', 'XCBuildConfiguration', name='Debug', buildSettings=settings)
        return self.add(f'{name} configurations', 'XCConfigurationList', buildConfigurations=[config],
                        defaultConfigurationIsVisible='0', defaultConfigurationName='Debug')


def _write_sender_info_plist(workspace):
    plist = workspace / 'Sender-Info.plist'
    plist.write_bytes(plistlib.dumps({
        'CFBundleDisplayName': 'Incoming Sender',
        'UIApplicationSceneManifest': {'UIApplicationSupportsMultipleScenes': False},
        'UILaunchScreen': {},
        'UIFileSharingEnabled': True,
        'LSSupportsOpeningDocumentsInPlace': True,
    }))
    return plist


def _target_settings(target, info_plist):
    settings = dict(PRODUCT_BUNDLE_IDENTIFIER=target.bundle, PRODUCT_NAME=target.name,
                    GENERATE_INFOPLIST_FILE='YES', CLANG_ENABLE_OBJC_ARC='YES',
                    CLANG_ENABLE_MODULES='YES', SWIFT_VERSION='5.0',
                    LD_RUNPATH_SEARCH_PATHS=['$(inherited)', '@executable_path/Frameworks',
                                             '@loader_path/Frameworks'])
    if target is SENDER_TARGET:
        settings.update(INFOPLIST_FILE=info_plist.name,
                        OTHER_LDFLAGS=['-framework', 'UIKit', '-framework', 'UniformTypeIdentifiers'])
    else:
        settings['TEST_TARGET_NAME'] = 'Sender'
    return settings


def _add_target(objects, workspace, target, info_plist):
    """Snapshot the target's source into workspace and add its file, product and build objects."""
    shutil.copyfile(SOURCES / target.source, workspace / target.source)
    source = objects.add(target.source, 'PBXFileReference', lastKnownFileType=target.file_type,
                         path=target.source, sourceTree='<group>')
    product = objects.add(target.product, 'PBXFileReference',
                          explicitFileType='wrapper.application' if target is SENDER_TARGET else 'wrapper.cfbundle',
                          path=target.product, sourceTree='BUILT_PRODUCTS_DIR')
    build_file = objects.add(f'{target.source} build file', 'PBXBuildFile', fileRef=source)
    build_sources = objects.add(f'{target.name} sources', 'PBXSourcesBuildPhase', buildActionMask=BUILD_PHASE_MASK,
                                files=[build_file], runOnlyForDeploymentPostprocessing='0')
    frameworks = objects.add(f'{target.name} frameworks', 'PBXFrameworksBuildPhase',
                             buildActionMask=BUILD_PHASE_MASK, files=[], runOnlyForDeploymentPostprocessing='0')
    native = objects.add(target.name, 'PBXNativeTarget', name=target.name, productName=target.name,
                         productReference=product, productType=f'com.apple.product-type.{target.product_type}',
                         buildConfigurationList=objects.configuration_list(
                             target.name, _target_settings(target, info_plist)),
                         buildPhases=[build_sources, frameworks], dependencies=[], buildRules=[])
    return source, product, native


def _write_pbxproj(project, workspace):
    """Write project.pbxproj with the sender app and its UI-test target; return both target identifiers."""
    objects = _ProjectObjects()
    info_plist = _write_sender_info_plist(workspace)
    sources, products, targets = zip(*(_add_target(objects, workspace, target, info_plist)
                                       for target in (SENDER_TARGET, TEST_TARGET)))
    product_group = objects.add('Products', 'PBXGroup', name='Products', children=list(products),
                                sourceTree='<group>')
    main_group = objects.add('Main', 'PBXGroup', children=[*sources, product_group], sourceTree='<group>')
    sender_target, test_target = targets
    root = objects.add('Project', 'PBXProject', compatibilityVersion='Xcode 14.0',
                       buildConfigurationList=objects.configuration_list('Project', dict(
                           SDKROOT='iphoneos', IPHONEOS_DEPLOYMENT_TARGET='15.0', TARGETED_DEVICE_FAMILY='1,2')),
                       mainGroup=main_group, productRefGroup=product_group, targets=list(targets),
                       projectDirPath='', projectRoot='', developmentRegion='en', knownRegions=['en'],
                       attributes={'TargetAttributes': {test_target: {'TestTargetID': sender_target}}})
    proxy = objects.add('Proxy', 'PBXContainerItemProxy', containerPortal=root, proxyType='1',
                        remoteGlobalIDString=sender_target, remoteInfo='Sender')
    dependency = objects.add('Dependency', 'PBXTargetDependency', target=sender_target, targetProxy=proxy)
    objects.objects[test_target]['dependencies'].append(dependency)
    (project / 'project.pbxproj').write_bytes(plistlib.dumps(dict(
        archiveVersion='1', objectVersion='56', classes={}, objects=objects.objects, rootObject=root)))
    return sender_target, test_target


def _write_intake_scheme(project, sender_target, test_target):
    """Write the shared Intake scheme that builds both targets and tests IntakeTests serially."""
    def buildable(parent, identifier, name, product):
        ET.SubElement(parent, 'BuildableReference', BuildableIdentifier='primary',
                      BlueprintIdentifier=identifier, BuildableName=product, BlueprintName=name,
                      ReferencedContainer=f'container:{project.name}')

    scheme = ET.Element('Scheme', LastUpgradeVersion='1600', version='1.3')
    build = ET.SubElement(scheme, 'BuildAction', parallelizeBuildables='NO', buildImplicitDependencies='YES')
    build_entries = ET.SubElement(build, 'BuildActionEntries')
    for identifier, target in ((sender_target, SENDER_TARGET), (test_target, TEST_TARGET)):
        entry = ET.SubElement(build_entries, 'BuildActionEntry', buildForTesting='YES', buildForRunning='YES',
                              buildForProfiling='NO', buildForArchiving='NO', buildForAnalyzing='YES')
        buildable(entry, identifier, target.name, target.product)
    test = ET.SubElement(scheme, 'TestAction', buildConfiguration='Debug',
                         selectedDebuggerIdentifier='Xcode.DebuggerFoundation.Debugger.LLDB',
                         selectedLauncherIdentifier='Xcode.IDEFoundation.Launcher.LLDB')
    entry = ET.SubElement(ET.SubElement(test, 'Testables'), 'TestableReference', skipped='NO', parallelizable='NO')
    buildable(entry, test_target, TEST_TARGET.name, TEST_TARGET.product)
    directory = project / 'xcshareddata' / 'xcschemes'
    directory.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(scheme).write(directory / 'Intake.xcscheme', encoding='utf-8', xml_declaration=True)


def write_sender_project(workspace):
    """Write Sender.xcodeproj (sender app, UI-test target, Intake scheme) and its sources into workspace."""
    project = workspace / 'Sender.xcodeproj'
    project.mkdir(parents=True, exist_ok=True)
    sender_target, test_target = _write_pbxproj(project, workspace)
    _write_intake_scheme(project, sender_target, test_target)
    return project


def xcodebuild_command(project, destination):
    """Return the serial, unsigned xcodebuild prefix for the Intake scheme; callers append the action."""
    return [
        'xcrun', 'xcodebuild', '-project', str(project), '-scheme', 'Intake',
        '-derivedDataPath', str(project.parent / 'DerivedData'),
        '-destination', destination, '-parallel-testing-enabled', 'NO',
        '-maximum-concurrent-test-simulator-destinations', '1',
        'CODE_SIGNING_ALLOWED=NO',
    ]


def run_logged(command, environment, log, timeout, observe=None):
    """Run command in its own session with output in log; return its exit code.

    observe(), when given, is called about every 0.1 s while it runs. Any error, including the
    timeout, terminates the whole process group before propagating.
    """
    with log.open('w', encoding='utf-8') as stream:
        stream.write(json.dumps(command) + '\n')
        stream.flush()
        with subprocess.Popen(command, env=environment, stdout=stream, stderr=subprocess.STDOUT,
                              start_new_session=True) as process:
            try:
                if observe is None:
                    return process.wait(timeout)
                return _wait_while_observing(process, command, timeout, observe)
            except BaseException:
                _stop_process_group(process)
                raise


def _wait_while_observing(process, command, timeout, observe):
    deadline = time.monotonic() + timeout
    while process.poll() is None:
        observe()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, timeout)
        try:
            return process.wait(min(0.1, remaining))
        except subprocess.TimeoutExpired:
            pass
    return process.returncode


def _stop_process_group(process):
    """SIGTERM the group, allow 5 s, then SIGKILL whatever is left."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
