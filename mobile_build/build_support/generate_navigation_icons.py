"""Bundle the desktop destination artwork for native mobile bars and rails.

Run with the desktop development interpreter; mobile needs no Qt dependency.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Python'))


def render_icons():
    from commonUtils.ui import pyside as qt
    from desktop.shell.sidebar import DestinationIcon

    app = qt.QApplication.instance() or qt.QApplication([])
    palette = app.palette()
    palette.setColor(qt.QPalette.ColorRole.ButtonText, qt.QColor('black'))
    app.setPalette(palette)
    result = {}
    for name, desktop in (('nav_home', 'home'), ('nav_notebooks', 'notebooks'), ('nav_files', 'hub'),
                          ('nav_documents', 'documents'), ('nav_chat', 'lm'),
                          ('nav_settings', 'settings')):
        pixmap = DestinationIcon(desktop).pixmap(qt.QSize(72, 72),
            qt.QIcon.Mode.Normal, qt.QIcon.State.Off)
        data = qt.QByteArray()
        buffer = qt.QBuffer(data)
        buffer.open(qt.QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buffer, 'PNG')
        result[name] = bytes(data)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    assets = ROOT / 'Python/mobile/ui/assets'
    rendered = {assets / f'{name}.png': data for name, data in render_icons().items()}
    stale = [path for path, data in rendered.items() if not path.is_file() or path.read_bytes() != data]
    if args.check:
        if stale:
            parser.exit(1, 'Navigation icons are stale; run mobile_build/build_support/generate_navigation_icons.py.\n')
        print('Navigation icons match desktop destination artwork.')
    else:
        for path in stale:
            path.write_bytes(rendered[path])


if __name__ == '__main__':
    main()
