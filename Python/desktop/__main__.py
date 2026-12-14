"""
Module launcher (``python -m desktop``) using the startup sequence in ``desktop/shell/startup.py``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from desktop.shell.startup import main


if __name__ == '__main__':
    raise SystemExit(main())
