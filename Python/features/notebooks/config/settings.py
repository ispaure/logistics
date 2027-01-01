"""Display-only notebook preferences, separate from native ink colors."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path


CONFIG = Path(__file__).with_name('config.ini')
# reMarkable over USB; kept here so mobile-staged settings need no SSH module.
DEFAULT_HOST = '10.11.99.1'
DEFAULT_PORT = 22


def paper_preview_enabled():
    from commonUtils.configuration.settings import get_setting
    return get_setting('Preview', 'paper_pro_colors_bool', False, path=CONFIG)


def remarkable_endpoint():
    """The tablet address and SSH port that desktop reMarkable connections start from."""
    from commonUtils.configuration.settings import get_setting
    return (get_setting('reMarkable', 'address', DEFAULT_HOST, path=CONFIG).strip() or DEFAULT_HOST,
            get_setting('reMarkable', 'port', DEFAULT_PORT, minimum=1, maximum=65535, path=CONFIG))
