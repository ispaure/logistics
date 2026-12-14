"""Transfer-owned video controls in an integrated desktop progress window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.runtime.resources.selection import ResourceChoice
from commonUtils.ui import pyside as qt
from ..presentation import PAGE_SIZE


class TransferFileControls(qt.QWidget):
    def __init__(self, window, files):
        super().__init__(window)
        self.files = files
        self.window = window
        self.signature = None
        layout = qt.QVBoxLayout(self)
        self.active = qt.QListWidget()
        self.finished = qt.QListWidget()
        self.search = qt.QLineEdit()
        self.search.setPlaceholderText('Search finished files by name or folder')
        self.previous = qt.QPushButton('Previous')
        self.next = qt.QPushButton('Next')
        self.active_title = qt.QLabel('Copying now')
        self.finished_title = qt.QLabel('Finished copying')
        for widget in (self.active_title, self.active, self.finished_title, self.search, self.finished):
            layout.addWidget(widget)
        pages = qt.QHBoxLayout()
        pages.addWidget(self.previous)
        pages.addWidget(self.next)
        layout.addLayout(pages)
        self.search.textChanged.connect(self.find)
        self.previous.clicked.connect(lambda: self.turn(-1))
        self.next.clicked.connect(lambda: self.turn(1))
        self.timer = qt.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(350)
        window.layout().insertWidget(window.layout().count() - 2, self)
        self.refresh()

    def find(self, value):
        self.files.query, self.files.page = value, 0
        self.refresh()

    def turn(self, step):
        self.files.page += step
        self.refresh()

    def refresh(self):
        try:
            model = self.files.model()
        except (OSError, ValueError):
            self.signature = None
            self.active.clear()
            self.finished.clear()
            self.hide()
            return
        if model == self.signature:
            return
        self.signature = model
        active = model['playing_files']
        self.setVisible(bool(active or model['finished_count'] or model['finished_query']))
        for widget in (self.active, self.active_title):
            widget.setVisible(bool(active))
        self.fill(self.active, active.items())
        self.fill(self.finished, model['finished_files'])
        self.previous.setEnabled(model['finished_page'] > 0)
        self.next.setEnabled((model['finished_page'] + 1) * PAGE_SIZE < model['finished_count'])
        self.previous.setVisible(model['finished_count'] > PAGE_SIZE)
        self.next.setVisible(model['finished_count'] > PAGE_SIZE)

    def fill(self, widget, rows):
        widget.clear()
        for name, token in rows:
            item = qt.QListWidgetItem(widget)
            row = qt.QWidget()
            layout = qt.QHBoxLayout(row)
            layout.setContentsMargins(3, 1, 3, 1)
            label = qt.QLabel(name)
            label.setTextFormat(qt.Qt.TextFormat.PlainText)
            layout.addWidget(label, 1)
            if token:
                button = qt.QPushButton('Play')
                button.setAccessibleName('Play ' + name)
                button.clicked.connect(lambda checked=False, token=token: self.play(token))
                layout.addWidget(button)
            item.setSizeHint(row.sizeHint())
            widget.setItemWidget(item, row)

    def play(self, token):
        from features.video.playback.desktop.player import open_video_choice
        try:
            member = self.files.select(token)
            return open_video_choice(ResourceChoice(member, member.name), self.window)
        except (OSError, ValueError) as error:
            self.window.details.setText(str(error))
