"""Settings → Features → PDF Reader: the magnifier, shared with comics."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_features import enabled
from .books import add_magnifier


def settings_controls(app, box):
    add_magnifier(app, box, 'Comic & PDF magnifier zoom' if enabled(app.preferences, 'comics') else 'Magnifier zoom')
