"""Repository history reads: commit log and search, commit details, trees, blobs, comparisons and reflog."""

import os
import re

from .models import TreeEntry, parse_log, parse_tree
from .runner import GitError


class CommitHistoryMixin:
    """Read-only history queries; part of ``Repository``."""

    def history(self, limit=200):
        if not 1 <= limit <= 5001:
            raise GitError('History limit must be between 1 and 5001.')
        return parse_log(self.run(['log', '--all', '--topo-order', f'--max-count={limit}',
                                  '--format=%H%x00%P%x00%an%x00' + ('%aI' if self.runner.author_date else '%cI') + '%x00%s%x00%D%x00%x00']).stdout)

    def search_history(self, query, mode='Commit Message', since='1980-01-01', until='2100-01-01', limit=200):
        from datetime import date, datetime, time
        try:
            first, last = date.fromisoformat(since), date.fromisoformat(until)
        except ValueError as exc:
            raise GitError('Choose valid search dates.') from exc
        if first > last:
            raise GitError('From date must be on or before To date.')
        if not 1 <= limit <= 5000:
            raise GitError('Search limit must be between 1 and 5000.')
        if mode not in ('Commit Message', 'Commit SHA', 'Branch', 'File Changes', 'User'):
            raise GitError('Unknown search field.')
        # Numeric bounds avoid Git's approximate-date parser misreading distant years.
        start = int(datetime.combine(first, time.min).timestamp())
        end = int(datetime.combine(last, time(23, 59, 59)).timestamp())
        # A backdated commit can have newer ancestors. Traverse through it
        # before filtering the results to the requested date range.
        bounds = [f'--since-as-filter=@{start}', f'--min-age={end}']
        refs = ['--all']
        options = []
        query = query.strip()
        if query and mode == 'Branch':
            refs = [ref.name for ref in self.refs() if ref.name.startswith(('refs/heads/', 'refs/remotes/'))
                    and not ref.symbolic_target and query.casefold() in ref.name.casefold()]
            if not refs:
                return []
        elif query and mode == 'Commit SHA':
            if not re.fullmatch(r'[a-fA-F0-9]{4,64}', query):
                return []
            hashes = self.run(['rev-list', '--all', *bounds]).stdout.decode('ascii').splitlines()
            refs = [oid for oid in hashes if oid.startswith(query.lower())][:limit + 1]
            if not refs:
                return []
            options = ['--no-walk']
        elif query and mode == 'File Changes':
            # Double NUL marks a header; filenames are NUL-separated and never empty.
            data = self.run(['log', '--all', *bounds, '--diff-merges=first-parent',
                             '--format=%x00%x00%H', '--name-only', '--no-renames', '-z']).stdout
            records = re.split(rb'\0\0([a-f0-9]{40}|[a-f0-9]{64})\0', data)
            refs = []
            for i in range(1, len(records), 2):
                paths = records[i + 1].removeprefix(b'\n').split(b'\0')
                if any(query.casefold() in os.fsdecode(path).casefold() for path in paths if path):
                    refs.append(records[i].decode('ascii'))
                    if len(refs) > limit:
                        break
            if not refs:
                return []
            options = ['--no-walk']
        elif query and mode == 'User':
            options = ['--regexp-ignore-case', '--extended-regexp', '--author=' + re.escape(query)]
        elif query:
            options = ['--regexp-ignore-case', '--fixed-strings', '--grep=' + query]
        if not self.refs():
            return []
        return parse_log(self.run(['log', *refs, *bounds, *options, f'--max-count={limit + 1}',
                                  '--format=%H%x00%P%x00%an%x00' + ('%aI' if self.runner.author_date else '%cI') + '%x00%s%x00%D%x00%x00']).stdout)

    def commit_details(self, oid):
        oid = self.object_id(oid)
        result = self.run(['show', '--no-ext-diff', '--no-textconv', '--format=fuller', '--stat', '--patch', oid,
                           '--'], check=False, limit=1024 * 1024)
        if result.returncode:
            raise GitError(result.stderr)
        return result.stdout.decode('utf-8', 'replace') + ('\n[Commit preview truncated]' if result.truncated else '')

    def commit_metadata(self, oid):
        """Read message and identity separately from potentially large patches."""
        data = self.run(['show', '-s', '--format=%H%x00%P%x00%an%x00%ae%x00%aI%x00%B%x00%D',
                         self.object_id(oid), '--'], limit=1024 * 1024).stdout
        fields = data.decode('utf-8', 'replace').split('\0', 6)
        return dict(zip(('oid', 'parents', 'author', 'email', 'date', 'message', 'labels'), fields))

    def _commit_comparison(self, oid):
        oid = self.object_id(oid)
        parents = self.run(['rev-list', '--parents', '-n', '1', oid]).stdout.decode('ascii').split()
        # Merge review deliberately compares the first parent, like the history UI.
        return [parents[1], oid] if len(parents) > 1 else [oid]

    def commit_files(self, oid):
        data = self.run(['diff-tree', '--root', '-r', '--no-commit-id', '--name-status', '-z',
                         '--no-renames', *self._commit_comparison(oid), '--']).stdout.split(b'\0')
        return [TreeEntry(data[i].decode('ascii'), 'change', oid, os.fsdecode(data[i+1]))
                for i in range(0,len(data)-1,2)]

    def commit_file_diff(self, oid, path, *, ignore_whitespace=False):
        result = self.run(['diff-tree', '--root', '-r', '--no-commit-id', '--patch', '--no-ext-diff',
                           '--no-textconv', *(['--ignore-all-space'] if ignore_whitespace else []),
                           *self._commit_comparison(oid), '--', path], check=False, limit=self.runner.diff_limit)
        if result.returncode:
            raise GitError(result.stderr)
        return result.stdout.decode('utf-8','replace') + ('\n[Diff truncated to configured preview limit]' if result.truncated else '')

    def tree(self, oid):
        return parse_tree(self.run(['ls-tree', '-rz', self.object_id(oid)]).stdout)

    def blob(self, oid):
        result = self.run(['cat-file', 'blob', self.object_id(oid)], check=False, limit=1024 * 1024)
        if result.returncode:
            raise GitError(result.stderr)
        if b'\0' in result.stdout:
            return 'Binary file (preview unavailable).'
        return result.stdout.decode('utf-8', 'replace') + ('\n[File preview truncated]' if result.truncated else '')

    def compare(self, first, second, *, ignore_whitespace=False):
        result = self.run(['diff', '--no-ext-diff', '--no-textconv', '--stat', '--patch',
                           *(['--ignore-all-space'] if ignore_whitespace else []),
                           self.object_id(first), self.object_id(second), '--'], check=False, limit=1024 * 1024)
        if result.returncode:
            raise GitError(result.stderr)
        return result.stdout.decode('utf-8', 'replace') + ('\n[Comparison truncated]' if result.truncated else '')

    def reflog(self):
        entries = []
        result = self.run(['reflog', '--max-count=100', '--format=%H%x00%gd%x00%gs'])
        for record in result.stdout.splitlines():
            oid, ref, message = record.split(b'\0', 2)
            entries.append((oid.decode('ascii'), ref.decode('utf-8', 'replace'), message.decode('utf-8', 'replace')))
        return entries
