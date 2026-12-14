"""Named mobile control sizes and gaps, in native points (iOS) / dp (Android).

Change a value here and every mobile screen follows. Host code imports these
through ``mobile.ui.metrics``; feature packages, which do not import the host,
import this module directly. Toolkit-free, so any platform may import it.

- ``BUTTON_HEIGHT``: text buttons, text fields, pickers and switch rows on pages,
  forms and settings. Equal to the shared touch target (48), which already
  sizes every icon button, so a row of mixed controls lines up.
- ``COMPACT_BUTTON_HEIGHT``: controls inside reader strips and dense panels
  that sit over or beside a document (find bars, chapter and page pickers,
  Notes tabs and chips, playlist rows). 44 is the iOS minimum touch target.
- ``ROW_GAP``: space between neighbouring controls or rows.
- ``SECTION_GAP``: space above a new group or heading.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__status__ = "Production"

from commonUtils.ui.native.presentation import TOUCH_TARGET as TOUCH_TARGET

BUTTON_HEIGHT = TOUCH_TARGET
COMPACT_BUTTON_HEIGHT = 44
ROW_GAP = 8
SECTION_GAP = 16
