"""Mobile payload selection and evidence checks, using isolated Git fixtures."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('mobile_tools', REPO / 'mobile_build/tools.py')
mobile_tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mobile_tools)


class MobilePackagingTests(unittest.TestCase):
    def test_public_help_source_lists_only_regular_files_from_published_logistics(self):
        project = 'https://github.com/ispaure/logistics'
        head, published = '1' * 40, '2' * 40
        paths = {
            b'100644 blob': (b'Python/tests/mobile_runtime_smoke.py', b'.github/workflows/mobile-build.yml',
                b'Python/commonUtils/docs/Guide.md', b'Python/features/emulation/README.md',
                b'docs/development/mobile-evidence/result.md', b'test-results/record.md',
                b'tmp/report.md', b'Credentials/example.json', b'service-account-example.json'),
            b'120000 blob': (b'Linked.md',),
            b'160000 commit': (b'External',),
        }

        def git(command, *, input, **kwargs):
            args = command[4:]
            output = {
                'config': (project + '.git\n').encode(),
                'for-each-ref': b'refs/remotes/origin/alpha\n',
                'rev-parse': (head + '\n').encode(),
                'merge-base': (published + '\n').encode(),
                'ls-tree': b''.join(mode + b' ' + b'3' * 40 + b'\t' + name + b'\0'
                                    for mode, names in paths.items() for name in names),
                'check-ignore': b'service-account-example.json\0',
            }[args[0]]
            if args[0] == 'ls-tree':
                self.assertEqual(args[-1], published)
            if args[0] == 'check-ignore':
                self.assertEqual(set(input.split(b'\0')), {b'', b'Python/tests/mobile_runtime_smoke.py',
                    b'.github/workflows/mobile-build.yml', b'service-account-example.json'})
            return subprocess.CompletedProcess(command, int(args[0] == 'check-ignore'), stdout=output)

        with patch.object(mobile_tools.subprocess, 'run', side_effect=git):
            self.assertEqual(mobile_tools.public_help_source(REPO, project), {
                'base': f'{project}/blob/{published}/',
                'paths': ['.github/workflows/mobile-build.yml', 'Python/tests/mobile_runtime_smoke.py'],
            })

    def test_qt_proof_packages_the_feature_owned_bridge_without_the_app(self):
        spec = importlib.util.spec_from_file_location('qt_proof_prepare', REPO / 'mobile_build/qt_proof/prepare.py')
        prepare = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prepare)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            payload = prepare.stage(root / 'payload')
            self.assertFalse((payload / 'mobile').exists())
            self.assertFalse((payload / 'features/rclone/config/initialization.py').exists())
            code = '''
import sys
from features.rclone.remote.mobile.cloud_bridge import CloudClient
assert CloudClient.__module__ == 'features.rclone.remote.mobile.cloud_bridge'
state = CloudClient.credential_state
state.publish('import', dict(package_name='Synthetic.zip', password='synthetic', session_only=True),
              dict(epoch=1, packages=[dict(package_name='Synthetic.zip', saved=False, remotes=['Test'])]))
assert state.session_privacy.verify('synthetic')
assert not state.session_privacy.locked
assert not any(name.startswith(('PySide', 'toga', 'mobile', 'config')) for name in sys.modules)
'''
            result = subprocess.run([sys.executable, '-c', code], cwd=root,
                env=dict(os.environ, PYTHONPATH=str(payload)), capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_feature_adapter_dependencies_are_checked_before_building(self):
        feature_modules = tuple(name for name in mobile_tools.DOCUMENT_MODULES
                                if name.startswith('features/rclone/') and name != 'features/rclone/mobile/controller.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged features.rclone.mobile.controller'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', feature_modules=feature_modules)

    def test_app_imports_are_all_in_the_packaged_payload(self):
        mobile_tools.validate_app_modules(REPO / 'Python/mobile')
        # This omission caused a black launch screen in signed iPhone builds.
        missing_recent = tuple(name for name in mobile_tools.APP_MODULES if name != 'hubs/recent_documents.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged mobile.hubs.recent_documents'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', missing_recent)
        missing_discovery = tuple(name for name in mobile_tools.APP_MODULES if name != 'workspaces/discovery.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged mobile.workspaces.discovery'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', missing_discovery)
        missing_listing = tuple(name for name in mobile_tools.APP_MODULES if name != 'files/folder_listing.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged mobile.files.folder_listing'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', missing_listing)
        missing_operations = tuple(name for name in mobile_tools.APP_MODULES if name != 'files/operations.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged mobile.files.operations'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', missing_operations)


        missing_markdown = tuple(name for name in mobile_tools.DOCUMENT_MODULES
                                 if name != 'services/documents/authoring/markdown_editor.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged services.documents.authoring.markdown_editor'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', document_modules=missing_markdown)

    def test_from_import_requires_existing_child_package_but_allows_attributes(self):
        with TemporaryDirectory() as directory:
            app = Path(directory) / 'mobile'
            package = app / 'package'
            child = package / 'child'
            child.mkdir(parents=True)
            (package / '__init__.py').write_text('value = 42\n')
            (child / '__init__.py').write_text('')
            consumer = app / 'consumer.py'
            consumer.write_text('''
from mobile.package import value
if TYPE_CHECKING:
    from mobile.package import child
if typing.TYPE_CHECKING:
    from mobile.package import child
''')
            modules = ('consumer.py', 'package/__init__.py')
            mobile_tools.validate_app_modules(app, modules, document_modules=())
            for statement in ('from mobile.package import child', 'from .package import child',
                              'if TYPE_CHECKING:\n    pass\nelse:\n    from .package import child',
                              'try:\n    pass\nexcept Exception:\n    from .package import child',
                              'match value:\n    case _:\n        from .package import child',
                              'async def nested():\n    from .package import child'):
                with self.subTest(statement=statement):
                    consumer.write_text(statement + '\n')
                    with self.assertRaisesRegex(ValueError, r'imports unstaged mobile\.package\.child'):
                        mobile_tools.validate_app_modules(app, modules, document_modules=())
                    mobile_tools.validate_app_modules(
                        app, (*modules, 'package/child/__init__.py'), document_modules=())

    def test_sub_features_ship_through_their_own_manifest_unless_hidden(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            for owner in mobile_tools.SOURCE_OWNERS:
                manifest = repo / 'Python' / owner / 'mobile_sources.json'
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps(dict(schema=1, modules=[])))
            parts = repo / 'Python/features/notes_library/subfeatures'
            for name in ('shipped', '_hidden', 'desktop_only'):
                (parts / name).mkdir(parents=True)
                (parts / name / '__init__.py').write_text('')
                if name != 'desktop_only':
                    (parts / name / 'mobile_sources.json').write_text(
                        json.dumps(dict(schema=1, modules=['__init__.py', 'boards.py'])))
            _, documents = mobile_tools.load_source_modules(repo)
            self.assertIn('features/notes_library/subfeatures/shipped/boards.py', documents)
            self.assertFalse([name for name in documents if '_hidden' in name or 'desktop_only' in name])
            self.assertEqual([prefix for prefix, _ in mobile_tools.source_manifests(repo, 'features/notes_library')],
                             ['', 'subfeatures/shipped/'])
            (parts / 'shipped' / 'mobile_sources.json').write_text(
                json.dumps(dict(schema=1, modules=['tests/mobile/test_boards.py'])))
            with self.assertRaisesRegex(ValueError, 'test folders'):
                mobile_tools.load_source_modules(repo)

    def test_payload_rejects_omitted_launcher_target_before_creating_destination(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            for owner in mobile_tools.SOURCE_OWNERS:
                manifest = repo / 'Python' / owner / 'mobile_sources.json'
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps(dict(schema=1, modules=[])))
            for name in mobile_tools.BASE_DOCUMENT_MODULES:
                (repo / 'Python' / name).touch()
            (repo / 'Python/mobile/app').mkdir()
            (repo / 'Python/mobile/app/application.py').write_text('def main(): pass\n')
            subprocess.run(['git', 'init', str(repo)], check=True, capture_output=True)
            payload = repo / 'payload'
            with self.assertRaisesRegex(ValueError, r'imports unstaged mobile\.app'):
                mobile_tools.stage(repo, payload, allow_dirty=True)
            self.assertFalse(payload.exists())

    def test_payload_excludes_private_files_desktop_features_and_links(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            repo = base / 'checkout'
            shared = repo / 'Python/commonUtils'
            shared.mkdir(parents=True)
            def git(root, *args):
                return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)
            git(shared, 'init')
            for name in ('__init__.py', 'tests/mobile_smoke.py', 'tools/mobile_ci.py', *mobile_tools.SHARED_REQUIRED_MODULES):
                target = shared / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((REPO / 'Python/commonUtils' / name).read_text())
            (shared / 'LICENSE.md').write_text('Shared license fixture')
            git(shared, 'add', '.')
            git(shared, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', 'commit', '-m', 'fixture')
            (shared / 'private.py').write_text('must not ship')
            (shared / 'remoteConfig.ini').write_text('must not ship')
            app = repo / 'Python/mobile'
            app.mkdir()
            for name in mobile_tools.APP_MODULES:
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / 'Python/mobile' / name, app / name)
            for name in mobile_tools.DOCUMENT_MODULES:
                target = repo / 'Python' / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / 'Python' / name, target)
            for owner in mobile_tools.SOURCE_OWNERS:
                for _, manifest in mobile_tools.source_manifests(REPO, owner):
                    target = repo / manifest.relative_to(REPO)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(manifest, target)
            (repo / 'LICENSE.md').write_text('Application license fixture')
            (repo / 'README.md').write_text('# Application fixture\n')
            shutil.copytree(REPO / 'Python/services/licenses', repo / 'Python/services/licenses')
            (repo / 'mobile_build').mkdir()
            shutil.copyfile(REPO / 'mobile_build/pyproject.toml', repo / 'mobile_build/pyproject.toml')
            tests = repo / 'Python/tests'
            for name in mobile_tools.PORTABLE_TEST_FIXTURES:
                (tests / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / 'Python/tests' / name, tests / name)
            git(repo, 'init')
            git(repo, 'add', 'Python/mobile', 'Python/features', 'Python/services', 'Python/tests',
                'Python/configFile.ini', 'mobile_build', 'LICENSE.md', 'README.md')
            git(repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', 'commit', '-m', 'fixture')
            (tests / 'test_mobile_unlisted.py').write_text('# Outside the portable inventory\n')
            # Local QA material must not enter offline help, even from an old
            # checkout with evidence still underneath the docs directory.
            evidence = ('docs/development/mobile-evidence/nested/report.md',
                        'docs/features/books/mobile-evidence/nested/report.md',
                        'docs/mobile-evidence/report.md',
                        'test-results/mobile-evidence/report.md')
            for name in evidence:
                artifact = repo / name
                artifact.parent.mkdir(parents=True, exist_ok=True)
                artifact.write_text('# Local QA fixture\n')
            guide = repo / 'docs/development/development.md'
            guide.write_text('# Public development guide\n')
            named_guide = repo / 'docs/development/mobile-evidence-policy.md'
            named_guide.write_text('# Public evidence policy\n')
            payload = base / 'payload'
            manifest = mobile_tools.stage(repo, payload)
            self.assertFalse(manifest['dirty'])
            self.assertEqual(manifest['logistics_committed_at'],
                git(repo, 'show', '-s', '--format=%cI', 'HEAD').stdout.decode().strip())
            self.assertTrue((payload / 'services/build_version.py').is_file())
            self.assertTrue((payload / 'mobile/settings/navigation.py').is_file())
            self.assertTrue((payload / 'mobile/platform/android/java/io/github/ispaure/logisticsmobile/SnowSignals.java').is_file())
            self.assertEqual(manifest['features'], ['text', 'markdown', 'epub', 'comics', 'lm', 'rclone', 'notebooks', 'video'])
            self.assertTrue((payload / 'features/video/mobile/ios/VideoPlayer.m').is_file())
            self.assertTrue((payload / 'features/video/playback/progress.py').is_file())
            self.assertTrue((payload / 'features/notebooks/mobile/android/io/github/ispaure/logistics/notebooks/BooxRefresh.java').is_file())
            self.assertTrue((payload / 'services/license_inventory.py').is_file())
            self.assertFalse((payload / 'services/licenses/qt-source-notices.json').exists())
            self.assertFalse((payload / 'services/licenses/rclone-dependency-notices.json').exists())
            assets = REPO / 'Python/features/notebooks/ink/assets'
            for asset in assets.iterdir():
                self.assertEqual((payload / 'features/notebooks/ink/assets' / asset.name).read_bytes(),
                                 asset.read_bytes())
            self.assertFalse((payload / 'features/notebooks/workspace.py').exists())
            self.assertTrue((payload / 'mobile/app/application.py').is_file())
            self.assertTrue((payload / 'services/licenses/LGPL-2.1.txt').is_file())
            self.assertEqual((payload / 'services/licenses/Dataview-MIT.txt').read_bytes(),
                             (REPO / 'Python/services/licenses/Dataview-MIT.txt').read_bytes())
            self.assertTrue((payload / 'services/open_source.py').is_file())
            self.assertTrue((payload / 'mobile/settings/licenses.py').is_file())
            dependencies = json.loads((payload / 'mobile/open-source-dependencies.json').read_text())
            self.assertIn('toga-android==0.5.7', dependencies['android'])
            self.assertNotIn('toga-iOS==0.5.7', dependencies['android'])
            self.assertTrue((payload / 'logisticsmobile/__main__.py').is_file())
            self.assertFalse((payload / 'logisticsmobile/app.py').exists())
            self.assertTrue((payload / 'mobile/workspaces/discovery.py').is_file())
            self.assertTrue((payload / 'mobile/files/operations.py').is_file())
            self.assertTrue((payload / 'mobile/files/folder_listing.py').is_file())
            self.assertTrue((payload / 'mobile/hubs/recent_documents.py').is_file())
            self.assertFalse((payload / 'commonUtils/private.py').exists())
            self.assertFalse((payload / 'commonUtils/remoteConfig.ini').exists())
            self.assertFalse((payload / 'commonUtils/.git').exists())
            self.assertEqual((payload / 'mobile/help/docs/development/development.md').read_text(),
                             '# Public development guide\n')
            self.assertFalse((payload / 'mobile/help/public-source.json').exists())
            self.assertFalse(any('mobile-evidence' in path.parts for path in payload.rglob('*')))
            self.assertEqual((payload / 'mobile/help/docs/development/mobile-evidence-policy.md').read_text(),
                             '# Public evidence policy\n')
            for name in evidence:
                self.assertEqual((repo / name).read_text(), '# Local QA fixture\n')
            self.assertTrue((payload / 'features/reading/epub/package.py').exists())
            self.assertTrue((payload / 'mobile/documents/providers/markdown.py').is_file())
            self.assertTrue((payload / 'commonUtils/ui/native/android/io/github/ispaure/commonutils/NavigationBack.java').exists())
            self.assertEqual(list(payload.glob('*.py')), [])
            testbed = base / 'testbed'
            testbed_manifest = mobile_tools.stage(repo, testbed, testbed=True)
            self.assertFalse(testbed_manifest['dirty'])
            fixtures = mobile_tools.PORTABLE_TEST_FIXTURES
            self.assertEqual({path.name for path in testbed.glob('*.py')}, {Path(name).name for name in fixtures})
            for name in fixtures:
                fixture = tests / name
                original = fixture.read_bytes()
                self.assertEqual((testbed / Path(name).name).read_bytes(), original)
                try:
                    fixture.write_bytes(original + b'\n# Local fixture change\n')
                    for include_fixtures in (False, True):
                        with self.subTest(fixture=name, testbed=include_fixtures):
                            rejected = base / 'dirty-fixture'
                            with self.assertRaisesRegex(ValueError, 'Commit mobile sources'):
                                mobile_tools.stage(repo, rejected, testbed=include_fixtures)
                            self.assertFalse(rejected.exists())
                finally:
                    fixture.write_bytes(original)
            repeated = mobile_tools.stage(repo, base / 'repeated')
            self.assertEqual(manifest['source_sha256'], repeated['source_sha256'])
            for index, name in enumerate(('document.html', 'drawing.js', 'base.css')):
                with self.subTest(asset=name):
                    asset = repo / 'Python/features/notebooks/ink/assets' / name
                    original = asset.read_bytes()
                    try:
                        asset.write_bytes(original + b'\n')
                        changed = mobile_tools.stage(repo, base / f'asset-{index}', allow_dirty=True)
                    finally:
                        asset.write_bytes(original)
                    for key in ('logistics_commit', 'commonUtils_commit'):
                        self.assertEqual(manifest[key], changed[key])
                    self.assertNotEqual(manifest['source_sha256'], changed['source_sha256'])
            bridge = shared / 'ui/native/android/io/github/ispaure/commonutils/NavigationBack.java'
            bridge.write_text(bridge.read_text() + '\n// local fixture mutation\n')
            with self.assertRaises(ValueError):
                mobile_tools.stage(repo, base / 'dirty-native-release')
            local_manifest = mobile_tools.stage(repo, base / 'dirty-native-local', allow_dirty=True)
            self.assertTrue(local_manifest['commonUtils_dirty'])
            self.assertNotEqual(manifest['source_sha256'], local_manifest['source_sha256'])
            self.assertFalse((payload / 'features/reading/epub/reader/desktop/reader.py').exists())
            (app / 'documents.py').write_text('# uncommitted change')
            with self.assertRaises(ValueError):
                mobile_tools.stage(repo, base / 'dirty')

    def test_owner_manifests_reject_escaping_duplicate_and_invalid_paths(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            for owner in mobile_tools.SOURCE_OWNERS:
                target = repo / 'Python' / owner / 'mobile_sources.json'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(dict(schema=1, modules=[])))
            target = repo / 'Python/features/reading/mobile_sources.json'
            for modules in (['../outside.py'], ['/outside.py'], ['C:/outside.py'], ['C:outside.py'], ['a.py', 'a.py'], ['a\\b.py'], ['a.txt']):
                target.write_text(json.dumps(dict(schema=1, modules=modules)))
                with self.subTest(modules=modules), self.assertRaises(ValueError):
                    mobile_tools.load_source_modules(repo)
            target.write_text(json.dumps(dict(schema=1, modules=['epub.py'])))
            _, sources = mobile_tools.load_source_modules(repo)
            self.assertIn('features/reading/epub.py', sources)
            self.assertNotIn('features/reading/desktop/reader.py', sources)

    def test_payload_never_stages_test_folders(self):
        # Feature tests sit beside the code; the owner manifests must keep them out of the app.
        staged = (*mobile_tools.APP_MODULES, *mobile_tools.DOCUMENT_MODULES)
        self.assertEqual([name for name in staged if 'tests' in Path(name).parts], [])
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            for owner in mobile_tools.SOURCE_OWNERS:
                target = repo / 'Python' / owner / 'mobile_sources.json'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(dict(schema=1, modules=[])))
            target = repo / 'Python/features/reading/mobile_sources.json'
            target.write_text(json.dumps(dict(schema=1, modules=['tests/mobile/test_reader.py'])))
            with self.assertRaisesRegex(ValueError, 'test folders'):
                mobile_tools.load_source_modules(repo)

    def test_service_dependencies_are_checked_as_well_as_feature_adapters(self):
        selected = tuple(name for name in mobile_tools.DOCUMENT_MODULES
                         if name != 'services/documents/readers.py')
        with self.assertRaisesRegex(ValueError, 'imports unstaged services.documents.readers'):
            mobile_tools.validate_app_modules(REPO / 'Python/mobile', document_modules=selected)

    def test_verifier_requires_complete_clean_mobile_evidence(self):
        spec = importlib.util.spec_from_file_location('smoke_contract', REPO / 'Python/tests/mobile_runtime_smoke.py')
        contract = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(contract)
        report = dict(schema=1, suite='logistics-mobile-documents', target='android',
                      sys_platform='android', environment='android-emulator', success=True,
                      tests_run=len(contract.EXPECTED_TESTS), expected_tests=list(contract.EXPECTED_TESTS),
                      failures=0, errors=0, skipped=0,
                      source=dict(dirty=False, logistics_commit='a' * 40, commonUtils_commit='b' * 40))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            log, output = root / 'runtime.log', root / 'result.json'
            def write(data, copies=1):
                log.write_text((contract.PREFIX + json.dumps(data) + '\n') * copies)
            write(report)
            self.assertEqual(mobile_tools.verify(log, 'android', output), report)
            for field, value in (('environment', 'desktop-harness'), ('tests_run', 12),
                                 ('skipped', 1), ('success', False), ('sys_platform', 'darwin')):
                altered = dict(report, **{field: value})
                write(altered)
                with self.assertRaises(ValueError):
                    mobile_tools.verify(log, 'android', output)
            write(dict(report, source=dict(report['source'], dirty=True)))
            with self.assertRaises(ValueError):
                mobile_tools.verify(log, 'android', output)
            write(report, copies=2)
            with self.assertRaises(ValueError):
                mobile_tools.verify(log, 'android', output)


    def test_local_runtime_verification_requires_exact_manifest_without_weakening_hosted_gate(self):
        spec = importlib.util.spec_from_file_location('local_smoke_contract', REPO / 'Python/tests/mobile_runtime_smoke.py')
        contract = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(contract)
        source = dict(dirty=True, logistics_commit='a'*40, commonUtils_commit='b'*40, source_sha256='c'*64)
        report = dict(schema=1,suite='logistics-mobile-documents',target='android',sys_platform='android',
                      environment='android-emulator',success=True,local_source_sha256='c'*64,tests_run=len(contract.EXPECTED_TESTS),
                      expected_tests=list(contract.EXPECTED_TESTS),failures=0,errors=0,skipped=0,source=source)
        with TemporaryDirectory() as directory:
            root=Path(directory);log=root/'run.log';manifest=root/'source.json';output=root/'result.json'
            log.write_text(contract.PREFIX+json.dumps(report)+'\n');manifest.write_text(json.dumps(source))
            with self.assertRaises(ValueError):mobile_tools.verify(log,'android',output)
            self.assertEqual(mobile_tools.verify(log,'android',output,local_manifest=manifest)['source'],source)
            log.write_text(contract.PREFIX+json.dumps(dict(report,source=dict(source,dirty=False)))+'\n')
            with self.assertRaises(ValueError):mobile_tools.verify(log,'android',output)
            log.write_text(contract.PREFIX+json.dumps(report)+'\n')
            manifest.write_text(json.dumps(dict(source,source_sha256='d'*64)))
            with self.assertRaisesRegex(ValueError,'different staged source'):
                mobile_tools.verify(log,'android',output,local_manifest=manifest)
