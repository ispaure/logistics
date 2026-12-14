"""Separate application-wide actions; encrypted state is erasable while locked."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import confirm as prompt_confirm, message as prompt_message

import asyncio
import toga
from mobile.ui_metrics import BUTTON_HEIGHT
from toga.style import Pack

from .forms import SettingsLabel


def controls(app, box):
    for title, handler, description in actions(app):
        button = toga.Button(title, on_press=handler, style=Pack(height=BUTTON_HEIGHT))
        button._settings_destructive = True
        box.add(button, SettingsLabel(description))


def actions(app):
    """(title, handler, description) for clearing history across every location."""
    async def clear(positions):
        title = "Clear all saved positions?" if positions else "Clear all recent files?"
        detail = (
            "Resets saved reading and video positions across all sources and windows. "
            "Open readers will not save their old position again until reopened. Files and bookmarks are kept."
            if positions
            else "Clears recent files for all sources and windows, including locked credentials. "
            "Legacy encrypted reopen references are also removed. Open documents and positions are kept."
        )
        if not await prompt_confirm(app.main_window, title, detail):
            return
        from services.documents.history_controls import (
            clear_saved_positions,
            clear_recent_files,
        )

        try:
            await asyncio.to_thread(
                clear_saved_positions if positions else clear_recent_files,
                app.private_root,
                mobile=True,
            )
            for destination in ("home", "documents"):
                app.refresh_hub(destination)
        except (OSError, ValueError) as error:
            await prompt_message(app.main_window, "Could not finish clearing history", str(error))

    async def positions(widget, **kwargs):
        await clear(True)

    async def recent(widget, **kwargs):
        await clear(False)

    async def favourites(widget, **kwargs):
        if not await prompt_confirm(app.main_window, "Clear all favourites?",
                                    "Removes every favourite, including those of locked connections. "
                                    "Your files, recent files and saved positions are kept."):
            return
        from services.documents.history_controls import clear_favourites
        try:
            await asyncio.to_thread(clear_favourites, app.private_root)
            from ..favourites import refresh
            refresh(app)
        except (OSError, ValueError) as error:
            await prompt_message(app.main_window, "Could not clear favourites", str(error))

    return (
        ("Clear all saved positions…", positions,
         "Reset saved reading and video positions across all sources. Files, bookmarks and recent-file lists are kept."),
        ("Clear all recent files…", recent,
         "Clear recent-file lists and old reopen references, including locked sources. Files and saved positions are kept."),
        ("Clear all favourites…", favourites,
         "Remove every favourite, including locked sources. Files, recent files and saved positions are kept."),
    )


def migration_controls(app, box, *, identity=None, completed=None, valid=lambda: True):
    """Protected-history migration for Workspaces settings."""
    from commonUtils.ui.native.password_input import PasswordInput

    password = PasswordInput(
        placeholder="Previous credential ZIP password", style=Pack(height=BUTTON_HEIGHT)
    )
    migration = toga.Box(style=Pack(direction="column"))

    async def restore(widget, **kwargs):
        if not valid():
            return
        secret = password.value
        password.value = ""
        submit.enabled = False
        try:
            from services.documents.state_migration import migrate, previous_password_needed

            result = await asyncio.to_thread(migrate, app.private_root, secret, app=app, identity=identity)
            if not valid():
                return
            manager = getattr(app, "credential_document_lists", None)
            if manager is not None:
                manager.forget_memory(identity)
                manager.refresh()
            if completed is not None:
                needs_password = await asyncio.to_thread(previous_password_needed, app.private_root,
                                                         app=app, identity=identity)
                if valid() and not needs_password:
                    completed()
                    return
            await prompt_message(app.main_window,
                "Reader history migration",
                f"Migrated {result['migrated']} records. Preserved {result['preserved']} records that could not be migrated. "
                "Reopen affected readers to restore their saved positions.",
                valid=valid)
        except (OSError, ValueError) as error:
            await prompt_message(app.main_window, "History was preserved", str(error), valid=valid)
        finally:
            submit.enabled = True

    migration.add(
        toga.Label(
            "After changing the ZIP password: unlock the updated ZIP, then enter its previous password. "
            "Unmatched or unreadable records are preserved.",
            style=Pack(font_size=12),
        )
    )
    migration.add(password)
    submit = toga.Button("Restore history" if completed is not None else "Migrate protected reader history…",
                         on_press=restore, style=Pack(height=BUTTON_HEIGHT))
    password.on_confirm = restore
    migration.add(submit)
    box.add(migration)
