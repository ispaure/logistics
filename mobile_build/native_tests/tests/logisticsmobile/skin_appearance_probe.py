"""Verify live skin changes on disposable native hosts and document views."""

import asyncio
from base64 import b64encode
import json
from pathlib import Path
import traceback

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from commonUtils.testing.stages import TestStage
from commonUtils.ui.native.inline_html import set_inline_html
from mobile.app.application import LogisticsMobile
from mobile.ui.appearance.theme import configure_android_eink
from mobile.ui.control_icons import icon_button
from services.documents.mobile_views import document_webview, retire_webview
from services.documents.raster.mobile.presentation import media_picture
from services.skins import media
from services.skins.profile import CONTRAST, GHOST, REFRESH, SIMULATE

from . import start_native_check
from .reader_appearance_probe import until
from .unified_progress_probe import solid_page, write_result

TEST_STAGE = TestStage.REGRESSION
RESULT = 'skin-appearance-result.json'


def check_native_imprint(apple):
    """A shared stroke disappears from the residue on both native renderers."""
    import struct
    import zlib
    from mobile.ui.appearance.ink_imprint import android_outgoing, apple_outgoing

    def mask(old):
        def chunk(kind, data):
            return (struct.pack('>I', len(data)) + kind + data
                    + struct.pack('>I', zlib.crc32(kind + data)))
        ink, blank = bytes((23, 23, 23, 255)) * 4, bytes(16)
        row = b'\0' + ink + (ink + blank if old else blank + ink)
        header = struct.pack('>IIBBBBB', 12, 8, 8, 6, 0, 0, 0)
        return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(row * 8)) + chunk(b'IEND', b'')

    if apple:
        from ctypes import byref, c_int, string_at
        from rubicon.objc import Block, CGRect, CGSize, ObjCClass, objc_id
        from services.documents.raster.mobile.portable import raster_bridge
        from toga_iOS.images import nsdata_to_bytes

        before, after = (toga.Image(src=mask(old))._impl.native for old in (True, False))
        outgoing = apple_outgoing(before, after)
        format = ObjCClass('UIGraphicsImageRendererFormat').defaultFormat()
        format.scale = 1
        renderer = ObjCClass('UIGraphicsImageRenderer').alloc().initWithSize(CGSize(12, 8), format=format)

        def draw(_):
            outgoing.drawInRect(CGRect((0, 0), (12, 8)))

        data = nsdata_to_bytes(renderer.PNGDataWithActions(Block(draw, None, objc_id)))
        decode, release = raster_bridge(False)
        width, height = c_int(), c_int()
        buffer = decode(data, len(data), 12, 8, byref(width), byref(height))
        assert buffer and (width.value, height.value) == (12, 8)
        try:
            pixels = string_at(buffer, width.value * height.value * 4)
            alphas = [pixels[(4 * width.value + x) * 4 + 3] for x in (1, 5, 9)]
        finally:
            release(buffer)
    else:
        from android.graphics import Bitmap, BitmapFactory

        def native_mask(old):
            data = mask(old)
            decoded = BitmapFactory.decodeByteArray(data, 0, len(data))
            try:
                return decoded.copy(Bitmap.Config.ARGB_8888, True)
            finally:
                decoded.recycle()

        before, after = (native_mask(old) for old in (True, False))
        try:
            outgoing = android_outgoing(before, after)
            alphas = [(outgoing.getPixel(x, 4) >> 24) & 255 for x in (1, 5, 9)]
        finally:
            before.recycle()
            after.recycle()
    assert alphas == [0, 255, 0], alphas


class SkinAppearanceProbe(LogisticsMobile):
    def on_running(self):
        start_native_check(self, type(self).probe)

    def apply_skin(self, **changes):
        self.preferences.save(**changes)
        configure_android_eink(self)
        self.refresh_native_theme()

    async def probe(self):
        result = {'success': False}
        try:
            await until(lambda: not getattr(self, '_startup_in_progress', False))
            # A single colorful source exercises the native thumbnail and DOM adapter.
            png = solid_page(193, 55, 17)
            image = toga.Image(src=png)
            preview = media_picture(image, role='thumbnail', style=Pack(width=96, height=96))
            action = icon_button('overflow', 'More')
            if self.routes.apple:
                from mobile.platform.ios.reader_chrome import content_control
                content_control(action, glass=True)
            web = document_webview(style=Pack(flex=1))
            section = toga.Box(children=[action, preview, web], style=Pack(direction=COLUMN, flex=1))
            assert self.show_view(section, destination='settings', route='skin-probe', title='Appearance QA')
            set_inline_html(web, 'https://logistics.invalid/skin-probe/', '<html><body>'
                + f'<img id="sample" src="data:image/png;base64,{b64encode(png).decode()}">'
                + '<p>Color sample</p></body></html>')
            async with asyncio.timeout(15):
                while not json.loads(await web.evaluate_javascript("JSON.stringify(!!document.getElementById('sample'))")):
                    await asyncio.sleep(.1)
            self.apply_skin(**{CONTRAST: 'high-contrast', SIMULATE: 'true', REFRESH: 'true', GHOST: 'true'})
            await asyncio.sleep(.3)
            assert media.current().profile.ghost and media.current().profile.refresh
            assert self._paper_effect is not None and preview.image is image
            if self.routes.apple:
                native = action._impl.native
                assert native.configuration is None and float(native.layer.cornerRadius) == 22
                assert float(native.layer.borderWidth) == 1
                from services.skins.apple import render
                assert render(image, media.current().for_role('thumbnail')) is not image
                result['native_media'] = 'apple-core-image'
            else:
                from android.os import Build
                if Build.VERSION.SDK_INT >= 33:
                    assert preview._compositor, 'The Android media shader did not compile'
                result['native_media'] = 'android-shader' if preview._compositor else 'android-raster'
            result['dom_filter'] = await web.evaluate_javascript("getComputedStyle(document.getElementById('sample')).filter")
            assert 'logistics-paper' in result['dom_filter']
            assert json.loads(await web.evaluate_javascript("JSON.stringify(!!document.getElementById('logistics-paper-texture'))"))
            check_native_imprint(self.routes.apple)
            result['native_imprint'] = 'outgoing ink only'
            await web.evaluate_javascript("""(() => {
                const page=document.createElement('canvas');
                page.width=page.height=64;document.body.prepend(page);
                const ink=page.getContext('2d');
                ink.fillRect(4,4,28,28);ink.fillRect(40,40,12,12);
                window.logisticsRefresh.imprint(page);
                ink.clearRect(0,0,36,36);
                window.dispatchEvent(new Event('logistics-screen-shift'));
            })()""")
            await asyncio.sleep(.15)
            assert json.loads(await web.evaluate_javascript("""JSON.stringify((() => {
                const mask=document.querySelector('canvas[aria-hidden=true]');
                if (!mask || !document.documentElement.classList.contains('logistics-ghost')) return false;
                const ink=mask.getContext('2d');
                return ink.getImageData(5,5,1,1).data[3] > 0 &&
                       ink.getImageData(45,45,1,1).data[3] === 0;
            })())"""))
            self.apply_skin(**{CONTRAST: 'standard'})
            await asyncio.sleep(.15)
            assert self._paper_effect is None and preview.image is image
            assert await web.evaluate_javascript("getComputedStyle(document.getElementById('sample')).filter") == 'none'
            retire_webview(web)
            result['success'] = True
        except Exception:
            result['error'] = traceback.format_exc()
        write_result(Path(self.paths.cache) / RESULT, result)


def main():
    return SkinAppearanceProbe('Skin Appearance QA', 'io.github.ispaure.logisticsstorageqa')
