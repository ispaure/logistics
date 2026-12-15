"""Deliver header, portrait band, fold, inset, paper and brush preset state to the mounted notebook canvas."""

import asyncio
import json

from ...ink.mobile.brush_presets import PREFERENCE as BRUSH_PRESETS, read_presets
from .script_waits import bounded_input_result, input_true


class CanvasPresentationUpdate:
    """Deliver view state to one WebView and bridge while its layout changes."""

    def __init__(self, panel):
        self.panel, self.web, self.bridge = panel, panel.web, panel.bridge

    def current(self):
        panel = self.panel
        return panel.web is self.web and panel.bridge is self.bridge and not panel.closed

    async def run(self):
        panel = self.panel
        try:
            panel.refresh_native_canvas_layout()
            if not await self._publish_header_preferences():
                return
            if not await self._acknowledge_portrait_band():
                return
            await self._publish_fold_viewport()
            await self._publish_paper_and_presets()
        finally:
            if getattr(panel, '_fold_pending', None) is asyncio.current_task():
                panel._fold_pending = None
                if panel._fold_refresh_requested and panel.web is self.web and panel.bridge is self.bridge:
                    panel.app.loop.call_soon(panel.refresh_fold)

    async def _publish_header_preferences(self):
        panel, web = self.panel, self.web
        editor = getattr(panel, 'editor', None)
        capture = getattr(editor, 'capture_clipboard', None)
        if capture is not None:
            clipboard = (None if panel.cutout_restricted() else
                         capture.state(editor.notebook))
            if clipboard != getattr(panel, '_cutout_clipboard_sent', None):
                accepted = await web.evaluate_javascript('window.notebookRefreshCutout?.(' + json.dumps(clipboard) + ')')
                if not self.current():
                    return False
                if input_true(accepted):
                    panel._cutout_clipboard_sent = clipboard
        title_layout = getattr(panel.view, '_notebook_title_layout', 'auto')
        if title_layout != getattr(panel, '_title_layout_sent', 'auto'):
            accepted = await web.evaluate_javascript(
                'window.notebookTitleLayout?.(' + json.dumps(title_layout) + ')')
            if not self.current():
                return False
            if input_true(accepted):
                panel._title_layout_sent = title_layout
        return True

    async def _acknowledge_portrait_band(self):
        panel, web = self.panel, self.web
        band = getattr(panel.view, '_reader_top_band_state', None)
        candidate = band.get('notebook_candidate') if band is not None else None
        ready = getattr(panel.view, '_notebook_dom_ready', None)
        needs_update = candidate != ready or (candidate is None and getattr(panel, '_portrait_css_enabled', False))
        query = getattr(panel, '_portrait_band_query', None)
        if needs_update and (query is None or query.done()):
            query = panel._portrait_band_query = asyncio.ensure_future(web.evaluate_javascript(
                'window.notebookPortraitBand?.(' + json.dumps(candidate is not None) + ')'))
            try:
                enabled = input_true(await bounded_input_result(query, 1))
            except Exception:
                enabled = False
            if not self.current():
                return False
            current = getattr(panel.view, '_reader_top_band_state', None)
            current_candidate = current.get('notebook_candidate') if current is not None else None
            if current_candidate == candidate and (candidate is None or candidate[0] == getattr(panel.view, '_notebook_dom_epoch', 0)):
                panel._portrait_css_enabled = enabled
                acknowledged = candidate if enabled else None
                if ready != acknowledged:
                    panel.view._notebook_dom_ready = acknowledged
                    panel.app.adaptive.render()
            else:
                # Retirement/rotation invalidates this acknowledgement,
                # even if the same numeric geometry later reappears.
                panel.app.adaptive.render()
                panel.app.loop.call_soon(panel.refresh_fold)
        return True

    async def _publish_fold_viewport(self):
        panel, web, bridge = self.panel, self.web, self.bridge
        region = panel.app.presentation.fold_division(web)
        geometry = None
        if region is not None and not region.vertical:
            height = float(web._impl.native.bounds.size.height)
            geometry = [region.y / height, (region.y + region.height) / height]
        signature = tuple(geometry) if geometry else None
        if panel.web is web and signature != panel._fold_signature:
            await web.evaluate_javascript('window.notebookFold?.(' + json.dumps(geometry) + ')')
            if panel.web is web:
                panel._fold_signature = signature
        insets = getattr(panel.view, '_notebook_viewport_insets', None)
        if panel.web is web and insets != getattr(panel, '_viewport_insets_sent', None):
            accepted = await web.evaluate_javascript(
                'window.notebookViewportInsets?.(' + json.dumps(insets) + ')')
            if panel.web is web and panel.bridge is bridge and input_true(accepted):
                panel._viewport_insets_sent = insets

    async def _publish_paper_and_presets(self):
        panel, web, bridge = self.panel, self.web, self.bridge
        if panel.web is web and panel.bridge is bridge and hasattr(panel, '_paper_preview_sent'):
            preview = panel.paper_preview
            if preview != panel._paper_preview_sent:
                accepted = await web.evaluate_javascript('window.notebookRefreshPaperPreview?.(' + json.dumps(preview) + ')')
                if panel.web is web and panel.bridge is bridge and input_true(accepted):
                    panel._paper_preview_sent = preview
            appearance = panel.paper_appearance
            if appearance != getattr(panel, '_paper_appearance_sent', None):
                accepted = await web.evaluate_javascript(
                    'window.notebookRefreshPaperAppearance?.(' + json.dumps(appearance) + ')')
                if panel.web is web and panel.bridge is bridge and input_true(accepted):
                    panel._paper_appearance_sent = appearance
        if panel.web is web and hasattr(panel, '_brush_presets_sent'):
            raw = panel.app.preferences.values.get(BRUSH_PRESETS, '[]')
            if raw != panel._brush_presets_sent:
                presets = json.dumps(read_presets(raw))
                accepted = await web.evaluate_javascript('window.notebookRefreshBrushPresets?.(' + presets + ')')
                if panel.web is web and input_true(accepted):
                    panel._brush_presets_sent = raw
