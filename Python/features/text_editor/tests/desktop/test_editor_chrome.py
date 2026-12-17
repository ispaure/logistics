"""Editor control rows share one look: docked rows are flat, floating pieces carry a surface."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import re
import unittest

from commonUtils.testing.stages import TestStage
from services.web_assets import EDITOR_CHROME_MARKER, editor_chrome_css

TEST_STAGE = TestStage.REGRESSION
PYTHON = Path(__file__).parents[4]
_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
_PSEUDO = re.compile(r'::?[\w-]+(\((?:[^()]|\([^()]*\))*\))?')
TRIM = ('background', 'background-color', 'border', 'border-top', 'border-bottom', 'box-shadow')


def rules(css):
    """Innermost ``selector { declarations }`` pairs in source order (media blocks flattened)."""
    for selectors, body in _RULE.findall(_COMMENT.sub('', css)):
        declarations = {}
        for item in body.split(';'):
            name, _, value = item.partition(':')
            if value:
                declarations[name.strip().lower()] = value.strip().lower().replace('!important', '').strip()
        yield [s.strip() for s in selectors.split(',')], declarations


def subject(selector):
    """The compound a selector styles, without pseudo-classes: ``body.editing nav`` → ``nav``."""
    return _PSEUDO.sub('', re.split(r'[\s>+~]+', selector.strip())[-1])


def flat(name, value):
    if name.startswith('background'):
        return value in ('transparent', 'none')
    if name == 'box-shadow':
        return value == 'none'
    return value in ('0', 'none', '0 none', '0px')


def trim_on(css, target):
    """Final fill, trim and shadow values that rules aimed exactly at ``target`` leave in place."""
    final = {}
    for selectors, declarations in rules(css):
        if any(subject(selector) == target for selector in selectors):
            for name, value in declarations.items():
                if name in TRIM:
                    # Shorthands reset their longhands, as in the browser's cascade.
                    for longhand in {'border': ('border-top', 'border-bottom'), 'background': ('background-color',)}.get(name, ()):
                        final.pop(longhand, None)
                    final[name] = value
    return {name: value for name, value in final.items() if not flat(name, value)}


def declared(css, target, name):
    """The last value rules aimed exactly at ``target`` give ``name``."""
    value = None
    for selectors, declarations in rules(css):
        if name in declarations and any(subject(selector) == target for selector in selectors):
            value = declarations[name]
    return value


def page_style(html):
    return '\n'.join(re.findall(r'<style>(.*?)</style>', html, re.S))


class SharedStylesheetTests(unittest.TestCase):
    def test_docked_rows_are_flat_and_floating_pieces_carry_a_surface(self):
        css = editor_chrome_css()
        self.assertTrue(css.startswith(EDITOR_CHROME_MARKER))
        for row in ('.ec-dock', '.ec-row', '.ec-tray'):
            self.assertEqual(trim_on(css, row), {}, row)
        floating = dict(next(d for s, d in rules(css) if '.ec-float' in s))
        self.assertIn('var(--surface', floating['background'])
        self.assertIn('box-shadow', floating)
        view = dict(next(d for s, d in rules(css) if '.ec-view' in s and 'position' in d))
        self.assertEqual(view['position'], 'absolute')
        self.assertIn('var(--edge-bottom', view['bottom'])

    def test_row_classes_leave_layout_and_visibility_to_the_page(self):
        # A page hides its tray with display:none; a shared display rule would override it.
        for selectors, declarations in rules(editor_chrome_css()):
            if any(subject(s) in ('.ec-dock', '.ec-row', '.ec-tray') for s in selectors):
                self.assertNotIn('display', declarations, selectors)

    def test_row_commands_are_plain_and_only_commits_keep_an_outline(self):
        css = editor_chrome_css()
        selectors, plain = next((s, d) for s, d in rules(css) if '.ec-row>button:not(.ec-commit)' in s and 'background' in d)
        self.assertEqual((plain['background'], plain['border-color']), ('transparent', 'transparent'))
        self.assertIn('.ec-row>details>summary', selectors)
        pressed = next(d for s, d in rules(css) if '.ec-row>button[aria-pressed=true]' in s)
        self.assertIn('--notes_selection', pressed['background'])

    def test_mobile_packages_the_stylesheet(self):
        sources = json.loads((PYTHON / 'services/mobile_sources.json').read_text())
        listed = json.dumps(sources)
        self.assertIn('web_assets/editor_chrome.css', listed)
        self.assertIn('web_assets/view_controls.js', listed)
        self.assertIn('web_assets/action_toolbar.js', listed)


class NotesPageTests(unittest.TestCase):
    def check_page(self, html, rows, *, row_trim=None):
        self.assertIn(EDITOR_CHROME_MARKER, html)
        css = page_style(html).replace(editor_chrome_css(), '')
        for target, classes in rows.items():
            self.assertEqual(trim_on(css, target), (row_trim or {}).get(target, {}), target)
            for name in classes:
                self.assertRegex(html, r'<[^>]*' + re.escape(target.lstrip('#')) + r'[^>]*class="[^"]*\b' + name + r'\b'
                                 if target.startswith('#') else r'<' + target + r'[^>]*class="[^"]*\b' + name + r'\b')

    def test_canvas_desktop_footer_and_mobile_view_pill_share_editor_chrome(self):
        from features.notes_library.canvas.surface import canvas_html

        html = canvas_html()
        self.check_page(html, {'#bar': ['ec-dock'], '#tools': ['ec-row', 'ec-tools'], '#viewbar': ['ec-footer']},
                        row_trim={'#bar': {'background': 'var(--alternate)'}})
        self.assertIn('.board-mobile #bar{background:var(--alternate);', page_style(html))
        self.assertNotIn('#viewbar{position', page_style(html))
        self.assertIn("view.classList.add('ec-view', 'ec-float', 'ec-wrap')", html)
        self.assertEqual(declared(page_style(html), '.ec-tools', 'justify-content'), 'safe center')

    def test_kanban_and_bases_headers_are_flat(self):
        from features.notes_library.subfeatures.obsidian_compat.bases.surface import surface_html as base_html
        from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.surface import surface_html as kanban_html

        for mobile in (False, True):
            self.check_page(kanban_html('token', mobile=mobile), {'header': ['ec-row'], '#status': []})
            self.check_page(base_html('token', mobile=mobile), {'header': ['ec-row'], 'footer': ['ec-row'], '#status': []})

    def test_kanban_and_bases_header_commands_are_plain(self):
        from features.notes_library.subfeatures.obsidian_compat.bases.surface import surface_html as base_html
        from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.surface import surface_html as kanban_html

        kanban, bases = page_style(kanban_html('token')), page_style(base_html('token'))
        self.assertEqual(declared(kanban, 'button', 'border-color'), 'transparent')
        self.assertIn('transparent', declared(bases, 'summary', 'border'))
        # The view picker reads as the base's title, like the board's name.
        self.assertEqual(declared(bases, 'select', 'border-color'), 'transparent')
        # Filter is a toggle: it shows the selection fill while the filter field is open.
        self.assertRegex(kanban_html('token'), r'<button id="find"[^>]*aria-pressed="false"')
        board = (PYTHON / 'features/notes_library/subfeatures/obsidian_compat/plugins/kanban/assets/board.js').read_text()
        self.assertIn("el('find').setAttribute('aria-pressed', String(open))", board)

    def test_neural_view_panels_keep_plain_chrome_and_outlined_settings_commands(self):
        from features.notes_library.neural_view.feed import neural_view_html

        css = page_style(neural_view_html('token', mobile=True, host_chrome='filter'))
        selectors, plain = next((s, d) for s, d in rules(css) if 'aside .heading [data-close]' in s and 'border-color' in d)
        self.assertEqual(plain['border-color'], 'transparent')
        for target in ('#listItems button', '#prev', '#next'):
            self.assertIn(target, selectors)
        # Settings commands (Refresh library, Reset settings) commit something and keep the default outline.
        default = next(d for s, d in rules(css) if s == ['button'] and 'border' in d)
        self.assertTrue(default['border'].startswith('1px solid'))

    def test_neural_view_controls_float_at_the_bottom_centre(self):
        from features.notes_library.neural_view.feed import neural_view_html

        html = neural_view_html('token', mobile=True, host_chrome='filter')
        self.assertIn(EDITOR_CHROME_MARKER, html)
        self.assertRegex(html, r'<div id="zoom" class="ec-float"')
        zoom = {}
        for selectors, declarations in rules(page_style(html)):
            if '#zoom' in selectors:
                zoom.update(declarations)
        self.assertEqual(zoom['justify-self'], 'center')


class NotebookAndMarkdownTests(unittest.TestCase):
    def test_notebook_rows_are_flat_on_desktop_and_the_mobile_title_row_too(self):
        from features.notebooks.ink.assets import asset

        desktop = asset('base.css') + asset('desktop.css') + asset('theme.css')
        for row in ('header', 'footer'):
            self.assertEqual(trim_on(desktop, row), {}, row)
        # Hidden icon buttons (Save in a library) stay hidden despite their own display.
        self.assertEqual(declared(desktop, '.icon-button[hidden]', 'display'), 'none')
        script = asset('desktop.js')
        self.assertLess(script.index('syncSave(state);'), script.index('window.notebookUpdate = (next, error) =>'))
        mobile = asset('base.css') + asset('mobile.css') + asset('theme.css')
        # The tool header is a docked row in every layout, with or without the title.
        title = 'header.mobile-head'
        self.assertEqual(trim_on(mobile, title), {})
        self.assertEqual(trim_on(mobile, 'header.mobile-head.canvas-document-header'), {})
        self.assertTrue(any(subject(s) == title and declarations.get('background') == 'transparent'
                            for selectors, declarations in rules(mobile) for s in selectors))

    def test_markdown_formatting_tray_is_flat(self):
        from services.documents.authoring.markdown_style import EDITOR_CSS

        self.assertEqual(trim_on(EDITOR_CSS, 'nav'), {})


if __name__ == '__main__':
    unittest.main()
