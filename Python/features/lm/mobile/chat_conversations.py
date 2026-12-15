"""Chat conversation inventory: listing, opening, creating and saving conversations and drafts."""

import asyncio

from features.lm.conversations.records import conversation


class ChatConversationsMixin:
    """Keep the conversation drawer, the open conversation and its draft in step with storage."""

    def refresh_chats(self):
        if not self.active_host:
            return
        try:
            asyncio.get_running_loop()
            asynchronous = True
        except RuntimeError:
            asynchronous = type(self._impl).__module__.startswith(('toga_iOS.', 'toga_android.'))
        if not asynchronous:
            self._publish_chat_inventory(*self.chat_store.summaries(), authoritative=True)
            return
        self._publish_chat_inventory(*self.chat_store.cached_summaries())
        self.state.inventory_again = True
        task = self.state.inventory_task
        if task is None or task.done():
            async def refresh():
                while self.active_host and self.state.inventory_again:
                    self.state.inventory_again = False
                    records, warnings = await asyncio.to_thread(self.chat_store.summaries)
                    if self.active_host and not self.state.inventory_again:
                        self._publish_chat_inventory(records, warnings, authoritative=True)
            self.state.inventory_task = self.loop.create_task(refresh())

    def _publish_chat_inventory(self, records, warnings, *, authoritative=False):
        self.state.loading = True
        labels = {}
        for record in records:
            label = record['title'][:60]
            while label in labels:
                label += ' (copy)'
            labels[label] = record['id']
        self.chat_labels = labels
        self.chat_selector.items = list(labels)
        if self.state.current:
            selected_label = next((label for label, key in labels.items() if key == self.state.current['id']), None)
            if selected_label is not None:
                self.chat_selector.value = selected_label
        self.state.loading = False
        self.chat_tree.publish(labels, records, self.state.current)
        if warnings:
            self.set_chat_status(f'{len(warnings)} conversation(s) could not be read; originals preserved.')
        if (authoritative and not self.state.busy
                and self.state.needs_initial_selection):
            self.state.needs_initial_selection = False
            if self.chat_labels:
                self.open_chat(next(iter(self.chat_labels.values())))
            else:
                self.new_chat()

    def _select_conversation_row(self, widget, **kwargs):
        if widget.updating or self.state.busy:
            return
        row = widget.selection
        if row is None:
            return
        if row.folder:
            self.chat_tree.toggle(row)
        elif self.state.current is None or row.key != self.state.current['id']:
            self.open_chat(row.key)

    def checkpoint_chat(self):
        return self._checkpoint_chat_record(self.state.current)

    def _checkpoint_chat_record(self, record):
        if record is None:
            return True
        try:
            self.chat_store.save(record)
            return True
        except (OSError, ValueError) as error:
            self.set_chat_status('Chat not saved: ' + str(error))
            return False

    def open_chat(self, key):
        if not self.active_host or self.state.busy or not self.checkpoint_chat():
            return
        self.state.needs_initial_selection = False
        try:
            self.state.current = self.chat_store.load(key)
            self.state.loading = True
            self.chat_prompt.value = self.state.current['draft']
            self.state.loading = False
            self.set_chat_status('')
            self.update_chat_transcript()
            self.refresh_chats()
            self.show_chat_messages()
        except (OSError, ValueError) as error:
            self.set_chat_status(str(error))

    def select_chat(self, widget, **kwargs):
        if not self.state.loading and not self.state.busy and widget.value in self.chat_labels:
            key = self.chat_labels[widget.value]
            # Android can deliver programmatic selection notifications after
            # chat_loading clears. Reopening the current chat republishes its
            # inventory and schedules another notification indefinitely.
            if self.state.current is None or key != self.state.current['id']:
                self.open_chat(key)

    def new_chat(self, widget=None, **kwargs):
        if not self.active_host or self.state.busy or not self.checkpoint_chat():
            return
        self.state.needs_initial_selection = False
        try:
            self.state.current = self.chat_store.new(self.chat_profile['settings'])
            self.state.loading = True
            self.chat_prompt.value = ''
            self.state.loading = False
            self.set_chat_status('')
            self.update_chat_transcript()
            self.refresh_chats()
            self.show_chat_messages()
        except (OSError, ValueError) as error:
            self.set_chat_status(str(error))

    def chat_draft_changed(self, widget, **kwargs):
        if not self.active_host:
            return
        self.resize_chat_composer()
        if (not self.state.loading and widget.value and self.state.current is None
                and self.state.needs_initial_selection):
            # Typing wins over a cold inventory result. Keep the new draft in
            # memory and use the normal queued save instead of opening an older
            # conversation (or clearing the composer) when discovery completes.
            self.state.needs_initial_selection = False
            self.state.current = conversation(self.chat_profile['settings'], profile_id='mobile')
        if not self.state.loading and self.state.current is not None:
            self.state.current['draft'] = widget.value
            self.chat_store.queue_save(self.state.current, self.loop,
                failed=lambda error: self.set_chat_status('Chat not saved: ' + str(error)))
