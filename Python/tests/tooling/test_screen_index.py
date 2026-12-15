"""Keep the developer screen index in step with the registered screens and routes."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import ast
import importlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[3]
PYTHON = ROOT / 'Python'
INDEX = ROOT / 'docs/development/architecture/screens.md'
GAP = '…'
# Folders whose Toga views are pushed with show_view(route=…); desktop Qt code has no routes.
ROUTE_SOURCES = ('Python/mobile/', 'Python/services/')
ROUTE_KEYWORDS = ('route', 'reader_route')


def index_tables(text=None):
    """Return {(platform, section): [row cells…]} for every table under a ### heading."""
    text = INDEX.read_text(encoding='utf-8') if text is None else text
    tables, platform, section = {}, None, None
    for line in text.splitlines():
        if line.startswith('## '):
            platform, section = line[3:].strip(), None
        elif line.startswith('### '):
            section = line[4:].strip()
        elif line.startswith('|') and section is not None:
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            if set(''.join(cells)) <= set('-: '):
                continue
            tables.setdefault((platform, section), []).append(cells)
    # Drop each table's header row.
    return {key: rows[1:] for key, rows in tables.items()}


def names(rows):
    """First-column names; a route cell may list several backticked ids."""
    found = set()
    for row in rows:
        ticked = re.findall(r'`([^`]+)`', row[0])
        found.update(ticked or [row[0].replace('**', '').strip()])
    return found



def string_values(node):
    """The route id(s) an expression can produce; dynamic parts become GAP."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.JoinedStr):
        return {re.sub(GAP + '+', GAP, ''.join(
            part.value if isinstance(part, ast.Constant) else GAP for part in node.values))}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = string_values(node.left) or {GAP}
        right = string_values(node.right) or {GAP}
        values = {re.sub(GAP + '+', GAP, a + b) for a in left for b in right}
        return {value for value in values if value != GAP}
    if isinstance(node, ast.IfExp):
        return string_values(node.body) | string_values(node.orelse)
    if isinstance(node, ast.BoolOp):
        return set().union(*(string_values(value) for value in node.values))
    return set()


def route_assignments(scope):
    """Values assigned to `route` or a *ROUTE name directly in scope (not in nested functions)."""
    found = set()
    for node in ast.walk(scope) if isinstance(scope, ast.Module) else scope.body:
        for statement in ast.walk(node) if not isinstance(scope, ast.Module) else [node]:
            if not isinstance(statement, ast.Assign):
                continue
            for target in statement.targets:
                pairs = (zip(target.elts, statement.value.elts)
                         if isinstance(target, ast.Tuple) and isinstance(statement.value, ast.Tuple)
                         else [(target, statement.value)])
                for name, value in pairs:
                    if isinstance(name, ast.Name) and (name.id == 'route' or name.id.endswith('ROUTE')):
                        found |= string_values(value)
    return found


def passes_route(function):
    return any(isinstance(node, ast.Call) and any(k.arg in ROUTE_KEYWORDS for k in node.keywords)
               for node in ast.walk(function))


def route_ids(paths=None):
    """Route ids passed to show_view-style calls, held in ROUTE constants, or in a `route`
    variable of a function that pushes a route. Ids that start with a dynamic part compose others."""
    if paths is None:
        paths = [path for path in PYTHON.rglob('*.py')
                 if (rel := path.relative_to(ROOT).as_posix()).startswith(ROUTE_SOURCES)
                 or re.match(r'Python/features/(?!emulation/).*/mobile/', rel)
                 and 'tests' not in path.relative_to(ROOT).parts]
    found = set()
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg in ROUTE_KEYWORDS:
                        found |= string_values(keyword.value)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and passes_route(node):
                found |= route_assignments(node)
            elif isinstance(node, ast.Assign) and node in tree.body:
                found |= {value for value in route_assignments(ast.Module(body=[node], type_ignores=[]))
                          if value}
    return {value for value in found if value and not value.startswith(GAP)}


def assigned(path, name):
    """The literal value assigned to a module- or class-level name."""
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f'{name} not found in {path}')


def mobile_categories():
    tree = ast.parse((PYTHON / 'mobile/settings/categories.py').read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'CATEGORIES' for t in node.targets):
            return {call.args[0].value for call in node.value.elts}
    raise AssertionError('CATEGORIES not found')


def desktop_core_tabs():
    tree = ast.parse((PYTHON / 'desktop/shell/main_window.py').read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'CORE_TABS' for t in node.targets):
            return {entry.elts[1].value for entry in node.value.elts}
    raise AssertionError('CORE_TABS not found')


def declarations():
    for path in sorted((PYTHON / 'features').glob('*/declaration.py')):
        if path.parent.name != 'emulation':
            yield importlib.import_module(f'features.{path.parent.name}.declaration').declare()


class ScreenIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = index_tables()

    def rows(self, platform, section):
        rows = self.tables.get((platform, section))
        self.assertTrue(rows, f'{INDEX.name} has no "{section}" table under "{platform}"')
        return rows

    def assertListed(self, expected, platform, section, *, exact=False):
        listed = names(self.rows(platform, section))
        self.assertEqual(set(), expected - listed, f'Add to {INDEX.name} → {platform} → {section}')
        if exact:
            self.assertEqual(set(), listed - expected, f'Remove from {INDEX.name} → {platform} → {section}')

    def test_desktop_main_window_pages_are_listed(self):
        launch = {entry[1] for entry in assigned('Python/desktop/shell/launch_catalog.py', 'CORE')}
        self.assertListed(desktop_core_tabs() | launch, 'Desktop', 'Main window pages')

    def test_desktop_feature_pages_match_declarations(self):
        pages = {page.name for feature in declarations() for page in feature.pages}
        self.assertListed(pages, 'Desktop', 'Feature pages', exact=True)

    def test_desktop_document_windows_cover_every_launcher(self):
        launchers = {item.name for feature in declarations() for item in feature.document_launchers}
        self.assertListed(launchers, 'Desktop', 'Document windows')

    def test_desktop_settings_sections_are_listed(self):
        groups = assigned('Python/desktop/settings/page.py', 'GROUPS')
        sections = {entry[1] for _, entries in groups for entry in entries}
        self.assertListed(sections, 'Desktop', 'Settings sections')

    def test_mobile_destinations_match_navigation(self):
        items = {item[1] for item in assigned('Python/mobile/app/navigation.py', 'DESTINATION_ITEMS')}
        self.assertListed(items, 'Mobile', 'Destinations', exact=True)

    def test_mobile_settings_categories_match(self):
        self.assertListed(mobile_categories(), 'Mobile', 'Settings categories', exact=True)

    def test_mobile_feature_settings_pages_match(self):
        modules = assigned('Python/mobile/settings/feature_pages/__init__.py', 'SETTINGS_MODULES')
        rows = self.rows('Mobile', 'Feature pages in Settings')
        listed = {re.search(r'feature_pages/(\w+)\.py', row[1]).group(1) for row in rows}
        self.assertEqual(set(modules.values()), listed)
        for module in modules.values():
            source = (PYTHON / 'mobile/settings/feature_pages' / f'{module}.py').read_text(encoding='utf-8')
            self.assertRegex(source, r'(?m)^def settings_controls\(app, box\):', module)

    def test_mobile_routes_match_source(self):
        self.assertListed(route_ids(), 'Mobile', 'Routes', exact=True)

    def test_files_and_names_exist(self):
        owners = set(json.loads((ROOT / 'logistics_build/dev/ownership.json').read_text())['owners'])
        for (platform, section), rows in self.tables.items():
            for row in rows:
                with self.subTest(platform=platform, section=section, row=row[0]):
                    self.assertGreaterEqual(len(row), 3)
                    files = re.findall(r'`([^`]+)`', row[1])
                    self.assertTrue(files, 'The second column names the file that builds the screen')
                    for entry in files:
                        path, _, symbol = entry.partition(':')
                        source = PYTHON / path
                        self.assertTrue(source.exists(), f'{path} does not exist under Python/')
                        if symbol:
                            pattern = rf'(?m)^\s*(class|def|async def)\s+{re.escape(symbol)}\b|^{re.escape(symbol)}\s*='
                            self.assertTrue(re.search(pattern, source.read_text(encoding='utf-8')),
                                            f'{path} defines no {symbol}')
                    self.assertIn(row[2], owners, 'The third column is an owner from logistics_build/dev/ownership.json')


class ScannerTests(unittest.TestCase):
    def test_dynamic_route_parts_become_gaps(self):
        call = ast.parse("show(v, route='private:' + session.id + ':layout')").body[0].value
        self.assertEqual({'private:…:layout'}, string_values(call.keywords[0].value))
        self.assertEqual({'reader:…', 'library'},
                         string_values(ast.parse("'reader:' + s.id if s else 'library'").body[0].value))
        self.assertEqual({'search-folder:…'}, string_values(ast.parse("f'search-folder:{id(x)}'").body[0].value))

    def test_table_rows_are_read_per_section(self):
        tables = index_tables('## Mobile\n\n### Routes\n\n| Route | File | Owner |\n| --- | --- | --- |\n'
                              '| `a`, `b:…` | `mobile/x.py` | mobile-host |\n')
        self.assertEqual({'a', 'b:…'}, names(tables['Mobile', 'Routes']))


if __name__ == '__main__':
    unittest.main()
