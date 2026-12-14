"""
Links page for the Logistics feature UI.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import point_size, setting_size
from commonUtils.ui import pyside

from features.links.catalog import actions, definitions as catalog


class LinksPage(pyside.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.scroll = pyside.resizable_scroll_area(framed=False)

        self._build_layout()
        self._populate_links()

    def _build_layout(self):
        root_layout = pyside.QVBoxLayout(self)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        title = pyside.QLabel('Links')
        title_font = title.font()
        title_font.setPointSizeF(point_size(setting_size(title_font) + 5.25))
        title_font.setBold(True)
        title.setFont(title_font)

        description = pyside.QLabel(
            'Frequently used web links grouped by purpose.'
        )
        description.setWordWrap(True)

        root_layout.addWidget(title)
        root_layout.addWidget(description)
        self.status = pyside.QLabel()
        self.status.setWordWrap(True)
        root_layout.addWidget(self.status)
        root_layout.addWidget(self.scroll, 1)

    def _populate_links(self):
        content = pyside.QWidget()
        layout = pyside.QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        for category in catalog.LINK_CATEGORIES:
            layout.addWidget(self._create_category(category))

        layout.addStretch()
        self.scroll.setWidget(content)

    def _create_category(self, category: catalog.LinkCategory):
        group_box = pyside.QGroupBox(category.name)
        group_layout = pyside.QVBoxLayout(group_box)
        group_layout.setSpacing(12)

        for link_group in category.groups:
            if link_group.name:
                group_label = pyside.QLabel(link_group.name)
                group_font = group_label.font()
                group_font.setBold(True)
                group_label.setFont(group_font)
                group_layout.addWidget(group_label)

            buttons_layout = pyside.QGridLayout()
            buttons_layout.setHorizontalSpacing(8)
            buttons_layout.setVerticalSpacing(8)

            for index, link in enumerate(link_group.links):
                button = pyside.QPushButton(link.label)
                button.clicked.connect(
                    lambda _checked=False, config_key=link.config_key: self._open_link(config_key)
                )

                row = index // 4
                column = index % 4
                buttons_layout.addWidget(button, row, column)

            for column in range(4):
                buttons_layout.setColumnStretch(column, 1)

            group_layout.addLayout(buttons_layout)

        return group_box

    def _open_link(self, config_key):
        try:
            opened = actions.open_config_file_url(config_key)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
        else:
            self.status.setText('Opened in your browser.' if opened else 'The browser could not open this link.')
