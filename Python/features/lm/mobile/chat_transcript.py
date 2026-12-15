"""Chat transcript WebView: incremental rendering, load handling and copy-to-clipboard."""

import asyncio

import toga

from features.lm.generation.mobile.on_device import configured
from features.lm.conversations.mobile.presentation import transcript_entries, transcript_update


class ChatTranscript(toga.WebView):
    # The transcript scrolls internally. Its default 100dp minimum must not
    # push the composer outside the smaller viewport above a phone keyboard.
    _MIN_HEIGHT = 0


class ChatTranscriptMixin:
    """Render the open conversation into the retained transcript WebView."""

    def update_chat_transcript(self):
        if not self.active_host:
            return
        self.transcript.revision += 1
        self.update_chat_header()
        self.schedule_chat_render()

    def chat_transcript_navigation(self, widget, url, **kwargs):
        if self.active_host and widget is self.chat_transcript and url == 'https://logistics.invalid/chat/copy':
            if policy := getattr(self.app, 'clipboard', None):
                self.loop.create_task(self.copy_transcript(widget, policy, self.transcript.generation))
        return False

    async def copy_transcript(self, widget, policy, generation):
        copied = False
        if not policy.restricted():
            text = await widget.evaluate_javascript("""(() => {
                const state = window.chatView;
                if (!state) return null;
                const text = state.clipboardText;
                delete state.clipboardText;
                return text ?? null;
            })()""")
            if not self.active_host or widget is not self.chat_transcript or generation != self.transcript.generation:
                return
            if isinstance(text, str) and text:
                copied = policy.copy_text(text)
        if self.active_host and widget is self.chat_transcript and generation == self.transcript.generation:
            message = 'Copied' if copied else 'Clipboard unavailable'
            await widget.evaluate_javascript(f"""(() => {{
                const notice = document.getElementById('copy-status');
                if (!notice) return;
                notice.textContent = '{message}';
                setTimeout(() => {{ if (notice.textContent === '{message}') notice.textContent = ''; }}, 3000);
            }})()""")

    def chat_transcript_loaded(self, widget=None, **kwargs):
        if not self.active_host:
            return
        self.transcript.ready = True
        self.transcript.revision += 1
        self.transcript.generation += 1
        self.transcript.key = None
        self.transcript.entries = []
        self.schedule_chat_render()

    def schedule_chat_render(self):
        if self.active_host and self.transcript.ready and (self.transcript.task is None or self.transcript.task.done()):
            self.transcript.task = self.loop.create_task(self.render_chat_transcript())

    async def render_chat_transcript(self):
        rendered = -1
        try:
            while self.active_host and rendered != self.transcript.revision:
                rendered = self.transcript.revision
                generation = self.transcript.generation
                data = self.state.current
                if data is None:
                    return
                if data['messages'] and data['messages'][-1]['status'] == 'streaming':
                    # One renderer owns each WebView; merge bursts while keeping
                    # all native control access on the UI loop.
                    await asyncio.sleep(.08)
                    if not self.active_host:
                        return
                force_latest, self.transcript.force_latest = self.transcript.force_latest, False
                previous = self.transcript.entries if self.transcript.key == data['id'] else []
                messages = [dict(role=entry['role'], status=entry['status'], content=entry['content'])
                            for entry in data['messages']]
                entries = await asyncio.to_thread(transcript_entries, messages, tuple(previous))
                if not self.active_host:
                    return
                if generation != self.transcript.generation or self.state.current is not data:
                    rendered = -1
                    continue
                start = 0
                while start < min(len(entries), len(previous)) and entries[start] is previous[start]:
                    start += 1
                script = transcript_update(data['id'], entries[start:],
                    self.presentation.font_size('markdown'),
                    configured=configured(self.chat_profile),
                    force_latest=force_latest, start=start, native_clipboard=getattr(self.app, 'clipboard', None) is not None)
                ready = await self.chat_transcript.evaluate_javascript(script)
                if not self.active_host:
                    return
                if not ready:
                    # The initial blank-page load may finish before set_content.
                    # Its next real load event will render the current record.
                    if rendered == self.transcript.revision:
                        self.transcript.ready = False
                        return
                elif generation == self.transcript.generation:
                    self.transcript.key, self.transcript.entries = data['id'], entries
        except (RuntimeError, ValueError) as error:
            self.set_chat_status('Conversation display unavailable: ' + str(error)[:200])
