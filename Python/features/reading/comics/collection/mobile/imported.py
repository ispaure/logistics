"""Imported comic batch presentation; storage publication is injected by the reader host."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio


class ImportedComicBatch:
    async def edit_imported_comics(self, widget=None, **kwargs):
        if self.book_busy:
            return
        selected = [
            record
            for record in self.imported_records
            if record["id"] in self.imported_selected
        ]
        if not selected:
            self.book_status.text = "Select comics before opening batch metadata."
            return
        if len(selected) > 200:
            self.book_status.text = "Select at most 200 comics per batch."
            return
        self.set_book_busy(True)
        try:
            documents = []
            for record in selected:
                _, reader = await asyncio.to_thread(
                    self.library_store.open, record["id"]
                )
                documents.append(reader.document)
        except Exception as error:
            self.book_status.text = "Cannot edit selection: " + str(error)[:300]
            return
        finally:
            self.set_book_busy(False)
        from features.reading.comics.metadata.mobile.editor import metadata_editor
        from features.reading.comics.metadata.mobile.form_values import values
        import threading

        cancel = threading.Event()

        async def save(changes):
            if self.book_busy:
                raise ValueError("Wait for the current batch.")
            self.set_book_busy(True)
            cancel.clear()
            try:
                completed, failures = await asyncio.to_thread(
                    self.library_store.edit_comics,
                    selected,
                    changes,
                    cancelled=cancel.is_set,
                )
                replacements = {record["id"]: record for record in completed}
                selected[:] = [
                    replacements.get(record["id"], record) for record in selected
                ]
                # Show what each saved comic now holds, not what was asked for.
                for index, record in enumerate(selected):
                    if record["id"] in replacements:
                        _, reader = await asyncio.to_thread(
                            self.library_store.open, record["id"]
                        )
                        documents[index] = reader.document
                self.refresh_library()
                return (
                    f"{len(completed)} saved; {len(failures)} failed; "
                    f"{len(selected) - len(completed) - len(failures)} unprocessed. "
                    + " ".join(message for _, message in failures)[:500]
                )
            finally:
                self.set_book_busy(False)

        # Library suggestions join the selection's own values once the index is ready.
        choices = (
            self.metadata_index.suggestions()
            if getattr(self, "metadata_ready", False)
            else {}
        )
        view = metadata_editor(
            [values(document) for document in documents],
            app=self.app,
            key="imported",
            save=save,
            back=self.show_library,
            back_label="Back to library",
            cancel=lambda *args, **kw: cancel.set(),
            reload=lambda: [values(document) for document in documents],
            choices=choices,
            destination=f"Saved to the imported copies of {len(documents)} comics. "
            "The files they came from are unchanged.",
        )
        self.show_view(view, reader_route="metadata-batch", title="Edit comic metadata")
