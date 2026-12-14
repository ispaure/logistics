"""The Opening document panel shown while a full-pane opening runs."""

from pathlib import PurePosixPath
import toga
from services.mobile_sizes import BUTTON_HEIGHT, SECTION_GAP
from toga.style import Pack
from services.mobile_busy import busy_bar
from toga.style.pack import COLUMN


class LibraryOpening:
    """Retain the current page while a cancellable full-pane opening runs."""
    def __init__(self, article, cancel):
        self.article = article
        self.cancel = cancel
        self.active = False
        self.panel = None
        self.retained = []

    def start(self, path, *, finding=False):
        self.finish()
        self.active = True
        article = self.article
        self.retained = list(article.children)
        article.clear()
        self.spinner = busy_bar()
        self.filename = toga.Label(PurePosixPath(path).name, style=Pack(font_size=18, text_align='center'))
        self.status = toga.Label('Finding file…' if finding else 'Opening document…',
                                 style=Pack(text_align='center', margin_top=12))
        content = toga.Box(children=[
            self.filename,
            self.spinner,
            self.status,
            toga.Button('Cancel', on_press=self.cancel, style=Pack(height=BUTTON_HEIGHT, margin_top=SECTION_GAP))],
            style=Pack(direction=COLUMN, margin=32))
        self.panel = toga.Box(children=[toga.Box(style=Pack(flex=1)), content,
            toga.Box(style=Pack(flex=1))], style=Pack(direction=COLUMN, flex=1))
        article.add(self.panel)
        self.spinner.start()

    def opening(self, path):
        if self.active:
            self.filename.text = PurePosixPath(path).name
            self.status.text = 'Opening document…'

    def finish(self):
        if not self.active:
            return
        self.active = False
        self.spinner.stop()
        self.filename.text = self.status.text = ''
        if self.panel.parent is self.article:
            self.article.remove(self.panel)
            for child in self.retained:
                self.article.add(child)
        self.retained.clear()
        self.panel = None
