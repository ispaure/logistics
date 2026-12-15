"""Text-file review against Git: single-hunk staging, side-by-side comparison and conflict resolution inputs."""

from dataclasses import dataclass
from pathlib import Path

from .runner import GitError


@dataclass(frozen=True)
class ConflictInputs:
    path: Path
    relative_path: str
    index_state: bytes
    base: str
    left: str
    right: str
    working: object
    existed: bool
    operation: str


class TextReviewMixin:
    """Read full text versions and apply reviewed edits; part of ``Repository``."""

    def apply_hunk(self, relative_path, index, expected_patch, *, staged=False, discard=False):
        from tempfile import TemporaryDirectory
        from ..changes.patches import single_hunk
        if discard and staged:
            raise GitError('Unstage this hunk before discarding it.')
        root = self.root().resolve()
        path = root / relative_path
        if Path(relative_path).is_absolute() or '..' in Path(relative_path).parts or path.is_symlink() or not path.resolve().is_relative_to(root):
            raise GitError('Hunks require a regular file within this repository.')
        change = next((change for change in self.status().changes if change.path == relative_path), None)
        if change is None or change.conflict or change.original_path or change.submodule != 'N...' or change.index == '?':
            raise GitError('Use file actions for untracked files, conflicts, renames and submodules.')
        self._check_text_attributes(relative_path)
        entries = self.run(['ls-files', '--stage', '-z', '--', relative_path]).stdout
        if not entries:
            entries = self.run(['ls-tree', '-z', 'HEAD', '--', relative_path]).stdout
        if not entries.startswith((b'100644 ', b'100755 ')):
            raise GitError('Hunk actions support regular text files only.')
        result = self.run(['diff', '--no-ext-diff', '--no-textconv', '--src-prefix=a/', '--dst-prefix=b/',
                           *(['--cached'] if staged else []), '--', relative_path], limit=self.runner.diff_limit)
        if result.truncated:
            raise GitError('A truncated patch cannot be applied. Use file actions.')
        if result.stdout.decode('utf-8', 'replace') != expected_patch:
            raise GitError('This file changed since the preview was loaded. Refresh before applying a hunk.')
        patch = single_hunk(result.stdout, index)
        if discard:
            self.backup_files([relative_path])
        with TemporaryDirectory(prefix='logistics-hunk-') as folder:
            patch_path = Path(folder) / 'hunk.patch'
            patch_path.write_bytes(patch)
            options = [*(['--reverse'] if staged or discard else []), *([] if discard else ['--cached']), '--whitespace=nowarn']
            self.run(['apply', '--check', *options, '--', str(patch_path)])
            return self.run(['apply', *options, '--', str(patch_path)])

    def _check_text_attributes(self, relative_path):
        attrs = self.run(['check-attr', '-z', 'filter', 'working-tree-encoding', '--', relative_path]).stdout.split(b'\0')
        if any(attrs[i] not in (b'unspecified', b'unset') for i in range(2, len(attrs)-1, 3)):
            raise GitError('This file uses a Git conversion filter or working-tree encoding; use its configured merge tool or unified preview.')

    def comparison_inputs(self, relative_path, *, staged=False, original_path=None):
        """Read full text snapshots for review; never reconstruct files from a patch."""
        from commonUtils.persistence.text import decode_bytes, read_text_file
        from commonUtils.persistence.merge import bounded
        root = self.root().resolve()
        path = root / relative_path
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise GitError('Comparison supports regular text files within the repository.')
        self._check_text_attributes(relative_path)
        if original_path:
            self._check_text_attributes(original_path)
        index_path = relative_path if staged else original_path or relative_path
        entries = self.run(['ls-files', '--stage', '-z', '--', index_path]).stdout.split(b'\0')
        index = ''
        for entry in filter(None, entries):
            metadata, _, name = entry.partition(b'\t')
            mode, oid, stage = metadata.split()
            if stage != b'0' or mode not in (b'100644', b'100755'):
                raise GitError('Use Resolve conflict for unmerged files; submodules and symlinks use the unified preview.')
            data = self.run(['cat-file', 'blob', oid.decode('ascii')], limit=1024*1024)
            if data.truncated:
                raise GitError('Comparison exceeds the 1 MiB limit.')
            index = decode_bytes(data.stdout).text
        if staged:
            head = ''
            if self.status().oid != '(initial)':
                tree = self.run(['ls-tree', '-z', 'HEAD', '--', original_path or relative_path]).stdout
                if tree:
                    metadata = tree.split(b'\t', 1)[0]
                    mode, kind, oid = metadata.split()
                    if mode not in (b'100644', b'100755'):
                        raise GitError('Use the unified preview for this file type.')
                    data = self.run(['cat-file', 'blob', oid.decode('ascii')], limit=1024*1024)
                    if data.truncated:
                        raise GitError('Comparison exceeds the 1 MiB limit.')
                    head = decode_bytes(data.stdout).text
            left, right = head, index
        else:
            left, right = index, read_text_file(path).text if path.exists() else ''
        bounded(left)
        bounded(right)
        return left, right

    def conflict_inputs(self, relative_path):
        from commonUtils.persistence.text import decode_bytes, read_text_file, TextSnapshot
        root = self.root().resolve()
        path = root / relative_path
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise GitError('Merge supports regular files within the repository.')
        state = self.run(['ls-files', '--unmerged', '-z', '--', relative_path]).stdout
        stages = {}
        for record in state.split(b'\0'):
            if not record:
                continue
            metadata, _, name = record.partition(b'\t')
            mode, oid, stage = metadata.split()
            if mode not in (b'100644', b'100755'):
                raise GitError('Resolve symbolic links and submodules with Git or the file browser.')
            stages[int(stage)] = oid.decode('ascii')
        if not stages:
            raise GitError('This file no longer has unresolved index entries. Refresh the repository.')
        if 2 not in stages or 3 not in stages:
            raise GitError('This is a delete/modify conflict. Choose whether to keep or delete the file with Git, then stage it.')
        self._check_text_attributes(relative_path)
        texts = []
        for stage in (1, 2, 3):
            if stage not in stages:
                texts.append('')
                continue
            result = self.run(['cat-file', 'blob', stages[stage]], limit=1024*1024)
            if result.truncated:
                raise GitError('Merge input exceeds the 1 MiB limit.')
            texts.append(decode_bytes(result.stdout).text)
        working = read_text_file(path) if path.exists() else TextSnapshot(path, b'', '')
        return ConflictInputs(path, relative_path, state, *texts, working, path.exists(), self.operation())

    def save_conflict(self, inputs, text, *, stage=False):
        from commonUtils.persistence.text import write_text_file
        from commonUtils.persistence.merge import bounded
        bounded(text)
        self._check_text_attributes(inputs.relative_path)
        root = self.root().resolve()
        if inputs.path.is_symlink() or not inputs.path.resolve().is_relative_to(root):
            raise GitError("The working file location changed. Reopen the merge.")
        current = self.run(['ls-files', '--unmerged', '-z', '--', inputs.relative_path]).stdout
        if current != inputs.index_state:
            raise GitError('The Git conflict changed. Reopen the merge before applying.')
        content = inputs.working.encode(text)
        write_text_file(inputs.path, content, expected=inputs.working.original if inputs.existed else None)
        if stage:
            current = self.run(['ls-files', '--unmerged', '-z', '--', inputs.relative_path]).stdout
            unchanged = False
            if current == inputs.index_state:
                from commonUtils.runtime.streams import read_up_to
                with inputs.path.open('rb') as stream:
                    unchanged = read_up_to(stream, len(content) + 1) == content
            if not unchanged:
                raise GitError('Result saved, but the file or index changed before staging. Review it and stage manually.')
            self.stage([inputs.relative_path])
        return inputs.path
