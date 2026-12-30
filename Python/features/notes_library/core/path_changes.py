"""Pure path and history projection after a published library mutation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PathChange:
    source: str | None = None
    destination: str | None = None
    deleted: str | None = None
    landing_note: tuple[str, str] | None = None
    rewritten: tuple[str, ...] = ()
    reference_errors: tuple[str, ...] = ()

    def removes(self, path):
        return bool(path is not None and self.deleted is not None and
                    (path == self.deleted or path.startswith(self.deleted + '/')))

    def remap(self, path):
        if self.landing_note is not None and path == self.landing_note[0]:
            return self.landing_note[1]
        if path is not None and self.source is not None and self.destination is not None and (
                path == self.source or path.startswith(self.source + '/')):
            return self.destination + path[len(self.source):]
        return path

    def reload_path(self, current):
        """Reload an open document only when its path or contents changed."""
        if current is None or self.removes(current):
            return None
        updated = self.remap(current)
        return updated if updated != current or current in self.rewritten else None

    def tree_state(self, expanded, selected, *, reveal):
        """Follow surviving paths and preserve the latest selection for background copies."""
        folders = {self.remap(path) for path in expanded if not self.removes(path)}
        if reveal:
            return folders, self.destination
        return folders, None if self.removes(selected) else self.remap(selected)

    def reference_moves(self):
        """Move the folder context, then update the landing note's basename."""
        yield self.source, self.destination
        if self.landing_note is not None:
            before, after = self.landing_note
            yield self.destination + before[len(self.source):], after

    def history(self, paths, index):
        """Preserve visit occurrences and the cursor, even for repeated paths."""
        retained = sum(not self.removes(path) for path in paths[:index + 1]) - 1
        return [self.remap(path) for path in paths if not self.removes(path)], retained

    def positions(self, positions):
        return {self.remap(path): value for path, value in positions.items()
                if not self.removes(path)}


@dataclass
class MutationResult:
    """A committed filesystem result survives refresh/reference failures."""
    change: PathChange
    folders: list = field(default_factory=list)
    refresh_errors: list = field(default_factory=list)
    reference_errors: list = field(default_factory=list)
