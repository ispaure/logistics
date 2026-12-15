"""Video Player feature: playback, and media tools (``media``); decoder imports stay in presentation factories."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = ('Play Local, LocalCrypt and remote/crypt MP4, MKV, AVI and other common video containers, '
                       'and rename MKA audio files from a CSV.')


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
