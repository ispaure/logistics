"""One zoom curve for every desktop editor: small wheel steps that ease in.

A mouse-wheel notch (or a zoom button) changes the zoom by ``NOTCH`` and the
view eases there over about ``DURATION_MS`` instead of jumping; a trackpad
pinch follows the fingers directly. The web editors (rmdoc pages, canvas
boards, the Notes graph) run ``web_assets/smooth_zoom.js`` with these values;
Qt views (the PDF viewer) use ``target_after_wheel`` and ``eased``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import math

NOTCH = 1.1             # One mouse-wheel notch: 10 % closer or farther.
BUTTON = 1.2            # One zoom button press.
PINCH = 0.01            # Per pixel of trackpad pinch (direct, not eased).
DURATION_MS = 140       # Time to settle on a new zoom: quick, but not a jump.
NOTCH_PIXELS = 100      # A wheel notch in pixels (Chromium) or 120 eighths of a degree (Qt).
MAX_NOTCHES = 3         # A fast flick moves at most three notches per event.


def notches(pixels):
    """Wheel notches in a pixel delta, bounded so one flick cannot leap."""
    return max(-MAX_NOTCHES, min(MAX_NOTCHES, pixels / NOTCH_PIXELS))


def target_after_wheel(target, pixels, *, pinch=False, minimum, maximum):
    """The zoom a wheel event aims for, from the zoom already aimed at."""
    factor = math.exp(-pixels * PINCH) if pinch else NOTCH ** -notches(pixels)
    return max(minimum, min(maximum, target * factor))


def eased(current, target, elapsed_ms):
    """One animation frame toward ``target``: even in zoom ratio, settled within DURATION_MS."""
    if current <= 0 or target <= 0:
        return target
    remaining = math.log(target / current)
    if abs(remaining) < 0.002:
        return target
    # 4.6 time constants (99 %) fit in DURATION_MS.
    portion = 1 - math.exp(-min(50.0, max(0.0, elapsed_ms)) * 4.6 / DURATION_MS)
    return current * math.exp(remaining * portion)


def web_constants():
    """The values the web editors' smooth zoom script is built with."""
    return dict(notch=NOTCH, button=BUTTON, pinch=PINCH, duration=DURATION_MS,
                notchPixels=NOTCH_PIXELS, maxNotches=MAX_NOTCHES)
