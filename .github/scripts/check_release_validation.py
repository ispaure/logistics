"""Verify hosted release checks and record confirmed runner admission failures."""

import json
import os
from pathlib import Path
import re

from select_release_evidence import REQUIRED, github_request, owned_tag, release_tag_lines


RUNNER_UNAVAILABLE = 'The job was not acquired by Runner of type hosted even after multiple attempts'
NATIVE_GATE = 'Require every selected native check'
NATIVE_GATE_STEP = 'Reject failed, cancelled or required skipped checks'
IOS_MATRIX = {'Validate iOS iphone', 'Validate iOS duo', 'Validate iOS ipad'}
IOS_SKIPPED = 'Validate iOS ${{ matrix.device }}'
PLATFORMS = {
    'validate': {'macos': 'macos', 'windows': 'windows', 'Fedora desktop': 'linux'},
    'mobile-runtime': {'ios': 'ios', 'android': 'android'},
    'mobile-build': {**{name: 'ios' for name in IOS_MATRIX}, 'Build shared iOS test app': 'ios',
                     'Build shared Android test app': 'android', 'Validate Android': 'android'},
}


def local_coverage(root, commit, ref, event):
    lines = release_tag_lines(root, commit, ref)
    markers = [line for line in lines if line.startswith('Build-Manager-Local-Validation:')]
    if event != 'push' or not owned_tag(lines) or len(markers) != 1:
        return set()
    platforms = markers[0].removeprefix('Build-Manager-Local-Validation: ').split(',')
    if platforms != sorted(set(platforms)) or set(platforms) - {'android', 'ios', 'linux', 'macos', 'windows'}:
        return set()
    return set(platforms)


def runner_unavailable(job, repository, request):
    if (job.get('status') != 'completed' or job.get('conclusion') != 'cancelled'
            or job.get('runner_id') not in (None, 0) or job.get('runner_name')
            or job.get('steps') != []):
        return False
    prefix = f'https://api.github.com/repos/{repository}'
    url = job.get('check_run_url', '')
    if not isinstance(url, str) or not re.fullmatch(re.escape(prefix) + r'/check-runs/[1-9][0-9]*', url):
        return False
    annotations = request(url.removeprefix(prefix) + '/annotations?per_page=100')
    return (isinstance(annotations, list)
            and [row.get('message') for row in annotations if row.get('annotation_level') == 'failure']
            == [RUNNER_UNAVAILABLE])


def inspect_family(family, jobs, local, repository, request):
    prefix = family + ' / '
    rows = {row['name'].removeprefix(prefix): row for row in jobs if row['name'].startswith(prefix)}
    if len(rows) != sum(row['name'].startswith(prefix) for row in jobs):
        raise ValueError(f'Ambiguous hosted jobs in {family}.')
    required = REQUIRED[family][1] | {'environment / profile'}
    waived = {}
    for name, platform in PLATFORMS[family].items():
        if name in rows and platform in local and runner_unavailable(rows[name], repository, request):
            waived[name] = {'job_id': rows[name]['id'], 'platform': platform, 'reason': RUNNER_UNAVAILABLE}

    consequences = set()
    if family == 'mobile-build':
        if 'Build shared iOS test app' in waived:
            if IOS_SKIPPED in rows:
                required = (required - IOS_MATRIX) | {IOS_SKIPPED}
                consequences.add(IOS_SKIPPED)
            else:
                consequences.update(IOS_MATRIX)
        if 'Build shared Android test app' in waived:
            consequences.add('Validate Android')
        gate = rows.get(NATIVE_GATE, {})
        bad_steps = [step.get('name') for step in gate.get('steps', ())
                     if step.get('conclusion') not in ('success', 'skipped')]
        if waived and gate.get('conclusion') == 'failure' and bad_steps == [NATIVE_GATE_STEP]:
            waived[NATIVE_GATE] = dict(job_id=gate['id'], reason='Native aggregate rejected unavailable checks')

    if not required <= rows.keys() or not waived:
        raise ValueError(f'{family} failed without complete runner admission evidence.')
    for name, job in rows.items():
        if (job.get('status') != 'completed' or (name not in waived and job.get('conclusion') != 'success'
                and not (name in consequences and job.get('conclusion') == 'skipped' and job.get('steps') == []))):
            raise ValueError(f'Hosted check did not pass: {prefix}{name}.')
    return {prefix + name: detail for name, detail in waived.items()}


def verify(results, reuse, skip, local, repository, request, run_id):
    inspect = []
    for family in REQUIRED:
        result = results[family]
        if result == 'skipped' and (skip or reuse[family]) or result == 'success' and not skip:
            continue
        if skip or result not in ('failure', 'cancelled', 'abandoned') or not local:
            raise ValueError(f'Required hosted validation did not pass: {family} ({result}).')
        inspect.append(family)
    if not inspect:
        return {}
    response = request(f'/actions/runs/{run_id}/jobs?filter=latest&per_page=100')
    jobs = response['jobs']
    if not jobs or response.get('total_count') != len(jobs) or len({row['id'] for row in jobs}) != len(jobs):
        raise ValueError('Incomplete or ambiguous hosted release job inventory.')
    exceptions = {}
    for family in inspect:
        exceptions.update(inspect_family(family, jobs, local, repository, request))
    return exceptions


def main():
    repo, commit, run_id = (os.environ[key] for key in ('GITHUB_REPOSITORY', 'GITHUB_SHA', 'GITHUB_RUN_ID'))
    if not re.fullmatch(r'[1-9][0-9]*', run_id):
        raise ValueError('Invalid GitHub run identity.')
    local = local_coverage(Path.cwd(), commit, os.environ['GITHUB_REF'], os.environ['GITHUB_EVENT_NAME'])
    families = {family: family.upper().replace('-', '_') for family in REQUIRED}
    results = {family: os.environ[key + '_RESULT'] for family, key in families.items()}
    reuse = {family: os.environ[key + '_REUSED'] == 'true' for family, key in families.items()}
    exceptions = verify(results, reuse, os.environ['HOSTED_SKIP'] == 'true', local, repo, github_request(repo), run_id)
    report = dict(source=commit, local_platforms=sorted(local), results=results, runner_exceptions=exceptions)
    Path('release-hosted-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    if exceptions:
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as stream:
            stream.write('## Hosted runner availability\n\n')
            for name, detail in exceptions.items():
                stream.write(f'- {name}: {detail["reason"]}.\n')
            stream.write('\nThe release tag records passing local validation for the affected platforms.\n')


if __name__ == '__main__':
    main()
