"""The bottom row a desktop library page shares with the File Browser.

One line: the page's status on the left, then its view buttons (zoom, Fit and
the like) on the right. In a library window the row joins the pane's
full-width ``operation_footer``, so it runs under the side panel too; a page in
a window of its own keeps the row below itself.
"""

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusBarRow

# The message starts where the library's other status messages do.
MESSAGE_INSET = 10


class PageStatusRow(StatusBarRow):
    def __init__(self, page, owner, *, message=None, shown=None):
        super().__init__(message=message)
        margins = self.layout().contentsMargins()
        self.layout().setContentsMargins(MESSAGE_INSET, margins.top(), margins.right(), margins.bottom())
        self.page, self.owner = page, owner
        self.shown = shown or (lambda: True)
        host = getattr(owner, "operation_footer", None)
        if host is not None:
            host.layout().addWidget(self, 1)
            page.destroyed.connect(self.deleteLater)
            stack = getattr(owner, "document_stack", None)
            if stack is not None:
                stack.currentChanged.connect(self.place)
        else:
            page.layout().addWidget(self)
        self.place()

    def button(self, label, tip, run, *, enabled=True):
        """A compact trailing button; the page keeps keyboard focus."""
        button = self.add_control(qt.QPushButton(label))
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setFocusPolicy(qt.Qt.FocusPolicy.NoFocus)
        button.setEnabled(enabled)
        button.clicked.connect(lambda _=False: run())
        return button

    def place(self, *_):
        """Show the row while its page is the one in front and has something to show."""
        stack = getattr(self.owner, "document_stack", None)
        self.setVisible(bool(self.shown()) and (stack is None or stack.currentWidget() is self.page))
