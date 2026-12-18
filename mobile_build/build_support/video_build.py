"""Install feature-owned native video adapters into managed mobile builds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / 'Python') not in sys.path:
    sys.path.insert(0, str(ROOT / 'Python'))

# The VLCKit pin and its Xcode linkage are shared with other commonUtils video apps.
from commonUtils.integrations.mobile_video import ANDROID_VLC_DEPENDENCY, APPLE_VLC_REVISION as VLC_REVISION
from commonUtils.integrations.mobile_video.native_build import link_apple_video
FFMPEG_HEADERS_URL = 'https://ffmpeg.org/releases/ffmpeg-9.0.tar.xz'
FFMPEG_HEADERS_SHA256 = '7f607a00dd0d28a729d5a4811205812eef01cf6ef6155025febb6f36a9062d52'


def install_remux_headers(support):
    """Stage public headers for the FFmpeg 9.0 ABI already linked in VLCKit."""
    from io import BytesIO

    for url in (FFMPEG_HEADERS_URL + '?download=1', FFMPEG_HEADERS_URL):
        try:
            with urlopen(url, timeout=45) as response:
                archive = response.read(16 * 1024 * 1024)
        except OSError as error:
            failure = error
        else:
            if sha256(archive).hexdigest() == FFMPEG_HEADERS_SHA256:
                break
            failure = ValueError('FFmpeg headers archive checksum mismatch.')
    else:
        raise ValueError('Could not download the verified FFmpeg headers archive.') from failure
    destination = Path(support) / 'VideoFFmpeg'
    with tarfile.open(fileobj=BytesIO(archive), mode='r:xz') as package:
        for member in package:
            parts = Path(member.name).parts
            if (len(parts) == 3 and parts[1] in {'libavformat', 'libavcodec', 'libavutil'}
                    and member.isfile() and parts[2].endswith('.h')):
                header = destination.joinpath(*parts[1:])
                header.parent.mkdir(parents=True, exist_ok=True)
                header.write_bytes(package.extractfile(member).read())
    (destination / 'libavutil/avconfig.h').write_text(
        '#pragma once\n#define AV_HAVE_BIGENDIAN 0\n#define AV_HAVE_FAST_UNALIGNED 1\n')


def configure_android(project):
    path = Path(project) / 'app/src/main/AndroidManifest.xml'
    namespace = 'http://schemas.android.com/apk/res/android'
    ET.register_namespace('android', namespace)
    def attr(name):
        return '{' + namespace + '}' + name
    tree = ET.parse(path)
    application = tree.getroot().find('application')
    for activity in application.findall('activity'):
        if any(category.get(attr('name')) == 'android.intent.category.LAUNCHER'
               for category in activity.findall('intent-filter/category')):
            activity.set(attr('supportsPictureInPicture'), 'true')
            flags = activity.get(attr('configChanges'), '').split('|')
            activity.set(attr('configChanges'), '|'.join(dict.fromkeys(
                [flag for flag in flags if flag] + ['screenSize', 'smallestScreenSize', 'screenLayout', 'orientation'])))
    tree.write(path, encoding='utf-8', xml_declaration=True)


def configure_ios(project, *, remux_headers=None):
    project = Path(project)
    source = ROOT / 'Python/features/video/mobile/ios/VideoPlayer.m'
    support = project / 'Support'
    support.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, support / 'VideoPlayer.m')
    shutil.copyfile(ROOT / 'Python/mobile/platform/ios/native/ScreenAwake.m', support / 'ScreenAwake.m')
    for helper in source.parent.glob('*.m'):
        shutil.copyfile(helper, support / helper.name)
    if remux_headers is not None:
        shutil.copytree(remux_headers, support / 'VideoFFmpeg', dirs_exist_ok=True)
    launcher = project / 'LogisticsMobile/main.m'
    text = launcher.read_text()
    include = '#import "../Support/VideoPlayer.m"'
    if include not in text:
        launcher.write_text(text.replace('#import <UIKit/UIKit.h>', '#import <UIKit/UIKit.h>\n' + include))
    pbx = next(project.glob('*.xcodeproj/project.pbxproj'))
    try:
        data = plistlib.loads(pbx.read_bytes())
    except plistlib.InvalidFileException:
        data = plistlib.loads(subprocess.check_output(['plutil', '-convert', 'xml1', '-o', '-', str(pbx)]))
    objects = data['objects']
    targets = [obj for obj in objects.values() if obj.get('productType') == 'com.apple.product-type.application' and obj.get('name') != 'LogisticsWatch']
    if len(targets) != 1:
        raise ValueError('Expected one containing iOS video app.')
    target = targets[0]
    phase = link_apple_video(data, target, namespace='logistics.video.').get('PBXFrameworksBuildPhase')
    if phase is None:
        raise ValueError('Missing iOS framework link phase.')
    if remux_headers is not None:
        for key in objects[target['buildConfigurationList']]['buildConfigurations']:
            paths = objects[key]['buildSettings']['HEADER_SEARCH_PATHS']
            if '$(SRCROOT)/Support/VideoFFmpeg' not in paths:
                paths.append('$(SRCROOT)/Support/VideoFFmpeg')

    def put(name, **value):
        key = sha256(('logistics.video.' + name).encode()).hexdigest()[:24].upper()
        objects[key] = value
        return key
    callkit = put('callkit-reference', isa='PBXFileReference', lastKnownFileType='wrapper.framework',
        path='System/Library/Frameworks/CallKit.framework', sourceTree='SDKROOT')
    callkit_build = put('callkit-build', isa='PBXBuildFile', fileRef=callkit)
    if callkit_build not in phase['files']:
        phase['files'].append(callkit_build)
    for name in ('AVKit', 'CoreImage'):
        reference = put(name + '-reference', isa='PBXFileReference', lastKnownFileType='wrapper.framework',
            path='System/Library/Frameworks/' + name + '.framework', sourceTree='SDKROOT')
        linked = put(name + '-build', isa='PBXBuildFile', fileRef=reference)
        if linked not in phase['files']:
            phase['files'].append(linked)
    pbx.write_bytes(plistlib.dumps(data, sort_keys=False))
    info = project / 'LogisticsMobile/LogisticsMobile-Info.plist'
    metadata = plistlib.loads(info.read_bytes())
    metadata.setdefault('NSAppTransportSecurity', {})['NSAllowsLocalNetworking'] = True
    # VLC's Chromecast discoverer uses mDNS, guarded by local-network permission.
    bonjour = metadata.setdefault('NSBonjourServices', [])
    for service in ('_googlecast._tcp',):
        if service not in bonjour:
            bonjour.append(service)
    info.write_bytes(plistlib.dumps(metadata, sort_keys=False))
