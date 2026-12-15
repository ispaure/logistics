"""Launch with PYTHONPATH=<package-parent> python -m features.system_tools.subfeatures.bulk_rename [folder]."""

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
from commonUtils.ui import pyside as qt
from .desktop.window import open_bulk_rename


def main():
    parser = argparse.ArgumentParser(description='Preview and safely batch-rename selected files and folders.')
    parser.add_argument('directory', nargs='?', type=Path, default=None)
    parser.add_argument('--paths', nargs='+', type=Path, help='Start with only these explicitly selected paths')
    args = parser.parse_args()
    app = qt.QApplication.instance() or qt.QApplication(sys.argv[:1])
    window = open_bulk_rename(args.directory or (None if args.paths else Path.cwd()), paths=args.paths or (), standalone=True)
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
