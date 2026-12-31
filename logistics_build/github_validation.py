"""Accept and observe the exact GitHub validation requested by a Manager plan."""

import json
import os
from pathlib import Path
import re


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
