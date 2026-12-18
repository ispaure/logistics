"""Disposable Android QA shell shared by the PiP and audio-tail checks: project, build and emulator steps."""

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
import shutil
import subprocess
import time

from mobile_build.build_support.video_build import ANDROID_VLC_DEPENDENCY
from mobile_build.deployment import manager_settings

ROOT = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsvideopipqa'


def write_qa_shell_project(project, activity='VideoPipQAActivity', *, config_changes=''):
    """Write a Gradle project compiling production video Java with one native check activity.

    Returns the app's assets folder (not yet created) and the Java sources it compiles.
    """
    template = ROOT / 'mobile_build/build/logisticsmobile/android/gradle'
    shutil.copytree(template / 'gradle', project / 'gradle', dirs_exist_ok=True)
    shutil.copy2(template / 'gradlew', project / 'gradlew')
    (project / 'settings.gradle').write_text("include ':app'\n")
    (project / 'gradle.properties').write_text('android.useAndroidX=true\norg.gradle.jvmargs=-Xmx1024m\n')
    (project / 'build.gradle').write_text("""buildscript {
        repositories { google(); mavenCentral() }
        dependencies { classpath 'com.android.tools.build:gradle:9.3.1' }
    }
    allprojects { repositories { google(); mavenCentral() } }
    """)
    app = project / 'app'
    (app / 'src/main/java').mkdir(parents=True, exist_ok=True)
    native = ROOT / 'Python/features/video/mobile/android'
    fixture = ROOT / 'mobile_build/validation/video/native_checks' / (activity + '.java')
    shutil.copy2(fixture, app / 'src/main/java' / fixture.name)
    (app / 'build.gradle').write_text("""apply plugin: 'com.android.application'
    android {
        namespace 'io.github.ispaure.logisticsvideopipqa'
        compileSdk 36
        defaultConfig {
            applicationId 'io.github.ispaure.logisticsvideopipqa'
            minSdk 30
            targetSdk 36
            versionCode 1
            versionName '1'
            ndk { abiFilters 'arm64-v8a' }
        }
        compileOptions { sourceCompatibility JavaVersion.VERSION_1_8; targetCompatibility JavaVersion.VERSION_1_8 }
        sourceSets.main.java.srcDir(""" + json.dumps(str(native)) + """)
    }
    dependencies {
        implementation '""" + ANDROID_VLC_DEPENDENCY + """'
        implementation 'androidx.appcompat:appcompat:1.7.1'
        implementation 'com.google.android.material:material:1.12.0'
        implementation 'androidx.constraintlayout:constraintlayout:1.1.3'
        implementation 'androidx.swiperefreshlayout:swiperefreshlayout:1.1.0'
        implementation 'androidx.webkit:webkit:1.15.0'
        implementation 'androidx.window:window-java:1.4.0'
    }
    """)
    (app / 'src/main/AndroidManifest.xml').write_text("""<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET"/>
    <application android:theme="@android:style/Theme.Material.Light.NoActionBar" android:label="Video PiP QA">
    <activity android:name="io.github.ispaure.logistics.video.""" + activity + """" android:exported="true"
        android:supportsPictureInPicture="true" android:resizeableActivity="true"
        android:configChanges="orientation|keyboardHidden|screenSize|smallestScreenSize|screenLayout|uiMode""" + config_changes + """">
        <intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter>
    </activity></application></manifest>""")
    return app / 'src/main/assets', [*native.rglob('*.java'), fixture]


def write_source_hashes(output, sources):
    """Record the SHA-256 of every compiled source in ``source.json``."""
    (output / 'source.json').write_text(json.dumps({
        str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest() for path in sources
    }, indent=2))


def manager_android_environment():
    """Return the Manager settings and an environment for their pinned Android SDK and JDK."""
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    sdk = options['tools.android_sdk']
    return options, dict(os.environ, ANDROID_HOME=sdk, ANDROID_SDK_ROOT=sdk, JAVA_HOME=options['tools.java'])


def build_debug_apk(project, env, log_path, *, timeout):
    """Assemble the shell offline, logging Gradle output; return the Debug APK path."""
    with log_path.open('w') as log:
        subprocess.run([str(project / 'gradlew'), '--offline', '--no-daemon', 'assembleDebug'], cwd=project,
                       env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=True)
    return project / 'app/build/outputs/apk/debug/app-debug.apk'


def activity_component(activity):
    """Return the ``am start -n`` component of a native check activity."""
    return BUNDLE + '/io.github.ispaure.logistics.video.' + activity


def install_awake(emulator, serial, apk):
    """Install the shell, then keep the emulator screen on, unlocked and tutorial-free."""
    emulator.invoke('-s', serial, 'install', str(apk), timeout=180)
    emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'system', 'screen_off_timeout', '600000')
    # The OS tutorial can take focus after first entering immersive mode.
    emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
    emulator.invoke('-s', serial, 'shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
    emulator.invoke('-s', serial, 'shell', 'wm', 'dismiss-keyguard')


def read_cache_file(emulator, serial, env, name):
    """Return the raw bytes of a file in the shell's cache (empty while it is absent)."""
    return subprocess.run([str(emulator.adb), '-s', serial, 'exec-out', 'run-as', BUNDLE,
        'cat', 'cache/' + name], env=env, capture_output=True, timeout=15).stdout


def read_cache_json(emulator, serial, env, name):
    """Return a JSON file from the shell's cache, or None while it is absent or partly written."""
    try:
        return json.loads(read_cache_file(emulator, serial, env, name))
    except (ValueError, UnicodeDecodeError):
        return None


def capture_screen(emulator, serial, env):
    """Return a PNG screenshot of the emulator display."""
    return subprocess.check_output([str(emulator.adb), '-s', serial, 'exec-out', 'screencap', '-p'],
                                   env=env, timeout=15)


def wait_for_result(emulator, serial, env, name, *, seconds, timeout_message, before_each_read):
    """Call ``before_each_read`` and poll a cached JSON result until it appears or time runs out."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        before_each_read()
        result = read_cache_json(emulator, serial, env, name)
        if result is not None:
            return result
        time.sleep(.3)
    raise TimeoutError(timeout_message)


def copy_emulator_files(emulator, output, names):
    """Copy the removed emulator's lease and log, when present, under their evidence names."""
    for source, destination in names.items():
        evidence = emulator.workspace / source
        if evidence.is_file():
            shutil.copy2(evidence, output / destination)
