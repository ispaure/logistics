"""Addon ZIP inspection, version parsing and extension/legacy identity pairing. Metadata is parsed, never imported."""

import ast
from functools import lru_cache
from datetime import date
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import stat
import tomllib
import zipfile

from commonUtils.runtime.streams import file_sha256
from features.blender.installation.releases import relative_path


def version_tuple(value):
    if isinstance(value, (tuple, list)):
        value = '.'.join(map(str, value))
    if not isinstance(value, str) or not re.fullmatch(r'\d+(?:\.\d+){0,3}', value):
        raise ValueError('Expected a numeric addon or Blender version')
    parts = tuple(map(int, value.split('.')))
    return parts + (0,) * max(0, 3 - len(parts))


def version_string(value):
    return '.'.join(map(str, version_tuple(value)))


@dataclass(frozen=True)
class Addon:
    identity: str
    name: str
    version: str
    minimum: str
    maximum: str
    kind: str
    module: str
    prefix: str
    platforms: tuple
    package: Path
    digest: str
    source: str = 'Personal'
    published: str = ''
    package_name: str = ''
    branch: str = ''

    def compatible(self, release):
        return (bool(self.minimum) and version_tuple(release.version) >= version_tuple(self.minimum)
                and (not self.maximum or version_tuple(release.version) < version_tuple(self.maximum))
                and (not self.platforms or release.platform in self.platforms))


def inspect_package(package):
    package = Path(package)
    before = package.stat()
    fingerprint = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
    try:
        result = _cached_package(package, fingerprint)
        after = package.stat()
        if fingerprint != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('Addon ZIP changed while reading it')
        return result
    except (zipfile.BadZipFile, SyntaxError, UnicodeError, KeyError, TypeError, RuntimeError) as error:
        raise ValueError(f'Cannot read addon ZIP metadata: {error}') from error


@lru_cache(maxsize=512)
def _cached_package(package, fingerprint):
    return _inspect_package(package)


def package_date(filename):
    match = re.search(r'_(\d{4})_(\d{2})_(\d{2})\.zip$', filename, re.IGNORECASE)
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return ''


def legacy_version(value):
    # Some publishers append a release nickname to the numeric bl_info tuple.
    if isinstance(value, (tuple, list)):
        value = list(value)
        while value and isinstance(value[-1], str):
            value.pop()
    return version_string(value)


def _inspect_package(package):
    package = Path(package)
    with zipfile.ZipFile(package) as archive:
        members = archive.infolist()
        if len(members) > 20000 or sum(item.file_size for item in members) > 1024 ** 3:
            raise ValueError('Addon ZIP exceeds the library size limit (1 GiB / 20,000 files)')
        names = set()
        for item in members:
            path = relative_path(item.filename)
            key = str(path).casefold()
            if key in names or stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError('Addon ZIP has duplicate paths or symbolic links')
            names.add(key)
        files = [item.filename for item in members if not item.is_dir()]
        manifests = [name for name in files if PurePosixPath(name).name == 'blender_manifest.toml']
        if manifests:
            if len(manifests) != 1:
                raise ValueError('Choose a ZIP containing exactly one addon')
            marker = manifests[0]
            prefix = str(PurePosixPath(marker).parent)
            prefix = '' if prefix == '.' else prefix + '/'
            if prefix + '__init__.py' not in files:
                raise ValueError('Extension ZIP is missing __init__.py')
            if archive.getinfo(marker).file_size > 1024 ** 2:
                raise ValueError('Addon metadata is too large')
            info = tomllib.loads(archive.read(marker).decode('utf-8-sig'))
            if info.get('type') != 'add-on':
                raise ValueError('Only addon extensions are supported')
            module = info.get('id', '')
            kind = 'Extension'
            minimum = info.get('blender_version_min', '')
            maximum = info.get('blender_version_max', '')
            platforms = info.get('platforms', [])
            if not isinstance(platforms, list) or any(not isinstance(p, str) for p in platforms):
                raise ValueError('Invalid extension platforms')
        else:
            candidates = [name for name in files if PurePosixPath(name).name == '__init__.py'
                          and len(PurePosixPath(name).parts) == 2]
            if not candidates:
                candidates = [name for name in files if '/' not in name and name.endswith('.py')]
            if len(candidates) != 1:
                raise ValueError('Choose a ZIP containing one top-level addon package or Python file')
            marker = candidates[0]
            module = PurePosixPath(marker).parts[0].removesuffix('.py')
            prefix = module + '/' if marker.endswith('/__init__.py') else ''
            if archive.getinfo(marker).file_size > 1024 ** 2:
                raise ValueError('Addon metadata is too large')
            from features.blender.addons.metadata import parse_addon_source
            tree = parse_addon_source(archive.read(marker).decode('utf-8-sig'), f'{package}!/{marker}')
            info = {}
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'bl_info' for t in node.targets):
                    info = ast.literal_eval(node.value)
                    break
            if not isinstance(info, dict) or not info:
                raise ValueError('Addon ZIP has no literal bl_info metadata')
            kind = 'Legacy addon'
            minimum, maximum, platforms = info.get('blender', ''), '', []
        if not isinstance(module, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', module):
            raise ValueError('Addon has an invalid module identity')
        # Ignore unrelated archive files; normalized payload is only this addon.
        if kind == 'Legacy addon' and not prefix and len(files) != 1:
            raise ValueError('Single-file addons must contain only their Python file')
        digest = file_sha256(package)
        return Addon(package_identity(kind, module),
                     str(info.get('name') or module), legacy_version(info.get('version', '')) if kind == 'Legacy addon' else version_string(info.get('version', '')),
                     version_string(minimum) if minimum else '', version_string(maximum) if maximum else '',
                     kind, module, prefix, tuple(platforms), package, digest, published=package_date(package.name), package_name=package.name)


def package_identity(kind, module):
    return 'extension:' + module.rsplit('.', 1)[-1] if kind == 'Extension' else 'legacy:' + module


def addon_replacements(entries, state=None):
    """Map unambiguous extension successors to the saved legacy selection."""
    from features.blender.addons.bluehole import IDENTITY

    def normalized(value):
        return re.sub(r'[\s_-]+', '', value.casefold())

    legacy = [addon for addon in entries if addon.kind == 'Legacy addon' and addon.identity != IDENTITY]
    extensions = [addon for addon in entries if addon.kind == 'Extension']
    candidates = {}
    for extension in extensions:
        name = normalized(extension.name)
        for addon in legacy:
            if normalized(addon.name) != name:
                continue
            # The vendor confirms the Zen UV conversion, including packages with a renamed module.
            if (normalized(addon.module) == normalized(extension.module)
                    or (addon.identity == 'legacy:ZenUV' and name == 'zenuv')):
                candidates.setdefault(extension.identity, set()).add(addon.identity)
    counts = {}
    for matches in candidates.values():
        for identity in matches:
            counts[identity] = counts.get(identity, 0) + 1
    replacements = {}
    if state is not None:
        # Keep a confirmed pairing when one ZIP is removed from the library.
        replacements.update(state.get('replacements', {}))
    available = {addon.identity for addon in entries}
    for extension, legacy_id in list(replacements.items()):
        if extension in available and legacy_id in available:
            # Recheck an installed pairing when both packages can be compared.
            replacements.pop(extension)
    for identity, matches in candidates.items():
        if len(matches) == 1:
            match, = matches
            if counts[match] == 1 and match not in replacements.values():
                replacements[identity] = match
    return replacements


def record_replacements(state, replacements):
    selected = set(state['selected'])
    confirmed = {key: identity for key, identity in replacements.items() if identity in selected}
    if confirmed:
        state['replacements'] = confirmed
    else:
        state.pop('replacements', None)
