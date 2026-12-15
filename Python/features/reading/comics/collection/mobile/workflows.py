"""Owned comic folder batches; host services supply storage, lifecycle and routing."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import threading
from services.documents.storage import local_folder_storage
from services.workflow_host import HostAttribute, HostService


class ComicBatchController:
    METHODS = (
        "edit_local_comic_folder",
        "retire_private_comic_batch",
        "edit_private_comic_folder",
    )
    FIELDS = ("local_comic_batch", "local_comic_batch_view", "private_comic_batch")

    def __init__(self, app):
        self.app = app
        self.local_comic_batch = None
        self.local_comic_batch_view = None
        self.private_comic_batch = None
        app.protection.register(self, self.privacy_gates)

    def privacy_gates(self):
        return (getattr(self.private_comic_batch, 'privacy_gate', None),)

    active_host = HostAttribute("active_host")
    cloud_busy = HostAttribute("cloud_busy")
    cloud_client = HostAttribute("cloud_client")
    file_action_status = HostAttribute("file_action_status")
    file_path = HostAttribute("file_path")
    file_provider = HostAttribute("file_provider")
    file_rows = HostAttribute("file_rows")
    file_selection = HostAttribute("file_selection")
    main_window = HostAttribute("main_window")
    navigation_generation = HostAttribute("navigation_generation")
    scene_manager = HostAttribute("scene_manager")
    screen_privacy = HostAttribute("screen_privacy")
    set_cloud_busy = HostService("set_cloud_busy")
    show_files = HostAttribute("show_files")
    show_view = HostService("show_view")

    async def edit_local_comic_folder(self, widget=None, *, folder=None, paths=None, **kwargs):
        """Edit the comics of a folder, or only ``paths`` (files or subfolders) within it."""
        if self.cloud_busy:
            return
        if self.file_provider.private:
            return await self.edit_private_comic_folder(folder=folder, paths=paths)
        from features.reading.comics.collection import (
            scan_comics,
            CollectionBatch,
            open_local_comic,
        )
        from features.reading.comics.metadata.mobile.editor import metadata_editor
        from features.reading.comics.metadata.mobile.form_values import values

        provider = self.file_provider
        if not local_folder_storage(provider):
            return
        folder = folder if folder is not None else self._comic_folder()
        cancel = threading.Event()
        self.set_cloud_busy(True)
        try:

            def prepare():
                entries = scan_comics(provider, folder, only=paths, cancelled=cancel.is_set)
                if not entries:
                    raise ValueError("No CBZ/ZIP comics found in this folder.")

                def document(path):
                    return open_local_comic(provider._locate(path))

                return CollectionBatch(
                    entries,
                    open_document=document,
                    revision=lambda path: provider.entry(path)["revision"],
                    publish=lambda path, doc, changes: doc.save(changes),
                )

            plan = await asyncio.to_thread(prepare)
        except Exception as error:
            self.file_action_status.text = "Cannot edit folder: " + str(error)[:200]
            return
        finally:
            self.set_cloud_busy(False)

        async def apply(changes):
            if self.cloud_busy:
                raise ValueError("Wait for the current operation.")
            self.set_cloud_busy(True)
            cancel.clear()
            try:
                completed, failures = await asyncio.to_thread(
                    plan.apply, changes, cancelled=cancel.is_set
                )
                return (
                    f"{len(completed)} saved; {len(failures)} failed; "
                    f"{len(plan.entries) - len(completed) - len(failures)} unprocessed. "
                    + " ".join(message for _, message in failures)[:300]
                )
            finally:
                self.set_cloud_busy(False)

        async def back(widget=None, **kwargs):
            await self.show_files()

        # Suggestions come from the comics in this folder, held in memory only.
        view = metadata_editor(
            [values(document) for document in plan.documents],
            app=self.app,
            key="folder",
            save=apply,
            reload=lambda: [values(document) for document in plan.documents],
            cancel=lambda *args, **kw: cancel.set(),
            back=back,
            back_label="Back to folder",
            destination=f"Written to {len(plan.documents)} comics in this folder.",
        )
        self.local_comic_batch, self.local_comic_batch_view = plan, view
        self.show_view(
            view,
            destination="files",
            route="comic-folder-batch",
            title="Edit folder comics",
        )

    def retire_private_comic_batch(self, *, view=None, stale_only=False):
        plan = getattr(self, "private_comic_batch", None)
        if plan is None or (view is not None and plan.view is view):
            return
        if stale_only and plan.valid():
            return
        plan.close()
        self.private_comic_batch = None
        privacy = getattr(self, "screen_privacy", None)
        if privacy is not None:
            privacy.refresh()

    def _comic_folder(self):
        selected = self.file_rows.get(self.file_selection.value)
        return selected["path"] if selected and selected["directory"] else self.file_path

    async def edit_private_comic_folder(self, *, folder=None, paths=None):
        from contextlib import contextmanager
        from services.documents.mobile_storage import document_source
        from services.documents.storage import DocumentPolicy
        from features.reading.comics.metadata.mobile.private_batch import PrivateCollectionBatch
        from features.reading.comics.metadata.mobile.editor import metadata_editor
        from features.reading.comics.metadata.mobile.form_values import values
        from commonUtils.runtime.operations import OperationCancelled

        provider = self.file_provider
        if (self.cloud_busy or not DocumentPolicy.for_provider(provider).writable
                or not hasattr(document_source(provider, '')[0], 'save_metadata')):
            return
        if len(self.scene_manager.owners.hosts) > 1:
            self.file_action_status.text = (
                "Close other windows before editing private collections."
            )
            return
        self.retire_private_comic_batch()
        capture = getattr(provider, 'capture_access', None)
        check_access = capture('') if capture is not None else lambda: None
        navigation = self.navigation_generation

        def valid():
            try:
                check_access()
            except ValueError:
                return False
            return self.active_host and getattr(self, "private_comic_batch", None) is plan

        def release(reader):
            source = reader.source
            if hasattr(source, "close"):
                source.close()
            if hasattr(source, "data"):
                source.data = b""
            reader.data, reader.password = None, ""
            reader.book = None
            reader.__dict__.pop("_comic", None)

        @contextmanager
        def opened(path):
            copies, key = document_source(provider, path)
            reader = copies.open(
                key,
                cancelled=lambda: plan.closed or plan.cancel.is_set() or not valid(),
            )
            try:
                yield reader
            finally:
                release(reader)

        def publish(reader, changes, *, cancelled):
            copies, _ = document_source(provider, reader.key)
            return copies.save_metadata(reader, changes, cancelled=cancelled)

        plan = PrivateCollectionBatch(
            valid=valid,
            open_reader=opened,
            revision=lambda path: provider.entry(path)["revision"],
            publish=publish,
            release_reader=release,
        )
        self.private_comic_batch = plan
        plan.privacy_gate = getattr(provider, "privacy_gate", None)
        self.screen_privacy.refresh()
        folder = folder if folder is not None else self._comic_folder()
        self.set_cloud_busy(True)
        try:
            await asyncio.to_thread(plan.prepare, provider, folder, only=paths)
            if not valid() or self.navigation_generation != navigation:
                self.retire_private_comic_batch()
                return

            async def save(changes):
                if (
                    self.cloud_busy
                    or not valid()
                    or plan.closed
                    or plan.requires_reopen
                ):
                    raise ValueError("Private batch is unavailable. Reopen the folder.")
                plan.cancel.clear()
                self.set_cloud_busy(True)
                count = len(plan.entries)
                try:
                    completed, failures = await asyncio.to_thread(plan.apply, changes)
                    message = f"{len(completed)} saved encrypted locally; {len(failures)} failed; {count - len(completed) - len(failures)} unprocessed."
                    if plan.requires_reopen:
                        message += " A file may already be saved. Reopen the batch before retrying."
                    return message
                finally:
                    self.set_cloud_busy(False)

            async def back(widget=None, **kwargs):
                self.retire_private_comic_batch()
                await self.show_files()

            # Suggestions come from this batch only and are forgotten when it closes or locks.
            view = metadata_editor(
                [values(document) for document in plan.documents],
                app=self.app,
                key="private-folder",
                save=save,
                back=back,
                back_label="Back to folder",
                reload=lambda: [values(document) for document in plan.documents],
                cancel=lambda *args, **kw: plan.cancel.set(),
                destination=f"Written to {len(plan.documents)} comics, encrypted in this folder.",
            )
            plan.view = view
            self.show_view(
                view,
                destination="files",
                route="private-comic-batch",
                title="Edit private folder comics",
            )
        except OperationCancelled:
            self.retire_private_comic_batch()
        except Exception:
            self.retire_private_comic_batch()
            self.file_action_status.text = "Private batch could not be opened. Check the folder, credentials and archive passwords."
        finally:
            self.set_cloud_busy(False)
