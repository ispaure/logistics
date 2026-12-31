"""Stage selected public sources and verify genuine mobile runtime evidence."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import ast
from collections import deque
import importlib.util
import json
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tomllib

SOURCE_OWNERS = (
    'mobile', 'services', 'features/archives', 'features/reading',
    'features/notebooks', 'features/images', 'features/lm', 'features/rclone', 'features/text_editor', 'features/notes_library', 'features/video',
)
BASE_DOCUMENT_MODULES = ('features/__init__.py', 'configFile.ini')
# Paths below Python/tests; the testbed payload stores each file flat by name.
PORTABLE_TEST_FIXTURES = (
    'mobile_runtime/portable_documents.py',
    'mobile_runtime/books_fixture.py',
    'mobile_runtime/test_mobile_documents.py',
    'mobile_runtime/test_mobile_hub.py',
    'mobile_runtime/test_mobile_readers.py',
    'mobile_runtime/test_mobile_chat.py',
    'mobile_runtime/test_mobile_cloud.py',
    'mobile_runtime/test_mobile_vault.py',
    'mobile_runtime/test_mobile_localcrypt.py',
    'mobile_runtime_smoke.py',
)


def source_manifests(repo, owner):
    """An owner's manifest, then one per shipped sub-feature, as (path prefix, manifest).

    A feature's sub-features (``subfeatures/<name>/``) follow the feature's
    rules with their own ``mobile_sources.json``. A sub-feature folder whose
    name starts with ``_`` is hidden, like a feature, so it is not staged.
    """
    root = Path(repo) / 'Python' / owner
    manifests = [('', root / 'mobile_sources.json')]
    folder = root / 'subfeatures'
    if owner.startswith('features/') and folder.is_dir() and not folder.is_symlink():
        for sub in sorted(folder.iterdir()):
            if (sub.name.startswith(('_', '.')) or not sub.is_dir() or sub.is_symlink()
                    or not (sub / '__init__.py').is_file() or not (sub / 'mobile_sources.json').exists()):
                continue
            manifests.append((f'subfeatures/{sub.name}/', sub / 'mobile_sources.json'))
    return manifests


def manifest_modules(owner, prefix, manifest):
    """Validated paths of one manifest, relative to its owner."""
    if manifest.is_symlink():
        raise ValueError('Refusing linked mobile source manifest: ' + owner + '/' + prefix)
    data = json.loads(manifest.read_text())
    if (not isinstance(data, dict) or set(data) != {'schema', 'modules'}
            or type(data['schema']) is not int or data['schema'] != 1
            or not isinstance(data['modules'], list)):
        raise ValueError('Invalid mobile source manifest: ' + owner + '/' + prefix)
    for name in data['modules']:
        if not isinstance(name, str) or not name or '\\' in name or ':' in name:
            raise ValueError('Invalid mobile source path in ' + owner)
        path = PurePosixPath(name)
        asset = len(path.parts) >= 2 and path.parts[-2] == 'assets' and path.suffix in {'.pdf', '.png'}
        source = path.suffix in {'.py', '.java', '.m', '.swift', '.js', '.css', '.html'} or path.name == 'keymaps.ini'
        if path.is_absolute() or '..' in path.parts or path.as_posix() != name or not (source or asset):
            raise ValueError('Invalid mobile source path in ' + owner)
        if 'tests' in path.parts:
            # Feature tests sit beside the code but never ship in the app payload.
            raise ValueError('Mobile source manifests must not list test folders: ' + owner + '/' + name)
        yield prefix + name


def load_source_modules(repo):
    """Aggregate strict, feature-owned allowlists without importing feature code."""
    inventories = {}
    for owner in SOURCE_OWNERS:
        selected = []
        for prefix, manifest in source_manifests(repo, owner):
            for name in manifest_modules(owner, prefix, manifest):
                if name in selected:
                    raise ValueError('Duplicate mobile source path in ' + owner)
                selected.append(name)
        inventories[owner] = tuple(selected)
    documents = list(BASE_DOCUMENT_MODULES)
    for owner in SOURCE_OWNERS:
        if owner != 'mobile':
            documents.extend(owner + '/' + name for name in inventories[owner])
    return inventories['mobile'], tuple(documents)


APP_MODULES, DOCUMENT_MODULES = load_source_modules(Path(__file__).resolve().parents[1])

# Explicit local-development supplements to the shared mobile allowlist.
# Release staging still requires every member to be committed.
SHARED_REQUIRED_MODULES = (
    # Canvas cards rendered by the web surface on both desktop and mobile.
    'ui/card_graph/__init__.py',
    'ui/card_graph/canvas.js',
    'ui/card_graph/geometry.py',
    'ui/card_graph/web.py',
    # Shared native acceptance mechanisms (also used by separate QA bundles).
    'testing/__init__.py',
    'testing/settings.py',
    'testing/waiting.py',
    'testing/rotation.py',
    'testing/screenshots.py',
    'testing/tasks.py',
    'testing/stages.py',
    'testing/event_loop.py',
    # Filesystem snapshots and local objects.
    'filesystem/index/validation.py',
    'filesystem/local_access.py',
    'filesystem/objects.py',
    'filesystem/snapshots.py',
    # Atomic publication and persistence.
    'persistence/atomic.py',
    'persistence/publication.py',
    'configuration/keymap.py',
    # Portable archive operations.
    'archives/callbacks.py',
    'archives/rebuilding.py',
    # Document parsing and syntax.
    'formats/code_blade.py',
    'formats/code_spans.py',
    'formats/code_syntax.py',
    'formats/code_language.py',
    'runtime/choices.py',
    'runtime/smooth_zoom.py',
    'formats/image_headers.py',
    'formats/image_frames.py',
    'formats/markdown/__init__.py',
    'formats/markdown/file.py',
    'formats/markdown/editing.py',
    'formats/markdown/images.py',
    'formats/markdown/properties.py',
    'formats/markdown/speech.py',
    'formats/markdown/tokens.py',
    'formats/markdown/wiki.py',
    # Portable resource, stream and lifecycle mechanisms.
    'runtime/browsing.py',
    'runtime/progress.py',
    'runtime/protected_keys.py',
    'runtime/resources/archives.py',
    'runtime/resources/documents.py',
    'runtime/resources/content.py',
    'runtime/resources/local.py',
    'runtime/resources/mutations.py',
    'runtime/resources/provider.py',
    'runtime/resources/range_reader.py',
    'runtime/resources/selection.py',
    'runtime/signals.py',
    'runtime/speech.py',
    'runtime/speech_text.py',
    'runtime/streams/progress.py',
    'runtime/streams/sse.py',
    # Portable query providers.
    'search/__init__.py',
    'search/indexed.py',
    'search/names.py',
    'search/policy.py',
    'search/providers.py',
    'search/text.py',
    # Shared native presentation and browser adapters.
    'ui/appearance/colors.py',
    'ui/appearance/formatting_glyphs.py',
    'ui/features/declarations.py',
    'ui/readers/__init__.py',
    'ui/readers/layout.py',
    'ui/native/__init__.py',
    'ui/native/adaptive.py',
    'ui/native/android/io/github/ispaure/commonutils/CodeEditorSupport.java',
    'ui/native/android/io/github/ispaure/commonutils/DrawReady.java',
    'ui/native/android/io/github/ispaure/commonutils/FileListView.java',
    'ui/native/android/io/github/ispaure/commonutils/ImageCanvasView.java',
    'ui/native/android/io/github/ispaure/commonutils/NavigationBack.java',
    'ui/native/android/io/github/ispaure/commonutils/SpeechListener.java',
    'ui/native/appearance.py',
    'ui/native/bars.py',
    'ui/native/panning_title.py',
    'ui/native/ios/ScrollingTitle.m',
    'ui/native/ios/RasterView.m',
    'ui/native/apple_raster.py',
    'ui/native/android/io/github/ispaure/commonutils/TitleMotion.java',
    'ui/native/chrome.py',
    'ui/native/code_input.py',
    'ui/native/documents.py',
    'ui/native/draw_ready.py',
    'ui/native/editor_search.py',
    'ui/native/event_loop.py',
    'ui/native/forms.py',
    'ui/native/icons.py',
    'ui/native/haptics.py',
    'ui/native/image_canvas.py',
    'ui/native/key_commands.py',
    'ui/native/keyboard.py',
    'ui/native/markdown.py',
    'ui/native/page_loading.py',
    'formats/markdown/image_sources.py',
    'ui/native/markdown_preview.py',
    'ui/native/markdown_search.py',
    'ui/native/memory.py',
    'ui/native/menus.py',
    'ui/native/web_dropdown.py',
    'ui/native/navigation.py',
    'ui/native/navigation_state.py',
    'ui/native/objc_properties.py',
    'ui/native/password_input.py',
    'ui/native/presentation.py',
    'ui/native/private_webview.py',
    'ui/native/recycled_list.py',
    'ui/native/recycled_list_android.py',
    'ui/native/recycled_list_ios.py',
    'ui/native/recycled_tree_ios.py',
    'ui/native/routes.py',
    'ui/native/sliders.py',
    'ui/native/speech.py',
    'ui/native/text_size.py',
    'ui/native/transitions.py',
    'ui/native_browser/__init__.py',
    'ui/native_browser/lifecycle.py',
    'ui/native_browser/paginated.py',
    'ui/native_browser/presentation.py',
    'ui/native_browser/recycled.py',
)


def _runtime_imports(body):
    """Visit import-bearing statements in breadth-first order without walking expressions."""
    def statements(nodes):
        for node in nodes:
            if isinstance(node, ast.If) and (
                    isinstance(node.test, ast.Name) and node.test.id == 'TYPE_CHECKING'
                    or isinstance(node.test, ast.Attribute) and node.test.attr == 'TYPE_CHECKING'
                    and isinstance(node.test.value, ast.Name) and node.test.value.id == 'typing'):
                yield from statements(node.orelse)
            elif isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                yield node

    pending = deque(statements(body))
    while pending:
        node = pending.popleft()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        else:
            pending.extend(statements(ast.iter_child_nodes(node)))


def validate_app_modules(root, modules=APP_MODULES, feature_modules=None, *, document_modules=DOCUMENT_MODULES):
    """Check staged application/feature/service imports before a native build."""
    root = Path(root)
    included = {'mobile/' + name for name in modules} | set(document_modules)
    if feature_modules is not None:
        included = {name for name in included if not name.startswith('features/rclone/')}
        included.update(feature_modules)
    for relative in sorted(included):
        if not relative.endswith('.py'):
            continue
        path = root.parent / relative
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=relative)
        if relative.startswith('features/') and relative.endswith('/__init__.py'):
            # Desktop registration factories remain lazy in portable packages.
            tree.body = [node for node in tree.body if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        package = relative.rsplit('/', 1)[0].replace('/', '.')
        if relative.endswith('/__init__.py'):
            package = relative[:-len('/__init__.py')].replace('/', '.')
        for node in _runtime_imports(tree.body):
            if isinstance(node, ast.ImportFrom):
                module = importlib.util.resolve_name('.' * node.level + (node.module or ''), package) if node.level else node.module or ''
                dependencies = [module] if node.module else [module + '.' + alias.name for alias in node.names]
                # "from package import module" also requires that selected child
                # when it is a source module or package.
                for alias in node.names:
                    child = module.replace('.', '/') + '/' + alias.name
                    if ((root.parent / (child + '.py')).is_file()
                            or (root.parent / child / '__init__.py').is_file()):
                        dependencies.append(module + '.' + alias.name)
            else:
                dependencies = [alias.name for alias in node.names]
            for dependency in dependencies:
                if not dependency.startswith(('mobile.', 'features.', 'services.')):
                    continue
                target = dependency.replace('.', '/')
                if target + '.py' not in included and target + '/__init__.py' not in included:
                    raise ValueError(f'{path.name} imports unstaged {dependency}; '
                                     'add its module to the owning mobile source manifest before building.')


def captured_source_fingerprint(repo):
    metadata = Path(repo) / '.manager-source.json'
    if not metadata.is_file():
        return None
    from logistics_build.build_snapshots import identity
    captured = json.loads(metadata.read_text())
    if identity(repo)['fingerprint'] != captured['snapshot_fingerprint']:
        raise ValueError('Captured source changed before mobile staging; prepare a fresh plan.')
    return captured['source']['fingerprint']


def copy_source(repo, original, target):
    for path in (original, *original.parents):
        if path == repo:
            break
        if path.is_symlink() or path.is_junction():
            raise ValueError(f'Refusing linked mobile source: {original.relative_to(repo)}')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, target)


def stage_help(repo, help_root):
    """Mirror the public wiki and its root companions into the mobile package."""
    for page in sorted((repo / 'docs').rglob('*.md')):
        relative = page.relative_to(repo)
        # Match the Git/release exclusion at every depth, including feature wikis.
        if 'mobile-evidence' not in relative.parts:
            copy_source(repo, page, help_root / relative)
    for name in ('README.md', 'LICENSE.md'):
        copy_source(repo, repo / name, help_root / name)


def public_help_source(repo, project_url):
    """Index regular Logistics files at an already known public revision."""
    if project_url != 'https://github.com/ispaure/logistics':
        return None

    def git(root, *args, input=None):
        command = ['git', '--no-replace-objects', '-C', str(root), *args]
        try:
            return subprocess.run(command, input=input, capture_output=True, timeout=10)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(command, 1, stdout=b'')

    upstream = repo
    origin = os.fsdecode(git(repo, 'config', '--local', '--get', 'remote.origin.url').stdout).strip()
    # Manager snapshots are cloned from the owning checkout. Their origin refs
    # represent local branches, so use the checkout's actual public origin refs.
    if (repo / '.manager-source.json').is_file() and Path(origin).is_absolute():
        upstream = Path(origin)
        origin = os.fsdecode(git(upstream, 'config', '--local', '--get', 'remote.origin.url').stdout).strip()
    if origin.rstrip('/').removesuffix('.git') not in {project_url, 'git@github.com:ispaure/logistics',
                                                       'ssh://git@github.com/ispaure/logistics'}:
        return None

    branches = [f'refs/remotes/origin/{name}' for name in ('main', 'beta', 'alpha')]
    refs = git(upstream, 'for-each-ref', '--format=%(refname)', *branches).stdout.decode().splitlines()
    if not refs:
        return None
    head = git(repo, 'rev-parse', 'HEAD').stdout.decode().strip()
    published = git(upstream, 'merge-base', head, *refs).stdout.decode().strip() if head else ''
    if not published:
        return None
    tree = git(upstream, 'ls-tree', '-r', '-z', '--full-tree', published)
    if tree.returncode:
        return None

    eligible = []
    for entry in tree.stdout.split(b'\0'):
        metadata, _, name = entry.partition(b'\t')
        if not metadata.startswith((b'100644 blob ', b'100755 blob ')):
            continue
        try:
            path = name.decode('utf-8')
        except UnicodeError:
            continue
        parts = tuple(part.casefold() for part in PurePosixPath(path).parts)
        if (parts[0] in {'.aws', 'addons', 'credentials', 'remotecredentials', 'software', 'test-results', 'tmp'}
                or 'mobile-evidence' in parts or parts[:2] == ('python', 'commonutils')
                or parts[:3] == ('python', 'features', 'emulation')):
            continue
        eligible.append(name)
    if not eligible:
        return None
    ignored = git(repo, 'check-ignore', '--no-index', '-z', '--stdin', input=b'\0'.join(eligible) + b'\0')
    if ignored.returncode not in (0, 1):
        return None
    paths = sorted(os.fsdecode(name) for name in set(eligible).difference(ignored.stdout.split(b'\0')))
    return {'base': f'{project_url}/blob/{published}/', 'paths': paths}


def stage(repo, destination, *, testbed=False, allow_dirty=False):
    captured_fingerprint = captured_source_fingerprint(repo)
    repo, destination = Path(repo).resolve(), Path(destination).resolve()
    app_modules, document_modules = load_source_modules(repo)
    if destination.exists():
        raise ValueError('Stage into a new directory; existing payloads are preserved.')
    # Both payload types check fixture changes, even though only the testbed copies them.
    paths = ['Python/mobile', 'mobile_build']
    paths.extend('Python/tests/' + name for name in PORTABLE_TEST_FIXTURES)
    paths.extend('Python/' + name for name in document_modules)
    paths.extend(manifest.relative_to(repo).as_posix() for owner in SOURCE_OWNERS
                 for _, manifest in source_manifests(repo, owner))
    paths.append('Python/services/licenses')
    # Batches keep each command line under Windows' 32,767-character limit.
    dirty = any(subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain', '--',
                                         *paths[start:start + 200]])
                for start in range(0, len(paths), 200))
    if dirty and not allow_dirty:
        raise ValueError('Commit mobile sources before creating a release/testbed payload.')
    if 'app/application.py' not in app_modules:
        raise ValueError('Generated launcher imports unstaged mobile.app.application; '
                         'add its module to the owning mobile source manifest before building.')
    validate_app_modules(repo / 'Python/mobile', app_modules, document_modules=document_modules)
    destination.mkdir(parents=True)
    shared = repo / 'Python/commonUtils'
    spec = importlib.util.spec_from_file_location('shared_mobile_tools', shared / 'tools/mobile_ci.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.stage(shared, destination, allow_dirty=allow_dirty)
    def copy(original, relative):
        copy_source(repo, original, destination / relative)
    # Explicit portable dependency: local development may include this new API
    # before it is committed, without admitting arbitrary untracked shared files.
    new_shared = False
    for name in SHARED_REQUIRED_MODULES:
        relative = Path('commonUtils') / name
        if not (destination / relative).exists():
            if not allow_dirty:
                raise ValueError('Commit required shared resource APIs before release staging.')
            copy(shared / name, relative)
            new_shared = True
    for name in app_modules:
        copy(repo / 'Python/mobile' / name, Path('mobile') / name)
    # Briefcase derives the installed identity and main module from its app key.
    # Keep that key stable while the application source lives in Python/mobile.
    launcher = destination / 'logisticsmobile'
    launcher.mkdir()
    (launcher / '__init__.py').write_text('# Stable native application entry point.\n')
    (launcher / '__main__.py').write_text(
        'from mobile.app.application import main\n\nmain().main_loop()\n')
    for owner in SOURCE_OWNERS:
        for prefix, manifest in source_manifests(repo, owner):
            copy(manifest, Path(owner) / prefix / 'mobile_sources.json')
    help_root = destination / 'mobile/help'
    stage_help(repo, help_root)
    briefcase = tomllib.loads((repo / 'mobile_build/pyproject.toml').read_text())['tool']['briefcase']
    public_source = public_help_source(repo, briefcase.get('url'))
    if public_source is not None:
        (help_root / 'public-source.json').write_text(json.dumps(public_source) + '\n', encoding='utf-8')
    copy(repo / 'LICENSE.md', Path('mobile/LICENSE.md'))
    copy(shared / 'LICENSE.md', Path('commonUtils/LICENSE.md'))
    # License resources are package data, separate from the executable allowlist.
    for resource in sorted((repo / 'Python/services/licenses').iterdir()):
        if resource.suffix in {'.txt', '.json'} and resource.name not in {
                'python.json', 'qt-source-index.json', 'qt-source-notices.json', 'qtwebengine-source-notices.json',
                'rclone-dependency-notices.json'}:
            copy(resource, Path('services/licenses') / resource.name)
    config = briefcase['app']['logisticsmobile']
    (destination / 'mobile/open-source-dependencies.json').write_text(json.dumps({
        platform: config['requires'] + config[section]['requires']
        for platform, section in (('android', 'android'), ('ios', 'iOS'))
    }, indent=2) + '\n')
    for name in document_modules:
        copy(repo / 'Python' / name, Path(name))
    # Briefcase copies package sources, not payload-root configuration files.
    copy(repo / 'Python/configFile.ini', Path('services/configFile.ini'))
    if testbed:
        for name in PORTABLE_TEST_FIXTURES:
            copy(repo / 'Python/tests' / name, Path(PurePosixPath(name).name))
    manifest = json.loads((destination / 'source.json').read_text())
    manifest['commonUtils_dirty'] = manifest.get('commonUtils_dirty', False) or new_shared
    manifest.update(logistics_commit=subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip(),
                    dirty=dirty or manifest.get('commonUtils_dirty', False), features=['text', 'markdown', 'epub', 'comics', 'lm', 'rclone', 'notebooks', 'video'])
    manifest['logistics_committed_at'] = subprocess.check_output(
        ['git', '-C', str(repo), 'show', '-s', '--format=%cI', 'HEAD'], text=True).strip()
    # Identify the exact local source snapshot independently of commit IDs.
    digest = sha256()
    source_suffixes = {'.py', '.go', '.java', '.m', '.swift', '.json', '.ini', '.mod', '.sum', '.txt',
                       '.html', '.js', '.css', '.png', '.sh'}
    roots = ((destination, ''), (repo / 'mobile_build/rclone_bridge', 'bridge/'),
             (repo / 'mobile_build/native_tests', 'native-tests/'),
             (repo / 'mobile_build/native_navigation', 'native-navigation/'))
    for root, prefix in roots:
        for path in sorted(root.rglob('*')):
            if path.is_file() and path.suffix in source_suffixes and path.name != 'source.json':
                digest.update((prefix + path.relative_to(root).as_posix()).encode() + b'\0')
                digest.update(path.read_bytes())
    manifest['source_sha256'] = digest.hexdigest()
    if captured_source_fingerprint(repo) != captured_fingerprint:
        raise ValueError('Captured source changed during mobile staging; prepare a fresh plan.')
    if captured_fingerprint is not None:
        manifest['manager_source_fingerprint'] = captured_fingerprint
    for path in (destination / 'source.json', destination / 'mobile/source.json'):
        path.write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def verify(log, target, output, *, local_manifest=None):
    from importlib.util import spec_from_file_location, module_from_spec
    source = Path(__file__).resolve().parents[1] / 'Python/tests/mobile_runtime_smoke.py'
    spec = spec_from_file_location('logistics_smoke_contract', source)
    contract = module_from_spec(spec)
    spec.loader.exec_module(contract)
    reports = [json.loads(line[len(contract.PREFIX):]) for line in Path(log).read_text(errors='replace').splitlines()
               if line.startswith(contract.PREFIX)]
    if len(reports) != 1:
        raise ValueError('Expected one complete mobile result.')
    report = reports[0]
    environment = {'android': 'android-emulator', 'ios': 'ios-simulator'}[target]
    manifest = report.get('source')
    if (report.get('schema') != 1 or report.get('suite') != 'logistics-mobile-documents'
            or report.get('target') != target or report.get('sys_platform') != target
            or report.get('environment') != environment or report.get('success') is not True
            or any(report.get(name) != 0 for name in ('failures', 'errors', 'skipped'))
            or report.get('tests_run') != len(contract.EXPECTED_TESTS)
            or report.get('expected_tests') != list(contract.EXPECTED_TESTS)
            or not isinstance(manifest, dict) or (local_manifest is None and
                (manifest.get('dirty') is not False or report.get('local_source_sha256') is not None))
            or any(not isinstance(manifest.get(key), str) or len(manifest[key]) != 40
                   or any(c not in '0123456789abcdef' for c in manifest[key])
                   for key in ('logistics_commit', 'commonUtils_commit'))):
        raise ValueError('Missing, failed, skipped, dirty or wrong-runtime mobile evidence.')
    if local_manifest is not None:
        expected = json.loads(Path(local_manifest).read_text())
        if (manifest != expected or len(manifest.get('source_sha256', '')) != 64
                or report.get('local_source_sha256') != manifest['source_sha256']):
            raise ValueError('Local runtime evidence came from a different staged source.')
        report['verification_scope'] = 'local exact snapshot; not hosted release evidence'
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('stage')
    prepare.add_argument('destination', type=Path)
    prepare.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    prepare.add_argument('--testbed', action='store_true')
    prepare.add_argument('--allow-dirty', action='store_true', help='Local development only; rejected as mobile evidence')
    check = commands.add_parser('verify')
    check.add_argument('log', type=Path)
    check.add_argument('--target', choices=('android', 'ios'), required=True)
    check.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'stage':
        print(json.dumps(stage(args.repo, args.destination, testbed=args.testbed, allow_dirty=args.allow_dirty)))
    else:
        verify(args.log, args.target, args.output)


if __name__ == '__main__':
    main()
