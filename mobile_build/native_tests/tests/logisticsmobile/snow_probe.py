"""Isolated native snow smoke test, using synthetic content only."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
from datetime import datetime
import json
from pathlib import Path
from types import SimpleNamespace
import traceback

import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from mobile.ui.snow import SeasonalSnow


class SnowProbe(toga.App):
    def startup(self):
        self.preferences = SimpleNamespace(values={'seasonal_snow': 'true', 'android_eink': 'false'})
        self.screen_privacy = SimpleNamespace(inactive=False)
        self.count = 0
        self.status = toga.Label('Snow is on. Tap the button through the flakes.')
        self.button = toga.Button('Tap through snow', on_press=self.tapped, style=Pack(height=60))
        self.main_window = toga.MainWindow(title='Snow QA')
        self.main_window.content = toga.Box(children=[self.status, self.button],
            style=Pack(direction=COLUMN, margin=32))
        self.main_window.show()

    def tapped(self, widget, **kwargs):
        self.count += 1
        self.status.text = f'Touch passed through: {self.count}'

    def on_running(self):
        self.loop.create_task(self.check())

    async def check(self):
        await asyncio.sleep(1)
        self.check_in_season()

    def check_in_season(self):
        result = {'success': False}
        try:
            self.seasonal_snow = SeasonalSnow(self, now=lambda: datetime(2026, 12, 15, 12))
            snow = self.seasonal_snow
            snow.refresh()
            assert snow.view is not None, 'No native snow attached'
            ios = type(self._impl).__module__.startswith('toga_iOS.')
            if ios:
                assert not snow.view.isUserInteractionEnabled()
                assert len(snow.view.layer.sublayers) == 28
                for layer in snow.view.layer.sublayers:
                    assert layer.animationForKey('snowfall') is not None
            else:
                assert not snow.view.isClickable()
                assert not snow.view.isFocusable()
            view, deadline = snow.view, snow.deadline
            snow.refresh()
            assert snow.view is view and snow.deadline is deadline
            result['native_overlay_attached'] = True
            result['one_overlay_and_deadline'] = True
            self.preferences.values['android_eink'] = 'true'
            snow.refresh()
            assert snow.view is None
            result['contrast_removes_overlay'] = True
            self.preferences.values['android_eink'] = 'false'
            snow.refresh()
            assert snow.view is not None
            self.preferences.values['seasonal_snow'] = 'false'
            snow.refresh()
            assert snow.view is None
            result['switch_removes_overlay'] = True
            self.preferences.values['seasonal_snow'] = 'true'
            snow.refresh()
            self.screen_privacy.inactive = True
            snow.sync_activity()
            assert snow.view is None and snow.deadline is None
            self.screen_privacy.inactive = False
            snow.sync_activity()
            assert snow.view is not None and snow.deadline is not None
            result['inactivity_removes_and_foreground_restores_overlay'] = True
            result['success'] = True
        except BaseException:
            result['error'] = traceback.format_exc()
        (Path(self.paths.cache) / 'snow-result.json').write_text(json.dumps(result, indent=2))
        print('SNOW_RESULT=' + json.dumps(result), flush=True)


def main():
    return SnowProbe('Snow QA', 'io.github.ispaure.logisticssnowqa')
