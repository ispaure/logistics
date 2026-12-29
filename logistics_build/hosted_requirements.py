"""Shared, dependency-free full-family coverage and reviewed automatic push defaults."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime, timedelta, timezone
import re

RUNNER_UNAVAILABLE = 'The job was not acquired by Runner of type hosted even after multiple attempts'
RUNNER_DISCONNECTED = ('The hosted runner lost communication with the server. '
                       'Anything in your workflow that terminates the runner process, starves it for CPU/Memory, '
                       'or blocks its network access can cause this error.')

REQUIRED = {
    'validate': ('.github/workflows/archive-platform-checks.yml',
                 {'static', 'macos', 'windows', 'Fedora desktop'}),
    'mobile-build': ('.github/workflows/mobile-build.yml',
                     {'Build shared iOS test app', 'Build shared Android test app', 'Validate Android',
                      'Validate iOS iphone', 'Validate iOS duo', 'Validate iOS ipad',
                      'Require every selected native check'}),
    'mobile-runtime': ('.github/workflows/mobile-runtime.yml', {'ios', 'android'}),
}

# These digests bind the actual push filters, full target scope, diagnostic
# defaults, source-based test environment and reuse policy reviewed here.
# Update deliberately alongside a workflow change; unknown contracts never adopt.
PUSH_DEFAULTS = {
    'archive-platform-checks.yml': dict(family='validate', targets=('macos', 'linux', 'windows'),
        sha256='af830d374582f452be5e9b7ff808399881b157c598e9b530492bc96a40ac0821'),
    'mobile-build.yml': dict(family='mobile-build', targets=('ios', 'android'),
        sha256='b93e0f92a88cecd60cef569dd55a1f8a3c76fdf611235209fac52afc4606f6b9'),
    'mobile-runtime.yml': dict(family='mobile-runtime', targets=('ios', 'android'),
        sha256='a8b6fe9f3bbc8e528be42044585fa2e43fe0fb42bef632c0dbd0bc51fabdf3e5'),
}


def complete_family_jobs(jobs, family, *, now=None, max_age=timedelta(hours=24)):
    """A top-level green conclusion never substitutes for complete fresh jobs."""
    now = now or datetime.now(timezone.utc)
    required = REQUIRED[family][1]
    selected = []
    for name in sorted(required):
        rows = [row for row in jobs if row.get('name') == name]
        if len(rows) != 1:
            raise ValueError('Hosted evidence lacks unambiguous full-family job coverage: ' + name)
        row = rows[0]
        if row.get('status') != 'completed' or row.get('conclusion') != 'success' or not row.get('completed_at'):
            raise ValueError('A required full-family hosted job did not pass: ' + name)
        stamp = datetime.fromisoformat(row['completed_at'].replace('Z', '+00:00'))
        if stamp.tzinfo is None or not timedelta(0) <= now - stamp <= max_age:
            raise ValueError('Hosted full-family job evidence is stale or invalid.')
        selected.append(stamp)
    return dict(jobs=sorted(required), oldest_completed_at=min(selected).isoformat())


def runner_failure_annotations(job, repository, request):
    """Read failures only from this repository's exact GitHub check run."""
    prefix = f'https://api.github.com/repos/{repository}'
    url = job.get('check_run_url', '')
    if not isinstance(url, str) or not re.fullmatch(re.escape(prefix) + r'/check-runs/[1-9][0-9]*', url):
        return []
    annotations = request(url.removeprefix(prefix) + '/annotations?per_page=100')
    if not isinstance(annotations, list) or any(not isinstance(row, dict) for row in annotations):
        return []
    return [row for row in annotations if row.get('annotation_level') == 'failure']


def runner_unavailable(job, repository, request):
    if (job.get('status') != 'completed' or job.get('conclusion') != 'cancelled'
            or job.get('runner_id') not in (None, 0) or job.get('runner_name')
            or job.get('steps') != []):
        return False
    return [row.get('message') for row in runner_failure_annotations(job, repository, request)] == [RUNNER_UNAVAILABLE]
