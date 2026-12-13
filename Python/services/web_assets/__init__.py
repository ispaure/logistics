"""Scripts shared by the web editors, inlined into each editor's page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from functools import lru_cache
import json
from pkgutil import get_data
import re


@lru_cache(maxsize=None)
def smooth_zoom_script():
    """``createSmoothZoom`` with the shared zoom curve from ``services.smooth_zoom``."""
    from services.smooth_zoom import web_constants
    data = get_data(__package__, 'smooth_zoom.js')
    if data is None:
        raise ValueError('The packaged smooth zoom script could not be loaded.')
    script = data.decode('utf-8')
    constants = json.dumps(web_constants())
    script, count = re.subn(r'/\*SMOOTH_ZOOM_CONSTANTS\*/\{[^}]*\}', lambda match: constants, script, count=1)
    if count != 1:
        raise ValueError('The smooth zoom script has no constants marker.')
    return script
