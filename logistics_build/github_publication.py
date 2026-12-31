"""Publish a reviewed source release and verify its exact GitHub run and asset."""

import json
from pathlib import Path
import re
import subprocess
import time

from logistics_build import publication_policy
from logistics_build.build_snapshots import git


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
    from logistics_build.release_workflow_contract import verify_release_workflow
    workflow = subprocess.check_output(['git', 'show', commit + ':.github/workflows/release.yml'], cwd=root, timeout=30)
    capacity_gate = verify_release_workflow(workflow)
    return publication_policy.jobs_accepted(jobs, capacity_gate=capacity_gate)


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
                if saved['reruns'] or not publication_policy.retryable_failure(client, jobs):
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
