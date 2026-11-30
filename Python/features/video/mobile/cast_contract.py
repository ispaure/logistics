"""Native video output and ownership transition ordinals."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from enum import IntEnum


class CastOutput(IntEnum):
    AIRPLAY = 1
    VLC = 2
    DISPLAY = 3


class CastAction(IntEnum):
    CHECK = 0
    ACQUIRE = 1
    PREPARE = 2
    ACTIVE = 3
    RETIRE = 4
    RELEASE = 5
