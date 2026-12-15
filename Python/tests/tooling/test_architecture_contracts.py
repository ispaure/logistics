"""Prevent new architectural edges without importing production presentation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistics_build.dev.architecture import ROOT, check, feature_edges, portable_sources, references


class ArchitectureTests(unittest.TestCase):
    def test_registry_is_infrastructure_but_its_outgoing_dependencies_remain_visible(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            feature = root / 'Python/features/books'
            registry = root / 'Python/feature_registry'
            feature.mkdir(parents=True)
            registry.mkdir()
            (feature / 'registration.py').write_text(
                'from feature_registry import dependencies\n')
            (registry / 'example.py').write_text(
                'from desktop import dialogs\nfrom features.books import epub\n')
            self.assertEqual(feature_edges(root), (
                {('Python/feature_registry/example.py', 'desktop.dialogs'),
                 ('Python/feature_registry/example.py', 'desktop')},
                {('feature_registry', 'books')}))

    def test_credential_ciphers_are_chosen_only_by_the_sealing_owner(self):
        from logistics_build.dev.architecture import cipher_errors
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            owner = root / 'Python/services/location_cache/sealing.py'
            store = root / 'Python/features/newcache/store.py'
            test = root / 'Python/tests/test_store.py'
            for path in (owner, store, test):
                path.parent.mkdir(parents=True, exist_ok=True)
            owner.write_text('def cipher_for(s):\n    return DesktopCredentialCipher(s)\n')
            test.write_text('cipher = MobileCredentialCipher(provider, app)\n')
            store.write_text('from services.documents import credential_state\n'
                             'cipher = credential_state.MobileCredentialCipher(provider, app)\n')
            errors = cipher_errors(root)
            self.assertEqual(len(errors), 1)
            self.assertIn('Python/features/newcache/store.py:2 MobileCredentialCipher', errors[0])
            store.write_text('from services.location_cache.sealing import keeping\n'
                             'kept = keeping(provider, app=app)\n')
            self.assertEqual(cipher_errors(root), [])
        self.assertEqual(cipher_errors(ROOT), [], 'Every cache asks the sealing owner')

    def test_mobile_feature_adapters_do_not_import_application_host(self):
        for owner in ('rclone', 'lm', 'text_editor', 'notes_library', 'notebooks'):
            for path in (ROOT / 'Python/features' / owner).rglob('*.py'):
                parts = path.relative_to(ROOT / 'Python/features').parts
                if 'mobile' not in parts or 'tests' in parts:  # Feature tests drive the host on purpose.
                    continue
                with self.subTest(source=path.relative_to(ROOT)):
                    found = references(path, ROOT / 'Python')
                    self.assertFalse(any(name == 'mobile' or name.startswith('mobile.')
                                         for name in found), str(path))

    def test_mobile_host_imports_and_deferred_references_are_architecture_edges(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'Python/features/rclone/localcrypt/mobile'
            folder.mkdir(parents=True)
            path = folder / 'adapter.py'
            for source, host in (
                    ('import mobile\n', 'mobile'),
                    ('from mobile import runtime\n', 'mobile'),
                    ('def load():\n    import mobile.runtime\n', 'mobile.runtime'),
                    ("HOST = 'mobile.runtime:Host'\n", 'mobile.runtime')):
                with self.subTest(source=source):
                    path.write_text(source)
                    self.assertIn((path.relative_to(root).as_posix(), host), feature_edges(root)[0])

    def test_packaged_asset_names_do_not_hide_real_module_references(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'features/example'
            (folder / 'assets').mkdir(parents=True)
            (folder / 'assets/desktop.js').write_text('/* packaged presentation */')
            path = folder / 'canvas.py'
            path.write_text("from .assets import asset as load_asset\n"
                            "SCRIPT = load_asset('desktop.js')\n"
                            "FACTORY = 'desktop.dialogs:prompt'\n"
                            "MISSING = load_asset('mobile.module')\n")
            found = references(path, root)
            self.assertNotIn('desktop.js', found)
            self.assertIn('desktop.dialogs', found)
            self.assertIn('mobile.module', found)

    def test_backend_neutral_services_reject_even_deferred_feature_imports(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'Python/features').mkdir(parents=True)
            (root / 'Python/services').mkdir()
            (root / 'logistics_build/dev').mkdir(parents=True)
            policy = dict(host_adapters=[], feature_dependencies=[], toolkit_adapters=[],
                          backend_neutral_modules=['services.protection'])
            (root / 'logistics_build/dev/architecture.json').write_text(json.dumps(policy))
            (root / 'Python/services/protection.py').write_text(
                'def proof():\n    from features.rclone import session\n')
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(check(root), 1)
            self.assertIn('Backend-neutral module services.protection imports feature', output.getvalue())

    def test_ui_toolkit_stays_below_shells_and_features_and_above_services(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'Python/features').mkdir(parents=True)
            (root / 'Python/services').mkdir()
            (root / 'Python/ui_toolkit/qt').mkdir(parents=True)
            (root / 'logistics_build/dev').mkdir(parents=True)
            policy = dict(host_adapters=[], feature_dependencies=[],
                          toolkit_adapters=[['Python/ui_toolkit/qt/reviewed.py', 'features.git']])
            (root / 'logistics_build/dev/architecture.json').write_text(json.dumps(policy))
            (root / 'Python/ui_toolkit/qt/reviewed.py').write_text(
                'def baseline():\n    from features.git.changes.editor_baseline import index_baseline\n')
            (root / 'Python/ui_toolkit/qt/allowed.py').write_text(
                'from services.protection import ProtectionScope\nfrom services.personal_preferences import preferences_path\n')
            with redirect_stdout(StringIO()):
                self.assertEqual(check(root), 0)
            for path, source, message in (
                    ('ui_toolkit/qt/shell.py', "FACTORY = 'desktop.dialogs:prompt'\n",
                     'toolkit-to-shell-or-feature dependency: Python/ui_toolkit/qt/shell.py -> desktop.dialogs'),
                    ('ui_toolkit/qt/feature.py', 'def open():\n    from features.pdf.desktop import reader\n',
                     'toolkit-to-shell-or-feature dependency: Python/ui_toolkit/qt/feature.py -> features.pdf'),
                    ('services/upward.py', 'def ask():\n    from ui_toolkit.qt import prompts\n',
                     'services-to-toolkit dependency: Python/services/upward.py -> ui_toolkit.qt.prompts')):
                with self.subTest(path=path):
                    target = root / 'Python' / path
                    target.write_text(source)
                    output = StringIO()
                    with redirect_stdout(output):
                        self.assertEqual(check(root), 1)
                    self.assertIn(message, output.getvalue())
                    target.unlink()

    def test_relative_imports_and_lazy_factories_are_visible(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'features/books'
            folder.mkdir(parents=True)
            path = folder / 'example.py'
            path.write_text("from ..comics import pages\nFACTORY = 'desktop.dialogs.prompt'\n")
            found = references(path, root)
            self.assertIn('features.comics.pages', found)
            self.assertIn('desktop.dialogs.prompt', found)

    def test_colon_qualified_factories_expose_their_module_dependencies(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'Python/features/books'
            folder.mkdir(parents=True)
            path = folder / 'example.py'
            path.write_text("TYPE = 'features.comics.cbz:CBZFile'\n"
                            "PROMPT = 'desktop.dialogs:prompt'\n"
                            "TEXT = 'Use features.other.Type for examples'\n"
                            "INVALID = 'features.invalid:Not a name'\n")
            found = references(path, root / 'Python')
            self.assertIn('features.comics.cbz', found)
            self.assertIn('desktop.dialogs', found)
            self.assertNotIn('features.invalid', found)
            self.assertEqual(feature_edges(root), (
                {('Python/features/books/example.py', 'desktop.dialogs')}, {('books', 'comics')}))

    def test_portable_contract_rejects_deferred_ui_dependencies(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'Python/features/books'
            folder.mkdir(parents=True)
            (root / 'logistics_build/dev').mkdir(parents=True)
            policy = {'host_adapters': [], 'feature_dependencies': [], 'toolkit_adapters': [],
                      'portable_modules': ['features.books.data']}
            (root / 'logistics_build/dev/architecture.json').write_text(json.dumps(policy))
            for factory in ('commonUtils.ui.native.forms:FittedLabel', 'PySide6.QtWidgets:QWidget',
                            'toga', 'features.books.desktop.panel:Reader', 'services.documents.ui.dialogs:Picker',
                            'ui_toolkit.qt.prompts:show_error'):
                with self.subTest(factory=factory):
                    (folder / 'data.py').write_text(f'FACTORY = {factory!r}\n')
                    output = StringIO()
                    with redirect_stdout(output):
                        self.assertEqual(check(root), 1)
                    self.assertIn('imports presentation', output.getvalue())

    def test_portable_package_includes_new_nested_modules_and_deduplicates(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / 'Python/features/books/core'
            folder.mkdir(parents=True)
            (folder / '__init__.py').write_text('')
            (folder / 'nested').mkdir()
            module = folder / 'nested/data.py'
            module.write_text("FACTORY = 'toga:Box'\n")
            policy = {'portable_modules': ['features.books.core.nested.data'],
                      'portable_packages': ['features.books.core']}
            self.assertEqual(list(portable_sources(root, policy)),
                             ['features.books.core', 'features.books.core.nested.data'])
            (root / 'logistics_build/dev').mkdir(parents=True)
            import json
            (root / 'logistics_build/dev/architecture.json').write_text(json.dumps(
                dict(policy, host_adapters=[], feature_dependencies=[], toolkit_adapters=[])))
            from contextlib import redirect_stdout
            from io import StringIO
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(check(root), 1)
            self.assertIn('imports presentation: toga', output.getvalue())

    def test_portable_scope_rejects_missing_malformed_and_linked_sources(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('missing.module', '../outside'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    portable_sources(root, {'portable_modules': [name]})
            folder = root / 'Python/features/books'
            folder.mkdir(parents=True)
            outside = root / 'outside.py'
            outside.write_text('')
            (folder / 'linked.py').symlink_to(outside)
            with self.assertRaisesRegex(ValueError, 'cannot traverse links'):
                portable_sources(root, {'portable_modules': ['features.books.linked']})
            with self.assertRaisesRegex(ValueError, 'cannot traverse links'):
                portable_sources(root, {'portable_packages': ['features.books']})

    def test_a_feature_reaches_its_sub_features_only_through_the_registry(self):
        from logistics_build.dev.architecture import sub_feature_edges
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            feature = root / 'Python/features/library'
            for folder in ('subfeatures/boards/desktop', 'subfeatures/tables', 'core', 'tests/desktop'):
                (feature / folder).mkdir(parents=True)
            (feature / 'subfeatures/boards/desktop/editor.py').write_text(
                'from ....core import model\nfrom ..board import Board\n')
            (feature / 'subfeatures/tables/table.py').write_text('from ..boards import board\n')
            (feature / 'core/model.py').write_text(
                'def later():\n    from ..subfeatures.boards.board import Board\n')
            (feature / 'tests/desktop/test_boards.py').write_text(
                'from features.library.subfeatures.boards import board\n')
            self.assertEqual(sub_feature_edges(root), {
                ('Python/features/library/core/model.py', 'features.library.subfeatures.boards'),
                ('Python/features/library/subfeatures/tables/table.py', 'features.library.subfeatures.boards'),
            })

    def test_the_contract_approves_no_feature_to_sub_feature_imports(self):
        policy = json.loads((ROOT / 'logistics_build/dev/architecture.json').read_text())
        self.assertEqual(policy['sub_feature_imports'], [])

    def test_external_feature_link_is_not_scanned(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'Python/features/emulation').mkdir(parents=True)
            (root / 'Python/features/emulation/invalid.py').write_text('this is not Python!')
            self.assertEqual(feature_edges(root), (set(), set()))


class OwnershipTests(unittest.TestCase):
    def test_declared_sources_guides_manifests_and_test_groups_exist(self):
        from logistics_build.dev.ownership import owners, selected_tests
        for name, entry in owners().items():
            with self.subTest(owner=name):
                self.assertTrue((ROOT / entry['guide']).is_file())
                for source in entry['sources']:
                    self.assertTrue((ROOT / source).exists())
                if 'mobile_manifest' in entry:
                    self.assertTrue((ROOT / entry['mobile_manifest']).is_file())
                self.assertTrue(selected_tests(ROOT, name))

    def test_unknown_owner_is_a_failure(self):
        from logistics_build.dev.ownership import selected_tests
        with self.assertRaisesRegex(ValueError, 'Unknown owner'):
            selected_tests(ROOT, 'not-a-real-owner')

    def test_workflow_owners_include_their_specialist_regressions(self):
        from logistics_build.dev.ownership import selected_tests
        required = {
            'feature-infrastructure': [('desktop', 'test_optional_feature_discovery.py')],
            'desktop-shell': [('desktop', 'test_folder_entry_identity.py')],
            'aviation_tools': [('desktop', 'test_aviation_tools_boundaries.py')],
            'git': [('desktop', 'test_git_models.py'), ('desktop', 'test_git_watchers.py'),
                    ('desktop', 'test_git_ui_operations.py')],
            'archives': [('desktop', 'test_archive_password_ui.py'), ('desktop', 'test_archive_workspace_ui.py')],
            'lm': [('desktop', 'test_mobile_chat.py'),
                   ('mobile', 'test_chat_inventory.py'), ('mobile', 'test_on_device.py')],
            'reading': [('mobile', 'test_reading_publication.py'), ('desktop', 'test_comic_password_ui.py'),
                        ('mobile', 'test_comic_sharing.py'), ('mobile', 'test_pdf_reader.py'),
                        ('desktop', 'test_calibre.py')],
            'rclone': [
                ('desktop', 'test_localcrypt_fixture.py'),
                ('desktop', 'test_credential_archive.py'),
                ('desktop', 'test_remote_browser.py'),
                ('desktop', 'test_transfer_adapters.py'),
                ('desktop', 'test_transfer_service.py'),
                ('desktop', 'test_remote_bridge_native.py'),
                ('mobile', 'test_credential_document_lists.py'),
                ('mobile', 'test_native_credential_service.py'),
                ('mobile', 'test_native_transfer_service.py'),
                ('mobile', 'test_home_unlock.py'),
                ('mobile', 'test_connection_packages.py'),
                ('mobile', 'test_remote_service.py'),
            ],
            'text_editor': [('desktop', 'test_editor_resource_picker.py'), ('mobile', 'test_provider_opening.py')],
            'document-services': [('desktop', 'test_document_protection.py'),
                                  ('mobile', 'test_protection_scope.py')],
            'mobile-host': [('mobile', 'test_application_lifecycle.py')],
            'mobile-storage': [('mobile', 'test_storage_location.py')],
            'developer-tools': [('desktop', 'test_regression_runner.py'),
                                ('desktop', 'test_parallel_regressions.py')],
            'build-adapter': [('desktop', 'test_validation_plans.py'), ('desktop', 'test_platform_checks.py'),
                              ('desktop', 'test_platform_entrypoint.py'), ('desktop', 'test_evidence_reuse.py')],
        }
        for owner, tests in required.items():
            with self.subTest(owner=owner):
                selection = selected_tests(ROOT, owner)
                self.assertTrue(set(tests) <= set(selection))
                self.assertEqual(len(selection), len(set(selection)))

    def test_invalid_suite_is_rejected_instead_of_selecting_mobile_tests(self):
        from unittest.mock import patch
        from logistics_build.dev.ownership import selected_tests
        with patch('logistics_build.dev.ownership.owners', return_value={'owner': {'tests': {'typo': ['test_*.py']}}}):
            with self.assertRaisesRegex(ValueError, 'unknown test suite'):
                selected_tests(ROOT, 'owner')


class CompatibilityTests(unittest.TestCase):
    def test_policy_declares_no_compatibility_modules(self):
        import json
        policy = json.loads((ROOT / 'logistics_build/dev/compatibility.json').read_text())
        self.assertEqual(policy['modules'], {})
