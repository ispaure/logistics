"""Scripts and styles shared by the web editors, inlined into each editor's page."""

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


EDITOR_CHROME_MARKER = '/* editor-chrome:'


@lru_cache(maxsize=None)
def editor_chrome_css():
    """The shared look of editor control rows: flat docked rows, surfaced floating pieces.

    Pages add the ``ec-*`` classes to their own elements and keep their ids and scripts.
    """
    data = get_data(__package__, 'editor_chrome.css')
    if data is None:
        raise ValueError('The packaged editor chrome stylesheet could not be loaded.')
    css = data.decode('utf-8')
    if not css.startswith(EDITOR_CHROME_MARKER):
        raise ValueError('The editor chrome stylesheet has no marker.')
    return css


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


@lru_cache(maxsize=None)
def live_markdown_script():
    """The shared live Markdown grammar for a web page, ready to inline.

    Defines ``livePatterns`` (inline, heading, selection and fence patterns),
    ``syntaxActive`` and ``liveSpans`` from ``commonUtils.formats.markdown.editing``,
    then ``inlinePatterns``, ``headingPattern`` and ``liveSegments`` from
    ``live_markdown.js``. The page owns its DOM, caret, source and undo.
    """
    from commonUtils.formats.markdown.editing import FENCE_OPEN, web_patterns
    data = get_data(__package__, 'live_markdown.js')
    if data is None:
        raise ValueError('The packaged live Markdown script could not be loaded.')
    patterns = web_patterns()
    active = patterns.pop('active')
    patterns['fence'] = FENCE_OPEN.pattern
    return 'const livePatterns = ' + json.dumps(patterns) + ';\n' + active + '\n' + data.decode('utf-8')
