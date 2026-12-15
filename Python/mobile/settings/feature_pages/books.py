"""Settings → Features → Books & Comics: EPUB reading, comic magnifier and covers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_features import enabled
from ..forms import SettingsLabel, section_heading, subsection


def settings_controls(app, box):
    if enabled(app.preferences, 'books'):
        from ..epub import epub
        section = epub(app)
        box.add(subsection(section, 'EPUB books'))
        page = box.parent
        if page is not None:
            page.epub_section = section
    if enabled(app.preferences, 'comics'):
        box.add(section_heading('Comics'))
        add_magnifier(app, box, 'Comic & PDF magnifier zoom' if enabled(app.preferences, 'pdf') else 'Magnifier zoom')
    from ..reader_cover import available, controls
    if available(app):
        box.add(section_heading('Outer display'))
        controls(app, box)


def add_magnifier(app, box, title):
    from ...reading.magnifier import setting
    box.add(setting(app, title))
    box.add(SettingsLabel('While holding the magnifier, tap − or + to change its zoom.'))
