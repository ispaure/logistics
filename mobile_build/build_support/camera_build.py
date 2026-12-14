"""Install native camera features into the generated iOS launcher."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import shutil
import plistlib
import tomllib


def configure(project):
    project = Path(project)
    python = Path(__file__).resolve().parents[2] / 'Python'
    source = python / 'features/images/mobile/ios/BurstCamera.m'
    support = project / 'Support'
    support.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, support / 'BurstCamera.m')
    cover = python / 'mobile/platform/ios/native/ReaderCoverDisplay.m'
    shutil.copyfile(cover, support / cover.name)
    launcher = project / 'LogisticsMobile/main.m'
    text = launcher.read_text()
    include = '#import "../Support/BurstCamera.m"'
    previous = text
    for header in (include, '#import "../Support/ReaderCoverDisplay.m"'):
        if header not in text:
            text = text.replace('#import <UIKit/UIKit.h>', '#import <UIKit/UIKit.h>\n' + header)
    if text != previous:
        launcher.write_text(text)
    info = project / 'LogisticsMobile/LogisticsMobile-Info.plist'
    data = plistlib.loads(info.read_bytes())
    configuration = Path(__file__).resolve().parents[1] / 'pyproject.toml'
    with configuration.open('rb') as stream:
        permissions = tomllib.load(stream)['tool']['briefcase']['app']['logisticsmobile']['iOS']['info']
    for key in ('NSCameraUsageDescription', 'NSPhotoLibraryAddUsageDescription'):
        data[key] = permissions[key]
    info.write_bytes(plistlib.dumps(data, sort_keys=False))
