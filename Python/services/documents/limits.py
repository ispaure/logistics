"""Application document limits shared by imported and provider readers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# Per-window mobile document lists, including credential-backed history.
MOBILE_RECENT_LIMIT = 20
MOBILE_OPEN_LIMIT = 32

MAX_BOOK = 256 * 1024 * 1024
MAX_MEMBER = 8 * 1024 * 1024
