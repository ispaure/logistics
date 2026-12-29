"""Reuse recent completed GitHub checks for the exact source and workflow contract."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
from urllib.request import Request, build_opener, HTTPRedirectHandler

# The evidence job does not check out submodules or install project dependencies.
# Load the shared stdlib policy without executing logistics_build.__init__.
import importlib.util


def source_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[2] / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_policy = source_module('logistics_hosted_requirements', 'logistics_build/hosted_requirements.py')
REQUIRED, complete_family_jobs = _policy.REQUIRED, _policy.complete_family_jobs
RUNNER_UNAVAILABLE, runner_unavailable = _policy.RUNNER_UNAVAILABLE, _policy.runner_unavailable
RELEASE_WORKFLOW = '.github/workflows/release.yml'
PROMOTION_TAG = re.compile(r'(v\d+\.\d+\.\d+)-(alpha|beta|main)[.-]\d+')
CHANNEL_ORDER = ('alpha', 'beta', 'main')


def published_release_jobs(request, root, commit, run, promotion):
    """Inspect jobs from an earlier channel's published release of this commit."""
    tag = run.get('head_branch', '')
    candidate = PROMOTION_TAG.fullmatch(tag) if isinstance(tag, str) else None
    if (run.get('path') != RELEASE_WORKFLOW or run.get('event') != 'push'
            or run.get('conclusion') not in {'success', 'failure'}
            or not candidate or candidate[1] != promotion[1]
            or CHANNEL_ORDER.index(candidate[2]) >= CHANNEL_ORDER.index(promotion[2])):
        return []
    ref = 'refs/tags/' + tag
    lines = release_tag_lines(root, commit, ref)
    if not owned_tag(lines) or hosted_validation_mode(root, commit, ref, 'push') != 'on':
        return []
    attempt, run_id = run.get('run_attempt'), run.get('id')
    if type(attempt) is not int or attempt < 1 or type(run_id) is not int or run_id < 1:
        return []
    response = request(f'/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100')
    jobs = response['jobs']
    if (response.get('total_count') != len(jobs) or len({j['id'] for j in jobs}) != len(jobs)
            or any(j.get('status') != 'completed' for j in jobs)):
        return []
    for job_name, step_name in (
        ('evidence', 'Verify recent exact-source workflow evidence'),
        ('package', 'Check hosted validation results'),
        ('publish', 'Publish without replacing existing assets'),
    ):
        matching = [job for job in jobs if job.get('name') == job_name]
        if len(matching) != 1 or matching[0].get('conclusion') != 'success':
            return []
        steps = [step for step in matching[0].get('steps', ()) if step.get('name') == step_name]
        if len(steps) != 1 or steps[0].get('conclusion') != 'success':
            return []
    release = request('/releases/tags/' + tag)
    if (release.get('tag_name') != tag or release.get('draft') is not False or not release.get('published_at')):
        return []
    assets = [asset for asset in release.get('assets', ()) if asset.get('name') == 'release.zip']
    if (len(assets) != 1 or assets[0].get('state') != 'uploaded'
            or type(assets[0].get('size')) is not int or assets[0]['size'] <= 0):
        return []
    return jobs


def select(request, repository, commit, *, now=None, max_age=timedelta(hours=24), reuse_allowed=True,
           root=None, promotion_ref=''):
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Evidence must identify an exact source commit.')
    if not reuse_allowed:
        return {}
    now = now or datetime.now(timezone.utc)
    result = {}
    promotion = PROMOTION_TAG.fullmatch(promotion_ref.removeprefix('refs/tags/'))
    if (root is None or not promotion_ref.startswith('refs/tags/') or not promotion
            or promotion[2] == 'alpha' or not owned_tag(release_tag_lines(root, commit, promotion_ref))):
        promotion = None
    status = 'completed' if promotion else 'success'
    runs = request(f'/actions/runs?head_sha={commit}&status={status}&per_page=100')['workflow_runs']
    exact = [run for run in runs if run.get('head_sha') == commit and run.get('status') == 'completed'
             and (run.get('head_repository') or {}).get('full_name') == repository]
    for family, (workflow, _) in REQUIRED.items():
        for run in exact:
            if (run.get('path') != workflow or run.get('conclusion') != 'success'
                    or run.get('event') not in {'push', 'workflow_dispatch'}):
                continue
            jobs = request('/actions/runs/' + str(run['id']) + '/jobs?filter=latest&per_page=100')['jobs']
            try:
                proof = complete_family_jobs(jobs, family, now=now, max_age=max_age)
            except (ValueError, KeyError, TypeError):
                continue
            result[family] = dict(run_id=run['id'], url=run['html_url'], workflow=workflow,
                                  commit=commit, **proof)
            break
    if promotion:
        releases = [run for run in exact if run.get('path') == RELEASE_WORKFLOW]
        deadline = monotonic() + 90
        for run in releases[:6]:
            if len(result) == len(REQUIRED) or monotonic() >= deadline:
                break
            try:
                jobs = published_release_jobs(request, root, commit, run, promotion)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                continue
            if not jobs:
                continue
            for family in REQUIRED:
                if family in result:
                    continue
                prefix = family + ' / '
                rows = [dict(job, name=job['name'].removeprefix(prefix))
                        for job in jobs if job['name'].startswith(prefix)]
                if any(row.get('conclusion') != 'success' for row in rows):
                    continue
                try:
                    proof = complete_family_jobs(rows, family, now=now, max_age=max_age)
                except (ValueError, KeyError, TypeError):
                    continue
                result[family] = dict(run_id=run['id'], url=run['html_url'], workflow=RELEASE_WORKFLOW,
                                      commit=commit, tag=run['head_branch'], run_attempt=run['run_attempt'], **proof)
    return result


def release_tag_lines(root, commit, ref):
    """Read policy lines only from the tag that directly owns this source."""
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Validation policy requires an exact source commit.')
    if not ref.startswith('refs/tags/'):
        return []
    if not re.fullmatch(r'refs/tags/v[A-Za-z0-9_.-]{1,199}', ref):
        raise ValueError('Invalid release tag for hosted validation policy.')
    def git(*args):
        result = subprocess.run(['git', *args], cwd=root, capture_output=True, check=True, timeout=15)
        if len(result.stdout) > 65536:
            raise ValueError('Release tag policy exceeds its bound.')
        return result.stdout
    if (git('rev-parse', 'HEAD').decode().strip() != commit
            or git('rev-parse', ref + '^{commit}').decode().strip() != commit):
        raise ValueError('Release tag policy does not match the captured source.')
    kind = git('cat-file', '-t', ref).strip()
    if kind == b'commit':
        return []
    if kind != b'tag':
        raise ValueError('Unsupported release tag policy object.')
    header, _, body = git('cat-file', '-p', ref).partition(b'\n\n')
    fields = dict(line.split(b' ', 1) for line in header.splitlines())
    if (fields.get(b'object') != commit.encode() or fields.get(b'type') != b'commit'
            or fields.get(b'tag') != ref.removeprefix('refs/tags/').encode()):
        raise ValueError('Annotated release policy must directly identify this tag and source.')
    return body.decode('utf-8').splitlines()


def owned_tag(lines):
    owners = [line for line in lines if line.startswith('Build-Manager-Publication:')]
    return len(owners) == 1 and bool(re.fullmatch(r'Build-Manager-Publication: [0-9a-f]{32}', owners[0]))


def hosted_validation_mode(root, commit, ref, event):
    """Only a source-bound, owned annotated push tag may opt out of validation."""
    lines = release_tag_lines(root, commit, ref)
    policies = [line.strip() for line in lines if line.lower().startswith('build-manager-hosted-validation')]
    if len(policies) > 1 or policies and not re.fullmatch(r'Build-Manager-Hosted-Validation: (?:on|off)', policies[0]):
        raise ValueError('Malformed or ambiguous hosted validation mode in release tag.')
    mode = policies[0].rsplit(' ', 1)[1] if policies else 'on'
    if mode == 'off':
        if not owned_tag(lines):
            raise ValueError('Hosted validation opt-out requires an owned publication tag.')
        # A manual workflow cannot turn a validation run into a no-test release.
        if event != 'push':
            return 'on'
    return mode


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def github_request(repository):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid repository identity.')
    opener = build_opener(NoRedirect())
    def request(path):
        req = Request('https://api.github.com/repos/' + repository + path,
            headers={'Accept': 'application/vnd.github+json',
                     'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
                     'User-Agent': 'LogisticsReleaseEvidence'})
        with opener.open(req, timeout=30) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError('Evidence response exceeds the inspection budget.')
        return json.loads(raw)
    return request


def main():
    repository, commit = os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_SHA']
    request = github_request(repository)
    mode = hosted_validation_mode(Path.cwd(), commit, os.environ.get('GITHUB_REF', ''),
                                  os.environ.get('GITHUB_EVENT_NAME', ''))
    try:
        policy = source_module('logistics_release_test_evidence', 'logistics_build/release_test_evidence.py')
        evidence = ({} if mode == 'off' else
                    select(request, repository, commit, reuse_allowed=not policy.reuse_disabled(Path.cwd()),
                           root=Path.cwd(), promotion_ref=(os.environ.get('GITHUB_REF', '')
                               if os.environ.get('GITHUB_EVENT_NAME') == 'push' else '')))
    except (OSError, ValueError, KeyError, TypeError):
        # An unavailable or malformed proof cannot skip tests.
        evidence = {}
    Path('release-evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    Path('release-validation-policy.json').write_text(json.dumps(dict(schema=1, source=commit,
        ref=os.environ.get('GITHUB_REF', ''), hosted_validation=mode, hosted_skip=mode == 'off',
        verified_reuse_families=sorted(evidence),
        reason='Operator selected no hosted validation in the immutable owned release tag.' if mode == 'off'
               else 'Hosted validation required; only verified exact-source evidence may be reused.'), indent=2) + '\n')
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as stream:
        stream.write(f'hosted-skip={str(mode == 'off').lower()}\n')
        for family in REQUIRED:
            stream.write(f'{family}={str(family in evidence).lower()}\n')
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as stream:
        stream.write('## Release validation evidence\n\n')
        if mode == 'off':
            stream.write('Operator selected **no hosted validation** in the owned release tag. '
                         'No hosted matrix or release-tooling tests were run; packaging integrity remains required.\n\n')
        for family in REQUIRED:
            proof = evidence.get(family)
            stream.write(f'- {family}: ' + (f'reused [verified prior run]({proof["url"]}) for `{commit}`'
                                          if proof else 'not run: explicit operator opt-out' if mode == 'off' else 'fresh checks required') + '\n')


if __name__ == '__main__':
    main()
