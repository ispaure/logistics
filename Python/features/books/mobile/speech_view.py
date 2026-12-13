"""Feature-owned floating speech controls; private text never enters a route cache."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import math
import textwrap
from contextlib import nullcontext
import toga
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT, ROW_GAP
from toga.style import Pack
from toga.style.pack import COLUMN, ROW, CENTER
from .speech import PlaybackTimer, SpeechSession
from commonUtils.ui.native.speech import NativeSpeech
from .speech_host import SpeechPresentation
from commonUtils.runtime.speech_language import passage_language


class ReadAloudPanel(toga.Box):
    def __init__(self, *, loop, source, on_range, close, engine=None, app=None, privacy_gate=lambda: None, valid=lambda: True,
                 document_title=lambda: '', presentation=None, next_chapter=None, seek=None):
        self.presentation = presentation or (app.speech_presentation if app is not None else SpeechPresentation())
        icon_button = self.presentation.icon_button
        self.playback = None
        self.source, self.closed = source, False
        self.next_chapter = next_chapter
        self.seek = seek
        self.speech_loop = loop
        self.continue_book = False
        self.continuation_task = None
        self.document_title = document_title
        self.engine = engine or NativeSpeech(loop)
        self.status = toga.Label('Starting system speech engine…', style=Pack(height=20, font_size=12, margin_top=8))
        self.voice = ''
        self.missing_saved_voice = False
        self.overlay = None
        self.speed_choice = toga.Slider(min=.5, max=2, tick_count=7, value=1,
            style=Pack(height=32, flex=1))
        self.speed_value = toga.Label('100%', style=Pack(font_size=14, font_weight='bold', text_align='right'))
        surface, accessible_name = self.presentation.surface, self.presentation.accessible_name
        accessible_name(self.speed_choice, 'Reading speed')
        def muted(text, font_size=11, **style):
            return surface(toga.Label(text, style=Pack(font_size=font_size, **style)),
                           background='transparent', foreground='muted', radius=0,
                           outlined=False, eink_outlined=False)
        self.speed_minimum, self.speed_maximum = muted('50%'), muted('200%')
        ticks = toga.Box(style=Pack(direction=ROW, margin_left=14, margin_right=14, height=12))
        for index in range(7):
            if index:
                ticks.add(toga.Box(style=Pack(flex=1)))
            ticks.add(muted('·', font_size=9, width=3, height=12, text_align='center'))
        self.speed_track = toga.Box(children=[self.speed_choice, ticks], style=Pack(direction=COLUMN, flex=1))
        self.play_button = icon_button('play', 'Play read-aloud', on_press=self.toggle_playback)
        self.play_button.enabled = False
        self.skip_back = icon_button('skip_back', 'Skip back about 15 seconds', on_press=lambda w: self.skip(-15))
        self.skip_forward = icon_button('skip_forward', 'Skip forward about 15 seconds', on_press=lambda w: self.skip(15))
        self.skip_back.enabled = self.skip_forward.enabled = False
        self.session = SpeechSession(self.engine, on_range=on_range, on_state=self.state)
        self.session.on_finished = self.finished
        self.timer_choice = toga.Selection(items=['Off', '15 min', '30 min', '45 min', '1 hr'],
            value='Off', style=Pack(height=COMPACT_BUTTON_HEIGHT, flex=1))
        accessible_name(self.timer_choice, 'Sleep timer duration')
        self.timer_remaining = toga.Label('Timer off', style=Pack(height=22, font_size=13, font_weight='bold', margin_top=4))
        self.reset_timer_button = icon_button('reset', 'Reset timer', on_press=self.reset_timer, enabled=False)
        self.reset_timer_button.style.update(width=COMPACT_BUTTON_HEIGHT, height=COMPACT_BUTTON_HEIGHT, margin_left=8)
        self.timer = PlaybackTimer(loop, changed=self.show_remaining, expired=self.timer_expired)
        self.playback_controls = toga.Box(children=[self.skip_back, self.play_button, self.skip_forward,
            icon_button('stop', 'Stop read-aloud', on_press=self.stop_playback)],
            style=Pack(direction=ROW, margin_top=12))
        for control in self.playback_controls.children:
            control.style.flex = 1
            del control.style.width
        super().__init__(children=[
            toga.Box(children=[toga.Label('Speed', style=Pack(font_size=14, flex=1)), self.speed_value],
                     style=Pack(direction=ROW, height=22)),
            toga.Box(children=[self.speed_minimum, self.speed_track, self.speed_maximum],
                     style=Pack(direction=ROW, align_items=CENTER, gap=ROW_GAP, height=COMPACT_BUTTON_HEIGHT)),
            toga.Box(children=[toga.Label('Sleep timer', style=Pack(font_size=14, flex=1)), self.timer_choice,
                               self.reset_timer_button],
                     style=Pack(direction=ROW, align_items=CENTER, margin_top=8, height=COMPACT_BUTTON_HEIGHT)),
            self.timer_remaining, self.playback_controls, self.status],
            style=Pack(direction=COLUMN, margin=16))
        self.speed_choice.on_change = self.change_speed
        self.timer_choice.on_change = self.change_timer
        self.playback = self.presentation.playback(self, gate=privacy_gate, valid=valid)
        if self.playback is not None:
            self.session.can_speak = self.playback.can_start
        self.ready_task = loop.create_task(self.wait_ready())

    def toggle_over(self, owner, *, anchor=None):
        if self.overlay is not None:
            self.hide()
        else:
            self.show_over(owner, anchor=anchor)

    def show_over(self, owner, *, anchor=None):
        if not self.closed and self.overlay is None:
            self.overlay = self.presentation.overlay(self, owner, anchor=anchor)
            if self.ready_task.done() and not self.engine.ready:
                self.ready_task = self.speech_loop.create_task(self.wait_ready())

    def hide(self, widget=None, **kwargs):
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None

    def change_speed(self, widget=None, **kwargs):
        self.speed_value.text = f'{self.speed_choice.value * 100:.0f}%'
        self.session.set_speed(float(self.speed_choice.value))

    def change_timer(self, widget=None, **kwargs):
        minutes = {'Off': 0, '15 min': 15, '30 min': 30, '45 min': 45, '1 hr': 60}
        self.timer.select(minutes[self.timer_choice.value] * 60)
        self.reset_timer_button.enabled = bool(self.timer.duration)

    def reset_timer(self, widget=None, **kwargs):
        self.timer.reset()

    def show_remaining(self, remaining):
        minutes, seconds = divmod(math.ceil(remaining), 60)
        self.timer_remaining.text = f'Time remaining: {minutes:02d}:{seconds:02d}' if self.timer.duration else 'Timer off'
        if self.playback is not None:
            self.playback.timer_changed(self.timer_remaining.text if self.timer.duration else '')

    def timer_expired(self):
        self.pause_playback()
        self.set_status('Timer finished · Play to start a new timer.')

    @property
    def overlay_height(self):
        # Keep the detached native container in sync with section heights/gaps.
        return 22 + 44 + 8 + 44 + 4 + 22 + 12 + 48 + 8 + self.status.style.height + 32

    def set_status(self, message):
        self.status.text = textwrap.fill(message, 36)
        self.status.style.height = 20 * max(1, len(self.status.text.splitlines()))
        if self.overlay is not None:
            self.overlay.reposition()

    async def wait_ready(self):
        for attempt in range(2):
            for _ in range(150):
                if self.engine.ready or self.engine.error or self.closed:
                    break
                await asyncio.sleep(.1)
            if (self.closed or self.engine.ready or attempt
                    or not getattr(self.engine, 'backend', '').startswith('toga_iOS.')):
                break
            # iOS can return an empty voice list while its speech service warms
            # up. Refresh here just as Settings does, retiring the failed engine
            # and its callbacks before publishing a replacement.
            self.set_status('Refreshing installed voices…')
            await asyncio.sleep(.25)
            if self.closed:
                return
            on_range, can_speak, on_exhausted = self.session.on_range, self.session.can_speak, self.session.on_exhausted
            self.session.dispose()
            self.engine = NativeSpeech(self.speech_loop)
            self.session = SpeechSession(self.engine, on_range=on_range, on_state=self.state)
            self.session.on_finished = self.finished
            self.session.on_exhausted = on_exhausted
            self.session.can_speak = can_speak
        if self.closed:
            return
        if self.engine.ready:
            voices = sorted(self.engine.voices)
            saved = self.presentation.voice()
            self.missing_saved_voice = bool(saved and saved not in voices)
            self.voice = saved if saved in voices else self.engine.default_voice or voices[0]
            self.play_button.enabled = True
            self.set_status('Saved voice unavailable; using the system default.' if self.missing_saved_voice
                            else 'Select text, or read from here.')
        else:
            self.set_status(self.engine.error or 'Speech engine did not start.')

    def state(self, state, message):
        if not self.closed:
            self.timer.set_running(state == 'speaking')
            if self.playback is not None:
                self.playback.changed(state)
            self.set_status(message)
            apply_icon = self.presentation.apply_icon
            self.skip_back.enabled = self.skip_forward.enabled = state in ('speaking', 'paused')
            apply_icon(self.play_button, 'pause' if state == 'speaking' else 'play',
                'Pause read-aloud' if state == 'speaking' else 'Resume read-aloud' if state == 'paused' else 'Play read-aloud')

    async def toggle_playback(self, widget=None, **kwargs):
        if self.closed:
            return
        if self.session.state == 'speaking':
            self.pause_playback()
        elif self.session.state == 'paused':
            self.resume_playback()
        else:
            await self.play()

    def skip(self, seconds):
        if not self.closed:
            return self.session.skip(seconds) if self.seek is None else self.seek(seconds)

    def stop_playback(self, widget=None, **kwargs):
        self.session.stop()

    def pause_playback(self):
        self.session.pause()

    def resume_playback(self, *, explicit=True):
        allowed = self.playback is None or (
            self.playback.request_start() if explicit else self.playback.can_start()
        )
        if allowed:
            self.session.resume()

    def monitor_pending_output(self, enabled=True):
        if enabled and self.playback is not None:
            return self.playback.monitor_pending_output()
        return nullcontext(lambda: True)

    async def play(self, widget=None, *, continuation=False, **kwargs):
        if self.closed:
            return
        if self.playback is not None:
            allowed = self.playback.can_start() if continuation else self.playback.request_start()
            if not allowed:
                return
        session = self.session
        generation = session.generation
        with self.monitor_pending_output() as pending:
            try:
                chapter, start, end = await self.source()
            except Exception:
                if pending() and not self.closed and self.session is session and generation == session.generation:
                    self.session.stop()
                    self.set_status('Could not read this passage. Try reopening the document.')
                return
            if pending() and not self.closed and self.session is session and generation == session.generation:
                self.continue_book = end is None
                await self.play_passage(chapter, start, end, valid=pending)

    async def play_passage(self, chapter, start=0, end=None, *, paused=False, valid=lambda: True):
        """Load already-admitted speech without requesting a fresh audio grant."""
        session = self.session
        generation = session.generation
        if self.closed or not valid():
            return False
        if self.playback is not None and not self.playback.can_start():
            self.set_status('Unlock the credential session before reading aloud.')
            return False
        sample = chapter.text.encode('utf-16-le')[start * 2:None if end is None else end * 2].decode('utf-16-le', 'ignore')
        language = await asyncio.to_thread(passage_language, sample, getattr(chapter, 'language', ''))
        if self.closed or self.session is not session or generation != session.generation or not valid():
            return False
        if self.playback is not None and not self.playback.can_start():
            self.set_status('Unlock the credential session before reading aloud.')
            return False
        voice = (self.engine.default_voice if self.missing_saved_voice
                 else self.engine.voice_for_language(language, self.voice))
        if not voice:
            self.set_status(f'No installed voice for {language}. Install an offline system voice for this language.')
            return False
        self.session.reposition(chapter.text, start, end, voice=voice, paused=paused,
            speed=float(self.speed_choice.value), breaks=getattr(chapter, 'breaks', ()))
        return True

    def finished(self):
        if not self.closed and self.continue_book and self.next_chapter is not None:
            session = self.session
            self.continuation_task = self.speech_loop.create_task(self.continue_chapter(session, session.generation))

    async def continue_chapter(self, session, generation):
        try:
            if (self.closed or self.session is not session or session.generation != generation
                    or (self.playback is not None and not self.playback.can_start())):
                return
            if self.timer.duration and self.timer.remaining <= 0:
                self.set_status('Timer finished · Play to start a new timer.')
                return
            with self.monitor_pending_output() as pending:
                more = await self.next_chapter(self)
                if not pending() or self.closed or self.session is not session or session.generation != generation:
                    return
                if more:
                    await self.play(continuation=True)
                else:
                    self.set_status('Finished book.')
        except Exception:
            if not self.closed and self.session is session and session.generation == generation:
                self.set_status('Could not open the next chapter. Try reopening the book.')

    def pause(self, widget=None, **kwargs):
        if self.session.state == 'paused':
            self.resume_playback()
        else:
            self.pause_playback()

    def dispose(self):
        if not self.closed:
            if self.continuation_task is not None:
                self.continuation_task.cancel()
            self.ready_task.cancel()
            self.session.dispose()
            self.timer.dispose()
            if self.playback is not None:
                self.playback.dispose()
            self.closed = True
            self.voice = ''
            if self.overlay is not None:
                self.overlay.close()
                self.overlay = None
            self.status.text = ''
            self.source = None
            self.next_chapter = None
            self.seek = None
            self.document_title = lambda: ''
