"""Release job acceptance and evidence required for a single retry."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import re


def jobs_accepted(jobs, *, capacity_gate):
    from logistics_build.release_workflow_contract import REQUIRED_SUCCESS_JOBS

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


def retryable_failure(client, jobs):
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
    """Every failed native iOS runner vanished before it returned a test verdict."""
    from logistics_build.hosted_requirements import RUNNER_DISCONNECTED, runner_failure_annotations, runner_unavailable

    candidates = [job for job in failed if job['name'] in _IOS_NATIVE_JOBS and job['conclusion'] == 'failure']
    candidate_names = {job['name'] for job in candidates}
    checks = {job.get('check_run_url') for job in candidates}
    if not candidates or len(candidates) != len(candidate_names) or len(candidates) != len(checks):
        return False
    downstream = {'package': 'Check hosted validation results', _NATIVE_GATE[0]: _NATIVE_GATE[1]}
    if not downstream.keys() <= {job['name'] for job in failed}:
        return False

    def request(path):
        return client.get(client.base + path)

    def disconnected(job):
        if not job.get('runner_id') or job.get('runner_group_name') != 'GitHub Actions':
            return False
        steps = job.get('steps', ())
        active = [step for step in steps if step.get('started_at') and not step.get('completed_at')]
        if (len(active) != 1 or active[0].get('name') != _IOS_NATIVE_STEP or active[0].get('conclusion')
                or any(step.get('conclusion') not in (None, 'success', 'skipped') for step in steps)):
            return False
        annotations = runner_failure_annotations(job, client.repository, request)
        return [(row.get('path'), row.get('message')) for row in annotations] == [('.github', RUNNER_DISCONNECTED)]

    try:
        if not all(disconnected(job) for job in candidates):
            return False
        for job in failed:
            if job in candidates:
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
        # Earlier selector, test or packaging failures must block retry.
        if not re.search(r'actions/(?:upload|download)-artifact@', _failed_step(job) or ''):
            return False
        text = client.job_log(job['id'], max_bytes=1024 * 1024, timeout=30)
        if not isinstance(text, str) or not re.search(r'Finaliz(?:ing|e).*artifact|artifact.*finaliz', text, re.I):
            return False
        if not (re.search(r'Unexpected token.*(?:<!DOCTYPE|<html)|<!DOCTYPE.*not valid JSON', text, re.I | re.S)
                or re.search(r'(?:HTTP|status(?: code)?)\s*[:=]?\s*(?:429|502|503|504)\b', text, re.I)):
            return False
    return True
