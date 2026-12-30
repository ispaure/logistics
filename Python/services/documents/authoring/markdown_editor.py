"""Offline formatted Markdown input; untouched blocks retain their exact source."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from html import escape
import json
import math
import re
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4

from commonUtils.ui.native.inline_html import set_inline_html
from toga.style import Pack
from markdown_it import MarkdownIt
from commonUtils.ui.appearance.formatting_glyphs import formatting_svg
from .markdown_script import SCRIPT as _SCRIPT
from .markdown_live_script import LIVE_SCRIPT
from services.web_assets import live_markdown_script
from .markdown_style import EDITOR_CSS
from services.documents.mobile_views import retire_webview


def editor_blocks(text, *, image_source=None, properties=None):
    """Map top-level CommonMark blocks to source, including invisible syntax.

    Complex syntax remains read-only in formatted mode. Source mode always owns
    the complete original text; merely entering/leaving formatted mode is lossless.
    ``properties`` is the rendered Properties panel. It replaces the raw
    frontmatter block, or becomes an empty first block for a note without one,
    so block 0 always owns the YAML prefix.
    """
    if len(text.encode('utf-8')) > 1024 * 1024:
        raise ValueError('Formatted editing is limited to 1 MiB. Use Source mode.')
    # CommonMark counts CR/LF lines; Unicode paragraph separators are text.
    lines = re.split(r'(?<=\n)|(?<=\r)(?!\n)', text)
    if lines and not lines[-1]:
        lines.pop()
    parser = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough'])
    render_fence = parser.renderer.rules['fence']
    def fence(renderer, items, index, options, env):
        token = items[index]
        metadata = ('<pre data-markdown-info="' + escape(token.info, quote=True)
                    + '" data-markdown-fence="' + escape(token.markup, quote=True) + '">')
        return render_fence(items, index, options, env).replace('<pre>', metadata, 1)
    parser.add_render_rule('fence', fence)
    from commonUtils.ui.native.markdown_preview import embedded_image, wiki_image
    if image_source is not None:
        parser.inline.ruler.before('image', 'wiki_image', wiki_image)
    def image(renderer, items, index, options, env):
        token = items[index]
        title = token.attrGet('title')
        suffix = (' \"' + title.replace('\"', '\\\"') + '\"') if title else ''
        original = token.meta.get('wiki_source') or ('![' + token.content + '](' + (token.attrGet('src') or '') + suffix + ')')
        return '<span contenteditable="false" data-markdown="' + escape(original, quote=True) + '">' + embedded_image(token.attrGet('src') or '', token.content or 'Image', image_source) + '</span>'
    parser.add_render_rule('image', image)
    ranges = []
    frontmatter = 0
    if lines and lines[0].strip() == '---':
        for index, line in enumerate(lines[1:], 1):
            if line.strip() in ('---', '...'):
                frontmatter = index + 1
                ranges.append((0, frontmatter, False, None))
                break
    body = ''.join(lines[frontmatter:])
    env = {}
    parsed = parser.parse(body, env)
    for token_index, token in enumerate(parsed):
        if token.level == 0 and token.map is not None and token.type != 'inline':
            start, end = (n + frontmatter for n in token.map)
            if ranges and start < ranges[-1][1]:
                continue
            source = ''.join(lines[start:end])
            # A simple wiki heading/paragraph uses the lossless live-source DOM.
            wiki = token.type in ('paragraph_open', 'heading_open') and '\n' not in source.rstrip('\r\n')
            checked = re.sub(r'(?<!!)\[\[[^]\n]+\]\]', 'wiki', source) if wiki else source
            safe = (token.type in ('paragraph_open', 'heading_open', 'blockquote_open',
                                  'bullet_list_open', 'ordered_list_open', 'fence', 'code_block', 'table_open')
                    and not re.search(r'\[\[|<|\$|^\s*\[[^]]+\]:', checked, re.M)
                    and not re.search(r'\][ \t]*\[|\[[^]\n]+\](?![([])', checked))
            if token.type in ('fence', 'code_block'):
                safe = True
            stop = token_index + 1
            if token.nesting == 1:
                while stop < len(parsed):
                    closing = parsed[stop]
                    stop += 1
                    if closing.level == token.level and closing.nesting == -1:
                        break
            ranges.append((start, end, safe, parsed[token_index:stop]))
    result, cursor = [], 0
    if properties is not None and not frontmatter:
        result.append(dict(source='', editable=False, html=properties, properties=True))
    for start, end, editable, block_tokens in ranges:
        if start > cursor:
            result.append(dict(source=''.join(lines[cursor:start]), editable=False, html=''))
        source = ''.join(lines[start:end])
        rendered = parser.renderer.render(block_tokens, parser.options, env) if block_tokens is not None else '<pre>' + escape(source) + '</pre>'
        if properties is not None and start == 0 and frontmatter:
            result.append(dict(source=source, editable=False, html=properties, properties=True))
            cursor = end
            continue
        tokens = block_tokens if editable else []
        if (len(tokens) == 3 and tokens[0].type in ('paragraph_open', 'heading_open')
                and all(child.type in ('text', 'strong_open', 'strong_close', 'em_open',
                                       'em_close', 'code_inline') for child in (tokens[1].children or []))
                and '\n' not in tokens[1].content and '\\' not in source
                and not re.search(r'&(?:#\w+|\w+);', source)
                and not (tokens[0].type == 'heading_open' and not source.startswith('#'))):
            # Keep delimiters in the editable DOM just as Qt does. The original
            # source remains the no-op baseline, including trailing newlines.
            raw = source.rstrip('\r\n')
            rendered = '<p><span data-live-source="">' + escape(raw) + '</span></p>'
        result.append(dict(source=source, editable=editable, html=rendered))
        cursor = end
    if cursor < len(lines):
        result.append(dict(source=''.join(lines[cursor:]), editable=False, html=''))
    # A trailing blank paragraph also permits appending after protected syntax.
    result.append(dict(source='', editable=True, html='<p><br></p>'))
    return result





def snapshot_script(bridge):
    return ('JSON.stringify(document.documentElement.dataset.editorBridge === '
            + json.dumps(bridge) + ' ? (window.markdownSnapshot?.() ?? null) : null)')


def editor_html(text, bridge, font_size=16, *, image_source=None, stylesheet='', blocks=None):
    from commonUtils.ui.native.markdown_properties import PROPERTIES_CSS, PROPERTIES_SCRIPT, property_dialog_html
    nonce = uuid4().hex
    data = json.dumps(blocks if blocks is not None else editor_blocks(text, image_source=image_source), ensure_ascii=True).replace('<', '\\u003c')
    from services.documents.keymap import web_keys
    script = (_SCRIPT + web_keys(__package__) + LIVE_SCRIPT).replace('LIVE_MARKDOWN', live_markdown_script(), 1).replace('location.href = BRIDGE', 'location.href = ' + json.dumps(bridge)).replace('const blocks = DATA;', 'const blocks = ' + data + ';')
    script += '\ndocument.documentElement.dataset.editorBridge=' + json.dumps(bridge) + ';'
    # Property edits and link taps reach native code as discrete bridge requests.
    script += ('\nwindow.markdownPropertyEdits = edits => { location.href = ' + json.dumps(bridge)
               + " + '?property=' + encodeURIComponent(JSON.stringify(edits)); };"
               + '\nwindow.markdownPropertyOpen = target => { location.href = ' + json.dumps(bridge)
               + " + '?open=' + encodeURIComponent(target); };\n" + PROPERTIES_SCRIPT)
    common = [('Bold', 'bold', ''), ('Italic', 'italic', ''), ('Undo', 'undo', ''), ('Redo', 'redo', '')]
    more = [('Strike', 'strikeThrough', ''), ('Bullets', 'insertUnorderedList', ''),
            ('Numbered', 'insertOrderedList', ''), ('Remove link', 'unlink', '')]
    glyphs = {'bold': 'bold', 'italic': 'italic', 'undo': 'undo', 'redo': 'redo',
              'strikeThrough': 'strike', 'insertUnorderedList': 'bullets',
              'insertOrderedList': 'numbered', 'unlink': 'unlink'}
    def icon_button(name, glyph, attributes):
        return (f'<button type="button" class="icon-button" {attributes} '
                f'aria-label="{name}" title="{name}">{formatting_svg(glyph)}</button>')
    def buttons(items):
        return ''.join(icon_button(name, glyphs[cmd], f'data-command="{cmd}" data-value="{value}"')
                       for name, cmd, value in items)
    styles = [('Paragraph', 'p'), *[(f'Heading {level}', f'h{level}') for level in range(1, 7)],
              ('Quote', 'blockquote'), ('Code block', 'pre')]
    style_menu = '<label><span aria-hidden="true">Block</span> <select id="block-style" aria-label="Block style"><option value="" selected disabled>Choose style…</option>' + ''.join(
        f'<option value="{value}">{name}</option>' for name, value in styles) + '</select></label>'
    tables = [('Insert table', 'insert'), ('Add row', 'row'), ('Add column', 'column'),
              ('Delete row', 'delete-row'), ('Delete column', 'delete-column')]
    table_glyphs = {'insert': 'table', 'row': 'row_add', 'column': 'column_add',
                    'delete-row': 'row_delete', 'delete-column': 'column_delete'}
    table_menu = ''.join(icon_button(name, table_glyphs[action], f'data-table="{action}"') for name, action in tables)
    toolbar = '<span class="mode-label" aria-hidden="true">Formatted</span>' + buttons(common) + '<details><summary aria-label="Markdown formatting" title="Markdown formatting">' + formatting_svg('format') + '<span aria-hidden="true">Format</span></summary><div class="format-menu"><div class="compact-formatting">' + buttons(common) + '</div>' + style_menu + buttons(more) + (
        icon_button('Inline code', 'code', 'id="inline-code"') +
        icon_button('Insert link', 'link', 'id="show-link" aria-haspopup="dialog"')) + table_menu + '</div></details>'
    link_dialog = ('<dialog id="link-dialog" aria-labelledby="link-title">'
                   '<h2 id="link-title">Insert link</h2>'
                   '<div class="link-fields">'
                   '<label for="link-target">URL or file path</label>'
                   '<input id="link-target" type="text" inputmode="url" autocomplete="off" '
                   'autocapitalize="none" spellcheck="false" placeholder="https://… or relative file">'
                   '<p id="link-error" role="alert"></p></div><div class="dialog-actions">'
                   '<button type="button" id="cancel-link">Cancel</button>'
                   '<button type="button" id="apply-link">Insert link</button></div></dialog>')
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="logistics-native-font" content="true">'
            '<meta name="viewport" content="width=device-width, initial-scale=1, interactive-widget=resizes-content">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            f'script-src \'nonce-{nonce}\'; style-src \'unsafe-inline\'; img-src data:; media-src http://127.0.0.1:*; base-uri \'none\'; form-action \'none\'">'
            f'<style>body{{font-size:{int(font_size)}px}}' + EDITOR_CSS + PROPERTIES_CSS + stylesheet +
            '</style></head><body><nav aria-label="Markdown formatting">' + toolbar + '</nav>'
            '<p id="notice" role="status"></p><main id="document" aria-label="Formatted Markdown editor"></main>' + link_dialog + property_dialog_html() +
            f'<script nonce="{nonce}">{script}</script></body></html>')


def prepare_editor(text, *, font_size=16, image_source=None, stylesheet='', properties=False, property_types=None):
    """Prepare an immutable document payload without touching native widgets."""
    bridge = 'logistics-editor://' + uuid4().hex + '/'
    panel = None
    if properties:
        from commonUtils.ui.native.markdown_properties import properties_html
        panel = properties_html(text, property_types, editable=True)
    blocks = editor_blocks(text, image_source=image_source, properties=panel)
    content = editor_html(text, bridge, font_size, stylesheet=stylesheet, blocks=blocks)
    return bridge, content, tuple(block['source'] for block in blocks)


from services.documents.mobile_views import markdown_webview


# Pictures pasted into the page, read from it in base64 chunks of PASTE_CHUNK characters.
PASTE_SUFFIXES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp'}
PASTE_LIMIT = 8 * 1024 * 1024
PASTE_CHUNK = 512 * 1024


class FormattedMarkdownInput:
    def __init__(self, changed, *, font_size=16, image_source=None, stylesheet='', private=False, presentation=None,
                 properties=False, property_types=None, open_link=None, on_save=None, paste_picture=None):
        self.changed, self.font_size = changed, font_size
        # ``async paste_picture(picture, refused=None)`` saves a pasted picture
        # (a ``PastedFile``) and returns the attachment to link (``markdown``,
        # ``label``, ``image``, ``url``), or None after telling the user why not.
        # It is called with ``picture=None`` and a ``refused`` message when the
        # picture cannot be used. Without it, pictures are not pasted.
        self.paste_picture = paste_picture
        self.paste_task = None
        # Ctrl/Cmd+S in the page calls the host's Save (sync or async); None ignores it.
        self.on_save = on_save
        # Opt-in Properties panel: block 0 then owns the YAML frontmatter prefix.
        self.properties = bool(properties)
        self.property_types = property_types
        self.open_link = open_link
        self._property_block = False
        self.image_source = image_source
        self.stylesheet = stylesheet
        self.closed = False
        self.presentation = presentation
        self.geometry_subscription = None
        self.geometry_task = None
        self.geometry_dirty = False
        self.text = None
        self._blocks = ()
        self._revision = 0
        self.scroll_top = 0
        self.bridge = 'logistics-editor://' + uuid4().hex + '/'
        self.view = markdown_webview(private=private, on_navigation_starting=self.navigate,
                                    on_webview_load=self.loaded, style=Pack(flex=1))
        self.view._document_editor = True
        self.view._on_content_terminated = self.redraw
        self._viewport_lock = None
        from commonUtils.ui.native.text_size import native_backend
        if native_backend(self.view).startswith('toga_android.'):
            from java import dynamic_proxy, jclass
            class ViewportLock(dynamic_proxy(jclass('android.view.View$OnScrollChangeListener'))):
                def onScrollChange(inner, native, x, y, old_x, old_y):
                    # Only the DOM writing pane scrolls. Older/vendor WebViews
                    # otherwise pan their entire viewport to reveal the caret,
                    # moving the formatting toolbar outside the visible area.
                    if x or y:
                        native.scrollTo(0, 0)
            self._viewport_lock = ViewportLock()
            self.view._impl.native.setOnScrollChangeListener(self._viewport_lock)

    def refresh_geometry(self):
        if self.closed or self.presentation is None:
            return
        self.geometry_dirty = True
        if self.geometry_task is not None and not self.geometry_task.done():
            return
        import asyncio
        async def update():
            while self.geometry_dirty and not self.closed:
                self.geometry_dirty = False
                region = self.presentation.fold_division(self.view)
                height = region.y if region is not None and not region.vertical else None
                await self.view.evaluate_javascript('window.markdownFold?.(' + json.dumps(height) + ')')
        self.geometry_task = asyncio.get_running_loop().create_task(update())

    async def loaded(self, widget=None, url=None, **kwargs):
        if self.presentation is not None and not self.closed:
            if self.geometry_subscription is None:
                self.geometry_subscription = self.presentation.register_layout(('markdown-fold', id(self)), self,
                    lambda owner, frame: owner.refresh_geometry())
            self.refresh_geometry()
        if not self.closed and self.paste_picture is not None:
            await self.view.evaluate_javascript('document.documentElement.dataset.pastePictures = "1"')
        if not self.closed and self.scroll_top:
            await self.view.evaluate_javascript('(function(){const root=document.getElementById("document");'
                'if(root)root.scrollTop=' + json.dumps(self.scroll_top) + ';})()')

    def preparation_inputs(self):
        # Capture native presentation inputs before moving pure parsing to a worker.
        return dict(font_size=self.font_size, stylesheet=self.stylesheet,
                    image_source=self.image_source() if self.image_source else None,
                    properties=self.properties, property_types=self.property_types)

    def load(self, text, *, prepared=None):
        if self.closed or self.text == text:
            return
        bridge, content, sources = prepared if prepared is not None else prepare_editor(text, **self.preparation_inputs())
        self.bridge = bridge
        self._blocks = sources
        self._property_block = self.properties
        self._revision = 0
        self.text = text
        set_inline_html(self.view, 'https://logistics.invalid/' + uuid4().hex + '/', content)

    def redraw(self):
        """Rebuild a page whose content process ended, from the text already received.

        Input the dead page had not yet sent cannot be read back. Everything it
        did send is in ``self.text``; the scroll position is restored on load.
        """
        if self.closed or self.text is None:
            return
        text, self.text = self.text, None
        try:
            self.load(text)
        except BaseException:
            if self.text is None:
                self.text = text
            raise

    def navigate(self, widget, url, **kwargs):
        if not self.closed and url.split('?', 1)[0] == self.bridge:
            values = parse_qs(urlsplit(url).query, keep_blank_values=True)
            text = None
            if set(values) == {'patch'} and len(values['patch']) == 1:
                try:
                    raw = values['patch'][0]
                    if len(raw.encode('utf-8')) > 8 * 1024 * 1024:
                        return False
                    payload = json.loads(raw)
                    revision = payload['revision']
                    changes = payload['changes']
                    if type(revision) is not int or revision <= self._revision or not isinstance(changes, list):
                        return False
                    parts = list(self._blocks)
                    seen = set()
                    for index, source in changes:
                        if (type(index) is not int or index in seen or not 0 <= index < len(parts)
                                or not isinstance(source, str)):
                            return False
                        seen.add(index)
                        parts[index] = source
                    text = ''.join(parts)
                    if len(text.encode('utf-8')) > 1024 * 1024:
                        return False
                    self._revision = revision
                    scroll = payload.get('scroll')
                    if type(scroll) in (int, float) and math.isfinite(scroll):
                        self.scroll_top = min(1_000_000_000, max(0, scroll))
                except (ValueError, TypeError, KeyError):
                    return False
            elif set(values) == {'text'} and len(values['text']) == 1:
                text = values['text'][0]
            elif set(values) == {'property'} and len(values['property']) == 1:
                self.apply_property_edits(values['property'][0])
                return False
            elif set(values) == {'open'} and len(values['open']) == 1:
                if self.open_link is not None:
                    self.open_link(values['open'][0])
                return False
            elif set(values) == {'paste'} and len(values['paste']) == 1:
                token = values['paste'][0]
                if self.paste_picture is not None and token.isalnum() and len(token) <= 64:
                    import asyncio
                    if self.paste_task is None or self.paste_task.done():
                        self.paste_task = asyncio.ensure_future(self.pasted(self.bridge, token))
                    else:
                        # One picture at a time; the page forgets this one.
                        asyncio.ensure_future(self.view.evaluate_javascript(
                            'window.markdownPastedDone?.(' + json.dumps(token) + ')'))
                return False
            elif set(values) == {'save'}:
                if self.on_save is not None:
                    import asyncio
                    import inspect
                    result = self.on_save()
                    if inspect.isawaitable(result):
                        asyncio.ensure_future(result)
                return False
            if text is not None and len(text.encode('utf-8')) <= 1024 * 1024 and text != self.text:
                self.text = text
                self.changed(text)
        return False

    def apply_property_edits(self, raw):
        """Apply panel edits to block 0 (the YAML prefix), then redraw the panel."""
        from commonUtils.formats.markdown.properties import split_frontmatter
        from commonUtils.formats.markdown.property_editing import apply_edit
        from commonUtils.ui.native.markdown_properties import properties_html
        if self.closed or not self._property_block or self.text is None:
            return False
        prefix = self._blocks[0]
        error = None
        try:
            edits = json.loads(raw)
            if not isinstance(edits, list) or len(raw.encode('utf-8')) > 256 * 1024:
                raise ValueError('Unsupported property edit.')
            updated = prefix
            for edit in edits:
                updated = apply_edit(updated, edit, self.property_types)
            parts = split_frontmatter(updated)
            if parts.body:
                raise ValueError('Unsupported property edit.')
            updated = parts.prefix
        except (ValueError, TypeError, OSError) as problem:
            error, updated = str(problem), prefix
        if updated != prefix:
            text = updated + self.text[len(prefix):]
            if len(text.encode('utf-8')) > 1024 * 1024:
                error, updated = 'Formatted editing is limited to 1 MiB.', prefix
            else:
                self._blocks = (updated,) + tuple(self._blocks[1:])
                self.text = text
                self.changed(text)
        html = properties_html(updated, self.property_types, editable=True)
        script = 'window.markdownProperties?.(' + json.dumps(html) + ',' + json.dumps(error) + ')'
        import asyncio
        try:
            asyncio.get_running_loop().create_task(self.view.evaluate_javascript(script))
        except RuntimeError:
            pass
        return error is None

    async def _attachment_bridge(self, bridge, method, *args):
        from urllib.parse import quote
        raw = await self.view.evaluate_javascript(
            'JSON.stringify(document.documentElement.dataset.editorBridge === '
            + json.dumps(bridge) + ' ? window.' + method + '?.('
            + ','.join(json.dumps(value) for value in args) + ') ?? null : null)')
        if self.closed or self.bridge != bridge:
            return False
        try:
            result = json.loads(raw)
            revision = result['revision']
        except (ValueError, KeyError, TypeError):
            return False
        self.navigate(None, bridge + '?patch=' + quote(raw, safe=''))
        return self._revision >= revision

    async def capture_attachment(self, token):
        return await self._attachment_bridge(self.bridge, 'markdownCaptureAttachment', token)

    async def insert_attachment(self, token, asset):
        return await self._attachment_bridge(self.bridge, 'markdownInsertAttachment',
                                             token, asset.markdown, asset.label, asset.image, asset.url)

    async def read_pasted(self, bridge, token):
        """The ``PastedFile`` the page holds for ``token``, read in base64 chunks.

        Raises ``ValueError`` for a kind or size of picture that cannot be pasted.
        """
        import base64
        from services.documents.dropped_files import PastedFile
        chunks, start, total = [], 0, None
        while total is None or start < total:
            raw = await self.view.evaluate_javascript(
                'JSON.stringify(document.documentElement.dataset.editorBridge === ' + json.dumps(bridge)
                + ' ? window.markdownPastedPicture?.(' + json.dumps(token) + f', {start}, {PASTE_CHUNK}) ?? null : null)')
            if self.closed or self.bridge != bridge:
                return None
            try:
                part = json.loads(raw)
                kind, total, data = str(part['type']), int(part['total']), str(part['data'])
            except (ValueError, KeyError, TypeError):
                return None
            if kind not in PASTE_SUFFIXES:
                raise ValueError('This kind of picture cannot be pasted. Copy it as a PNG or JPEG picture, '
                                 'or save it and use Add image or video.')
            if total > PASTE_LIMIT * 4 // 3 + 4:
                raise ValueError(f'Pasted pictures are limited to {PASTE_LIMIT // (1024 * 1024)} MiB.')
            if not data:
                break
            chunks.append(data)
            start += len(data)
        try:
            data = base64.b64decode(''.join(chunks), validate=True)
        except ValueError:
            return None
        return PastedFile.picture(data, PASTE_SUFFIXES[kind]) if data else None

    async def pasted(self, bridge, token):
        """A picture pasted into the page: save it through the host, then link it at the caret."""
        try:
            if not await self.capture_attachment(token):
                if not self.closed and self.bridge == bridge:
                    await self.paste_picture(None, refused='Place the cursor in ordinary text, outside code '
                                             'and links, then paste the picture again.')
                return False
            try:
                picture = await self.read_pasted(bridge, token)
            except ValueError as error:
                await self.paste_picture(None, refused=str(error))
                return False
            if picture is None or self.closed or self.bridge != bridge:
                return False
            asset = await self.paste_picture(picture)
            if asset is None or self.closed or self.bridge != bridge:
                return False
            return await self.insert_attachment(token, asset)
        finally:
            if not self.closed and self.bridge == bridge:
                await self.view.evaluate_javascript('window.markdownPastedDone?.(' + json.dumps(token) + ')')

    async def capture_link_at(self, x, y):
        """Wait for the newly opened editor and reserve a valid drop point before copying."""
        import asyncio
        bridge = self.bridge
        ready = ('document.documentElement?.dataset.editorBridge === ' + json.dumps(bridge)
                 + ' && typeof window.markdownCaptureAttachment === "function"')
        # A drop in reading mode mounts a fresh WebView. A previous page or
        # an initial blank document cannot safely accept its caret or link.
        deadline = asyncio.get_running_loop().time() + 4
        while not self.closed and bridge == self.bridge:
            if await self.view.evaluate_javascript(ready):
                break
            if asyncio.get_running_loop().time() >= deadline:
                return None
            await asyncio.sleep(.05)
        if self.closed or bridge != self.bridge:
            return None
        if x is not None and y is not None:
            await self.view.evaluate_javascript(f'window.markdownCaretAt?.({float(x)}, {float(y)})')
        token = uuid4().hex
        if not self.closed and bridge == self.bridge and await self.capture_attachment(token):
            return token
        return None

    async def flush(self):
        """Read pending DOM input before saving; failures keep the draft open."""
        from commonUtils.ui.native.text_size import native_backend
        if self.closed or not native_backend(self.view).startswith(('toga_iOS.', 'toga_android.')):
            return
        bridge = self.bridge
        raw = await self.view.evaluate_javascript(snapshot_script(bridge))
        if self.closed or bridge != self.bridge:
            raise ValueError('The Markdown editor closed before its edits could be saved.')
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict) or payload.get('revision', 0) <= self._revision:
                raise ValueError('Markdown input is not ready. Keep this note open and try again.')
            from urllib.parse import quote
            self.navigate(None, self.bridge + '?patch=' + quote(raw, safe=''))
            if self._revision != payload['revision']:
                raise ValueError('Markdown input could not be synchronized. Keep this note open.')
        except (TypeError, json.JSONDecodeError) as error:
            raise ValueError('Markdown input is not ready. Keep this note open and try again.') from error

    def dispose(self):
        self.closed = True
        if self.geometry_subscription is not None:
            self.geometry_subscription.dispose()
        if self.geometry_task is not None:
            self.geometry_task.cancel()
        self.presentation = None
        self.changed = None
        self.text = None
        self._blocks = ()
        self.scroll_top = 0
        self.image_source = None
        if self._viewport_lock is not None:
            self.view._impl.native.setOnScrollChangeListener(None)
            self._viewport_lock = None
        retire_webview(self.view)
