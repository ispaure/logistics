"""Android Markdown route identity and viewport reflow on disposable local files."""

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
import json
from pathlib import Path
import traceback
from uuid import uuid4

from commonUtils.runtime.resources.local import LocalFiles
from features.text_editor.documents.text_sessions import LocalTextCopies
from mobile.app.application import LogisticsMobile
from . import start_native_check
from .settings import MARKDOWN_ROTATION_SETTLE
from commonUtils.testing.rotation import NativeRotation
from .rotation_checks import rotate


class MarkdownRotationProbe(LogisticsMobile):
    def startup(self):
        self.storage_root = Path(self.paths.cache) / ('markdown-rotation-' + uuid4().hex)
        super().startup()

    def on_running(self):
        start_native_check(self, type(self).probe)

    async def probe(self):
        report = dict(success=False, platform='android', samples=[])
        activity = self._impl.native
        rotation = NativeRotation(self.main_window, activity=activity)
        try:
            async with rotation.restored():
                await rotate(self, 'portrait', settle=MARKDOWN_ROTATION_SETTLE)
                root = self.storage_root / 'notes'
                root.mkdir()
                text = '# Mobile reading guide\n\n' + ('A paragraph that wraps within the portrait viewport. ' * 16)
                text += '\n\n## Wide table\n\n|' + '|'.join('Column ' + str(i) for i in range(10))
                text += '|\n|' + '|'.join('---' for i in range(10))
                text += '|\n|' + '|'.join('A long cell value' for i in range(10)) + '|\n'
                text += '\n```\n' + 'Long code sample ' * 80 + '\n```\n'
                name = 'A long Markdown filename for portrait layout and rotation.md'
                (root / name).write_text(text)
                assert await self.open_crypt(copies=LocalTextCopies(LocalFiles(root)), key=name, destination='files')
                owner = self.private_sessions.active
                web, body = owner.crypt_preview, self.routes.body('files')
                for label, configuration in (('portrait', 1), ('landscape', 2), ('portrait-return', 1)):
                    await rotate(self, 'landscape-left' if configuration == 2 else 'portrait', settle=MARKDOWN_ROTATION_SETTLE)
                    if label == 'landscape':
                        self.adaptive.menu_open['files'] = True
                        self.adaptive.render()
                        await asyncio.sleep(.5)
                    from android.graphics import Rect
                    visible = Rect()
                    web._impl.native.getGlobalVisibleRect(visible)
                    metrics = json.loads(await web.evaluate_javascript(
                        'JSON.stringify({viewport:innerWidth,body:document.body.clientWidth,'
                        'scroll:document.documentElement.scrollWidth,font:getComputedStyle(document.body).fontSize})'))
                    metrics.update(label=label, orientation=int(activity.getResources().getConfiguration().orientation),
                        window_width=self.main_window.size.width, web_pixels=web._impl.native.getWidth(),
                        visible_pixels=visible.width(), drawer_open=self.adaptive.menu_open['files'])
                    report['samples'].append(metrics)
                    assert metrics['orientation'] == configuration, metrics
                    assert self.routes.body('files') is body and owner.crypt_view in body.children
                    assert self.native_host.state.destination == 'files'
                    assert owner.crypt_preview is web and owner.crypt_text.value == text
                    assert owner.crypt_edit_mode not in owner.crypt_markdown_footer.children
                    assert metrics['scroll'] <= metrics['viewport'] + 1, metrics
                    if configuration == 1:
                        assert not metrics['drawer_open'] and metrics['visible_pixels'] >= metrics['web_pixels'] * .95, metrics
                    from .fixtures import capture_window
                    await capture_window(self, Path(self.paths.cache) / ('markdown-rotation-' + label + '.png'))
                samples = report['samples']
                assert samples[1]['window_width'] > samples[0]['window_width'], samples
                assert abs(samples[0]['viewport'] - samples[2]['viewport']) <= 1, samples
                assert len({sample['font'] for sample in samples}) == 1, samples
                # Selection callbacks can arrive after native layout settles.
                await asyncio.sleep(8)
                assert self.routes.body('files') is body and owner.crypt_view in body.children
                assert (root / name).read_text() == text
                report.update(success=True, route_retained=True, content_retained=True,
                    portrait_no_overflow=True, native_rotation=True)
        except BaseException:
            report['error'] = traceback.format_exc()
        (Path(self.paths.cache) / 'markdown-rotation-result.json').write_text(json.dumps(report, indent=2))
