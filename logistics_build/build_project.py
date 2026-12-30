"""Logistics adapter for the reusable manager; suites and app policy live here."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import signal
import shutil
import subprocess
import sys
import time
from threading import Event
from uuid import uuid4

try:
    from build_manager import Phase, Plan
    from build_manager.identity import API_VERSION
    if API_VERSION != 1:
        raise ImportError('Unsupported manager adapter API')
except ImportError as error:
    raise RuntimeError('Install the external build-deployment-manager into this project environment '
                       'with python -m pip install --no-deps -e /path/to/build-deployment-manager; '
                       'adapter API 1 is required.') from error
from mobile_build.deployment import manager_settings
from logistics_build.locations import (RUN_WORKSPACES, VERIFICATION, cpython_cache, firebase_cli, go_bin,
                                       release_wheels, snapshot_path)
from logistics_build.build_snapshots import git, identity, materialize
from logistics_build.validation_plans import desktop_checks


class LogisticsProject:
    secret_environment = ('GH_TOKEN', 'GITHUB_TOKEN', 'FIREBASE_TOKEN')
    run_options = {'include_ipad': dict(label='Include iPad independent-window coverage in the sequential local run', default=False)}
    platforms = ('macos', 'linux', 'windows', 'ios', 'android')
    operations = ('Test', 'Build', 'Prepare TestFlight', 'Prepare Firebase', 'Prepare Google Play',
                  'Reviewed TestFlight workflow', 'Reviewed Firebase workflow', 'Reviewed Google Play workflow', 'Release')
    description = 'Select source, platform and execution location; inspect the ordered plan before running.'

    def __init__(self, root, *, results_directory=None):
        self.root = Path(root).resolve()
        descriptor = self.root / 'build-project.json'
        metadata = json.loads(descriptor.read_text()) if descriptor.is_file() else {}
        self.descriptor = metadata
        self.test_suites = metadata.get('test_suites', [])
        self.run_fields = metadata.get('run_fields', [])
        try:
            from build_manager.journeys import for_host
        except ImportError:
            # Keep API-1 single-platform operations usable with the published pin.
            self.journey_capability = None
        else:
            self.journey_capability = for_host(metadata.get('journey'))
        self.mobile = self.root / 'mobile_build'
        self.interpreter = self.root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        self.runner_directory = self.root
        self.private = self.mobile / '.tools/build-manager'
        legacy_results = self.root / metadata.get('results', 'test-results/build-manager')
        self.results_directory = legacy_results
        if results_directory is not None:
            from build_manager.retention import linked
            selected = Path(results_directory)
            if (selected not in (legacy_results, self.root / 'tmp/build-manager/runs',
                                 self.root / 'tmp/test-results/build-manager', self.root / 'test-results/build-manager')
                    or not selected.is_relative_to(self.root) or selected == self.root
                    or '..' in selected.parts
                    or any(linked(path) or (path.exists() and not path.is_dir())
                           for path in (selected, *selected.parents))):
                raise ValueError('Invalid Manager result storage for this checkout.')
            self.results_directory = selected

    def backend_options(self, target, operation='Test'):
        from build_manager.adapter_sdk import backend_options
        return backend_options(self.descriptor, target, operation)

    def operations_for(self, target):
        from build_manager.adapter_sdk import operations_for
        return operations_for(self.descriptor, target)

    def settings_view(self):
        values, sources, resets = manager_settings.settings_with_resets(self.mobile)
        rows = {}
        reserved = {'vm.shared_host', 'vm.shared_guest'}
        guarded = {'testflight.app_id', 'testflight.bundle_id', 'firebase.bundle_id',
                   'google_play.package_name', 'github.token_environment'}
        for name, value in values.items():
            kind = ('bool' if isinstance(value, bool) else
                    'int' if isinstance(value, int) else
                    'directory' if name in {'tools.xcode', 'tools.android_sdk', 'tools.java', 'tools.manager_checkout', 'tools.node_modules', 'vm.shared_host'} else
                    'reference' if name.endswith('reference') or name.startswith('signing.') or name.endswith('_python') or name in {'tools.node', 'tools.chrome'} else 'text')
            rows[name] = dict(value=value, origin=sources[name], kind=kind, read_only=name in guarded or name in reserved or name in {'android.image', 'android.model'})
            if name in resets:
                rows[name]['reset'] = resets[name]
            if name in reserved:
                rows[name]['origin'] += '; legacy reserved field, not used by isolated local backends'
            if name == 'android.avd':
                rows[name]['label'] = 'Existing AVD name (unsupported)'
                rows[name]['origin'] += '; unsupported existing-AVD selection; clear this legacy value'
        rows['config.profile'] = dict(value=str(manager_settings.profile_path(self.mobile)),
            origin='local configuration file', read_only=True, section='Local settings',
            label='Private project settings file',
            description='Save writes project settings here. The manager uses its private application configuration directory; this file is not tracked in the project repository.')
        rows['app.version'] = dict(value=manager_settings.app_version(self.mobile, check_project=False),
                                  origin='tracked pyproject.toml; intentional source edit required', read_only=True)
        config = self.mobile / '.device.json'
        team = json.loads(config.read_text()).get('team_id', 'not configured') if config.exists() else 'not configured'
        rows['signing.team'] = dict(value=team, origin='existing pinned device/signing configuration', read_only=True)
        reference = Path(values['auth.testflight_reference'])
        rows['auth.reference_status'] = dict(value='configured' if reference.is_file() else 'missing',
                                              origin='file availability; connection is verified separately', read_only=True)
        rows['build.uniqueness'] = dict(value='Local reservations are locked. Other machines require provider verification.',
                                       origin='local allocator limitation', read_only=True)
        from mobile_build.deployment.testflight_deploy import next_build
        from mobile_build.deployment.firebase_deploy import next_build as next_android
        rows['build.next_ios'] = dict(value=next_build(self.mobile), origin='preview only; reserved at build start', read_only=True)
        rows['build.next_android'] = dict(value=next_android(self.mobile, self.mobile / '.android-beta'), origin='preview only; reserved at build start', read_only=True)
        from build_manager.providers import settings_rows
        from build_manager.hosts import capabilities
        rows.update(settings_rows(self.platforms))
        for capability in capabilities(self.platforms,hosted=self.platforms):
            rows['host.'+capability['location']+'.'+capability['target']] = dict(
                value={'unconfigured': 'Not configured'}.get(capability['status'], capability['status'].capitalize()),
                origin='explicit host/target capability policy',
                read_only=True,section='Host capabilities',description=capability['reason'],
                label={'macos': 'macOS', 'ios': 'iOS'}.get(capability['target'], capability['target'].capitalize())
                      + (' · this computer' if capability['location'] == 'local' else ' · GitHub-hosted'))
        from mobile_build.deployment.settings_help import describe_settings
        return describe_settings(rows)

    def storage_inventory(self):
        from logistics_build.build_retention import storage_inventory
        return storage_inventory(self.root)

    def enroll_storage(self, kind, location):
        from logistics_build.storage_extras import enroll
        return enroll(self.root, kind, location)

    def delete_storage(self, selections):
        from logistics_build.build_retention import delete_storage
        return delete_storage(self.root, selections)

    def run_defaults(self, *, cancelled=lambda:False):
        rows=self.settings_view()
        defaults = {field['id']:rows[field['id']]['value'] for field in self.run_fields if field['id'] in rows}
        ios = rows['testflight.what_to_test']['value']
        android = rows['firebase.release_notes']['value']
        play = rows['google_play.release_notes']['value']
        defaults['testers.message'] = ios if ios == android == play else ''
        return defaults

    def save_settings(self, values, *, resets=()):
        manager_settings.save(self.mobile, values, resets=resets)

    def set_app_version(self, value):
        from logistics_build.app_version import set_version
        return set_version(self.root, value)

    def make_journey(self, goal, platforms, destinations, **options):
        if self.journey_capability is None:
            raise RuntimeError('Install the reviewed local build-deployment-manager with journey schema 1 to use combined workflows; legacy single-platform operations remain available.')
        from logistics_build.manager_journeys import make_journey
        return make_journey(self, dict(schema=1, goal=goal, platforms=platforms, destinations=destinations), **options)

    def retained_delivery_plan(self, run_directory, destinations, run_overrides=None):
        """Prepare a separately reviewed device delivery from this project's saved run."""
        from logistics_build.retained_devices import make_plan
        return make_plan(self, run_directory, destinations, run_overrides)

    def make_plan(self, operation, target, backend, **options):
        started = time.monotonic()
        from logistics_build.manager_suites import acceptance_phase, selection, with_host_gates, with_suite_projection
        run_overrides = options.pop('run_overrides', None)
        if run_overrides:
            from logistics_build.manager_journeys import capture
            if options.get('_context') is not None:
                raise ValueError('Cannot replace captured settings inside a workflow.')
            options['_context'] = capture(self, options.get('revision', 'working-tree'), run_overrides)
        suite = options.pop('suite', '')
        release_validation = options.pop('_release_validation', False)
        pattern = options.get('pattern', '')
        selection(self.root, suite, operation, target, backend, pattern)
        from logistics_build.build_retention import clean
        try:
            if options.get('_context') is None:
                clean(self.root, apply=True)
        except (OSError, RuntimeError) as error:
            print('Build retention incomplete: ' + str(error), flush=True)

        base_operation = operation
        if operation == 'Reviewed TestFlight workflow':
            base_operation = 'Prepare TestFlight'
        elif operation == 'Reviewed Firebase workflow':
            base_operation = 'Prepare Firebase'
        elif operation == 'Reviewed Google Play workflow':
            base_operation = 'Prepare Google Play'
        plan = self._make_plan(base_operation, target, backend, suite=suite, **options)
        mobile_test = target in {'ios', 'android'} and operation == 'Test'
        if base_operation != operation:
            plan = self._with_reviewed_distribution(plan, operation, target, options)
        elif release_validation:
            if not mobile_test:
                raise ValueError('Release validation applies only to complete mobile tests.')
            host_python = plan.source['effective_settings']['values']['tools.desktop_python']
            plan = with_host_gates(plan, host_python, release=True)
            plan = replace(plan, phases=(*plan.phases, acceptance_phase(plan, target)))
        elif mobile_test and not suite and not pattern and backend != 'GitHub':
            values = plan.source.get('effective_settings', {}).get('values', {})
            plan = with_host_gates(plan, values.get('tools.desktop_python', str(self.interpreter)))

        plan = with_suite_projection(plan, suite, pattern)
        return self._finalize_plan(plan, base_operation, target, started)

    def _with_reviewed_distribution(self, plan, operation, target, options):
        from logistics_build.manager_suites import acceptance_phase, with_host_gates
        validation_options = dict(options)
        if target == 'ios':
            validation_options['include_ipad'] = True  # Required release inventory.
        validation = self._make_plan('Test', target, self.backend_options(target, 'Test')[0], **validation_options)
        if any(validation.source.get(key) != plan.source.get(key)
               for key in ('fingerprint', 'logistics_commit', 'commonUtils_commit')):
            raise ValueError('Native validation and preparation must use the exact same source.')
        values = validation.source.get('effective_settings', {}).get('values', {})
        validation = with_host_gates(validation, values.get('tools.desktop_python', str(self.interpreter)), release=True)
        gate = acceptance_phase(validation, target)
        # Required native/runtime gates and owned cleanup precede signing.
        plan = replace(plan, phases=(*validation.phases, gate,
            *(replace(phase, dependencies=(*phase.dependencies, gate.id)) for phase in plan.phases)))

        preparation = plan.phases[-1]
        report = Path(preparation.artifacts[0])
        receipt = report.with_name(report.stem + '-distribution.json')
        upload = Phase('reviewed-distribution', (preparation.argv[0], '-m', 'logistics_build.distribute_prepared',
            '--report', str(report), '--receipt', str(receipt)), preparation.cwd, timeout=14400,
            dependencies=(preparation.id,), environment=dict(preparation.environment), kind='distribution',
            effect='upload', provider=('testflight' if target == 'ios' else
                                       'google-play' if 'Google Play' in operation else 'firebase'),
            artifacts=(str(receipt),))
        return replace(plan, operation=operation, phases=(*plan.phases, upload))

    def _finalize_plan(self, plan, base_operation, target, started):
        from logistics_build.manager_suites import with_reports, with_structure_gate, with_worker_budget
        from logistics_build.native_prerequisites import with_prerequisites
        from logistics_build.source_layout import adapt_plan
        from logistics_build.storage_extras import with_storage_owner
        from logistics_build.evidence_reuse import with_reuse

        plan = with_structure_gate(plan, str(self.interpreter))
        plan = with_prerequisites(plan, target, self.interpreter)
        plan = with_reports(plan, target)
        plan = with_worker_budget(plan, target)
        snapshot = snapshot_path(self.root, plan.source.get('fingerprint', ''))
        snapshot_locks = (str(snapshot.with_suffix('.lock')),) if (snapshot / '.manager-source.json').is_file() else ()
        plan = declare_resources(plan, target)

        settings_snapshot = plan.source.get('effective_settings')
        values = settings_snapshot['values'] if settings_snapshot else {}
        if settings_snapshot:
            plan = self._with_settings_profile(plan, values)
        if plan.backend == 'GitHub':
            destination = values.get('github.repository', 'declared GitHub repository')
        elif base_operation == 'Prepare TestFlight':
            destination = {'app': values.get('testflight.app_id'), 'group': values.get('testflight.external_group')}
            if internal := values.get('testflight.internal_group', '').strip():
                destination['internal_group'] = internal
        elif base_operation == 'Prepare Firebase':
            destination = {'app': values.get('firebase.app_id'), 'group': values.get('firebase.group')}
        elif base_operation == 'Prepare Google Play':
            destination = {'package': values.get('google_play.package_name'), 'track': values.get('google_play.track')}
        else:
            destination = 'local ' + target + ' workspace'
        plan = replace(plan, resource_locks=(*plan.resource_locks, *snapshot_locks), source=dict(
            plan.source, destination=destination, plan_preparation_seconds=time.monotonic() - started))

        # Capture receipts from the actual selected-source command, then resolve
        # the newly added probe through that same historical layout.
        plan = adapt_plan(plan)
        plan = with_reuse(plan)
        return with_storage_owner(adapt_plan(plan), self.root)

    def _with_settings_profile(self, plan, values):
        from build_manager.profiles import save_profile
        profile = Path(plan.workspace) / 'settings' / (uuid4().hex + '.json')
        save_profile(profile, values, allowed=manager_settings.defaults(self.mobile))
        phases = tuple(replace(phase, environment=dict(phase.environment,
            LOGISTICS_MANAGER_PROFILE=str(profile), LOGISTICS_MANAGER_ACCOUNT_DEFAULTS='{}')) for phase in plan.phases)
        secrets = plan.secret_environment
        github_reference = values.get('auth.github_reference', '')
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', github_reference):
            secrets = tuple(dict.fromkeys((*secrets, github_reference)))
        return replace(plan, phases=phases, secret_environment=secrets)

    def _make_plan(self, operation, target, backend, *, revision='working-tree', pattern='', build_override='', include_ipad=False, release_tag='', suite='', _context=None):
        if operation not in self.operations or target not in self.platforms or backend not in self.backend_options(target, operation):
            raise ValueError('Unsupported operation/platform/backend selection.')
        if pattern and (not pattern.endswith('.py') or '/' in pattern or '\\' in pattern):
            raise ValueError('Use a focused test filename/glob, not a path or command.')
        if _context is None:
            source = identity(self.root, revision)
            source.update(host=platform.platform(), architecture=platform.machine())
            source['app_version'] = manager_settings.app_version(self.mobile,
                revision=None if revision == 'working-tree' else source['logistics_commit'])
            options, origins = manager_settings.settings(self.mobile)
            source['effective_settings'] = dict(values=options, origins=origins)
        else:
            from logistics_build.manager_journeys import PlanningContext
            if not isinstance(_context, PlanningContext):
                raise ValueError('Invalid internal planning context.')
            source = _context.source(self, revision)
            options = dict(source['effective_settings']['values'])
            origins = dict(source['effective_settings']['origins'])
        workspace = self.root / RUN_WORKSPACES / target
        if operation == 'Release':
            from logistics_build.build_snapshots import require_committed_source
            require_committed_source(source, operation)
        if backend == 'GitHub':
            return self.github_plan(operation, target, source, workspace, options, revision, release_tag)
        if operation == 'Release':
            raise ValueError('Choose GitHub for a release; tests do not publish automatically.')
        if target in ('linux', 'windows') and backend == 'Local Parallels VM':
            return self.local_vm_plan(operation, target, source, workspace, options, pattern)
        if target in ('macos','linux','windows'):
            expected_system={'macos':'Darwin','linux':'Linux','windows':'Windows'}[target]
            from build_manager.local import inspect_python
            source['toolchain'] = inspect_python(options['tools.desktop_python'], ('Pillow', 'PySide6', 'pyzipper', 'yt-dlp'))
            if source['toolchain']['python'].split()[0] != options['testing.python_version']:
                raise ValueError('Selected desktop Python differs from the shared test environment profile.')
            if source['toolchain']['system'] != expected_system:
                raise ValueError('The selected interpreter does not run on the requested native host; no fallback was selected.')
        snapshot = snapshot_path(self.root, source['fingerprint'])
        materialize(self.root, snapshot, revision, expected=source)
        env = dict(PYTHONPATH=os.pathsep.join((str(snapshot), str(snapshot / 'Python'))),
                   QT_QPA_PLATFORM='offscreen', PYTHONUNBUFFERED='1',
                   LOGISTICS_MANAGER_ACCOUNT_DEFAULTS=os.environ.get('LOGISTICS_MANAGER_ACCOUNT_DEFAULTS', '{}'))
        from logistics_build.browser_tooling import environment as browser_environment
        env.update(browser_environment(options, root=snapshot))
        python = options['tools.desktop_python']
        if target in ('macos','linux','windows'):
            if platform.system() != expected_system:
                raise ValueError('Requested native target is unsupported on this host; no fallback was selected.')
            if operation != 'Test':
                raise ValueError('Desktop Build is not implemented by the existing source-package workflow; select Test or GitHub release.')
            commands = [('focused', ['dev.py', 'test', 'desktop', pattern, '--python', python], 600)] if pattern else desktop_checks(expected_system, workspace / 'reports', snapshot)
            if suite in {'portable.contracts', 'desktop.ui'}:
                directory = 'Python/tests/tooling' if suite == 'portable.contracts' else 'Python/tests/desktop_shell'
                commands = [(suite, ['Python/tests/run_regressions.py', directory, '--isolate-modules',
                                     '--pattern', pattern or 'test*.py'], 900)]
            if not pattern and not suite:
                commands += [('release-tooling', ['-m', 'unittest', 'discover', '-s', '.github/scripts', '-p', 'test_*.py'], 300)]
            env['LOGISTICS_REQUIRE_LOCALCRYPT_TESTS'] = '1'
            prerequisites = Phase('environment', (python, '-m', 'logistics_build.local_desktop'), str(snapshot),
                                  timeout=180, environment=env, kind='setup')
            from build_manager.test_manifest import discover as discover_tests
            test_dependencies = {row['id']: tuple(row['after']) for row in discover_tests(snapshot, 'desktop')} if not pattern and not suite else {}
            from logistics_build.validation_plans import POOLED_SUITE
            if any(name == POOLED_SUITE for name, _, _ in commands):
                test_dependencies[POOLED_SUITE] = test_dependencies.get('logistics', ())
            smoke_ids = tuple(name for name, _, _ in commands if name.endswith('.smoke'))
            for name, _, _ in commands:
                if name.endswith('.smoke'):
                    original = name.removesuffix('.smoke')
                    test_dependencies[name] = tuple(d + '.smoke' for d in test_dependencies.get(original, ()) if d + '.smoke' in smoke_ids)
                elif name != 'test-structure':
                    test_dependencies[name] = tuple(dict.fromkeys((*test_dependencies.get(name, ()), *smoke_ids)))
            phases = (prerequisites,) + tuple(Phase(name, (python, *arguments), str(snapshot), timeout=timeout,
                                 environment=env, dependencies=('environment', *test_dependencies.get(name, ())),
                                 kind='setup' if name == 'test-structure' else 'test') for name, arguments, timeout in commands)
            return Plan('Logistics', operation, source, phases, str(workspace), backend=backend)
        if operation == 'Test' and target == 'ios' and suite == 'ios.runtime':
            return self.ios_simulator_plan(source, snapshot, workspace, options, env, pattern, False, runtime_only=True)
        if operation == 'Test' and target == 'ios' and suite in {'ios.video-pip', 'ios.video-pip-baseline'}:
            from logistics_build.video_pip_validation import plan
            return plan(self, source, snapshot, workspace, options, env, baseline=suite.endswith('-baseline'))
        if operation == 'Test' and suite in {'ios.incoming', 'android.incoming'}:
            from logistics_build.incoming_acceptance import plan
            return plan(self, target, source, snapshot, workspace, options, env)
        return self.mobile_plan(operation, target, source, snapshot, workspace, options, env,
                                pattern, build_override, include_ipad)

    def github_plan(self, operation, target, source, workspace, options, revision, release_tag):
        if revision == 'working-tree' and source['dirty']:
            raise ValueError('GitHub cannot run uncommitted source. Select an explicitly published revision.')
        if operation == 'Release':
            if not release_tag:
                from logistics_build.release_naming import suggest_tag, source_version
                release_tag = suggest_tag(self.root, source_version(self.root, source['logistics_commit']))
            if not re.fullmatch(r'v\d+\.\d+\.\d+-(?:alpha\.\d+|beta\.\d+|main\.\d+)', release_tag):
                raise ValueError('Choose an explicit release channel/tag, separate from app version and mobile build numbers.')
            command = (str(self.interpreter), '-m', 'logistics_build.build_project', 'release', '--tag', release_tag,
                       '--commit', source['logistics_commit'], '--root', str(self.root))
            validation = source.get('run_overrides', {}).get('testing.github_validation', 'on')
            if validation not in {'on', 'off'}:
                raise ValueError('Choose On or Off for GitHub release validation.')
            if validation == 'off':
                command += ('--skip-hosted-validation',)
            owner = uuid4().hex
            command += ('--operation-receipt', str(workspace / 'remote' / ('release-' + owner + '.json')),
                        '--publication-owner', owner)
            if re.fullmatch(r'[0-9a-f]{40}', revision):
                command += ('--published-commit',)
            if source.get('run_overrides', {}).get('testing.reuse_verified_results') == 'off':
                command += ('--no-test-reuse',)
            return Plan('Logistics', operation, dict(source, release_tag=release_tag, github_validation=validation),
                        (Phase('release-source-and-gates', command, str(self.root), timeout=14400,
                               kind='publication', effect='publish', provider='github'),),
                        str(workspace), backend='GitHub', effect='publish')
        if operation not in ('Test', 'Build'):
            raise ValueError('Tester preparation uses the local verified signing/build tools, not a generic hosted dispatch.')
        ref = git(self.root, 'branch', '--show-current') if revision in ('working-tree', 'HEAD') else revision
        if not ref:
            raise ValueError('Choose a published branch or tag for hosted validation.')
        selected = [('native', 'mobile-build.yml'), ('runtime', 'mobile-runtime.yml')] if target in ('ios', 'android') else [('desktop-matrix', 'archive-platform-checks.yml')]
        source['hosted_coverage'] = target
        phases = []
        for name, workflow in selected:
            receipt = workspace / 'remote' / (uuid4().hex + '.json')
            command = (str(self.interpreter), '-m', 'logistics_build.build_project', 'github-dispatch', '--operation-receipt', str(receipt), '--platform', target,
                       '--workflow', workflow, '--ref', ref, '--commit', source['logistics_commit'], '--root', str(self.root))
            if source.get('run_overrides', {}).get('testing.reuse_verified_results') == 'off':
                command += ('--no-test-reuse',)
            dispatch_id = 'github-' + name
            phases.append(Phase(dispatch_id, command, str(self.root), timeout=600,
                                artifacts=(str(receipt),), effect='dispatch', kind='validation-dispatch'))
            observe = (*command[:3], 'github-observe', *command[4:])
            observation = receipt.with_name(receipt.stem + '-observation.json')
            observe += ('--observation-receipt', str(observation))
            phases.append(Phase(dispatch_id + '-result', observe, str(self.root), timeout=14400,
                                dependencies=(dispatch_id,), artifacts=(str(observation),),
                                effect='test', kind='test'))
        return Plan('Logistics', operation, source, tuple(phases),
                    str(workspace), backend='GitHub', effect='dispatch')

    def local_manager_test_arguments(self, source):
        if source.get('run_overrides', {}).get('testing.manager_source') != 'working-tree-local':
            return ()
        checkout = os.environ.get('LOGISTICS_MANAGER_CHECKOUT', '')
        if not checkout:
            raise ValueError('Local manager validation requires the owning CLI checkout identity.')
        from build_manager.dependency_sources import local_test_identity
        from logistics_build.guest_manager import dependency_pin
        capture = local_test_identity(checkout, dependency_pin(self.root))
        source['manager_local_test_capture'] = {key: value for key, value in capture.items() if key != 'files'}
        return ('--manager-checkout', checkout, '--manager-working-tree', capture['fingerprint'])

    def local_vm_plan(self, operation, target, source, workspace, options, pattern):
        if target == 'windows':
            return self.windows_vm_plan(operation, source, workspace, options, pattern)
        if operation != 'Test':
            raise ValueError('This Linux backend accepts Test plans; no Build operation is implied.')
        from build_manager.parallels import Parallels
        client = Parallels()
        if options['vm.fedora_mode'] not in ('guest', 'container-on-ubuntu'):
            raise ValueError('Choose an explicit supported Fedora backend mode.')
        selector = options['vm.fedora_container_host'] if options['vm.fedora_mode'] == 'container-on-ubuntu' else options['vm.fedora']
        if not selector:
            raise ValueError('No Fedora test machine is configured. Open Manager settings → Test machines to add or recover the dedicated Linux machine, then reopen Project settings and Save. Container mode requires its own explicit host.')
        guest = client.selected(selector)  # Existing read-only inventory; no VM start.
        snapshot = snapshot_path(self.root, source['fingerprint'])
        materialize(self.root, snapshot, source['selection'], expected=source)
        from logistics_build.guest_source_readiness import ensure
        source['guest_source_readiness'] = ensure(self.root, snapshot, options['tools.manager_checkout'], source)
        local_manager = self.local_manager_test_arguments(source)
        results = workspace / ('fedora-' + uuid4().hex)
        command = (str(self.interpreter), '-m', 'logistics_build.vm_backend', '--vm', guest['uuid'],
            '--snapshot', str(snapshot), '--results', str(results), '--distribution', 'fedora',
            '--source-identity', json.dumps(source))
        if options['vm.fedora_mode'] == 'container-on-ubuntu':
            command += ('--container-image', 'localhost/logistics-fedora-tests:43')
        if local_manager:
            command += local_manager
        elif options['tools.manager_checkout']:
            command += ('--manager-checkout', options['tools.manager_checkout'])
        if options['vm.shutdown_after_run']:
            command += ('--shutdown',)
        if pattern:
            command += ('--pattern', pattern)
        phases = (Phase('fedora', command, str(snapshot), timeout=5400, stop_grace=240,
                        artifacts=(str(results / 'result.json'),),
                        resources={'host.parallels-vm:' + guest['uuid'].strip('{}').lower(): 1}),)
        source['selected_guests'] = [{'distribution': 'fedora', 'name': guest['name'],
                                      'uuid': guest['uuid'], 'initial_state': guest['status']}]
        source['linux_coverage'] = 'fedora'
        source['fedora_mode'] = options['vm.fedora_mode']
        source['focused_pattern'] = pattern
        return Plan('Logistics', 'Local Linux tests (Fedora)', source, tuple(phases), str(workspace),
                    backend='Local Parallels VM')

    def windows_vm_plan(self, operation, source, workspace, options, pattern):
        if operation != 'Test':
            raise ValueError('Windows guest supports Test plans; no Build operation is implied.')
        from build_manager.parallels import Parallels
        if not options['vm.windows']:
            raise ValueError('No Windows test machine is configured. Open Manager settings → Test machines to add or recover the dedicated Windows machine, then reopen Project settings and Save.')
        guest = Parallels().selected(options['vm.windows'])  # Read-only inventory.
        snapshot = snapshot_path(self.root, source['fingerprint'])
        materialize(self.root, snapshot, source['selection'], expected=source)
        from logistics_build.guest_source_readiness import ensure
        source['guest_source_readiness'] = ensure(self.root, snapshot, options['tools.manager_checkout'], source)
        local_manager = self.local_manager_test_arguments(source)
        results = workspace / ('windows-' + uuid4().hex)
        from logistics_build.environment_matrix import load, windows_python, windows_webengine
        architecture = options.get('vm.windows_python_architecture', 'x86_64')
        version = windows_python(load(snapshot), architecture, options.get('vm.windows_python_version', ''))
        source['windows_python'] = dict(architecture=architecture, version=version)
        if architecture == 'arm64':
            webengine = windows_webengine(options.get('vm.windows_webengine_wheel', ''),
                                         options.get('vm.windows_webengine_sha256', ''))
            if webengine:
                source['windows_python']['webengine'] = webengine
        command = (str(self.interpreter), '-m', 'logistics_build.windows_backend', '--vm', guest['uuid'],
                   '--snapshot', str(snapshot), '--results', str(results), '--source-identity', json.dumps(source),
                   '--python-architecture', architecture, '--python-version', version)
        if local_manager:
            command += local_manager
        elif options['tools.manager_checkout']:
            command += ('--manager-checkout', options['tools.manager_checkout'])
        prepared = options['vm.windows_prepared_reference']
        if prepared:
            command += ('--prepared', prepared)
        if pattern:
            command += ('--pattern', pattern)
        if options['vm.shutdown_after_run']:
            command += ('--shutdown',)
        source.update(selected_guest=guest, focused_pattern=pattern)
        return Plan('Logistics', 'Focused Windows contracts' if pattern else 'Complete local Windows tests', source,
                    (Phase('windows', command, str(snapshot), timeout=7200, stop_grace=240,
                           artifacts=(str(results / 'result.json'),),
                           resources={'host.parallels-vm:' + guest['uuid'].strip('{}').lower(): 1}),),
                    str(workspace), backend='Local Parallels VM')

    def android_emulator_plan(self, operation, source, snapshot, workspace, options, env, pattern):
        from build_manager.hosts import android_abi, android_acceleration
        abi=android_abi()
        if operation=='Test' and (platform.system()!='Darwin' or abi!='arm64-v8a'):
            raise ValueError('Logistics CPython Android runtime suite currently requires macOS ARM; the generic transport is portable but this project compiler is unavailable on this host.')
        if pattern:
            raise ValueError('Native/runtime Android acceptance uses the complete declared suites, not host filename filters.')
        if options['android.avd']:
            raise ValueError('Existing AVD state is preserved. Configure the disposable image/model instead of an existing AVD name.')
        from build_manager.android_emulators import AndroidEmulator
        from logistics_build.environment_matrix import load as load_environments, android_image
        environments = load_environments(snapshot)
        options = dict(options, **{'android.image': android_image(environments), 'android.model': environments['android_model']})
        sdk = Path(options['tools.android_sdk'])
        java = Path(options['tools.java'])
        if not options['tools.android_sdk'] or not options['tools.java'] or not (java/'bin/java').is_file():
            raise ValueError('Configure an explicit complete Android SDK and Java17 JDK in Settings.')
        env = dict(env, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk), JAVA_HOME=str(java),
                   PATH=str(go_bin())+os.pathsep+env.get('PATH',os.environ.get('PATH','')),
                   PIP_FIND_LINKS=str(release_wheels()), GRADLE_OPTS='-Dorg.gradle.daemon=false')
        if options['tools.xcode']:
            env['DEVELOPER_DIR'] = options['tools.xcode']
        run_id = 'emulator-' + uuid4().hex
        device = workspace / run_id / 'device'
        run = self.root / 'tmp/evidence' / run_id if operation == 'Test' else device.parent
        python = options['tools.mobile_python']
        base = (python,'-m','logistics_build.android_backend')
        common = ('--root',str(snapshot),'--workspace',str(device))
        apk = run/'validated-test.apk'
        phases = [Phase('android-build',(*base,'build',*common,'--result',str(run/'build.json')),str(snapshot),
                        timeout=3600,environment=env,kind='build',artifacts=(str(run/'build.json'),str(apk)))]
        source = dict(source, sdk=str(sdk),java=str(java),abi=abi,image=options['android.image'],
                      device_lifecycle='owned disposable accelerated ARM AVD; preserve physical and existing emulator data')
        if operation=='Test':
            source['acceleration'] = AndroidEmulator(sdk,device,environment=env).inspect(options['android.image'], acceleration=android_acceleration())
            pin = json.loads((self.root/'logistics_build/mobile_runtime_tools.json').read_text())['cpython']
            cache = cpython_cache(pin['revision'])
            phases += [Phase('android-runtime-tools',(python,'-m','logistics_build.mobile_runtime','prepare','--cache',str(cache),
                                '--result',str(run/'runtime-prepared.json')),str(snapshot),timeout=5400,environment=env,kind='setup',
                                artifacts=(str(run/'runtime-prepared.json'),)),
                       Phase('android-ready',(*base,'ready',*common,'--image',options['android.image'],'--model',options['android.model'],
                                '--result',str(run/'ready.json')),str(snapshot),timeout=360,environment=env,kind='setup',
                                dependencies=('android-build','android-runtime-tools'),artifacts=(str(run/'ready.json'),))]
            for action in ('native','runtime'):
                report = run/(action+'.json')
                phase_env = dict(env, LOGISTICS_STORAGE_OWNER_ROOT=str(self.root)) if action == 'runtime' else env
                phases.append(Phase('android-'+action,(*base,action,*common,'--runtime-cache',str(cache),'--result',str(report)),
                    str(snapshot),timeout=2500 if action=='native' else 1900,environment=phase_env,dependencies=('android-ready',),
                    artifacts=(str(report),),artifact_types={str(report): 'json'}))
            phases.append(Phase('android-cleanup',(*base,'cleanup',*common),str(snapshot),timeout=180,environment=env,always=True,kind='cleanup'))
        return Plan('Logistics','Complete Android native and runtime validation' if operation=='Test' else 'Build native Android test APK; no install',
                    source,tuple(phases),str(workspace),backend=self.backend_options('android',operation)[0],effect='test' if operation=='Test' else 'build')

    def ios_simulator_plan(self, source, snapshot, workspace, options, env, pattern, include_ipad, *, runtime_only=False):
        if sys.platform != 'darwin':
            raise ValueError('Local iOS simulator validation requires macOS.')
        if pattern:
            raise ValueError('Native iOS acceptance runs the canonical complete native plan; filename filters apply to host contracts.')
        from build_manager.apple_simulators import AppleSimulators
        from mobile_build.validation.native_suite.ios_simulators import select_ios_device
        env = dict(env)
        from logistics_build.environment_matrix import load as load_environments, runtime_id
        environments = load_environments(snapshot)
        if options['tools.xcode']:
            env['DEVELOPER_DIR'] = options['tools.xcode']
        env.update(PATH=str(go_bin())+os.pathsep+env.get('PATH',os.environ.get('PATH','')),
                   PIP_FIND_LINKS=str(release_wheels()))
        client = AppleSimulators(env)
        from mobile_build.select_ios_sdk import choose
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'], env=env, text=True, timeout=30).strip()
        choose([(env.get('DEVELOPER_DIR', 'selected Xcode'), sdk)], environments['ios_sdk'])
        inventory = client.devices()['devices']
        selected = []
        kinds = ('iphone',) if runtime_only else ('iphone', 'duo', 'ipad') if include_ipad else ('iphone', 'duo')
        for kind in kinds:
            configured = options['ios.'+kind]
            rows = [(runtime, row) for runtime, devices in inventory.items() if runtime == runtime_id(environments, kind) for row in devices
                    if row.get('isAvailable') and (not configured or configured in (row['udid'], row['name']))]
            candidate = select_ios_device({'devices': {runtime: [row for rt,row in rows if rt == runtime] for runtime,_ in rows}}, ipad=kind=='ipad', duo=kind=='duo')
            matches = [(runtime,row) for runtime,row in rows if row['udid']==candidate]
            runtime, row = matches[0]
            model = row.get('deviceTypeIdentifier')
            if not model:
                raise ValueError('Selected simulator lacks an explicit device model.')
            selected.append(dict(kind=kind, model=model, runtime=runtime, template=row['udid']))
        source = dict(source, simulator_toolchain=client.toolchain(), simulator_sequence=selected, device_lifecycle='create owned disposable simulator; delete after evidence')
        run_id = 'simulators-' + uuid4().hex
        run = self.root / 'tmp/evidence' / run_id
        leases = workspace / run_id
        python = options['tools.mobile_python']
        base = (python, '-m', 'logistics_build.ios_backend')
        build_report = run/'build.json'
        phases = [Phase('ios-build', (*base,'build','--root',str(snapshot),'--result',str(build_report)), str(snapshot),
                        timeout=3600, environment=env, kind='build', artifacts=(str(build_report),))]
        previous_cleanup = None
        for row in selected:
            kind = row['kind']
            report = run/kind/'result.json'
            lease = leases / (kind + '-lease.json')
            phases.append(Phase(kind, (*base,'test','--root',str(snapshot),'--kind',kind,'--model',row['model'],
                          '--runtime',row['runtime'],'--lease',str(lease),'--result',str(report)), str(snapshot),
                          timeout=2700, environment=env, dependencies=('ios-build', *((previous_cleanup,) if previous_cleanup else ())),
                          artifacts=(str(report),), artifact_types={str(report): 'json'}))
            phases.append(Phase(kind+'-cleanup', (*base,'cleanup','--root',str(snapshot),'--lease',str(lease)), str(snapshot),
                          timeout=180, environment=env, always=True, kind='cleanup', dependencies=(kind,)))
            previous_cleanup = kind+'-cleanup'
        pin = json.loads((self.root / 'logistics_build/mobile_runtime_tools.json').read_text())['cpython']
        cache = cpython_cache(pin['revision'], ios=True)
        core = (python, '-m', 'logistics_build.ios_runtime')
        lease = leases / 'runtime-lease.json'
        report = run / 'runtime' / 'result.json'
        phases.extend([
            Phase('ios-runtime-tools', (*core, 'prepare', '--cache', str(cache), '--result', str(run / 'runtime-prepared.json')),
                  str(snapshot), timeout=5400, environment=env, kind='setup', artifacts=(str(run / 'runtime-prepared.json'),)),
            Phase('ios-runtime', (*core, 'test', '--root', str(snapshot), '--cache', str(cache), '--model', selected[0]['model'],
                  '--runtime', selected[0]['runtime'], '--lease', str(lease), '--result', str(report)), str(snapshot), timeout=1500,
                  environment=env, dependencies=('ios-runtime-tools', previous_cleanup), artifacts=(str(report), str(report.with_suffix('.log')), str(report.with_suffix('.raw.log')))),
            Phase('ios-runtime-cleanup', (*core, 'cleanup', '--lease', str(lease)), str(snapshot), timeout=180,
                  environment=env, always=True, kind='cleanup', dependencies=('ios-runtime',))])
        source = dict(source, ios_core_runtime=dict(revision=pin['revision'], version=pin['version'],
                      architecture='arm64', lifecycle='owned disposable simulator; adapted clone preserves pinned interpreter and core inventory'))
        return Plan('Logistics', 'Complete iOS native and runtime validation', source, tuple(phases), str(workspace),
                    backend='This Mac — iOS Simulators')

    def mobile_plan(self, operation, target, source, snapshot, workspace, options, env, pattern, build_override, include_ipad):
        if operation in ('Test','Build') and target == 'android':
            return self.android_emulator_plan(operation, source, snapshot, workspace, options, env, pattern)
        if operation == 'Build' and target == 'ios':
            if sys.platform != 'darwin':
                raise ValueError('Local iOS development builds require macOS.')
            if pattern:
                raise ValueError('A development build does not select test filenames.')
            env = dict(env, PATH=str(go_bin())+os.pathsep+env.get('PATH',os.environ.get('PATH','')),
                       PIP_FIND_LINKS=str(release_wheels()))
            if options['tools.xcode']:
                env['DEVELOPER_DIR'] = options['tools.xcode']
            report = workspace / ('build-' + uuid4().hex) / 'build.json'
            workspace_args = ()
            # Historical snapshots execute their original runner and CLI.
            if (snapshot / 'logistics_build/ios_simulator_workspace.py').is_file():
                from build_manager.profiles import save_json
                from build_manager.retention import linked
                from logistics_build.device_workspace_paths import DEVICE_WORKSPACES
                from logistics_build.ios_simulator_workspace import recipe_binding
                workspace = self.root / DEVICE_WORKSPACES / 'ios' / uuid4().hex
                if any(linked(part) for part in (workspace, *workspace.parents)):
                    raise ValueError('Simulator build requires an unlinked workspace.')
                workspace.mkdir(parents=True)
                save_json(workspace / 'recipe.json', recipe_binding(snapshot, workspace))
                report = workspace / 'build.json'
                workspace_args = ('--workspace', str(workspace))
            phase = Phase('ios-build', (options['tools.mobile_python'], '-m', 'logistics_build.ios_backend', 'build',
                '--root', str(snapshot), '--result', str(report), *workspace_args), str(snapshot), timeout=3600,
                environment=env, kind='build', artifacts=(str(report),))
            return Plan('Logistics', 'Build native iOS development app; no install', source,
                        (phase,), str(workspace), backend='This Mac', effect='build')
        if operation == 'Test' and target == 'ios':
            return self.ios_simulator_plan(source, snapshot, workspace, options, env, pattern, include_ipad)
        if operation in ('Prepare TestFlight', 'Prepare Firebase', 'Prepare Google Play'):
            expected = 'ios' if operation == 'Prepare TestFlight' else 'android'
            if target != expected:
                raise ValueError('Choose ' + expected + ' for ' + operation + '.')
            if build_override and not build_override.isdigit():
                raise ValueError('Mobile build override must be numeric.')
            # Link existing protected inputs, never copy keys into source or a
            # profile. Generated builds remain in this source snapshot.
            from logistics_build.build_snapshots import PRIVATE_RUNTIME_NAMES
            for name in PRIVATE_RUNTIME_NAMES:
                canonical = self.mobile / name
                destination = snapshot / 'mobile_build' / name
                if canonical.exists() and not destination.exists():
                    destination.symlink_to(canonical, target_is_directory=canonical.is_dir())
            env.update(LOGISTICS_MANAGER_PROFILE=str(manager_settings.profile_path(self.mobile)),
                       LOGISTICS_BUILD_HISTORY=str(self.mobile / 'build'))
            artifact = workspace / 'prepared-artifacts' / (uuid4().hex + '.json')
            env['LOGISTICS_MANAGER_ARTIFACT_REPORT'] = str(artifact)
            if options['tools.xcode']:
                env['DEVELOPER_DIR'] = options['tools.xcode']
            if options['tools.android_sdk']:
                env.update(ANDROID_HOME=options['tools.android_sdk'], ANDROID_SDK_ROOT=options['tools.android_sdk'])
            if options['tools.java']:
                env['JAVA_HOME'] = options['tools.java']
            env['PATH'] = str(go_bin()) + os.pathsep + env.get('PATH', os.environ.get('PATH', ''))
            env['PIP_FIND_LINKS'] = str(release_wheels())
            module = ('testflight_deploy' if target == 'ios' else
                      'play_deploy' if operation == 'Prepare Google Play' else 'firebase_deploy')
            if operation == 'Prepare Google Play' and os.environ.get('LOGISTICS_MANAGER_CHECKOUT'):
                # Until the pinned manager includes the Play client, sign and upload with the running manager's.
                from logistics_build.tooling_bootstrap import manager_source
                env['BUILD_MANAGER_PYTHONPATH'] = str(manager_source(os.environ['LOGISTICS_MANAGER_CHECKOUT']))
            arguments = ['--prepare-only'] if target == 'ios' else ['--build-only']
            if build_override:
                arguments += ['--build-number' if target == 'ios' else '--version-code', build_override]
            if target == 'ios':
                state = artifact.with_name(artifact.stem + '-archive.json')
                archive_args = [arg for arg in arguments if arg != '--prepare-only']
                from logistics_build.manager_devices import APPLE_SIGNING, SIGNING_SETTING, apple_signing
                signing = apple_signing()
                archive_env, export_env = dict(env), dict(env)
                if signing is not None:
                    if signing.get('problems'):
                        raise ValueError('Apple signing (' + SIGNING_SETTING + '): ' + ' '.join(signing['problems']))
                    # The Manager's App Store signing: its team, and each bundle's installed App Store
                    # profile through the signing helper. The archive needs no App Store Connect key;
                    # the export, and the upload and TestFlight steps that copy its environment, use the
                    # Manager's key.
                    archive_args += ['--team', signing['team']]
                    archive_env[APPLE_SIGNING] = json.dumps(
                        {key: value for key, value in signing.items() if key != 'xcodebuild_authentication'})
                    export_env[APPLE_SIGNING] = json.dumps(signing)
                command = (options['tools.mobile_python'], '-m', 'logistics_build.manager_packages')
                archive = Phase('build-release-archive', (*command, 'archive', '--state', str(state), *archive_args),
                    str(snapshot), timeout=14400, environment=archive_env, kind='build', effect='build',
                    artifacts=(str(state),), label='Build iOS Release archive',
                    description='Shared compiled archive · device exports use separate provisioning')
                export = Phase('prepare-verified-artifact', (*command, 'export-testflight', '--state', str(state)),
                    str(snapshot), timeout=14400, dependencies=(archive.id,), environment=export_env,
                    kind='build', effect='build', artifacts=(str(artifact),), label='Export & sign for TestFlight',
                    description='App Store distribution package · no upload')
                return Plan('Logistics', operation, source, (archive, export), str(workspace), backend='This Mac', effect='build')
            label, description = (('Build & sign Android release bundle', 'Upload-key signed AAB for Google Play testing')
                                  if module == 'play_deploy' else
                                  ('Build & sign Android Release APK', 'One signed APK can serve Firebase and selected Release devices'))
            phase = Phase('prepare-verified-artifact', (options['tools.mobile_python'], '-m',
                'mobile_build.deployment.' + module, *arguments), str(snapshot), timeout=14400,
                environment=env, kind='build', artifacts=(str(artifact),), label=label, description=description)
            return Plan('Logistics', operation, source, (phase,), str(workspace), backend='This Mac', effect='build')
        raise ValueError('Local mobile backend is not installed yet; no hosted fallback or passing result is implied.')

    def verification_plan(self):
        source = identity(self.root)
        from build_manager.profiles import save_profile
        values, origins = manager_settings.settings(self.mobile)
        reference = self.root / VERIFICATION / 'settings' / (uuid4().hex + '.json')
        save_profile(reference, values, allowed=manager_settings.defaults(self.mobile))
        source['effective_settings'] = dict(values=values, origins=origins)
        environment = dict(LOGISTICS_MANAGER_PROFILE=str(reference), LOGISTICS_MANAGER_ACCOUNT_DEFAULTS='{}')
        command = (str(self.interpreter), '-m', 'logistics_build.build_project', 'verify', '--root', str(self.root))
        return Plan('Logistics', 'Read-only connection verification', source,
                    (Phase('verify-settings', command, str(self.root), timeout=120, kind='inspect', environment=environment),),
                    str(self.root / VERIFICATION), effect='inspect')


def declare_resources(plan, target):
    """Project policy: lock actual shared build/cache/signing resources per step."""
    from dataclasses import replace
    from logistics_build.validation_plans import POOLED_SUITE
    if plan.backend == 'GitHub':
        return plan
    phases=[]
    for phase in plan.phases:
        requirements=dict(phase.resources)
        if phase.kind=='build' or phase.id in {'android-runtime-tools','ios-runtime-tools'}:
            requirements.update({'host.mobile-build':1,'project.workspace:'+phase.cwd:1})
        if phase.id in {'android-runtime-tools', 'ios-runtime-tools', 'android-runtime', 'ios-runtime'}:
            # Both platforms acquire the same project-owned mobile-runtime.lock.
            requirements['project.mobile-runtime:' + str(Path(plan.workspace).parent)] = 1
        if phase.id.startswith('android-'):
            if phase.id in {'android-native','android-runtime','android-ready','android-cleanup'}:
                requirements['android.device-workspace:'+plan.workspace]=1
            else:
                requirements['android.sdk-cache']=1
        if phase.id in {'logistics', POOLED_SUITE} and any(p.id == POOLED_SUITE for p in plan.phases):
            # Exclusive files never ran beside pooled ones. Take turns without a
            # dependency, so a failure in one step still lets the other report.
            requirements['project.desktop-suite:' + phase.cwd] = 1
        if phase.id in {'prepare-verified-artifact', 'build-release-archive'}:requirements['host.signing-keychain']=1
        if phase.effect in {'upload','publish'}:
            requirements['provider.destination:'+phase.provider+':'+plan.project]=1
        phases.append(replace(phase,resources=requirements,stop_grace=5 if target in {'ios','android'} else phase.stop_grace))
    return replace(plan,phases=tuple(phases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('verify', 'github', 'github-dispatch', 'github-observe', 'release'))
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--platform', choices=LogisticsProject.platforms)
    parser.add_argument('--ref')
    parser.add_argument('--commit')
    parser.add_argument('--operation-receipt', type=Path)
    parser.add_argument('--publication-owner')
    parser.add_argument('--observation-receipt', type=Path)
    parser.add_argument('--workflow')
    parser.add_argument('--tag')
    parser.add_argument('--test-evidence-request', type=Path)
    parser.add_argument('--test-evidence-sha256')
    parser.add_argument('--no-test-reuse', action='store_true')
    parser.add_argument('--skip-hosted-validation', action='store_true',
                        help='Explicit reviewed GitHub source-publication bypass; local workflow gates remain unchanged.')
    parser.add_argument('--local-validation', action='append', default=[],
                        choices=('macos', 'linux', 'windows', 'ios', 'android'),
                        help='Exact-source local tests required by the owning release journey.')
    parser.add_argument('--published-commit', action='store_true',
                        help='Tag an exact commit already published on GitHub without pushing development branches.')
    args = parser.parse_args()
    if args.command == 'verify':
        values, sources = manager_settings.settings(args.root / 'mobile_build')
        print(json.dumps(dict(status='configuration valid', effective_sources=sources,
                              checked_at=datetime.now(timezone.utc).isoformat())))
        # Providers are verified separately, so a missing authentication method
        # cannot be mislabeled as verified signing or a successful upload.
        from mobile_build.deployment.testflight_external import Client, credentials, settings, targets
        targets(Client(credentials()), settings())
        from mobile_build.deployment.firebase_deploy import preflight
        firebase = firebase_cli()
        cli = str(firebase) if firebase.is_file() else shutil.which('firebase')
        if not cli:
            raise ValueError('Firebase CLI is missing; install it before verifying a connection.')
        preflight(cli, allow_login=False)
        print('App Store Connect and Firebase app/group read-only checks passed.')
        if Path(values['auth.google_play_reference']).is_file():
            from mobile_build.deployment.play_deploy import check as play_check
            play_check()
        else:
            print('Google Play is not configured: no service account key at ' + values['auth.google_play_reference'] + '.')
        github_client(values, args.root).verify()
        print('GitHub repository read access verified; workflow write permission was not exercised.')
        return 0
    values, _ = manager_settings.settings(args.root / 'mobile_build')
    client = github_client(values, args.root)
    cancelled = Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: cancelled.set())
    if args.command in ('github-dispatch', 'github-observe'):
        return hosted_validation(client, values, args, cancelled)
    if args.command == 'github':
        inputs = {'target': args.platform}
        if args.no_test_reuse and args.workflow == 'archive-platform-checks.yml':
            inputs['reuse_test_results'] = 'off'
        run = client.dispatch(args.workflow, args.ref, args.commit, inputs, confirmed=True)
        receipt = dict(schema=1, provider='github', run_id=run, repository=values['github.repository'],
                       expected_commit=args.commit, workflow=args.workflow, status='queued',
                       operation_id=os.environ.get('BUILD_MANAGER_OPERATION_ID',''))
        if args.operation_receipt:
            from build_manager.profiles import save_json
            save_json(args.operation_receipt, receipt)
        print(json.dumps(receipt), flush=True)
        result = client.wait(run, args.commit, timeout=13800, cancelled=cancelled,
                             progress=lambda value: print(json.dumps(value), flush=True))
        return int(result.get('status') != 'completed')
    if args.skip_hosted_validation and args.operation_receipt is None:
        raise ValueError('Hosted validation bypass requires its reviewed publication journal and owner.')
    if args.operation_receipt is not None:
        _publication_capabilities(client)  # Also precedes optional Git-notes export.
        if (not re.fullmatch(r'[a-f0-9]{40}', args.commit or '')
                or not re.fullmatch(r'[a-f0-9]{32}', args.publication_owner or '')
                or not re.fullmatch(r'v\d+\.\d+\.\d+-(?:alpha\.\d+|beta\.\d+|main\.\d+)', args.tag or '')):
            raise ValueError('Owned release requires its exact reviewed source, owner and tag.')
    owned_resume = args.operation_receipt is not None and args.operation_receipt.exists()
    if not args.published_commit and not owned_resume and (git(args.root, 'status', '--porcelain') or git(args.root, 'rev-parse', 'HEAD') != args.commit):
        raise ValueError('Commit intended source before requesting a release.')
    if args.test_evidence_request and not args.no_test_reuse and not args.published_commit and not owned_resume:
        from logistics_build.release_test_evidence import prepare_export, publish_note
        try:
            proof = prepare_export(args.root, client.repository, args.test_evidence_request,
                                   args.test_evidence_sha256)
            if proof:
                if cancelled.is_set():
                    raise RuntimeError('Release cancelled before evidence publication.')
                publish_note(args.root, proof, args.test_evidence_request.with_name('published-evidence.json'))
                print('Signed local test evidence published; hosted suites independently check equivalence.', flush=True)
            else:
                print('No eligible local receipts; hosted checks will run fresh.', flush=True)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, RuntimeError):
            print('Local evidence export unavailable or rejected; hosted checks independently verify any existing proof.', flush=True)
    return release_source(args.root, client, args.tag, args.commit, cancelled,
                          reuse_test_results=not args.no_test_reuse, published_commit=args.published_commit,
                          operation_receipt=args.operation_receipt, publication_owner=args.publication_owner,
                          skip_hosted_validation=args.skip_hosted_validation, local_validation=args.local_validation)


def hosted_validation(client, values, args, cancelled):
    """Separate irreversible acceptance from repeatable observation of that run."""
    from build_manager.profiles import save_json
    if args.operation_receipt is None or not args.ref or not args.workflow or not args.platform:
        raise ValueError('Hosted validation requires its reviewed receipt, ref, workflow and platform.')
    inputs = {'target': args.platform}
    if args.no_test_reuse and args.workflow == 'archive-platform-checks.yml':
        inputs['reuse_test_results'] = 'off'
    expected = dict(repository=values['github.repository'], expected_commit=args.commit,
                    workflow=args.workflow, ref=args.ref, platform=args.platform, inputs=inputs)
    if not re.fullmatch('[0-9a-f]{40}', args.commit or ''):
        raise ValueError('Hosted validation requires an exact reviewed source commit.')
    receipt = args.operation_receipt
    if receipt.is_symlink():
        raise ValueError('Hosted acceptance receipt must not be linked.')
    if args.command == 'github-dispatch':
        # A pre-existing receipt is never permission to repeat a POST. Unknown
        # acceptance must be reconciled by its owning operation journal.
        if receipt.exists():
            raise ValueError('Hosted acceptance receipt already exists; observe or review the original operation.')
        operation = os.environ.get('BUILD_MANAGER_OPERATION_ID', '')
        if not operation:
            raise ValueError('Dispatch requires the owning manager operation identity.')
        if not args.no_test_reuse:
            from logistics_build.hosted_run_intake import intake
            adopted = intake(client, getattr(args, 'root', Path(__file__).resolve().parents[1]), expected)
            if adopted is not None:
                adopted['operation_id'] = operation
                save_json(receipt, adopted)
                print(json.dumps(adopted), flush=True)
                return 0
        run = client.dispatch(args.workflow, args.ref, args.commit, inputs, confirmed=True)
        if type(run) is not int or run <= 0:
            raise ValueError('Dispatch acceptance has no run identity; review it without dispatching again.')
        accepted = dict(schema=1, provider='github', run_id=run, status='queued',
                        operation_id=operation, **expected)
        save_json(receipt, accepted)
        print(json.dumps(accepted), flush=True)
        return 0
    if not receipt.is_file() or receipt.stat().st_size > 1024 * 1024:
        raise ValueError('Original hosted acceptance receipt is missing or invalid.')
    accepted = json.loads(receipt.read_text())
    if (args.observation_receipt is None or args.observation_receipt.is_symlink()
            or args.observation_receipt.resolve() == receipt.resolve()):
        raise ValueError('Hosted observation requires a separate result receipt.')
    if isinstance(accepted, dict) and accepted.get('schema') == 2:
        if args.no_test_reuse:
            raise ValueError('Fresh validation cannot adopt an automatic hosted run.')
        from logistics_build.hosted_run_intake import observe
        result = observe(client, accepted, getattr(args, 'root', Path(__file__).resolve().parents[1]), expected, cancelled,
                         progress=lambda value: print(json.dumps(value), flush=True))
        save_json(args.observation_receipt, dict(schema=2, provider='github',
            operation_id=accepted['operation_id'], **result, **expected))
        return 0
    if (not isinstance(accepted, dict) or accepted.get('schema') != 1
            or accepted.get('provider') != 'github' or accepted.get('status') != 'queued'
            or type(accepted.get('run_id')) is not int or accepted['run_id'] <= 0
            or not isinstance(accepted.get('operation_id'), str) or not accepted['operation_id']
            or any(accepted.get(key) != value for key, value in expected.items())):
        raise ValueError('Hosted acceptance receipt differs from the reviewed operation.')
    if (args.observation_receipt is None or args.observation_receipt.is_symlink()
            or args.observation_receipt.resolve() == receipt.resolve()):
        raise ValueError('Hosted observation requires a separate result receipt.')
    run_id = accepted['run_id']
    from build_manager.github import GitHubHTTPError
    for delay in (2, 4, 8, 0):
        try:
            remote = client.request('GET', client.base + f'/actions/runs/{run_id}')
            break
        except GitHubHTTPError as error:
            # The dispatch API can return an ID before the read replica
            # exposes it. Retry only observation of the accepted ID.
            if error.status != 404 or not delay or cancelled.wait(delay):
                raise
    if (type(remote.get('id')) is not int or remote['id'] != run_id or remote.get('head_sha') != args.commit
            or remote.get('event') != 'workflow_dispatch'
            or remote.get('path', '').split('@')[0] != '.github/workflows/' + args.workflow
            or remote.get('repository', {}).get('full_name') != values['github.repository']
            or remote.get('head_branch') != re.sub(r'^refs/(heads|tags)/', '', args.ref)):
        raise ValueError('Recorded hosted run differs from the reviewed source, workflow, repository or ref.')
    result = client.wait(run_id, args.commit, timeout=13800, cancelled=cancelled,
                         progress=lambda value: print(json.dumps(value), flush=True))
    if result.get('status') != 'completed' or result.get('conclusion') != 'success':
        raise RuntimeError('Recorded hosted validation did not pass.')
    save_json(args.observation_receipt, dict(schema=1, provider='github', run_id=run_id,
        operation_id=accepted['operation_id'], status='passed', **expected))
    return 0


def github_client(values, root):
    from build_manager.github import GitHub, credential_token
    kind=values.get('auth.github_kind','auto')
    reference=values.get('auth.github_reference') or values['github.token_environment']
    if kind=='auto' and values['github.authentication']!='existing git credential helper':kind='environment-name'
    token=credential_token(reference=reference,kind=kind,root=root)
    return GitHub(values['github.repository'],token)


def _publication_capabilities(client):
    from importlib import import_module

    required = ('get', 'attempt', 'rerun_failed', 'reconcile_rerun', 'job_log')
    if any(not callable(getattr(client, name, None)) for name in required):
        raise RuntimeError('Pinned build-manager lacks owned publication recovery APIs; '
                           'qualify and publish its update before preparing this release. No external effect was attempted.')
    try:
        import_module('logistics_build.release_workflow_contract')
    except ImportError as error:
        raise RuntimeError('Owned publication recovery requires the locked desktop dependencies. '
                           'Run python3 dev.py setup desktop before publishing.') from error


def _publication_get(client, path, cancelled):
    try:
        return client.get(path, cancelled=cancelled)
    except RuntimeError as error:
        if getattr(error, 'status', None) == 404:
            return None
        raise


def _publication_jobs(client, run_id, attempt, cancelled):
    rows = []
    for page in range(1, 21):
        result = _publication_get(client, client.base + f'/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}', cancelled)
        if not isinstance(result, dict) or not isinstance(result.get('jobs'), list):
            raise ValueError('Exact-attempt job evidence is unavailable.')
        batch = result['jobs']
        rows.extend(batch)
        if len(batch) < 100:
            if len({row['id'] for row in rows}) != len(rows):
                raise ValueError('Duplicate exact-attempt job evidence.')
            return rows
    raise ValueError('Exact-attempt job inventory exceeds its bound.')


def _publication_terminal(root, commit, jobs):
    from logistics_build.release_workflow_contract import REQUIRED_SUCCESS_JOBS, verify_release_workflow
    workflow = subprocess.check_output(['git', 'show', commit + ':.github/workflows/release.yml'], cwd=root, timeout=30)
    capacity_gate = verify_release_workflow(workflow)
    if not jobs or any(row.get('status') != 'completed' for row in jobs):
        return False
    for name in REQUIRED_SUCCESS_JOBS:
        matches = [row for row in jobs if row.get('name') == name]
        if len(matches) != 1 or matches[0].get('conclusion') != 'success':
            return False
    if any(row.get('conclusion') not in {'success', 'skipped'} for row in jobs):
        # Only the reviewed, source-bound packaging gate can admit a failed
        # matrix with proven no-runner exceptions. Keep the raw job outcomes.
        package = next(row for row in jobs if row['name'] == 'package')
        checks = [step for step in package.get('steps', ()) if step.get('name') == 'Check hosted validation results']
        return capacity_gate and len(checks) == 1 and checks[0].get('conclusion') == 'success'
    return True


_ANDROID_BUILD = ('mobile-build / Build shared Android test app', 'Generate and build the Android application')
_NATIVE_GATE = ('mobile-build / Require every selected native check', 'Reject failed, cancelled or required skipped checks')
_IOS_NATIVE_JOBS = {f'mobile-build / Validate iOS {family}' for family in ('iphone', 'duo', 'ipad')}
_IOS_NATIVE_STEP = 'Exercise panels, rotation and safe areas'
_DEPENDENCY_429 = re.compile(
    r"Could not resolve all (?:artifacts|files|dependencies) for configuration .{0,2000}?"
    r"Could not GET 'https://[^'\s]+'\. Received status code 429", re.S)


def _publication_transient(client, jobs):
    """Require provider evidence before retrying required release jobs."""
    failed = [row for row in jobs if row.get('conclusion') not in {'success', 'skipped'}]
    if not failed or any(row.get('status') != 'completed' for row in jobs):
        return False
    if _artifact_transient(client, failed):
        return True
    if _ios_runner_disconnected(client, failed):
        return True
    # Packaging now reports the upstream failure after examining its proof.
    # The known Android repository rate-limit path still gets one retry.
    upstream = [row for row in failed if row.get('name') != 'package'
                or _failed_step(row) != 'Check hosted validation results']
    return _dependency_rate_limited(client, upstream)


def _failed_step(job):
    """The single failed step after only successful steps, or None."""
    steps = [step for step in job.get('steps', []) if not step.get('name', '').startswith(('Post ', 'Complete job'))]
    bad = [step for step in steps if step.get('conclusion') not in {'success', 'skipped'}]
    if len(bad) != 1:
        return None
    number = bad[0].get('number', 0)
    if any(step.get('conclusion') != 'success' for step in steps if step.get('number', 0) < number):
        return None
    return bad[0].get('name')


def _ios_runner_disconnected(client, failed):
    """An assigned GitHub iOS runner vanished without completing its native test step."""
    from logistics_build.hosted_requirements import RUNNER_DISCONNECTED, runner_failure_annotations, runner_unavailable

    candidates = [job for job in failed if job['name'] in _IOS_NATIVE_JOBS and job['conclusion'] == 'failure']
    if len(candidates) != 1:
        return False
    candidate = candidates[0]
    if not candidate.get('runner_id') or candidate.get('runner_group_name') != 'GitHub Actions':
        return False
    steps = candidate.get('steps', ())
    active = [step for step in steps if step.get('started_at') and not step.get('completed_at')]
    if (len(active) != 1 or active[0].get('name') != _IOS_NATIVE_STEP or active[0].get('conclusion')
            or any(step.get('conclusion') not in (None, 'success', 'skipped') for step in steps)):
        return False
    downstream = {'package': 'Check hosted validation results', _NATIVE_GATE[0]: _NATIVE_GATE[1]}
    if not downstream.keys() <= {job['name'] for job in failed}:
        return False

    def request(path):
        return client.get(client.base + path)

    try:
        annotations = runner_failure_annotations(candidate, client.repository, request)
        if len(annotations) != 1 or (annotations[0].get('path'), annotations[0].get('message')) != ('.github', RUNNER_DISCONNECTED):
            return False
        for job in failed:
            if job is candidate:
                continue
            if job['name'] in downstream:
                if job['conclusion'] != 'failure' or _failed_step(job) != downstream[job['name']]:
                    return False
            elif not runner_unavailable(job, client.repository, request):
                return False
    except (OSError, ValueError, RuntimeError):
        return False
    return True


def _dependency_rate_limited(client, failed):
    """Maven Central refused the Android build's dependency downloads (HTTP 429).

    The build step must fail before compiling or testing anything, with
    Gradle's own resolution report naming a 429; the native gate may only
    reject that missing build.
    """
    builds = [job for job in failed if job.get('name') == _ANDROID_BUILD[0]]
    if len(builds) != 1:
        return False
    for job in failed:
        expected = _ANDROID_BUILD if job is builds[0] else _NATIVE_GATE
        if job.get('name') != expected[0] or job.get('conclusion') != 'failure' or _failed_step(job) != expected[1]:
            return False
    text = client.job_log(builds[0]['id'], max_bytes=4 * 1024 * 1024, timeout=30)
    return (isinstance(text, str) and _DEPENDENCY_429.search(text) is not None and 'BUILD FAILED' in text
            and re.search(r'(?:^|Z )Ran \d+ tests? in |Tests? run: \d+|> Task :app:(?:compile|test)', text, re.M) is None)


def _artifact_transient(client, failed):
    for job in failed:
        if job.get('name') not in {'evidence', 'package', 'publish'} or job.get('conclusion') not in {'failure', 'timed_out', 'cancelled'}:
            return False
        steps = [step for step in job.get('steps', []) if not step.get('name', '').startswith(('Post ', 'Complete job'))]
        bad = [step for step in steps if step.get('conclusion') not in {'success', 'skipped'}]
        if len(bad) != 1 or not re.search(r'actions/(?:upload|download)-artifact@', bad[0].get('name', '')):
            return False
        # A prior failed selector, test or package step must never be retried as infrastructure.
        number = bad[0].get('number', 0)
        if any(step.get('conclusion') != 'success' for step in steps if step.get('number', 0) < number):
            return False
        text = client.job_log(job['id'], max_bytes=1024 * 1024, timeout=30)
        if not isinstance(text, str) or not re.search(r'Finaliz(?:ing|e).*artifact|artifact.*finaliz', text, re.I):
            return False
        if not (re.search(r'Unexpected token.*(?:<!DOCTYPE|<html)|<!DOCTYPE.*not valid JSON', text, re.I | re.S)
                or re.search(r'(?:HTTP|status(?: code)?)\s*[:=]?\s*(?:429|502|503|504)\b', text, re.I)):
            return False
    return True


def _publication_metadata(root, commit, tag, release, client, cancelled):
    """Use the publisher's single policy, reading notes from the captured source."""
    import importlib.util
    from logistics_build.build_retention import scratch
    spec = importlib.util.spec_from_file_location('logistics_release_notes_policy', root / '.github/scripts/publish_release.py')
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)
    with scratch(root) as work:
        notes = work / 'notes'
        notes.mkdir()
        names = git(root, 'ls-tree', '-r', '--name-only', commit, '.github/release-notes').splitlines()
        for name in names:
            if Path(name).parent.as_posix() != '.github/release-notes' or not name.endswith('.md'):
                continue
            (notes / Path(name).name).write_bytes(subprocess.check_output(['git', 'show', commit + ':' + name], cwd=root, timeout=30))
        expected = policy.expected_metadata(tag, notes_dir=notes)
    if expected is None:
        return release
    try:
        policy.verify_metadata(release, expected)
    except RuntimeError:
        if cancelled.is_set():
            raise RuntimeError('Notes reconciliation cancelled before metadata update.')
        # Metadata repair is idempotent; never change publication state or assets.
        before = (release['id'], release['draft'], release['prerelease'], policy.asset_identities(release))
        client.request('PATCH', client.base + '/releases/' + str(release['id']), expected)
        current = _publication_get(client, client.base + '/releases/' + str(release['id']), cancelled)
        after = (current['id'], current['draft'], current['prerelease'], policy.asset_identities(current))
        if after != before:
            raise RuntimeError('Release identity, state or assets changed during notes reconciliation.')
        policy.verify_metadata(current, expected)
        return current
    return release


def _publication_asset(root, client, tag, commit, dependency, cancelled):
    release = _publication_get(client, client.base + '/releases/tags/' + tag, cancelled)
    if release is None:
        return None
    channel = tag.split('-')[1].split('.')[0]
    assets = [row for row in release.get('assets', []) if row.get('name') == 'release.zip']
    if release.get('tag_name') != tag or release.get('prerelease') != (channel in {'alpha', 'beta'}) or len(assets) > 1:
        raise RuntimeError('Existing release differs from the reviewed publication identity or channel.')
    if release.get('draft') or not assets:
        return None  # Observe an owned in-progress release; never publish a draft or upload another ZIP.
    from logistics_build.release_verification import verify_asset
    verified = verify_asset(assets[0], commit, dependency, cancelled, tag=tag)
    release = _publication_metadata(root, commit, tag, release, client, cancelled)
    return dict(release=release['html_url'], release_id=release['id'], asset_id=assets[0]['id'], verified=verified)


def _publish_shared_branch(shared, branch):
    """Publish the pinned shared commit on its branch unless GitHub's branch already contains it.

    Other work may land on the shared branch after this release's commit was
    pinned; that branch then has the release commit and a local branch push
    would be rejected as non-fast-forward. Returns 'contained' or 'pushed'.
    """
    try:
        fetched = subprocess.run(['git', 'fetch', '-q', 'origin', 'refs/heads/' + branch], cwd=shared,
                                 capture_output=True, text=True, timeout=120)
        contained = fetched.returncode == 0 and subprocess.run(
            ['git', 'merge-base', '--is-ancestor', 'HEAD', 'FETCH_HEAD'], cwd=shared,
            capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        contained = False
    if contained:
        return 'contained'
    subprocess.run(['git', 'push', 'origin', branch], cwd=shared, check=True, timeout=120)
    return 'pushed'


class _RetainedPublication:
    """Own one receipt's binding and transitions under the caller's single lock."""

    def __init__(self, client, receipt, binding, cancelled):
        from build_manager.profiles import save_json
        self.client, self.receipt = client, receipt
        self.binding, self.cancelled = binding, cancelled
        self._save_json = save_json
        saved = json.loads(self.receipt.read_text()) if self.receipt.exists() else None
        if saved is not None and (saved.get('schema') != 1 or saved.get('binding') != binding):
            raise ValueError('Publication receipt differs from the reviewed owner/source/tag/dependency.')
        self.saved = saved

    def check_cancel(self):
        if self.cancelled.is_set():
            raise RuntimeError('Owned publication cancelled before external effect or completion.')

    def save(self, **values):
        self.saved.update(values)
        self._save_json(self.receipt, self.saved)

    def publish_tag(self, *, published_commit):
        """Publish or reconcile only this receipt's immutable source tag."""
        from urllib.parse import quote
        client, binding, cancelled, saved = self.client, self.binding, self.cancelled, self.saved
        root, tag, commit = Path(binding['root']), binding['tag'], binding['commit']
        owner, reuse_test_results = binding['owner'], binding['reuse_test_results']
        github_validation = binding['github_validation']
        tag_path = client.base + '/git/ref/tags/' + quote(tag, safe='')
        remote = _publication_get(client, tag_path, cancelled)
        if saved is None:
            if remote is not None:
                raise ValueError('Release tag already exists without this operation ownership proof; it will never be moved.')
            self.saved = saved = dict(schema=1, binding=binding, status='prepared', reruns=[])
        if remote is not None:
            if (saved.get('status') == 'prepared' or saved.get('tag_object') != remote.get('object', {}).get('sha')
                    or client.resolve_ref('refs/tags/' + tag) != commit):
                raise ValueError('Existing release tag is unowned, moved or mismatched.')
        else:
            if saved.get('status') not in {'prepared', 'branch-push-intent', 'tag-create-intent', 'tag-push-intent'}:
                raise ValueError('Previously observed owned tag disappeared; do not recreate it automatically.')
            if published_commit or saved['status'] in {'tag-create-intent', 'tag-push-intent'}:
                if _publication_get(client, client.base + '/commits/' + commit, cancelled).get('sha') != commit:
                    raise ValueError('Reviewed release source is not published.')
            else:
                if git(root, 'status', '--porcelain') or git(root, 'rev-parse', 'HEAD') != commit:
                    raise ValueError('Commit intended source before requesting a release.')
                shared = root / 'Python/commonUtils'
                if git(shared, 'status', '--porcelain'):
                    raise ValueError('Commit intended shared changes first.')
                branch = git(shared, 'branch', '--show-current')
                if not branch:
                    raise ValueError('Select the intended shared publication branch.')
                self.save(status='branch-push-intent')
                self.check_cancel()
                _publish_shared_branch(shared, branch)
                self.check_cancel()
                subprocess.run(['git', 'push', 'origin', commit + ':refs/heads/' + tag.split('-')[1].split('.')[0]], cwd=root, check=True, timeout=120)
            message = 'Logistics source release\n\nBuild-Manager-Publication: ' + owner
            if not reuse_test_results:
                message += '\nBuild-Manager-Reuse: off'
            if github_validation == 'off':
                message += '\nBuild-Manager-Hosted-Validation: off'
            if platforms := binding.get('local_validation'):
                message += '\nBuild-Manager-Local-Validation: ' + ','.join(platforms)
            # Local tags are adopted only after our prior durable create intent,
            # exact owner annotation and source prove this operation created them.
            local = subprocess.run(['git', 'rev-parse', '--verify', 'refs/tags/' + tag], cwd=root, capture_output=True, text=True, timeout=30)
            if local.returncode == 0:
                if saved.get('status') not in {'tag-create-intent', 'tag-push-intent'} or git(root, 'for-each-ref', '--format=%(contents)', 'refs/tags/' + tag) != message:
                    raise ValueError('Local release tag has no matching retained creation intent.')
                if git(root, 'rev-parse', tag + '^{commit}') != commit:
                    raise ValueError('Local owned tag identifies another source.')
            else:
                self.save(status='tag-create-intent')
                self.check_cancel()
                subprocess.run(['git', 'tag', '-a', tag, commit, '-m', message], cwd=root, check=True, timeout=30)
            self.save(status='tag-push-intent', tag_object=git(root, 'rev-parse', 'refs/tags/' + tag))
            self.check_cancel()
            subprocess.run(['git', 'push', 'origin', 'refs/tags/' + tag], cwd=root, check=True, timeout=120)
            remote = _publication_get(client, tag_path, cancelled)
            if remote is None or remote['object']['sha'] != saved['tag_object'] or client.resolve_ref('refs/tags/' + tag) != commit:
                raise RuntimeError('Tag push outcome is unverified; resume this operation, never create another tag.')
            self.save(status='tag-pushed')

    def observe(self, *, timeout, poll):
        """Verify bytes and terminal jobs, retaining at most one owned rerun."""
        client, binding, cancelled, saved = self.client, self.binding, self.cancelled, self.saved
        root, tag, commit = Path(binding['root']), binding['tag'], binding['commit']
        dependency, github_validation = binding['commonUtils_commit'], binding['github_validation']
        deadline = time.monotonic() + timeout
        asset = _publication_asset(root, client, tag, commit, dependency, cancelled)
        terminal_asset_deadline = None
        while time.monotonic() < deadline and not cancelled.is_set():
            if not saved.get('run_id'):
                runs = _publication_get(client, client.base + '/actions/runs?event=push&head_sha=' + commit + '&per_page=100', cancelled)
                candidates = [row for row in runs['workflow_runs'] if row.get('head_sha') == commit
                              and row.get('head_branch') == tag and row.get('path', '').split('@')[0] == binding['workflow']]
                if len(candidates) > 1:
                    raise ValueError('More than one release run identifies this immutable tag.')
                if not candidates:
                    cancelled.wait(min(5, poll))
                    continue
                self.save(run_id=candidates[0]['id'], attempt=candidates[0].get('run_attempt', 1))
            run_id, attempt = saved['run_id'], saved['attempt']
            if saved['reruns'] and saved['reruns'][-1]['status'] == 'intent':
                accepted = client.reconcile_rerun(run_id, commit, expected_attempt=saved['reruns'][-1]['from_attempt'],
                    expected_ref='refs/tags/' + tag, expected_workflow=binding['workflow'], cancelled=cancelled)
                saved['reruns'][-1].update(status='accepted', attempt=accepted['run_attempt'])
                self.save(attempt=accepted['run_attempt'])
                attempt = saved['attempt']
            observed = client.attempt(run_id, attempt, commit, expected_ref='refs/tags/' + tag,
                                      expected_workflow=binding['workflow'])
            jobs = _publication_jobs(client, run_id, attempt, cancelled)
            witness = _publication_terminal(root, commit, jobs)
            if asset is None:
                asset = _publication_asset(root, client, tag, commit, dependency, cancelled)
            if witness and asset is None:
                terminal_asset_deadline = terminal_asset_deadline or min(deadline, time.monotonic() + 60)
                if time.monotonic() >= terminal_asset_deadline:
                    raise RuntimeError('Terminal publish succeeded without a visible verified release ZIP; resume observation, never upload again.')
            if witness and asset is not None:
                # Gate observation can outlive the first download. Confirm the
                # currently published bytes/identity before recording completion.
                current_asset = _publication_asset(root, client, tag, commit, dependency, cancelled)
                if current_asset is None or current_asset != asset:
                    raise RuntimeError('Published release or verified asset changed during gate observation; inspect the owned operation.')
                asset = current_asset
                self.check_cancel()
                self.save(status='verified', proof=dict(run_id=run_id, run_attempt=attempt,
                    github_validation=github_validation, hosted_validation_skipped=github_validation == 'off',
                    aggregate_status=observed.get('status'), jobs=[{k: row.get(k) for k in ('id', 'name', 'status', 'conclusion')} for row in jobs], **asset))
                print(json.dumps(dict(tag=tag, commit=commit, **saved['proof'])), flush=True)
                return 0
            failed = jobs and all(row.get('status') == 'completed' for row in jobs) and any(row.get('conclusion') not in {'success', 'skipped'} for row in jobs)
            if failed:
                if saved['reruns'] or not _publication_transient(client, jobs):
                    self.save(status='failed', failed_attempt=attempt)
                    raise RuntimeError('Required release jobs failed; no automatic product-test retry is permitted.')
                saved['reruns'].append(dict(status='intent', from_attempt=attempt))
                self.save(status='rerun-intent')  # Persist BEFORE the one irreversible POST.
                self.check_cancel()
                accepted = client.rerun_failed(run_id, commit, expected_attempt=attempt,
                    expected_ref='refs/tags/' + tag, expected_workflow=binding['workflow'], confirmed=True, cancelled=cancelled)
                saved['reruns'][-1].update(status='accepted', attempt=accepted['run_attempt'])
                self.save(attempt=accepted['run_attempt'])
                continue
            cancelled.wait(poll)
        self.save(status='observation-stopped')
        raise TimeoutError('Owned release remains unverified; resume this exact receipt/tag without repeating publication.')


def _owned_release_source(root, client, tag, commit, cancelled, *, receipt, owner,
                          reuse_test_results, published_commit, github_validation='on', local_validation=(),
                          timeout=13600, poll=15):
    """One retained publication operation; only its exact immutable tag may resume."""
    from build_manager.locking import workspace_lock
    import math
    _publication_capabilities(client)  # Before ANY tag, branch or provider write.
    if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0 for value in (timeout, poll)):
        raise ValueError('Publication observation timeout and poll must be finite and positive.')
    if github_validation not in {'on', 'off'}:
        raise ValueError('Choose On or Off for GitHub release validation.')
    if not re.fullmatch(r'[a-f0-9]{40}', commit or ''):
        raise ValueError('Publication requires an exact reviewed commit.')
    if cancelled.is_set():
        raise RuntimeError('Publication observation was cancelled before any external effect.')
    if not re.fullmatch(r'[a-f0-9]{32}', owner or ''):
        raise ValueError('Publication requires its reviewed operation owner token.')
    root, receipt = Path(root).resolve(), Path(receipt)
    if receipt.is_symlink() or any(path.is_symlink() for path in receipt.parents):
        raise ValueError('Publication receipt refuses linked paths.')
    shared_entry = git(root, 'ls-tree', commit, 'Python/commonUtils').split()
    if len(shared_entry) < 3 or shared_entry[:2] != ['160000', 'commit'] or not re.fullmatch(r'[a-f0-9]{40}', shared_entry[2]):
        raise ValueError('Reviewed release requires its exact commonUtils gitlink.')
    dependency = shared_entry[2]
    binding = dict(repository=client.repository, root=str(root), tag=tag, commit=commit,
                   commonUtils_commit=dependency, owner=owner, reuse_test_results=reuse_test_results,
                   github_validation=github_validation,
                   workflow='.github/workflows/release.yml')
    if local_validation:
        if not set(local_validation) <= {'macos', 'linux', 'windows', 'ios', 'android'}:
            raise ValueError('Local release validation contains an unknown platform.')
        binding['local_validation'] = sorted(set(local_validation))
    # Binding, tag effects and observation are one serialized transaction.
    with workspace_lock(receipt.with_suffix('.lock')):
        publication = _RetainedPublication(client, receipt, binding, cancelled)
        publication.publish_tag(published_commit=published_commit)
        return publication.observe(timeout=timeout, poll=poll)


def release_source(root, client, tag, commit, cancelled, *, reuse_test_results=True, published_commit=False,
                   operation_receipt=None, publication_owner=None, skip_hosted_validation=False, local_validation=()):
    if not re.fullmatch(r'v\d+\.\d+\.\d+-(?:alpha\.\d+|beta\.\d+|main\.\d+)', tag or ''):
        raise ValueError('Select an explicit supported release tag.')
    if operation_receipt is not None:
        return _owned_release_source(root, client, tag, commit, cancelled, receipt=operation_receipt,
            owner=publication_owner, reuse_test_results=reuse_test_results, published_commit=published_commit,
            github_validation='off' if skip_hosted_validation else 'on', local_validation=local_validation)
    if skip_hosted_validation:
        raise ValueError('Hosted validation bypass requires its reviewed publication journal and owner.')
    if local_validation:
        raise ValueError('Local validation requires its reviewed publication journal and owner.')
    if published_commit:
        if (not re.fullmatch(r'[0-9a-f]{40}', commit or '')
                or client.request('GET', client.base + '/commits/' + commit).get('sha') != commit):
            raise ValueError('Published release source must be an exact commit already on GitHub.')
        if git(root, 'rev-parse', commit + '^{commit}') != commit:
            raise ValueError('Published release source is unavailable locally.')
    elif git(root, 'status', '--porcelain') or git(root, 'rev-parse', 'HEAD') != commit:
        raise ValueError('Commit intended source before requesting a release.')
    remote = subprocess.check_output(['git', 'ls-remote', '--tags', 'origin', 'refs/tags/' + tag], cwd=root, text=True, timeout=30)
    if remote.strip():
        raise ValueError('Release tag already exists; it will never be moved.')
    shared = root / 'Python/commonUtils'
    if not published_commit and git(shared, 'status', '--porcelain'):
        raise ValueError('Commit intended shared changes first.')
    channel = tag.split('-')[1].split('.')[0]
    if not published_commit:
        branch = git(shared, 'branch', '--show-current')
        if not branch:
            raise ValueError('Select the intended commonUtils publication branch before releasing.')
        _publish_shared_branch(shared, branch)
        subprocess.run(['git', 'push', 'origin', commit + ':refs/heads/' + channel], cwd=root, check=True, timeout=120)
    tag_command = ['git', 'tag', tag, commit] if reuse_test_results else [
        'git', 'tag', '-a', tag, commit, '-m', 'Logistics source release\n\nBuild-Manager-Reuse: off']
    subprocess.run(tag_command, cwd=root, check=True, timeout=30)
    subprocess.run(['git', 'push', 'origin', 'refs/tags/' + tag], cwd=root, check=True, timeout=120)
    # Tag pushes start the gated publication workflow. Dispatching another run
    # would duplicate the matrix and a manual run does not publish an asset.
    import time
    deadline = time.monotonic() + 120
    run = None
    while time.monotonic() < deadline and not cancelled.is_set():
        response = client.request('GET', client.base + '/actions/runs?event=push&head_sha=' + commit + '&per_page=100')
        candidates = [row for row in response['workflow_runs'] if row['head_branch'] == tag and row['path'] == '.github/workflows/release.yml']
        if len(candidates) == 1:
            run = candidates[0]['id']
            break
        cancelled.wait(5)
    if run is None:
        raise RuntimeError('Release tag was pushed; inspect that exact tag rather than pushing/dispatching again.')
    result = client.wait(run, commit, timeout=13600, cancelled=cancelled,
                         progress=lambda value: print(json.dumps(value), flush=True))
    if result.get('status') == 'cancelled':
        return 1
    release = client.request('GET', client.base + '/releases/tags/' + tag)
    assets = [a for a in release['assets'] if a['name'] == 'release.zip' and a.get('digest', '').startswith('sha256:')]
    if (release['draft'] or len(assets) != 1 or release['prerelease'] != (channel in ('alpha', 'beta'))
            or client.resolve_ref(tag) != commit):
        raise RuntimeError('Workflow finished without a verified published ZIP/digest.')
    from logistics_build.release_verification import verify_asset
    dependency = git(root, 'ls-tree', commit, 'Python/commonUtils').split()[2]
    verified = verify_asset(assets[0], commit, dependency, cancelled, tag=tag)
    print(json.dumps(dict(release=release['html_url'], tag=tag, commit=commit, verified=verified)), flush=True)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        from build_manager.redaction import Redactor
        print(Redactor()(str(error)), file=sys.stderr)
        raise SystemExit(1)
