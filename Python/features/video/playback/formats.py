"""Video container admission, independent of providers and native decoders."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# The admitted containers and the XVID probe are shared with other LibVLC
# consumers through commonUtils; this module keeps the feature-local import path.
from commonUtils.integrations.mobile_video import AVI_HEADER_BYTES, VIDEO_EXTENSIONS, avi_uses_xvid

__all__ = ['AVI_HEADER_BYTES', 'VIDEO_EXTENSIONS', 'avi_uses_xvid']
