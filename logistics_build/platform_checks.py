"""Project check inventory delegates child ownership and timeouts to the manager."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import shutil
import sys
from uuid import uuid4
from build_manager import Executor, Phase, Plan


def run_check(name, argv, *, root, results, environment, timeout):
    results = Path(results)
    execution = results/'checks'/name/uuid4().hex
    from logistics_build.evidence_reuse import with_reuse
    # A nested check needs its own reservation. The enclosing runner's
    # worker variables cannot be carried into the new plan as declarations.
    environment = {key: value for key, value in environment.items() if key not in {
        'BUILD_MANAGER_TEST_PLATFORM', 'BUILD_MANAGER_TEST_WORKERS', 'BUILD_MANAGER_RESERVED_TEST_WORKERS'}}
    if len(argv) > 1 and argv[1] == 'Python/tests/run_regressions.py':
        for flag, filename in (('--junit', 'junit.xml'), ('--report', 'timing.json')):
            if flag not in argv:
                argv = (*argv, flag, str(execution / filename))
    outputs = tuple(str(argv[index + 1]) for index, value in enumerate(argv[:-1]) if value in {'--junit', '--report'})
    phase = Phase(name, tuple(argv), str(root), timeout=timeout, environment=environment, effect='test',
                  artifacts=outputs, artifact_types={path: 'junit' if path.endswith('.xml') else 'json' for path in outputs})
    plan = Plan('Logistics', 'Native platform check: '+name, {'check': name},
                (phase,),
                str(execution/'workspace'), effect='test')
    from logistics_build.manager_suites import with_worker_budget
    target = {'darwin': 'macos', 'win32': 'windows'}.get(sys.platform, 'linux')
    plan = with_worker_budget(plan, target)
    plan = with_reuse(plan)
    import os
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        from logistics_build.release_test_evidence import matched_proof
        proof = matched_proof(root, plan.phases[0])
        if proof:
            import json
            execution.mkdir(parents=True, exist_ok=True)
            results.mkdir(parents=True, exist_ok=True)
            (results / (name + '.log')).write_text(
                'Reused verified signed local test evidence: ' + json.dumps(proof, sort_keys=True) + '\n')
            row = dict(name=name, exit_code=0, seconds=0, status='passed', reused=True,
                       evidence=proof, execution=str(execution))
            (execution / 'signed-reuse.json').write_text(json.dumps(row, indent=2) + '\n')
            return row
    def progress(event):
        if event.get('type') == 'output':
            print(event['text'], end='', flush=True)
    report = Executor(event=progress).run(plan, execution/'result')
    row = report['phases'][0]
    log = results / (name + '.log')
    if row.get('log'):
        shutil.copy2(execution/'result'/row['log'], log)
    else:
        # Admission can reject changed limits before a child/log exists.
        log.write_text(row.get('error') or report.get('error') or 'Check did not start.', encoding='utf-8')
    code = 0 if row['status']=='passed' else 124 if row['status']=='timeout' else row.get('exit_code') or 1
    return dict(name=name, exit_code=code, seconds=round(row['seconds'],2), status=row['status'],
                execution=str(execution/'result'),
                **{key: row[key] for key in ('error', 'cleanup_error', 'reused', 'reuse') if row.get(key)})
