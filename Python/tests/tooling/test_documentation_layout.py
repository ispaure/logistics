"""Documentation ownership and navigation contracts for migrated manuals."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from functools import cache
from os.path import abspath
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import unquote, urlsplit

from commonUtils.formats.markdown import split_frontmatter
from commonUtils.formats.markdown.image_sources import local_image_source
from commonUtils.formats.markdown.tokens import markdown_parser
from commonUtils.formats.markdown.wiki import MarkdownWiki, documentation_root, resolve_document_link
from commonUtils.persistence.text import is_text_path
from commonUtils.ui.native.markdown_preview import markdown_body
from mobile_build.tools import stage_help
from desktop.shell.help_guides import feature_guide

ROOT = Path(__file__).resolve().parents[3]
SCOPES = [ROOT / 'docs']
FEATURES = ROOT / 'docs/features'


def links(text):
    # Examples inside code are not navigation destinations.
    text = re.sub(r'^```.*?^```[^\n]*', '', text, flags=re.M | re.S)
    text = re.sub(r'`[^`\n]*`', '', text)
    return re.findall(r'\[[^\]\n]*\]\(([^\s)]+)', text)


def staged_help_link_errors(repo, help_root):
    """Check links in the same tree installed by the mobile build."""
    parser = markdown_parser(wiki_images=True)

    @cache
    def headings(path):
        rendered = markdown_body(path.read_text(encoding='utf-8-sig'))
        return set(re.findall(r'<h[1-6] id="([^"]+)"', rendered))

    def check_public_target(path):
        relative = path.relative_to(repo)
        if ('mobile-evidence' in relative.parts or relative.parts[:1] in {('test-results',), ('tmp',)}
                or relative.parts[:3] == ('Python', 'features', 'emulation')):
            raise ValueError('Links to local evidence and optional integrations are excluded from Help.')

    def check(page, href, *, image):
        parsed = urlsplit(href)
        if parsed.scheme == 'file' or (not parsed.netloc and parsed.path.startswith(('/', '\\'))):
            raise ValueError('Use a relative path for local Help links.')
        if parsed.scheme or parsed.netloc:
            return
        source = repo / page.relative_to(help_root)
        if parsed.path:
            check_public_target(Path(abspath(source.parent / unquote(parsed.path))))
        if parsed.query == 'checkout':
            if image or not parsed.path:
                raise ValueError('The checkout route is for links to repository files.')
            target = resolve_document_link(parsed.path, base=source.parent)
            check_public_target(target)
            if (help_root / target.relative_to(repo)).is_file():
                raise ValueError('Remove ?checkout from links to bundled files.')
            return
        if image:
            root = documentation_root(page, help_root / 'docs')
            if local_image_source(page, root if page.is_relative_to(root) else page.parent)(href) is None:
                raise ValueError('Image is unavailable in staged Help.')
            return
        target = resolve_document_link(parsed.path, base=page.parent) if parsed.path else page
        if not target.is_relative_to(help_root):
            raise ValueError('Help link resolves outside the staged tree.')
        if target.suffix.lower() in {'.md', '.markdown'}:
            if parsed.fragment and unquote(parsed.fragment) not in headings(target):
                raise ValueError('Heading anchor is unavailable in staged Help.')
        elif not is_text_path(target):
            raise ValueError('The mobile Help reader cannot open this file.')

    errors = []
    for page in sorted(help_root.rglob('*.md')):
        tokens = parser.parse(split_frontmatter(page.read_text(encoding='utf-8-sig')).body)
        for block in tokens:
            for token in block.children or ():
                if token.type not in {'link_open', 'image'}:
                    continue
                image = token.type == 'image'
                href = token.attrGet('src' if image else 'href')
                try:
                    check(page, href, image=image)
                except (OSError, ValueError) as error:
                    errors.append(f'{page.relative_to(help_root)} → {href}: {error}')
    return errors


class DocumentationLayoutTests(unittest.TestCase):
    def test_landing_h1_and_parent_mentions(self):
        for scope in SCOPES:
            catalog = MarkdownWiki(scope)
            self.assertFalse(catalog.errors)
            for page, text in catalog.pages.items():
                with self.subTest(page=page.relative_to(ROOT)):
                    self.assertTrue(split_frontmatter(text).body.lstrip().startswith('# '))
                    self.assertNotIn('emulation', page.relative_to(ROOT).parts)
                    self.assertNotIn('commonUtils', page.relative_to(ROOT).parts)
            for folder in [scope, *[p for p in scope.rglob('*') if p.is_dir()]]:
                landing = folder / (folder.name + '.md')
                self.assertTrue(landing.is_file(), str(landing))
                destinations = {(landing.parent / unquote(urlsplit(u).path)).resolve()
                                for u in links(landing.read_text())}
                for child in folder.iterdir():
                    target = child / (child.name + '.md') if child.is_dir() else child
                    if target != landing and target.suffix == '.md':
                        self.assertIn(target.resolve(), destinations, str(landing))

    def test_relative_document_and_asset_links(self):
        for scope in SCOPES:
            for page in scope.rglob('*.md'):
                for url in links(page.read_text()):
                    parsed = urlsplit(url)
                    if parsed.scheme or parsed.netloc or not parsed.path:
                        continue
                    with self.subTest(page=page.relative_to(ROOT), url=url):
                        target = page.parent / unquote(parsed.path)
                        self.assertFalse(target.resolve().is_relative_to(ROOT / 'test-results'),
                                         'Public docs link to a local test artifact')
                        self.assertFalse(target.resolve().is_relative_to(
                            ROOT / 'docs/development/mobile-evidence'),
                            'Public docs link to the legacy local evidence archive')
                        self.assertTrue(target.exists())
                        if parsed.fragment and target.suffix == '.md':
                            headings = re.findall(r'^#{1,6} (.+)', target.read_text(), re.M)
                            anchors = {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-')
                                       for h in headings}
                            self.assertIn(unquote(parsed.fragment), anchors)

    def test_feature_guide_scope_and_compatibility_links(self):
        for scope in sorted(p for p in FEATURES.iterdir() if p.is_dir()):
            owner = (ROOT / 'Python/desktop/bulk_rename' if scope.name == 'bulk_rename'
                     else ROOT / 'Python/features' / scope.name)
            page, directory = feature_guide(owner)
            self.assertEqual(page, scope / 'user/user.md')
            self.assertEqual(directory, ROOT / 'docs')
            self.assertTrue(page.is_file())
            index = owner / 'user_docs/index.md'
            if index.is_file():
                destinations = [(index.parent / urlsplit(u).path).resolve() for u in links(index.read_text())]
                self.assertIn(page, destinations)
            self.assertEqual(documentation_root(page), ROOT / 'docs')

    def test_staged_mobile_help_links(self):
        with TemporaryDirectory() as directory:
            help_root = Path(directory).resolve() / 'help'
            stage_help(ROOT, help_root)
            self.assertTrue((help_root / 'docs/user_mobile/user_mobile.md').is_file())
            self.assertFalse(list(help_root.rglob('mobile-evidence')))
            self.assertFalse((help_root / 'Python').exists())
            self.assertEqual(staged_help_link_errors(ROOT, help_root), [])

    def test_staged_help_requires_explicit_checkout_links_and_rejects_local_only_targets(self):
        with TemporaryDirectory() as directory:
            fixture = Path(directory).resolve()
            repo, help_root = fixture / 'repo', fixture / 'help'
            files = {
                'README.md': '# Home\n\n[License](LICENSE.md)\n',
                'LICENSE.md': '# License\n',
                'docs/docs.md': '# Docs\n\n[[Guide|Open guide]]\n\n[Quoted title][guide]\n\n'
                    '[guide]: Guide.md#hello\n\n`[Example](missing.txt)`\n\n'
                    '[Source](../sample.py?checkout)\n\n'
                    '[Forgot marker](../sample.py)\n\n'
                    '[Missing source](../missing.py?checkout)\n\n'
                    '[Extra marker](Guide.md?checkout)\n\n'
                    '[Missing heading](Guide.md#missing)\n\n'
                    '![Missing image](missing.png)\n\n'
                    '[Evidence](mobile-evidence/record.md?checkout)\n\n'
                    '[Old archive](../test-results/record.md?checkout)\n\n'
                    '[Optional tool](../Python/features/emulation/README.md?checkout)\n',
                'docs/Guide.md': '# Hello\n',
                'docs/mobile-evidence/record.md': '# Evidence\n',
                'test-results/record.md': '# Evidence\n',
                'Python/features/emulation/README.md': '# Local\n',
                'sample.py': 'pass\n',
            }
            for name, body in files.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body)
            stage_help(repo, help_root)
            self.assertFalse(list(help_root.rglob('mobile-evidence')))
            self.assertFalse((help_root / 'Python').exists())
            errors = staged_help_link_errors(repo, help_root)
            self.assertEqual([error.split(' → ', 1)[1].split(': ', 1)[0] for error in errors], [
                '../sample.py', '../missing.py?checkout', 'Guide.md?checkout', 'Guide.md#missing',
                'missing.png', 'mobile-evidence/record.md?checkout', '../test-results/record.md?checkout',
                '../Python/features/emulation/README.md?checkout',
            ])

    def test_mobile_owners_and_systemic_hub_have_separate_scopes(self):
        for owner in ('books', 'comics', 'lm', 'rclone', 'text_editor'):
            scope = FEATURES / owner
            self.assertTrue((scope / 'user_mobile/user_mobile.md').is_file())
        guide = ROOT / 'docs/user_mobile/user_mobile.md'
        self.assertTrue(guide.is_file())
        self.assertEqual(documentation_root(guide), ROOT / 'docs')

    def test_external_acknowledgement_remains_single_sentence(self):
        text = (ROOT / 'README.md').read_text()
        self.assertEqual(text.count('ally-tools'), 1)
        self.assertIn('Additional emulator tools are available on request through ispaure’s **ally-tools**.', text)
