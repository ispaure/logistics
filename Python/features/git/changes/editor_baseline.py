"""Read-only editor baselines independent of repository registration and Git UI."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.formats.unified_diff import iter_hunk_headers
from commonUtils.persistence.text import decode_bytes
from ..repository.runner import GitRunner, GitError


def editor_runner(timeout, cancel=None):
    from commonUtils.configuration.settings import get_setting
    from ..config.settings import config_path
    executable = get_setting('Git', 'executable_str', 'git', path=config_path()).strip() or 'git'
    return GitRunner(executable, timeout=timeout, cancel=cancel)


def index_baseline(path, encoding, *, cancel=None, cache=None):
    runner = editor_runner(3, cancel)
    path = Path(path).resolve()
    root = runner.run(['rev-parse', '--show-toplevel'], cwd=path.parent)
    root = Path(root.stdout.decode().rstrip('\n'))
    relative = path.relative_to(root).as_posix()
    from ..repository.operations import Repository
    Repository(root, runner=runner)._check_text_attributes(relative)
    result = runner.run(['ls-files', '--stage', '-z', '--', relative], cwd=root)
    entries = result.stdout.split(b'\0')
    entry = next((row for row in entries if row and row.split(b'\t', 1)[0].endswith(b' 0')), None)
    if entry is None:
        if any(entries):
            raise GitError('Unmerged index')
        return '', 'Git index (untracked file)'
    mode, oid, stage = entry.split(b'\t', 1)[0].split()
    if mode not in (b'100644', b'100755'):
        raise GitError('Not a regular text file')
    # Revalidate repository, attributes and stage on each pass. The decoded
    # blob alone is immutable, and kept only for this editor's latest index.
    key = (root, relative, oid, encoding)
    if cache is not None and key in cache:
        return cache[key]
    data = runner.run(['cat-file', 'blob', oid.decode('ascii')], cwd=root, limit=1024 * 1024)
    if data.truncated:
        raise GitError('Baseline exceeds gutter limit')
    baseline = decode_bytes(data.stdout, encoding=encoding).text, 'Git index (unstaged changes)'
    if cache is not None:
        cache.clear()
        cache[key] = baseline
    return baseline


def stage_preview(path, encoding, text, start, end):
    """Review a complete Git hunk only after the entire buffer has been saved."""
    from commonUtils.persistence.text import read_text_file
    from ..repository.operations import Repository
    from .patches import single_hunk
    path = Path(path).resolve()
    if read_text_file(path, encoding=encoding).text != text:
        raise ValueError('Save the buffer before staging, then reopen the hunk.')
    repo = Repository(path.parent, runner=editor_runner(5))
    root = repo.root().resolve()
    relative = path.relative_to(root).as_posix()
    repo = Repository(root, runner=editor_runner(5))
    repo._check_text_attributes(relative)
    patch = repo.diff(relative)
    if read_text_file(path, encoding=encoding).text != text:
        raise ValueError('The file changed while loading its patch. Reopen the hunk.')
    for index, header in enumerate(iter_hunk_headers(patch)):
        count = header.new_count
        first = header.new_start - (1 if count else 0)
        if first <= start and end <= first + count:
            preview = single_hunk(patch.encode('utf-8'), index).decode('utf-8')
            return str(root), relative, patch, index, preview
    raise ValueError('No saved Git hunk matches this change. Save or refresh first.')


def stage_reviewed(inputs):
    from ..repository.operations import Repository
    root, relative, patch, index, _ = inputs
    Repository(root, runner=editor_runner(5)).apply_hunk(relative, index, patch)
