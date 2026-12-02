"""Parse and present Git patches independently of Qt and Git execution."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field
import re


@dataclass(frozen=True)
class DiffLine:
    text: str
    old: str = ''
    new: str = ''
    kind: str = ''


@dataclass
class DiffView:
    lines: list[DiffLine] = field(default_factory=list)
    raw_lines: list[DiffLine] = field(default_factory=list)
    hunks: list[tuple[int, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    added: int = 0
    removed: int = 0

    @property
    def text(self):
        return '\n'.join(line.text for line in self.lines)

    @property
    def raw_text(self):
        return '\n'.join(line.text for line in self.raw_lines)

    @property
    def summary(self):
        counts = f'{len(self.hunks)} hunk{"s" if len(self.hunks) != 1 else ""} · +{self.added} added · −{self.removed} removed' if self.hunks else 'No text hunks'
        return ' · '.join([counts, *dict.fromkeys(self.notes)])


_HUNK_HEADER = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
_NOTICE_PREFIXES = {
    'diff --cc ': 'combined',
    'diff --combined ': 'combined',
    'new file mode ': 'new_file',
    'deleted file mode ': 'deleted_file',
    'old mode ': 'mode_change',
    'rename from ': 'rename_from',
    'rename to ': 'rename_to',
    'Binary files ': 'binary',
    'GIT binary patch': 'binary',
}


@dataclass(frozen=True, slots=True)
class _PatchLine:
    index: int
    old: int | None = None
    new: int | None = None
    kind: str = ''


@dataclass
class _PatchHunk:
    header_index: int
    path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[_PatchLine] = field(default_factory=list)


@dataclass
class _PatchFile:
    is_git_diff: bool = False
    path: str = ''
    hunks: list[_PatchHunk] = field(default_factory=list)
    leading_newline_markers: int = 0
    notices: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class _ParsedPatch:
    raw_lines: list[str]
    files: list[_PatchFile]
    recognized: bool
    incomplete_hunk: bool


def _parse_patch(patch: str) -> _ParsedPatch:
    raw_lines = patch.split('\n')
    patch_file = _PatchFile()
    files = [patch_file]
    hunk = None
    in_hunk = recognized = False

    for index, line in enumerate(raw_lines):
        match = _HUNK_HEADER.match(line)
        if match:
            old, old_left = int(match[1]), int(match[2] or 1)
            new, new_left = int(match[3]), int(match[4] or 1)
            hunk = _PatchHunk(index, patch_file.path, old, old_left, new, new_left)
            patch_file.hunks.append(hunk)
            recognized = in_hunk = True
        elif in_hunk and line.startswith(('+', '-', ' ')):
            if line[0] == '+':
                hunk.lines.append(_PatchLine(index, new=new, kind='add'))
                new += 1
                new_left -= 1
            elif line[0] == '-':
                hunk.lines.append(_PatchLine(index, old=old, kind='remove'))
                old += 1
                old_left -= 1
            else:
                hunk.lines.append(_PatchLine(index, old, new))
                old += 1
                new += 1
                old_left -= 1
                new_left -= 1
            in_hunk = old_left > 0 or new_left > 0
        elif line.startswith('\\ No newline at end of file'):
            if hunk is None:
                patch_file.leading_newline_markers += 1
            else:
                hunk.lines.append(_PatchLine(index, kind='note'))
        elif line.startswith('diff --git '):
            patch_file = _PatchFile(is_git_diff=True)
            files.append(patch_file)
            recognized = True
            in_hunk = False
            hunk = None
        elif line.startswith(('--- ', '+++ ')):
            path = line[4:]
            if path != '/dev/null':
                patch_file.path = path.removeprefix('a/').removeprefix('b/')
        elif line.startswith('['):
            if 'truncated' in line.lower():
                patch_file.notices.append(('truncated', line.strip('[]')))
        else:
            for prefix, kind in _NOTICE_PREFIXES.items():
                if line.startswith(prefix):
                    patch_file.notices.append((kind, line[len(prefix):]))
                    if kind == 'combined':
                        recognized = True
                    break

    return _ParsedPatch(raw_lines, files, recognized, in_hunk and (old_left > 0 or new_left > 0))


_NOTICE_LABELS = {
    'combined': 'Combined merge diff; double-click the conflicted file to Resolve conflict, or select Raw for review',
    'new_file': 'Added file',
    'deleted_file': 'Deleted file',
    'mode_change': 'File permissions changed',
    'rename_from': 'Renamed from {}',
    'rename_to': 'Renamed to {}',
    'binary': 'Binary file changed; text preview unavailable',
    'truncated': '{}',
}


def _line_span(start: int, count: int) -> str:
    if count == 0:
        return 'empty'
    if count == 1:
        return str(start)
    return f'{start}–{start + count - 1}'


def _format_preview(parsed: _ParsedPatch) -> DiffView:
    view = DiffView()
    annotated_rows: list[DiffLine | None] = [None] * len(parsed.raw_lines)
    multiple_files = sum(patch_file.is_git_diff for patch_file in parsed.files) > 1
    newline_notice = DiffLine('No newline at end of file', kind='note')

    for patch_file in parsed.files:
        view.notes.extend(_NOTICE_LABELS[kind].format(detail) for kind, detail in patch_file.notices)
        view.lines.extend([newline_notice] * patch_file.leading_newline_markers)
        for hunk in patch_file.hunks:
            old_span = _line_span(hunk.old_start, hunk.old_count)
            new_span = _line_span(hunk.new_start, hunk.new_count)
            label = f'Hunk {len(view.hunks) + 1} · Original {old_span} → New {new_span}'
            if multiple_files and hunk.path:
                label += ' · ' + hunk.path
            if view.lines:
                view.lines.append(DiffLine(''))
            view.hunks.append((len(view.lines), label))
            view.lines.append(DiffLine(label, kind='hunk'))
            annotated_rows[hunk.header_index] = DiffLine(parsed.raw_lines[hunk.header_index], kind='hunk')

            for line in hunk.lines:
                if line.kind == 'note':
                    view.lines.append(newline_notice)
                    continue
                row = DiffLine(
                    parsed.raw_lines[line.index],
                    '' if line.old is None else str(line.old),
                    '' if line.new is None else str(line.new),
                    line.kind,
                )
                annotated_rows[line.index] = row
                view.lines.append(row)
                view.added += line.kind == 'add'
                view.removed += line.kind == 'remove'

    view.raw_lines = [row if row is not None else DiffLine(text) for text, row in zip(parsed.raw_lines, annotated_rows)]
    if parsed.incomplete_hunk:
        view.notes.append('Incomplete patch; select Raw to inspect the captured output')
    if not view.lines:
        view.lines.append(DiffLine(view.summary if parsed.recognized else view.raw_text or 'No differences.'))
    return view


def present_diff(patch: str) -> DiffView:
    """Hide patch plumbing, retaining hunk content and exact old/new positions."""
    return _format_preview(_parse_patch(patch))
