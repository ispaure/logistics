"""Build and link the pinned read-only rclone bridge into generated native apps."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tomllib

if __package__:
    from .build_support import camera_build, icon_build, privacy_build, scene_build, incoming_build, video_build, wifi_build, widget_build, lm_build, license_build
    from .deployment.deployment_paths import output_root
else:
    from build_support import camera_build, icon_build, privacy_build, scene_build, incoming_build, video_build, wifi_build, widget_build, lm_build, license_build
    from deployment.deployment_paths import output_root

ROOT = Path(__file__).resolve().parent
FLAGS = '-s -w -X github.com/rclone/rclone/fs.Version=v1.74.1'


def ios_compiler(target, sdk_path):
    # Go parses CC into arguments; the SDK may live in "Xcode 27.1.app".
    return shlex.join(['clang', '-target', target, '-isysroot', sdk_path])


def pinned_go_environment(environ, root=ROOT.parent):
    """The environment with the project's prepared Go first on PATH.

    Build Manager adds the pinned Go to PATH for its own runs; direct commands
    such as ``python -m mobile_build.deployment.device_tools deploy`` find the
    same toolchain here. Without a prepared toolchain the environment is
    unchanged, so the missing-Go message still applies.
    """
    locations = Path(root) / 'logistics_build/locations.py'
    if not locations.is_file():
        return dict(environ)
    spec = importlib.util.spec_from_file_location('logistics_pinned_locations', locations)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not module.go_executable().is_file():
        return dict(environ)
    folder, path = str(module.go_bin()), environ.get('PATH', '')
    if folder in path.split(os.pathsep):
        return dict(environ)
    return dict(environ, PATH=folder + os.pathsep + path if path else folder)


def run(*args, env=None, cwd=ROOT / 'rclone_bridge'):
    subprocess.run(args, check=True, env=env, cwd=cwd)


def configure_android_sources(project):
    """Refresh native source roots even when Briefcase reuses an older project."""
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    android = config['tool']['briefcase']['app']['logisticsmobile']['android']
    gradle = Path(project) / 'app/build.gradle'
    text = gradle.read_text()
    # Briefcase update retains the generated project's original version code.
    # Keep in-place device updates aligned with the current source manifest.
    text, count = re.subn(r'(?m)^([ \t]*versionCode[ \t]+)\d+[ \t]*$',
                         lambda match: match[1] + str(android['version_code']), text)
    if count != 1:
        raise ValueError('Expected one Android versionCode in generated build.gradle.')
    for line in android['build_gradle_extra_content'].splitlines():
        if line.startswith(('android.sourceSets.main.java.srcDir(', 'repositories { exclusiveContent {',
                            'configurations.configureEach {', 'android { packagingOptions {')) and line not in text.splitlines():
            text += '\n' + line + '\n'
    # Reused Briefcase projects also need newly declared native dependencies.
    missing = [dependency for dependency in android['build_gradle_dependencies'] if dependency not in text]
    if missing:
        text += '\ndependencies {\n' + ''.join('    implementation "' + dependency + '"\n' for dependency in missing) + '}\n'
    gradle.write_text(text)
    properties = Path(project) / 'gradle.properties'
    settings = properties.read_text() if properties.exists() else ''
    settings = re.sub(r'(?m)^android.enableJetifier=.*\n?', '', settings)
    properties.write_text(settings.rstrip() + '\nandroid.enableJetifier=true\n')
    # Chaquopy isolates pip from PIP_* environment variables. Forward the
    # prepared wheel directory explicitly, including on reused projects.
    wheel_links = os.environ.get('PIP_FIND_LINKS')
    if wheel_links:
        options = Path(project) / 'app/pip-options.txt'
        lines = options.read_text().splitlines() if options.exists() else []
        for link in shlex.split(wheel_links):
            argument = '--find-links=' + link
            if argument not in lines:
                lines.append(argument)
        options.write_text('\n'.join(lines) + '\n')
    # Media custom actions need resource IDs, including Android 13+ lock screens.
    import shutil
    resources = ROOT.parent / 'Python/features/reading/mobile/android_res'
    shutil.copytree(resources, Path(project) / 'app/src/main/res', dirs_exist_ok=True)
    shutil.copytree(ROOT.parent / 'Python/mobile/platform/android/res',
                    Path(project) / 'app/src/main/res', dirs_exist_ok=True)
    # Firebase builds invoke Gradle directly, so Briefcase's build-time metadata
    # hook has not run in a fresh checkout (and may retain test mode in an old one).
    metadata = Path(project) / 'app/src/main/res/values/briefcase.xml'
    metadata.parent.mkdir(parents=True, exist_ok=True)
    metadata.write_text('<resources><string name="main_module">logisticsmobile</string></resources>\n')
    (Path(project) / 'app/extract-packages.txt').write_text('')
    license_build.configure_android(project, sys.executable)



def configure_android_appearance(project):
    """Use DayNight resources and preserve Python sessions across uiMode changes."""
    import xml.etree.ElementTree as ET
    project = Path(project)
    # Replace Briefcase's combined toolbar/status inset with live chrome geometry.
    activity = project / 'app/src/main/java/org/beeware/android/MainActivity.java'
    if activity.exists():
        source = activity.read_text()
        hook = 'io.github.ispaure.logisticsmobile.SystemChrome.install(this, view);'
        if hook not in source:
            start = source.index('        // EdgeToEdge.enable', source.index('public void setContentView(View view,'))
            end = source.index('\n    }', start)
            if 'statusBarBackground' not in source[start:end] or 'setOnApplyWindowInsetsListener' not in source[start:end]:
                raise ValueError('Unexpected Briefcase window inset listener.')
            activity.write_text(source[:start] + '        ' + hook + source[end:])
    styles = project / 'app/src/main/res/values/styles.xml'
    text = styles.read_text()
    text = text.replace('Theme.AppCompat.Light.DarkActionBar', 'Theme.MaterialComponents.DayNight')
    styles.write_text(text)
    manifest = project / 'app/src/main/AndroidManifest.xml'
    namespace = 'http://schemas.android.com/apk/res/android'
    ET.register_namespace('android', namespace)
    tree = ET.parse(manifest)
    for activity in tree.getroot().findall('application/activity'):
        key = '{' + namespace + '}configChanges'
        flags = activity.get(key, '').split('|')
        if 'uiMode' not in flags:
            activity.set(key, '|'.join([flag for flag in flags if flag] + ['uiMode']))
    root = tree.getroot()
    permission = 'android.permission.MANAGE_EXTERNAL_STORAGE'
    if not any(item.get('{' + namespace + '}name') == permission for item in root.findall('uses-permission')):
        ET.SubElement(root, 'uses-permission', {'{' + namespace + '}name': permission})
    for permission in ('android.permission.FOREGROUND_SERVICE', 'android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK',
                       'android.permission.WAKE_LOCK', 'android.permission.ACCESS_WIFI_STATE',
                       'android.permission.ACCESS_COARSE_LOCATION', 'android.permission.ACCESS_FINE_LOCATION',
                       'android.permission.POST_NOTIFICATIONS'):
        if not any(item.get('{' + namespace + '}name') == permission for item in root.findall('uses-permission')):
            ET.SubElement(root, 'uses-permission', {'{' + namespace + '}name': permission})
    application = root.find('application')
    # The Onyx device AAR declares its demo label; retain Logistics' own label.
    tools_namespace = 'http://schemas.android.com/tools'
    ET.register_namespace('tools', tools_namespace)
    # Wi-Fi identity is used by the opt-in session resume policy. Remove any
    # stale manifest-merger exclusion from an older prepared project.
    for item in list(root.findall('uses-permission')):
        if (item.get('{' + namespace + '}name') == 'android.permission.ACCESS_WIFI_STATE'
                and item.get('{' + tools_namespace + '}node') == 'remove'):
            del item.attrib['{' + tools_namespace + '}node']
    for permission in ('CHANGE_WIFI_STATE', 'BLUETOOTH', 'DUMP'):
        name = 'android.permission.' + permission
        if not any(item.get('{' + namespace + '}name') == name for item in root.findall('uses-permission')):
            ET.SubElement(root, 'uses-permission', {
                '{' + namespace + '}name': name, '{' + tools_namespace + '}node': 'remove'})
    label = '{' + namespace + '}label'
    if application.get(label) is not None:
        key = '{' + tools_namespace + '}replace'
        replacements = [item.strip() for item in application.get(key, '').split(',') if item.strip()]
        if 'android:label' not in replacements:
            application.set(key, ','.join([*replacements, 'android:label']))
    service = 'io.github.ispaure.logistics.books.SpeechMediaService'
    if not any(item.get('{' + namespace + '}name') == service for item in application.findall('service')):
        ET.SubElement(application, 'service', {'{' + namespace + '}name': service,
            '{' + namespace + '}exported': 'false', '{' + namespace + '}foregroundServiceType': 'mediaPlayback'})
    speech_queries = ET.parse(ROOT.parent / 'Python/features/reading/mobile/android_speech_queries.xml').getroot()
    query = root.find('queries')
    if query is None:
        root.append(speech_queries)
    elif not any(action.get('{' + namespace + '}name') == 'android.intent.action.TTS_SERVICE'
                 for action in query.findall('intent/action')):
        query.append(speech_queries.find('intent'))
    tree.write(manifest, encoding='utf-8', xml_declaration=True)
    incoming_build.configure_android(project)
    video_build.configure_android(project)
    lm_build.configure_android(project)


def android():
    sdk = Path(os.environ.get('ANDROID_HOME') or os.environ['ANDROID_SDK_ROOT'])
    ndk = sdk / 'ndk' / '27.2.12479018'
    if not ndk.is_dir():
        managers = [sdk / 'cmdline-tools/latest/bin/sdkmanager', *sorted(sdk.glob('cmdline-tools/*/bin/sdkmanager'), reverse=True)]
        manager = next((path for path in managers if path.is_file()), None)
        if manager is None:
            raise ValueError('Android SDK command-line tools are required to install the NDK.')
        run(str(manager), 'ndk;27.2.12479018')
    host = 'linux-x86_64' if platform.system() == 'Linux' else 'darwin-x86_64'
    tools = ndk / 'toolchains/llvm/prebuilt' / host / 'bin'
    project = output_root(ROOT) / 'build/logisticsmobile/android/gradle'
    configure_android_sources(project)
    configure_android_appearance(project)
    icon_build.configure_android(project)
    for arch, abi, compiler in [('arm64', 'arm64-v8a', 'aarch64-linux-android24-clang'),
                                 ('amd64', 'x86_64', 'x86_64-linux-android24-clang')]:
        destination = project / 'app/src/main/jniLibs' / abi
        destination.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, CGO_ENABLED='1', GOOS='android', GOARCH=arch, CC=str(tools / compiler),
                   CGO_LDFLAGS='-Wl,-z,max-page-size=16384')
        run('go', 'build', '-trimpath', '-ldflags=' + FLAGS, '-buildmode=c-shared',
            '-o', str(destination / 'liblogisticscloud.so'), '.', env=env)
        headers = subprocess.check_output([str(tools / 'llvm-readelf'), '-l', '--wide',
                                            str(destination / 'liblogisticscloud.so')], text=True)
        loads = [line.split() for line in headers.splitlines() if line.strip().startswith('LOAD ')]
        if not loads or any(int(row[-1], 16) < 16384 for row in loads):
            raise ValueError('The Android rclone library is missing 16 KiB ELF load alignment.')
        (destination / 'liblogisticscloud.h').unlink()


def ios(project=None, *, include_watch=False):
    project = Path(project) if project is not None else output_root(ROOT) / 'build/logisticsmobile/ios/xcode'
    icon_build.configure_ios(project)
    scene_build.configure(project)
    privacy_build.configure(project)
    camera_build.configure(project)
    support = project / 'Support'
    support.mkdir(parents=True, exist_ok=True)
    arch = {'arm64': 'arm64', 'aarch64': 'arm64', 'x86_64': 'amd64'}[platform.machine()]
    for sdk, variant, go_arch, target in [
        ('iphonesimulator', 'simulator', arch, ('arm64' if arch == 'arm64' else 'x86_64') + '-apple-ios15.0-simulator'),
        ('iphoneos', 'device', 'arm64', 'arm64-apple-ios15.0')]:
        path = subprocess.check_output(['xcrun', '--sdk', sdk, '--show-sdk-path'], text=True).strip()
        env = dict(os.environ, CGO_ENABLED='1', GOOS='ios', GOARCH=go_arch,
                   CC=ios_compiler(target, path))
        run('go', 'build', '-trimpath', '-ldflags=' + FLAGS, '-buildmode=c-archive',
            '-o', str(support / f'liblogisticscloud-{variant}.a'), '.', env=env)
    pbx = project / 'Logistics Mobile.xcodeproj/project.pbxproj'
    data = json.loads(subprocess.check_output(['plutil', '-convert', 'json', '-o', '-', str(pbx)]))
    found = 0
    objects = data['objects']
    app_targets = [obj for obj in objects.values() if obj.get('productType') == 'com.apple.product-type.application' and obj.get('name') != 'LogisticsWatch']
    if len(app_targets) != 1:
        raise ValueError('Expected one containing iOS app.')
    for key in objects[app_targets[0]['buildConfigurationList']]['buildConfigurations']:
        obj = objects[key]
        found += 1
        settings = obj['buildSettings']
        for sdk, variant in [('iphonesimulator', 'simulator'), ('iphoneos', 'device')]:
            settings[f'OTHER_LDFLAGS[sdk={sdk}*]'] = ['$(inherited)',
                f'-Wl,-force_load,$(SRCROOT)/Support/liblogisticscloud-{variant}.a',
                '-Wl,-u,_LogisticsCloud', '-Wl,-u,_LogisticsCloudFree',
                '-Wl,-u,_LogisticsRasterRGBA', '-Wl,-export_dynamic',
                '-framework', 'CoreFoundation', '-framework', 'Security',
                '-framework', 'AVFoundation', '-framework', 'Photos', '-framework', 'PhotosUI',
                '-framework', 'ImageIO', '-framework', 'CoreGraphics', '-lresolv']
    if found != 2:
        raise ValueError('Unexpected Briefcase iOS build configuration; refusing to silently omit the bridge.')
    pbx.write_bytes(plistlib.dumps(data, sort_keys=False))
    incoming_build.configure_ios(project)
    wifi_build.configure_ios(project)
    if not __package__:
        # Direct invocation from the generated mobile workspace.
        sys.path.insert(0, str(ROOT.parent))
    from logistics_build.build_retention import scratch
    with scratch() as workspace:
        video_build.install_remux_headers(workspace)
        video_build.configure_ios(project, remux_headers=workspace / 'VideoFFmpeg')
    widget_build.configure_ios(project, include_watch=include_watch)
    lm_build.configure_ios(project)


def licenses(destination=None, *, platform='host'):
    """Carry notices for the modules actually compiled into the native engine."""
    raw = ''
    for arch in (('arm64', 'amd64') if platform in ('ios', 'android') else (None,)):
        env = dict(os.environ)
        if arch is not None:
            env.update(GOOS=platform, GOARCH=arch, CGO_ENABLED='1')
        raw += subprocess.check_output(['go', 'list', '-deps', '-json', '.'],
                                       cwd=ROOT / 'rclone_bridge', text=True, env=env) + '\n'
    decoder, modules, packages, embedded = json.JSONDecoder(), {}, {}, {}
    while raw.strip():
        value, end = decoder.raw_decode(raw.lstrip())
        raw = raw.lstrip()[end:]
        module = value.get('Module', {})
        if module.get('Version'):
            modules[module['Path']] = module
            packages.setdefault(module['Path'], set()).add(Path(value['Dir']))
            embedded.setdefault(module['Path'], set()).update(
                Path(value['Dir']) / name for name in value.get('EmbedFiles', ()))
    destination = Path(destination) if destination is not None else output_root(ROOT) / 'payload/mobile/native-licenses'
    destination.mkdir(parents=True, exist_ok=True)
    manifest = []
    reader = license_build.inventory_module()
    for name, module in sorted(modules.items()):
        root = Path(module['Dir']).resolve()
        files = reader.package_notice_paths(root, packages[name], embedded[name])
        if not files:
            raise ValueError('No license notice found for native dependency: ' + name)
        records = []
        for source in files:
            if source.stat().st_size > 512 * 1024:
                raise ValueError('Unexpected native dependency notice size.')
            relative = source.relative_to(root).as_posix()
            suffix = hashlib.sha256(relative.encode()).hexdigest()[:12]
            target = destination / (name.replace('/', '_') + '-' + module['Version'] + '-' + suffix + '-' + source.name)
            shutil.copyfile(source, target)
            records.append(dict(file=target.name, path=relative, sha256=hashlib.sha256(target.read_bytes()).hexdigest()))
        manifest.append(dict(module=name, version=module['Version'], notices=records))
    goroot = Path(subprocess.check_output(['go', 'env', 'GOROOT'], text=True).strip())
    shutil.copyfile(goroot / 'LICENSE', destination / 'Go-LICENSE')
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=['android', 'ios', 'host', 'licenses'])
    parser.add_argument('--platform', choices=['android', 'ios', 'host'], default='host')
    parser.add_argument('--skip-tests', action='store_true', help='Compile the bridge without running its Go tests')
    args = parser.parse_args()
    os.environ.update(pinned_go_environment(os.environ))
    if not shutil.which('go'):
        parser.error('Install the pinned Go 1.26.9 toolchain first.')
    if args.target == 'licenses':
        licenses(platform=args.platform)
        return
    if not args.skip_tests:
        run('go', 'test', './...')
    if args.target == 'android':
        android()
    elif args.target == 'ios':
        ios()
    else:
        destination = ROOT / 'build/cloud-host'
        destination.mkdir(parents=True, exist_ok=True)
        run('go', 'build', '-buildmode=c-shared', '-o', str(destination / 'liblogisticscloud.dylib'), '.')


if __name__ == '__main__':
    main()
