"""Desktop startup: Qt, settings, indexing, features, then the main window until it closes.

Python/launch.py (the script the project launchers run) and ``python -m desktop`` call ``main``.
"""

# ----------------------------------------------------------------------------------------------------------------------
# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2020-2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# ----------------------------------------------------------------------------------------------------------------------

from commonUtils.runtime.diagnostics import Severity, log
from commonUtils.runtime.platform import OS, get_os
from commonUtils.integrations.wrappers.cmdShellWrapper import minimize_console_window
from commonUtils.ui import pyside
from commonUtils.ui.appearance.theme import apply_theme
from commonUtils.ui.appearance.styling import apply_styling
from feature_registry.settings import initialize_settings
from feature_registry.application import registry
from commonUtils.runtime.diagnostics import configure
from commonUtils.ui.diagnostics import present_diagnostic

from desktop.shell.main_window import MainWindow
from desktop.shell.speech_outputs import monitor_private_speech
from desktop.shell.folder_indexing import IndexService


def main() -> int:
    # Before anything can log: session-only names never reach the console, logging or a traceback.
    from services import log_privacy
    from services.desktop_video_access import session_contexts
    log_privacy.install(lambda: bool(session_contexts()))
    log(Severity.INFO, 'Logistics', 'Executing launch.py')

    # Startup errors may show a dialog, so Qt must exist before feature hooks run.
    log(Severity.DEBUG, 'PySide6', 'Create QApplication')
    app = pyside.initialize_q_app()
    from desktop.shell.keyboard_shortcuts import install as install_keyboard_shortcuts
    install_keyboard_shortcuts(app)
    from commonUtils.ui.pyside.raster import install_raster_decoder
    from commonUtils.ui.readers.reader_chrome import install_document_tool_palette
    from services.appearance_palette import LIGHT, DARK
    from services.documents.raster.qt import decode_qt
    install_raster_decoder(decode_qt)
    install_document_tool_palette(app, LIGHT['window'], DARK['window'])
    configure(presenter=present_diagnostic)
    initialize_settings()
    # Move per-location data left by older versions into Location Data.
    from threading import Thread
    from services.location_cache import LocationCache

    def migrate_location_data():
        try:
            LocationCache.for_desktop().migrate()
        except (OSError, ValueError, RuntimeError):
            pass  # Retried at the next launch.
    Thread(target=migrate_location_data, name='Location data migration', daemon=True).start()
    from ui_toolkit.qt.documents.protection.clipboard import install as install_clipboard
    install_clipboard(app)
    indexing = IndexService(separate_process=True)
    main_window = None
    try:
        indexing.start()
        apply_theme(app)
        apply_styling(app)
        from desktop.settings.skin import apply_saved
        apply_saved()
        monitor_private_speech(app)
        from desktop.settings.window import open_settings
        app._commonutils_open_settings = open_settings
        log(Severity.DEBUG, 'Logistics', 'Initialize Features')
        registry.load_feature_preferences()
        registry.initialize_features()

        log(Severity.DEBUG, 'PySide6', 'Display Main UI Window')
        main_window = MainWindow()
        main_window.display_ui()
        main_window.start_updates()
        if get_os() == OS.WIN:
            # Let Qt display the landing page before minimizing its console.
            pyside.QTimer.singleShot(0, main_window.dlg, minimize_console_window)
        exit_code = app.exec()
    except BaseException as error:
        # Construction rolls itself back until it returns an owned window.
        # A failed display, updater startup or event loop must retire it too.
        if main_window is not None:
            main_window.pending_update = None
            try:
                main_window._cleanup_failed_startup()
            except BaseException as cleanup_error:
                # Keep the launch failure authoritative without exposing any
                # resource path or provider detail from the cleanup exception.
                error.add_note(f'Main window cleanup also failed ({type(cleanup_error).__name__}).')
        raise
    finally:
        indexing.stop()
    if main_window.pending_update is not None:
        from services.updates import launch_helper
        launch_helper(main_window.pending_update)
    return exit_code
