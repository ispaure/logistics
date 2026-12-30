"""Offline searchable notices for the desktop runtime."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from concurrent.futures import ThreadPoolExecutor

from commonUtils.ui import pyside as qt
from services.open_source import installed_notices


_scans = ThreadPoolExecutor(max_workers=1, thread_name_prefix='license-inventory')


class LicensesPanel(qt.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.notices = []
        self.visible = []
        self.scan = None
        self.poll = qt.QTimer(self)
        self.poll.setInterval(40)
        self.poll.timeout.connect(self._finish_scan)
        layout = qt.QVBoxLayout(self)
        layout.addWidget(qt.QLabel('Open-source licenses'))
        self.search = qt.QLineEdit()
        self.search.setPlaceholderText('Search components')
        self.search.setAccessibleName('Search components')
        layout.addWidget(self.search)
        splitter = qt.QSplitter()
        self.components = qt.QListWidget()
        self.components.setAccessibleName('Components')
        self.text = qt.QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName('License and notices')
        splitter.addWidget(self.components)
        splitter.addWidget(self.text)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        self.components.currentRowChanged.connect(self.select)
        qt.connect_search(self.search, self.filter, pass_text=True)
        self.retry = qt.QPushButton('Retry')
        self.retry.clicked.connect(self._load)
        layout.addWidget(self.retry)
        self._load()

    def _load(self):
        self.retry.hide()
        self.text.setPlainText('Loading licenses…')
        # The worker owns only Python data. Destruction stops the child timer
        # and no completion callback can reach a retired widget.
        self.scan = _scans.submit(installed_notices)
        self.poll.start()

    def _finish_scan(self):
        if not self.scan.done():
            return
        self.poll.stop()
        try:
            self.notices = self.scan.result()
        except Exception as error:
            self.text.setPlainText(f'Could not load licenses: {error}')
            self.retry.show()
            return
        self.filter(self.search.text())

    def closeEvent(self, event):
        self.poll.stop()
        self.scan.cancel()
        super().closeEvent(event)

    def filter(self, query):
        if self.poll.isActive() or not self.retry.isHidden():
            return
        self.components.clear()
        self.visible = [notice for notice in self.notices
                        if query.casefold() in notice.content.casefold()]
        self.components.addItems([notice.title for notice in self.visible])
        self.components.setCurrentRow(0 if self.visible else -1)
        if not self.visible:
            self.text.setPlainText('No matching components.')

    def select(self, index):
        if 0 <= index < len(self.visible):
            self.text.setPlainText(self.visible[index].content)
