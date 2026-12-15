"""Inspect Logistics imports without importing features, toolkits or external links."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import ast
import importlib.util
import json
from pathlib import Path
import re

if __package__:
    from .document_architecture import DEFAULT_TEST_PATHS, is_test_source
else:
    from document_architecture import DEFAULT_TEST_PATHS, is_test_source

ROOT = Path(__file__).resolve().parents[2]
# The feature registry is application infrastructure: a valid dependency of any
# feature, not another feature. Still scan it below as an owner so its outgoing
# host and feature edges remain reviewed.
INFRASTRUCTURE = 'feature_registry'


def references(path, source_root):
    """Include relative imports and literal module[:attribute] references."""
    relative = path.relative_to(source_root).with_suffix('')
    package = '.'.join(relative.parts[:-1])
    tree = ast.parse(path.read_text(encoding='utf-8'))
    # Packaged web assets can have module-shaped names such as desktop.js.
    # Exclude arguments to the explicitly imported owner-relative asset loader,
    # while retaining literal module references everywhere else.
    asset_loaders = {alias.asname or alias.name for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module == 'assets'
                     and node.level == 1 for alias in node.names if alias.name == 'asset'}
    asset_literals = {id(argument) for node in ast.walk(tree)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                      and node.func.id in asset_loaders for argument in node.args
                      if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
                      and (path.parent / 'assets' / argument.value).is_file()}
    result = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if node.level:
                module = importlib.util.resolve_name('.' * node.level + module, package)
            result.add(module)
            result.update(module + '.' + alias.name for alias in node.names if alias.name != '*')
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in asset_literals:
                continue
            module, separator, attribute = node.value.partition(':')
            if separator and not re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*', attribute):
                continue
            application = re.fullmatch(r'(features|feature_registry|desktop|mobile|commonUtils|services|ui_toolkit)(\.[A-Za-z_]\w*)+', module)
            toolkit = re.fullmatch(r'(PySide6|toga)(\.[A-Za-z_]\w*)*', module)
            if application or toolkit:
                result.add(module)
    return result


def host_module(source_root, parts):
    """The shell module a dotted reference names, ignoring an imported symbol.

    Shell subpackages (``desktop.browser.moves``) resolve to their module file,
    so each approval names one module however the shell groups its files. A
    reference that names nothing on disk keeps its first two parts.
    """
    for end in range(1, len(parts) + 1):
        path = source_root.joinpath(*parts[:end])
        if path.with_suffix('.py').is_file():
            return '.'.join(parts[:end])
        if not (path / '__init__.py').is_file():
            return '.'.join(parts[:max(end - 1, 2)])
    return '.'.join(parts)


def test_paths(root):
    """Folders of tests that sit beside product code, relative to Python/."""
    try:
        policy = json.loads((Path(root) / 'logistics_build/dev/architecture.json').read_text())
    except (OSError, ValueError):
        policy = {}
    return tuple(policy.get('test_paths', DEFAULT_TEST_PATHS))


def feature_edges(root):
    host, feature = set(), set()
    tests = test_paths(root)
    feature_root = root / 'Python/features'
    owners = sorted(feature_root.iterdir()) if feature_root.is_dir() else []
    infrastructure = root / 'Python' / INFRASTRUCTURE
    for owner in owners + ([infrastructure] if infrastructure.is_dir() else []):
        if not owner.is_dir() or owner.is_symlink() or owner.name.startswith('_') or owner.name == 'emulation':
            continue
        for path in owner.rglob('*.py'):
            if ('__pycache__' in path.parts or path.is_symlink()
                    or is_test_source(path.relative_to(root / 'Python'), tests)):
                continue
            source = path.relative_to(root).as_posix()
            for module in references(path, root / 'Python'):
                parts = module.split('.')
                if parts[0] in {'desktop', 'mobile'}:
                    # Preserve module-level approval when an imported symbol is added.
                    host.add((source, host_module(root / 'Python', parts)))
                if parts[0] == 'features' and len(parts) > 1 and parts[1] != owner.name:
                    feature.add((owner.name, parts[1]))
    return host, feature


def sub_feature_edges(root):
    """Imports of a sub-feature from outside it, within its own feature.

    A sub-feature (``features/<feature>/subfeatures/<name>/``) may import its
    feature; the feature and its other sub-features reach it only through the
    registry (``services.sub_features`` slots and its declaration), so it can
    be turned off or removed.
    """
    edges = set()
    tests = test_paths(root)
    feature_root = root / 'Python/features'
    owners = sorted(feature_root.iterdir()) if feature_root.is_dir() else []
    for owner in owners:
        if (not owner.is_dir() or owner.is_symlink() or owner.name.startswith('_') or owner.name == 'emulation'
                or not (owner / 'subfeatures').is_dir()):
            continue
        for path in owner.rglob('*.py'):
            relative = path.relative_to(root / 'Python')
            if '__pycache__' in path.parts or path.is_symlink() or is_test_source(relative, tests):
                continue
            inside = relative.parts[3] if len(relative.parts) > 4 and relative.parts[2] == 'subfeatures' else None
            for module in references(path, root / 'Python'):
                parts = module.split('.')
                if (len(parts) > 3 and parts[:3] == ['features', owner.name, 'subfeatures']
                        and parts[3] != inside):
                    edges.add((path.relative_to(root).as_posix(), '.'.join(parts[:4])))
    return edges


def layer_edges(root):
    """Services sit below the shared UI toolkit, which sits below shells and features.

    Return the toolkit's references to a shell module or a feature (the
    feature registry is allowed), and every services reference back up to the
    toolkit.
    """
    source_root = root / 'Python'
    toolkit, services_toolkit = set(), set()
    for area in ('ui_toolkit', 'services'):
        for path in sorted((source_root / area).rglob('*.py')):
            if '__pycache__' in path.parts or path.is_symlink():
                continue
            source = path.relative_to(root).as_posix()
            for module in references(path, source_root):
                parts = module.split('.')
                if area == 'services':
                    if parts[0] == 'ui_toolkit':
                        services_toolkit.add((source, '.'.join(parts[:3])))
                elif parts[0] in {'desktop', 'mobile'} and len(parts) > 1:
                    toolkit.add((source, host_module(source_root, parts)))
                elif parts[0] == 'features' and len(parts) > 1:
                    toolkit.add((source, 'features.' + parts[1]))
    return toolkit, services_toolkit


def portable_sources(root, policy):
    """Resolve reviewed modules/packages deterministically; never follow source links."""
    source_root = root / 'Python'
    tests = tuple(policy.get('test_paths', test_paths(root)))
    found = {}
    def linked(path):
        current = source_root
        for part in path.relative_to(source_root).parts:
            current = current / part
            if current.is_symlink():
                return True
        return False
    for key, package in [('portable_modules', False), ('portable_packages', True)]:
        for name in policy.get(key, []):
            if not re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*', name):
                raise ValueError(f'Invalid portable module: {name!r}')
            relative = Path(*name.split('.'))
            target = source_root / relative if package else (source_root / relative).with_suffix('.py')
            if linked(target):
                raise ValueError(f'Portable source cannot traverse links: {name}')
            if not target.exists() or (package and not target.is_dir()) or (not package and not target.is_file()):
                raise ValueError(f'Portable source does not exist: {name}')
            paths = sorted(target.rglob('*.py')) if package else [target]
            for path in paths:
                if '__pycache__' in path.parts or is_test_source(path.relative_to(source_root), tests):
                    continue
                if linked(path):
                    raise ValueError(f'Portable source cannot traverse links: {path.relative_to(source_root)}')
                parts = path.relative_to(source_root).with_suffix('').parts
                module = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
                found[module] = path
    return dict(sorted(found.items()))


CIPHERS = {'DesktopCredentialCipher', 'MobileCredentialCipher'}
CIPHER_OWNER = Path('services/location_cache/sealing.py')
# Stores that seal everything they hold may take their connection's key from
# the owner (``cipher_for``). Everything else lets the owner decide whether to
# seal (``keeping_for``, ``keeping``, ``unlocked``).
SEALED_STORES = {
    Path('services/documents/credential_state.py'),
    Path('features/rclone/localcrypt/backend.py'),
    Path('features/rclone/localcrypt/mobile/resources.py'),
    Path('mobile/settings/saved_data.py'),
}


def cipher_errors(root):
    """Credential ciphers are chosen only by the location cache's sealing owner.

    Any other cache asks the owner whether and how to seal (``keeping_for``),
    so a session-only connection's data cannot be written unsealed by a new
    store. Only listed always-sealed stores take a key with ``cipher_for``.
    """
    source_root = root / 'Python'
    tests = test_paths(root)
    errors = []
    for path in sorted(source_root.rglob('*.py')):
        relative = path.relative_to(source_root)
        if (relative == CIPHER_OWNER or relative.parts[0] in {'tests', 'commonUtils'}
                or relative.parts[:2] == ('features', 'emulation') or path.is_symlink()
                or is_test_source(relative, tests)):
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, 'id', None) or getattr(node.func, 'attr', None)
                if name in CIPHERS:
                    errors.append(f'Cipher outside the sealing owner: Python/{relative.as_posix()}:{node.lineno} '
                                  f'{name}(...); use services.location_cache.sealing.keeping_for')
                elif name == 'cipher_for' and relative not in SEALED_STORES:
                    errors.append(f'Sealing decided outside the cache manager: Python/{relative.as_posix()}:'
                                  f'{node.lineno} cipher_for(...); use sealing.keeping_for, keeping or unlocked')
    return errors


def presentation_dependency(module):
    parts = module.split('.')
    return (parts[0] in {'PySide6', 'toga', 'desktop', 'mobile', 'ui_toolkit'}
            or parts[:2] == ['commonUtils', 'ui']
            or (parts[0] in {'features', 'services'} and {'ui', 'desktop'} & set(parts[1:])))


def check(root=ROOT):
    policy = json.loads((root / 'logistics_build/dev/architecture.json').read_text())
    host, feature = feature_edges(root)
    toolkit, services_toolkit = layer_edges(root)
    errors = []
    for label, actual, allowed in [('feature-to-host', host, policy['host_adapters']),
                                    ('cross-feature', feature, policy['feature_dependencies']),
                                    ('feature-to-own-sub-feature', sub_feature_edges(root),
                                     policy.get('sub_feature_imports', [])),
                                    ('toolkit-to-shell-or-feature', toolkit, policy['toolkit_adapters']),
                                    ('services-to-toolkit', services_toolkit, [])]:
        for edge in sorted(actual - {tuple(edge) for edge in allowed}):
            errors.append(f'Unapproved {label} dependency: {edge[0]} -> {edge[1]}')
    try:
        portable = portable_sources(root, policy)
    except ValueError as error:
        portable = {}
        errors.append(str(error))
    for name, path in portable.items():
        for module in sorted(references(path, root / 'Python')):
            if presentation_dependency(module):
                errors.append(f'Portable module {name} imports presentation: {module}')
    if __package__:
        from .document_architecture import document_errors
    else:
        from document_architecture import document_errors
    try:
        storage_errors, documents = document_errors(root, policy, portable_sources, references)
        errors.extend(storage_errors)
    except (ValueError, SyntaxError) as error:
        documents = 0
        errors.append(f'Document storage scope: {error}')
    errors.extend(cipher_errors(root))
    for name in policy.get('backend_neutral_modules', []):
        path = root / 'Python' / Path(*name.split('.')).with_suffix('.py')
        for module in references(path, root / 'Python'):
            if module == 'features' or module.startswith('features.'):
                errors.append(f'Backend-neutral module {name} imports feature: {module}')
    for error in errors:
        print(error)
    print(f'Architecture: {len(host)} host adapters, {len(feature)} feature edges, {len(toolkit)} toolkit adapters, '
          f'{len(portable)} portable modules, {documents} document modules; {len(errors)} violations.')
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(check())
