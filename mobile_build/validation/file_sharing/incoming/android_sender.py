"""Build disposable, debuggable Android fixture APKs (the SendFile06 sender and similar endpoints)."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from mobile_build.validation.file_sharing.evidence import require, write_json
from mobile_build.validation.file_sharing.incoming.android_device import SENDER, content_digest

SENDER_SOURCE = Path(__file__).resolve().parents[3] / 'native_tests/android/incoming'
PLATFORM_JAR = 'platforms/android-36/android.jar'


def build_sender(workspace, sdk, java, output):
    """Build in a caller-owned disposable workspace and record the sender APK hash."""
    return build_fixture_apk(workspace, sdk, java, output, source=SENDER_SOURCE, package=SENDER,
                             activity='IncomingSender', artifact='sender')


def build_fixture_apk(workspace, sdk, java, output, *, source, package, activity, artifact):
    """Compile, sign and verify one single-activity debuggable APK, logging every SDK tool call."""
    project = Path(workspace).resolve() / activity
    sdk, java, output = (Path(path).resolve() for path in (sdk, java, output))
    project.mkdir(parents=True)
    output.mkdir(parents=True, exist_ok=True)
    classes = project / 'classes'
    classes.mkdir()
    sources = ('AndroidManifest.xml', activity + '.java')
    for name in sources:
        shutil.copyfile(source / name, project / name)
    platform = sdk / PLATFORM_JAR
    tools = _latest_build_tools(sdk)
    log = output / (artifact + '-build.log')
    run_tool = _logged_tool_runner(project, java, log)
    log.write_bytes(b'')
    apk = project / (artifact + '.apk')
    _compile_and_sign(run_tool, tools, java, platform, classes, activity, apk)
    run_tool(tools / 'aapt', 'dump', 'badging', apk)
    badging = log.read_text(errors='replace')
    require(f"package: name='{package}'" in badging and '\napplication-debuggable\n' in badging,
            'The fixture APK must have the disposable package identity and allow run-as')
    write_json(output / (artifact + '-apk.json'), dict(apk=str(apk), package=package, sdk=str(sdk),
               java=str(java), build_tools=tools.name, **content_digest(apk.read_bytes()),
               sources={name: content_digest((project / name).read_bytes()) for name in sources}))
    return apk


def _latest_build_tools(sdk):
    versions = sorted((path for path in (sdk / 'build-tools').iterdir()
                       if re.fullmatch(r'\d+(\.\d+)+', path.name)),
                      key=lambda path: tuple(map(int, path.name.split('.'))))
    require(versions, f'No Android build tools installed under {sdk}')
    return versions[-1]


def _logged_tool_runner(project, java, log):
    """Return a callable that runs one SDK tool in project and appends its command and output to log."""
    environment = dict(os.environ, JAVA_HOME=str(java), PATH=str(java / 'bin') + os.pathsep + os.environ['PATH'])

    def run_tool(*args):
        with log.open('ab') as stream:
            stream.write(('$ ' + shlex.join(map(str, args)) + '\n').encode())
            stream.flush()
            subprocess.run(args, cwd=project, env=environment, timeout=90, check=True,
                           stdout=stream, stderr=subprocess.STDOUT)

    return run_tool


def _compile_and_sign(run_tool, tools, java, platform, classes, activity, apk):
    run_tool(tools / 'aapt2', 'link', '--manifest', 'AndroidManifest.xml', '-I', platform,
             '-o', 'resources.apk')
    run_tool(java / 'bin/javac', '--release', '8', '-classpath', platform, '-d', classes,
             activity + '.java')
    run_tool(tools / 'd8', '--min-api', '26', '--lib', platform, '--output', classes.parent,
             *sorted(classes.rglob('*.class')))
    run_tool(tools / 'aapt', 'add', 'resources.apk', 'classes.dex')
    run_tool(tools / 'zipalign', '-f', '4', 'resources.apk', 'aligned.apk')
    run_tool(java / 'bin/keytool', '-genkeypair', '-keystore', 'debug.jks',
             '-storepass', 'android', '-keypass', 'android', '-alias', 'androiddebugkey',
             '-keyalg', 'RSA', '-dname', 'CN=Disposable Logistics Transfer Fixture', '-validity', '7')
    run_tool(tools / 'apksigner', 'sign', '--ks', 'debug.jks', '--ks-pass', 'pass:android',
             '--out', apk, 'aligned.apk')
    run_tool(tools / 'apksigner', 'verify', '--verbose', apk)
