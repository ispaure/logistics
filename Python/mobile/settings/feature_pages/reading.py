"""Settings → Features → Reading: EPUB reading, the comic and PDF magnifier and covers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from ..forms import SettingsLabel, section_heading, subsection


def settings_controls(app, box):
    from ..epub import epub
    section = epub(app)
    box.add(subsection(section, 'EPUB books'))
    page = box.parent
    if page is not None:
        page.epub_section = section
    box.add(section_heading('Comics & PDFs'))
    add_magnifier(app, box, 'Comic & PDF magnifier zoom')
    from ..reader_cover import available, controls
    if available(app):
        box.add(section_heading('Outer display'))
        controls(app, box)


def add_magnifier(app, box, title):
    from ...reading.magnifier import setting
    box.add(setting(app, title))
    box.add(SettingsLabel('While holding the magnifier, tap − or + to change its zoom.'))
