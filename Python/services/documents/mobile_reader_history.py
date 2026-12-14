"""Native password recovery controls shared by settings and credential import."""

import asyncio
import toga
from toga.style import Pack
from services.mobile_prompts import message as prompt_message
from services.mobile_sizes import BUTTON_HEIGHT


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
