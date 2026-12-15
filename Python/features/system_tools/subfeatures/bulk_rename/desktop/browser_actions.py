"""The File Browser's Bulk Rename… selection action, offered while the feature is enabled."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import weakref

from commonUtils.ui import pyside as qt
from feature_registry.application import registry
from .widget import BulkRenameWidget
from .window import open_bulk_rename


def bulk_rename_actions(selected, context):
    """Opt-in FileBrowser action provider; refreshes the browser after rename or undo."""
    from commonUtils.filesystem import BrowserAction
    if not context.selection or not registry.is_feature_enabled('system_tools.bulk_rename'):
        return ()
    def run(ctx):
        window = open_bulk_rename(paths=[item.path for item in ctx.selection], parent=ctx.widget.window())
        renamer = window if isinstance(window, BulkRenameWidget) else window.renamer
        browsers = getattr(renamer, "_refresh_browsers", None)
        if not isinstance(browsers, weakref.WeakSet):
            browsers = renamer._refresh_browsers = weakref.WeakSet()
            def refresh(receipt):
                from shiboken6 import isValid
                for browser in tuple(browsers):
                    if not isinstance(browser, qt.QObject) or isValid(browser):
                        browser.refresh()
            renamer.renamed.connect(refresh)
        browsers.add(ctx.browser)
        return window
    return (BrowserAction('bulk.rename', 'Bulk Rename…', run, source='Files', category='rename', order=10),)
