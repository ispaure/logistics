"""Settings → Features → Image Tools: Burst camera, where the device has a camera."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from ..forms import section_heading


def settings_controls(app, box):
    from features.images.mobile.burst_camera import available, settings_controls as camera_controls
    if not available(app):
        return
    box.add(section_heading('Burst camera'))
    camera_controls(app, box)
