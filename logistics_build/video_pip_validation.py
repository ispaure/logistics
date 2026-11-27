"""Run the focused Subtitle PiP probes against the same Manager iOS build."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from build_manager import Phase
from logistics_build.test_environments import load


def plan(project, source, snapshot, workspace, options, environment, *, baseline):
    build = project.mobile_plan('Build', 'ios', source, snapshot, workspace, options, environment, '', '', False)
    compile_app, = build.phases
    python = compile_app.argv[0]
    build_receipt = compile_app.artifacts[0]
    results = project.root / 'tmp/test-results' / ('ios-subtitle-pip-' + uuid4().hex)
    env = dict(compile_app.environment, LOGISTICS_STORAGE_OWNER_ROOT=str(project.root))
    runtime = load(snapshot)['ipad_runtime']
    cases = [
        ('pip-sdr', ('--pip-subtitles',)),
        ('pip-pq', ('--pip-subtitles', '--embedded-subtitles', '--hdr')),
    ]
    if baseline:
        cases = [(name, (*args, '--pip-pause-baseline')) for name, args in cases]
    else:
        cases.insert(0, ('pip-controls', ('--pip-controls',)))
    phases = [compile_app]
    previous = compile_app.id
    resource = {'host.apple-simulator': 1}
    for name, arguments in cases:
        output = results / name
        recovery = Path(build.workspace) / (name + '-simulator.json')
        phases.append(Phase(name, (python, '-m', 'mobile_build.validation.video_chrome_tools',
            '--build-report', build_receipt, '--output', str(output), '--model', 'iPad', '--runtime', runtime,
            '--recovery-lease', str(recovery), *arguments), compile_app.cwd, timeout=480,
            dependencies=(previous,), environment=env, resources={**resource, 'host.mobile-build': 1},
            artifacts=(str(output / 'result.json'), str(output / 'cleanup.json'))))
        previous = name + '-cleanup'
        phases.append(Phase(previous, (python, '-m', 'logistics_build.ios_backend', 'cleanup',
            '--root', str(snapshot), '--lease', str(recovery)), compile_app.cwd, timeout=90,
            dependencies=(name,), environment=env, resources=resource, kind='cleanup', always=True))
    return replace(build, operation='iOS Subtitle PiP baseline' if baseline else 'iOS Subtitle PiP checks',
                   source=dict(source, simulator_model='iPad', simulator_runtime=runtime),
                   phases=tuple(phases), backend='This Mac — iOS Simulators', effect='test')
