"""Where each host test suite's files live: its central root plus colocated feature tests.

A feature keeps its own tests in ``Python/features/<feature>/tests/<platform>/``,
and each sub-feature in ``<feature>/subfeatures/<name>/tests/<platform>/``.
``test-structure.json`` declares which central root also runs which platform's
feature tests (``"feature_tests": "desktop"``), so the desktop suite started at
``Python/tests`` and the mobile suite started at ``mobile_build/tests`` select
the same files whether a contributor, CI or the Build Manager starts them.

Files inside the central root are named relative to it, as before. Colocated
files are named by their repository path, so a report or progress view groups
them under their feature. Linked features (separate repositories) are skipped.
"""

import json
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
FEATURES = Path('Python/features')
FEATURE_TESTS = 'tests'
SUB_FEATURES = 'subfeatures'
PLATFORMS = ('desktop', 'mobile')


def declared_roots(repository=REPOSITORY):
    """The test-structure rows, or none when the declaration is absent."""
    try:
        data = json.loads((Path(repository) / 'test-structure.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    return data.get('roots', []) if isinstance(data, dict) else []


def _public_folders(folder):
    return [path for path in sorted(folder.iterdir()) if path.is_dir() and not path.is_symlink()
            and not path.name.startswith(('_', '.'))] if folder.is_dir() and not folder.is_symlink() else []


def _tests(owner, platform):
    folder = owner / FEATURE_TESTS / platform
    return [folder] if (folder.is_dir() and not (owner / FEATURE_TESTS).is_symlink()
                        and not folder.is_symlink()) else []


def feature_test_directories(repository, platform):
    """Every real feature's ``tests/<platform>`` folder, then its sub-features', sorted by feature."""
    if platform not in PLATFORMS:
        raise ValueError(f'Unknown feature test platform: {platform!r}')
    features = Path(repository) / FEATURES
    if not features.is_dir():
        return []
    directories = []
    for owner in _public_folders(features):
        directories.extend(_tests(owner, platform))
        for sub in _public_folders(owner / SUB_FEATURES):
            directories.extend(_tests(sub, platform))
    return directories


def colocated_platform(directory, repository=REPOSITORY):
    """The feature-test platform a central suite root also runs, if declared."""
    directory = Path(directory).resolve()
    repository = Path(repository).resolve()
    for row in declared_roots(repository):
        if (isinstance(row, dict) and isinstance(row.get('directory'), str)
                and (repository / row['directory']).resolve() == directory):
            return row.get('feature_tests')
    return None


def suite_directories(directory, repository=REPOSITORY):
    """The central root first, then the colocated feature test folders it runs."""
    directory = Path(directory)
    platform = colocated_platform(directory, repository)
    if platform is None:
        return [directory]
    return [directory, *feature_test_directories(repository, platform)]


def display_name(path, directory, repository=REPOSITORY):
    """A stable report name: root-relative inside the root, else repository-relative."""
    path = Path(path).resolve()
    directory = Path(directory).resolve()
    if path.is_relative_to(directory):
        return path.relative_to(directory).as_posix()
    return path.relative_to(Path(repository).resolve()).as_posix()


def resolve_name(name, directory, repository=REPOSITORY):
    """The file a display name refers to, or None when it is outside the suite."""
    relative = Path(name)
    if relative.is_absolute() or '..' in relative.parts or relative.as_posix() != name:
        return None
    for base in (Path(directory), Path(repository)):
        path = base / relative
        if path.is_file() and any(path.resolve().is_relative_to(root.resolve())
                                  for root in suite_directories(directory, repository)):
            return path
    return None


def owner(name, directory, repository=REPOSITORY):
    """Who a reported test file belongs to, from where it lives.

    A colocated file belongs to its feature (``rclone``), including the tests of
    its sub-features. A file in a central
    root belongs to the root's declared owner and its first folder
    (``logistics/tooling``, ``mobile-host/documents``), or to the root owner
    alone when it sits at the root.
    """
    parts = Path(name).parts
    if len(parts) > 3 and parts[:2] == FEATURES.parts and parts[3] == FEATURE_TESTS:
        return parts[2]
    if len(parts) > 5 and parts[:2] == FEATURES.parts and parts[3] == SUB_FEATURES and parts[5] == FEATURE_TESTS:
        return parts[2]
    directory = Path(directory).resolve()
    repository = Path(repository).resolve()
    root = next((row['owner'] for row in declared_roots(repository)
                 if isinstance(row, dict) and isinstance(row.get('directory'), str)
                 and isinstance(row.get('owner'), str) and (repository / row['directory']).resolve() == directory),
                directory.name)
    return f'{root}/{parts[0]}' if len(parts) > 1 else root
