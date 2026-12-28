"""Logistics policy for one captured multi-platform validation/delivery journey."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, replace
import json
from pathlib import Path
import sys
from uuid import uuid4

from build_manager import Phase, Plan
from build_manager.credentials import reject_secrets
from build_manager.journeys import request, validate_plan
from build_manager.workflows import EXTERNAL, transitive_dependency_ids
from logistics_build.locations import RUN_WORKSPACES


@dataclass(frozen=True)
class PlanningContext:
    root: str
    revision: str
    captured: str

    def source(self, project, revision):
        if str(project.root) != self.root or revision != self.revision:
            raise ValueError('The shared planning context belongs to different source.')
        return json.loads(self.captured)


RUN_FIELDS={'devices.availability','testing.manager_source','testing.reuse_verified_results','testing.github_validation','devices.android_signing','devices.android_connections','devices.android_variant','devices.ios_variant','devices.ios_provisioning','devices.android','devices.ios','testers.message','testflight.what_to_test','firebase.release_notes','google_play.release_notes','testflight.external_group','firebase.group'}


def run_values(values):
    reject_secrets(values)
    if not isinstance(values,dict) or set(values)-RUN_FIELDS or any(not isinstance(v,str) or len(v)>20000 for v in values.values()):
        raise ValueError('Only declared non-secret run choices can be changed for one run.')
    result = dict(values)
    # Retired with the Manager's signing helper, which always provisions; saved presets may still name it.
    result.pop('devices.ios_provisioning', None)
    if result.get('devices.availability', 'bounded') not in {'bounded', 'wait'}:
        raise ValueError('Choose Try once or Wait until reachable for device availability.')
    if result.get('testing.manager_source', 'pinned') not in {'pinned', 'working-tree-local'}:
        raise ValueError('Choose pinned or working-tree-local manager source for local tests.')
    if result.get('testing.reuse_verified_results', 'on') not in {'on', 'local-off', 'off'}:
        raise ValueError('Choose reuse, fresh local tests, or fresh local and GitHub tests.')
    if result.get('testing.github_validation', 'on') not in {'on', 'off'}:
        raise ValueError('Choose On or Off for GitHub release validation.')
    if result.get('devices.android_signing', 'debug') not in {'debug', 'beta'}:
        raise ValueError('Choose Debug or the existing Beta key for Android device signing.')
    if 'testers.message' in result:
        message = result.pop('testers.message')
        # Empty shared messages mean use each service's saved notes, including
        # when the manager restores a blank remembered choice without service fields.
        if message.strip():
            result.update({'testflight.what_to_test': message, 'firebase.release_notes': message,
                           'google_play.release_notes': message})
    from build_manager.run_fields import selection_ids
    if 'devices.android_connections' in result:
        from logistics_build.manager_devices import android_connections
        android_connections(result['devices.android_connections'])
    for key in ('devices.android', 'devices.ios'):
        if key in result:selection_ids(result[key])
    for target in ('android', 'ios'):
        if result.get('devices.' + target + '_variant', 'debug') not in {'debug', 'release'}:
            raise ValueError('Choose Debug or Release for device packages.')
    return result


def capture(project, revision, run_overrides=None):
    # Use the canonical project owners, including its real pinned commonUtils.
    from logistics_build import build_project as owner
    source = owner.identity(project.root, revision)
    source.update(host=owner.platform.platform(), architecture=owner.platform.machine())
    source['app_version'] = owner.manager_settings.app_version(project.mobile,
        revision=None if revision == 'working-tree' else source['logistics_commit'])
    values, origins = (owner.manager_settings.settings(project.mobile, overrides={key: value for key, value in run_values(run_overrides).items() if not key.startswith(('devices.', 'testing.'))})
                       if run_overrides else owner.manager_settings.settings(project.mobile))
    if run_overrides:
        source['run_overrides'] = run_values(run_overrides)
    source['effective_settings'] = dict(values=values, origins=origins)
    reject_secrets(source)
    return PlanningContext(str(project.root), revision, json.dumps(source))


def _without_version(argv):
    """Drop an explicit --version-code: a bundle packaged from the Firebase build reuses its number."""
    argv = list(argv)
    if '--version-code' in argv:
        index = argv.index('--version-code')
        del argv[index:index + 2]
    return tuple(argv)


def _namespace(plan, prefix, barrier=()):
    """Normalize owned cleanup before combining explicitly shared-context branches."""
    names = {phase.id: prefix + '.' + phase.id for phase in plan.phases}
    phases = []
    for phase in plan.phases:
        dependencies = phase.dependencies
        if phase.always and not dependencies:
            # An unscoped finalizer would wait for unrelated pending deliveries.
            # Exclude consumers of this cleanup (notably release acceptance).
            dependencies = tuple(other.id for other in plan.phases if not other.always
                                 and phase.id not in transitive_dependency_ids(plan, other.id))
        mapped = tuple(names[name] for name in dependencies)
        if not phase.always and not dependencies:
            mapped = (*mapped, *barrier)
        effect = phase.effect if phase.effect != 'inherit' else plan.effect
        phases.append(replace(phase, id=names[phase.id], dependencies=mapped,
                              waits_for=tuple(names[key] for key in phase.waits_for), effect=effect,
                              kind='publication' if effect == 'publish' and phase.kind == 'test' else phase.kind,
                              section='platforms' if prefix.endswith('.validation') else 'delivery'))
    return phases


class _JourneyBuilder:
    """Combine project branch plans into one Build Manager journey."""

    def __init__(self, project, selected, context, release_devices):
        self.project = project
        self.selected = selected
        self.context = context
        self.release_devices = release_devices
        self.phases = []
        self.gates = {}
        self.branch_sources = {}
        self.executions = {}
        self.preparations = {}
        self.evidence = {}
        self.plans = []
        self.locks = set()
        self.resources = {}
        self.capacities = {}

    def _retain(self, plan):
        self.plans.append(plan)
        self.locks.update(plan.resource_locks)
        self.locks.add(str(Path(plan.workspace) / 'operation.lock'))
        for name, amount in plan.resources.items():
            self.resources[name] = max(self.resources.get(name, 0), amount)
        for name, amount in plan.capacities.items():
            if name in self.capacities and self.capacities[name] != amount:
                raise ValueError('Project branches disagree about resource capacity: ' + name)
            self.capacities[name] = amount

    def add_validation(self):
        locations = self.selected.get('backends', {})
        destinations = self.selected['destinations']
        delivery = self.selected['goal'] == 'deliver'
        for target in self.selected['platforms']:
            row = self.project.journey_capability['platforms'][target]
            backend = locations.get(target, row['backend'])
            tester_destinations = {'ios': {'testflight'}, 'android': {'firebase', 'google-play'}}.get(target, set())
            release_validation = delivery and bool(tester_destinations) and (
                bool(tester_destinations & set(destinations)) or target in self.release_devices)
            plan = self.project.make_plan('Test', target, backend, revision=self.context.revision,
                include_ipad=target == 'ios', _context=self.context, _release_validation=release_validation)
            self._retain(plan)
            self.branch_sources[target] = plan.source
            branch = _namespace(plan, target + '.validation')
            if any(phase.effect in EXTERNAL - {'dispatch'} for phase in branch):
                raise ValueError('Validation cannot publish or deliver builds.')
            self.executions[target] = dict(backend=backend,
                steps=[phase.id for phase in branch if phase.effect == 'dispatch'])
            self.phases.extend(branch)
            gate = Phase(target + '.validated', (str(self.project.interpreter), '-c', 'pass'), str(self.project.root),
                dependencies=tuple(phase.id for phase in branch), effect='test', section='platforms')
            self.phases.append(gate)
            self.gates[target] = [gate.id]

    def add_preparation(self, build_override):
        destinations = self.selected['destinations']
        for target, provider, operation in (('ios', 'testflight', 'Prepare TestFlight'),
                                            ('android', 'firebase', 'Prepare Firebase')):
            if provider not in destinations and target not in self.release_devices:
                continue
            plan = self.project.make_plan(operation, target, 'This Mac', revision=self.context.revision,
                                          build_override=build_override, _context=self.context)
            if target == 'ios' and provider not in destinations:
                plan = replace(plan, phases=tuple(phase for phase in plan.phases if phase.id != 'prepare-verified-artifact'))
            self._retain(plan)
            preparation = _namespace(plan, target + '.preparation', tuple(self.gates[target]))
            if any(phase.effect in EXTERNAL for phase in preparation):
                raise ValueError('Release preparation must stop before delivery.')
            self.phases.extend(preparation)
            self.preparations[target] = preparation
        if 'google-play' in destinations:
            plan = self.project.make_plan('Prepare Google Play', 'android', 'This Mac', revision=self.context.revision,
                                          build_override=build_override, _context=self.context)
            firebase = self.preparations.get('android', ())
            if firebase:
                # One Android build for both services: package the Play bundle from the Firebase
                # preparation's compiled project, with the same version code.
                report = firebase[-1].artifacts[0]
                plan = replace(plan, phases=tuple(
                    replace(phase, argv=(*_without_version(phase.argv), '--from-firebase', report),
                            label='Package Android bundle from the same build',
                            description='Same build number as the Firebase APK · signed with the Play upload key')
                    if phase.id == 'prepare-verified-artifact' else phase for phase in plan.phases))
            self._retain(plan)
            # Both Android packages use the one generated Gradle project, so run them in turn.
            after = (*self.gates['android'], *(phase.id for phase in firebase))
            preparation = _namespace(plan, 'google-play.preparation', after)
            if any(phase.effect in EXTERNAL for phase in preparation):
                raise ValueError('Release preparation must stop before delivery.')
            self.phases.extend(preparation)
            self.preparations['google-play'] = preparation

    def add_delivery(self, device_targets, release_tag, source, values):
        for name in self.selected['destinations']:
            platforms = self.selected['destination_platforms'][name]
            required_gates = tuple(step for target in platforms for step in self.gates[target])
            if name in {'android-devices', 'ios-devices'}:
                target = 'android' if name == 'android-devices' else 'ios'
                self._add_device_delivery(name, target, device_targets[target], platforms, required_gates)
            elif name == 'github':
                self._add_github_delivery(release_tag, source, values)
            else:
                self._add_tester_delivery(name, source, values, platforms, required_gates)

    def _add_device_delivery(self, name, target, devices, platforms, required_gates):
        from logistics_build.manager_devices import make_plan as device_plan

        shared = None
        if target in self.release_devices:
            preparation = self.preparations[target]
            shared = next((phase for phase in preparation if phase.id.endswith('.build-release-archive')), preparation[-1])
        plan = device_plan(self.project, target, devices, self.context, self.context.revision,
                           shared=shared, skip_tests=not self.selected['platforms'])
        self._retain(plan)
        dependencies = (*required_gates, shared.id) if shared else required_gates
        branch = _namespace(plan, target + '.devices', dependencies)
        self.phases.extend(branch)
        evidence = dict(
            identity='Install in place · ' + ', '.join(device['name'] + ' [' + device['id'] + ']' for device in devices),
            steps=[phase.id for phase in branch if phase.effect == 'deploy'], platforms=platforms,
            testing_optional=bool(self.project.journey_capability['destinations'][name].get('testing_optional')))
        recipients = {}
        for device in devices:
            steps = [phase.id for phase in branch if '--device' in phase.argv
                     and phase.argv[phase.argv.index('--device') + 1] == device['id']]
            if steps:
                recipients[device['id']] = dict(label=device['name'], steps=steps)
        actions = set(evidence['steps'])
        if recipients and actions.issubset({step for row in recipients.values() for step in row['steps']}):
            evidence['recipients'] = recipients
        self.evidence[name] = evidence

    def _add_github_delivery(self, release_tag, source, values):
        # Tag only after every selected validator has completed, so local
        # mobile coverage can also be used if a hosted runner is unavailable.
        platforms = self.selected['platforms']
        required_gates = tuple(step for platform in platforms for step in self.gates[platform])
        target = platforms[0]
        plan = self.project.make_plan('Release', target, 'GitHub', revision=self.context.revision,
                                      release_tag=release_tag, _context=self.context)
        self._retain(plan)
        branch = [replace(phase, dependencies=tuple(dict.fromkeys((*phase.dependencies, *required_gates))))
                  for phase in _namespace(plan, 'github.delivery')]
        local = tuple(argument for platform in sorted(platforms)
                      if self.executions[platform]['backend'] != 'GitHub'
                      for argument in ('--local-validation', platform))
        branch = [replace(phase, argv=(*phase.argv, *local)) if phase.id.endswith('release-source-and-gates')
                  else phase for phase in branch]
        self.phases.extend(branch)
        self.evidence['github'] = dict(identity=values['github.repository'] + ' · ' + release_tag +
            ' · commit ' + source['logistics_commit'] +
            ' · pushes shared/app source and tag; hosted release ZIP (separate from local tester packages)',
            steps=[phase.id for phase in branch if phase.effect in EXTERNAL], platforms=platforms)

    def _add_tester_delivery(self, provider, source, values, platforms, required_gates):
        target, label = {'testflight': ('ios', 'TestFlight'), 'firebase': ('android', 'Firebase'),
                         'google-play': ('android', 'Google Play')}[provider]
        preparation = self.preparations['google-play' if provider == 'google-play' else target]
        output = preparation[-1]
        report = Path(output.artifacts[0])
        receipt = report.with_name(report.stem + '-distribution.json')
        upload = Phase(provider + '.upload', (output.argv[0], '-m', 'logistics_build.distribute_prepared',
            '--report', str(report), '--receipt', str(receipt)), output.cwd, timeout=14400,
            dependencies=(*required_gates, *(phase.id for phase in preparation)), environment=dict(output.environment),
            kind='distribution', effect='upload', provider=provider, artifacts=(str(receipt),),
            label='Upload to ' + label, section='delivery',
            resources={'provider.destination:' + provider + ':Logistics': 1})
        self.phases.append(upload)
        if provider == 'testflight':
            groups = [values['testflight.external_group']]
            if internal := values.get('testflight.internal_group', '').strip():
                groups.append(internal)
            identity = str(values['testflight.app_id']) + ' · ' + ' and '.join(groups)
        else:
            identity = (values['google_play.package_name'] + ' · ' + values['google_play.track'] + ' track'
                        if provider == 'google-play' else values['firebase.app_id'] + ' · ' + values['firebase.group'])
        self.evidence[provider] = dict(identity=provider + ' · app ' + identity + ' · version ' + source['app_version'],
                                      steps=[upload.id], platforms=platforms)

    def build_plan(self, source):
        # Preparation-only work is intentionally not an external effect. All deliveries
        # carry explicit effects and retain the existing session/artifact-scoped review.
        workspace = self.project.root / RUN_WORKSPACES / 'journeys' / uuid4().hex
        secrets = tuple(dict.fromkeys(secret for plan in self.plans for secret in plan.secret_environment))
        # The executor chooses ready phases in plan order. Give mobile delivery
        # branches their worker slots before desktop work, including signing and
        # uploads once their own validation gate passes. All gates remain required.
        destinations = self.selected['destinations']
        mobile_prefixes = tuple(prefix for target, provider in (('ios', 'testflight'), ('android', 'firebase'),
                                                                 ('android', 'google-play'))
                                if provider in destinations or target + '-devices' in destinations
                                for prefix in (target + '.', provider + '.'))
        if mobile_prefixes:
            self.phases.sort(key=lambda phase: not phase.id.startswith(mobile_prefixes))
        goal = self.selected['goal']
        return Plan('Logistics', 'Validate and deliver' if goal == 'deliver' else 'Validate selected platforms',
            dict(source, platform_plans=self.branch_sources), tuple(self.phases), str(workspace),
            backend='Per-platform execution choices', max_workers=4, capacities=self.capacities, resources=self.resources,
            resource_locks=tuple(sorted(self.locks)), secret_environment=secrets,
            journey=dict(schema=1, goal=goal, platforms=self.gates, destinations=self.evidence, executions=self.executions))


def make_journey(project, intent, *, revision='working-tree', pattern='', build_override='', release_tag='', backends=None, run_overrides=None):
    if not isinstance(intent, dict):
        raise ValueError('A Logistics journey needs a structured intent.')
    selected = request(project.journey_capability, intent.get('goal'), intent.get('platforms', []), intent.get('destinations', []), backends=backends or intent.get('backends'))
    if intent.get('schema') != 1:
        raise ValueError('Unsupported Logistics journey intent schema.')
    targets, destinations = selected['platforms'], selected['destinations']
    delivery = selected['goal'] == 'deliver'
    overrides = run_values(run_overrides or {})
    release_devices = {target for target in ('android', 'ios') if target + '-devices' in destinations
                       and overrides.get('devices.' + target + '_variant', 'debug') == 'release'}
    if any(name not in {'github', 'firebase', 'google-play', 'testflight', 'android-devices', 'ios-devices'} for name in destinations):
        raise ValueError('This Logistics destination has no reviewed integrated delivery implementation.')
    if pattern:
        raise ValueError('Combined validation uses complete project suites. Use an advanced operation for focused checks.')
    locations = selected.get('backends', {})
    for target in targets:
        row = project.journey_capability['platforms'][target]
        if locations.get(target,row['backend']) not in project.backend_options(target, 'Test'):
            raise ValueError(target + ': the declared validation host is unavailable; no hosted fallback was selected.')
    from logistics_build.build_retention import clean
    try:
        clean(project.root, apply=True)
    except (OSError, RuntimeError) as error:
        print('Build retention incomplete: ' + str(error), flush=True)
    context = capture(project, revision, run_overrides)
    source = context.source(project, revision)
    if delivery and 'github' in destinations:
        from logistics_build.build_snapshots import require_committed_source
        require_committed_source(source, 'Release and tester delivery')
    values = source['effective_settings']['values']
    if release_devices - set(targets):
        raise ValueError('Release device packages require their selected native test platform; use Debug for an explicit deployment without tests.')
    if 'github' in destinations and not release_tag:
        from logistics_build.release_naming import suggest_tag, source_version
        release_tag = suggest_tag(project.root, source_version(project.root, source['logistics_commit']))
    for name,target in (('testflight','ios'),('firebase','android'),('google-play','android')):
        if name in destinations and locations.get(target,project.journey_capability['platforms'][target]['backend']) == 'GitHub':
            raise ValueError(name+' preparation needs local native validation and matching receipts. Choose the local host for '+target+' or remove this delivery destination; GitHub validation is available for checks-only runs.')
    if source.get('run_overrides', {}).get('testing.manager_source') == 'working-tree-local' and (delivery or any(value == 'GitHub' for value in locations.values())):
        raise ValueError('Uncommitted manager source is available for local validation only; no delivery or GitHub effects.')
    if 'github' in destinations:
        from logistics_build.build_snapshots import git
        if git(project.root, 'status', '--porcelain') or git(project.root, 'rev-parse', 'HEAD') != source['logistics_commit']:
            raise ValueError('GitHub publication uses the current clean checkout. Commit intended changes and select its HEAD before planning a release.')
    if any(name in destinations for name in ('firebase', 'google-play', 'testflight')) and sys.platform != 'darwin':
        raise ValueError('Local tester preparation currently requires the configured macOS signing/build host.')

    device_targets = {}
    from logistics_build.manager_devices import selected_devices
    for target in ('android', 'ios'):
        if target + '-devices' in destinations:
            if sys.platform != 'darwin':raise ValueError('Device app preparation currently requires the configured Mac build host.')
            if locations.get(target, project.journey_capability['platforms'][target]['backend']) == 'GitHub':
                raise ValueError('Choose local validation for device delivery; hosted evidence is not linked to local development packages.')
            device_targets[target] = selected_devices(project.root, target, run_values(run_overrides or {}))

    builder = _JourneyBuilder(project, selected, context, release_devices)
    builder.add_validation()
    builder.add_preparation(build_override)
    builder.add_delivery(device_targets, release_tag, source, values)

    # Refuse changes during preparation, including changing selected settings.
    final = capture(project, revision, run_overrides).source(project, revision)
    if final != source:
        raise ValueError('Source or effective settings changed during combined planning. Prepare a fresh plan.')
    result = builder.build_plan(source)
    from logistics_build.source_layout import adapt_plan
    result = adapt_plan(result)
    validate_plan(result, selected)
    from logistics_build.release_test_evidence import with_export_request
    from logistics_build.storage_extras import with_storage_owner
    return with_storage_owner(with_export_request(result), project.root)
