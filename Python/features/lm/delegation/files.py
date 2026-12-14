"""Descriptor-relative I/O for independently approved local capabilities."""

from contextlib import contextmanager
import os
from pathlib import Path
import stat
from unicodedata import normalize
from uuid import uuid4

from commonUtils.persistence.publication import save_transaction
from commonUtils.persistence.text import FileConflictError
from features.ide.projects.registrations import is_excluded


class Denied(ValueError):
    pass


def relative_path(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 4096 or Path(value).is_absolute()
            or any(c in value for c in ('\\', ':')) or not value.isprintable()
            or any(part in ('', '.', '..') for part in value.split('/'))):
        raise Denied('Use a canonical project-relative file name.')
    return Path(value)


@contextmanager
def directory(path):
    """Open every ancestor from the filesystem root without following a link."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def identity(info):
    return info.st_dev, info.st_ino


def read_regular(parent, name, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise Denied('Only regular files with a single link are available.')
        if info.st_size > limit:
            raise Denied('File exceeds its size limit.')
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise Denied('File exceeds its size limit.')
        return data, info


class ScopedFiles:
    def __init__(self, project, private_root):
        if not hasattr(os, 'fwalk') or not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
            raise Denied('Scoped file access requires no-follow directory descriptors on this platform.')
        root = Path(project.root_path)
        if (not root.is_absolute() or root.resolve(strict=True) != root
                or '.git' in str(root).casefold().split('/') or root == Path(root.anchor)):
            raise Denied('Approve an absolute, nonlinked local folder outside Git metadata.')
        # Exclude the whole private application tree, including grants, run journals
        # and project registrations, even when the requested scope is an ancestor.
        private = private_root.resolve()
        # samefile also recognizes case aliases on case-insensitive volumes.
        if (any(parent.samefile(root) for parent in (private, *private.parents) if parent.exists())
                or private.exists() and any(parent.samefile(private) for parent in (root, *root.parents))):
            raise Denied('Choose a scope separate from Logistics private application data.')
        self.root = root
        self.rules = tuple(normalize('NFC', rule.casefold()) for rule in [*project.excluded_paths, '.git'])
        self.patterns = tuple(normalize('NFC', pattern.casefold()) for pattern in project.excluded_patterns)
        with directory(root) as fd:
            self.identity = identity(os.fstat(fd))

    def relative(self, value):
        path = relative_path(value)
        if is_excluded(Path(normalize('NFC', value.casefold())), self.rules, self.patterns):
            raise Denied('This path is excluded from the project.')
        return path

    @contextmanager
    def parent(self, relative='.'):
        with directory(self.root) as root_fd:
            if identity(os.fstat(root_fd)) != self.identity:
                raise Denied('The approved folder has changed.')
            fd = os.dup(root_fd)
            try:
                for part in Path(relative).parts:
                    child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    os.close(fd)
                    fd = child
                yield fd
            finally:
                os.close(fd)

    def check(self, value, *, regular=False):
        path = self.relative(value)
        with self.parent(path.parent) as fd:
            info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            if not regular and stat.S_ISDIR(info.st_mode):
                return self.root / path
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise Denied('Linked and special files are unavailable.')
        return self.root / path

    def read(self, value, limit):
        path = self.relative(value)
        with self.parent(path.parent) as fd:
            return read_regular(fd, path.name, limit)[0]

    def walk(self):
        with self.parent() as fd:
            for folder, dirs, files, _ in os.fwalk('.', dir_fd=fd, follow_symlinks=False):
                yield self.root / folder, dirs, files

    def replace(self, value, expected, content):
        """Use the shared validate-stage-verify-validate-publish transaction.

        Bind both rename operands to a checked parent fd throughout publication.
        """
        path = self.relative(value)
        with self.parent(path.parent) as fd:
            staged = '.lm-' + uuid4().hex
            allocated = False
            mode = 0

            def validate():
                nonlocal mode
                with self.parent(path.parent) as current:
                    if identity(os.fstat(current)) != identity(os.fstat(fd)):
                        raise FileConflictError('The containing folder changed.')
                actual, info = read_regular(fd, path.name, len(expected))
                if actual != expected or not info.st_mode & 0o222:
                    raise FileConflictError('The file changed or is read-only.')
                mode = stat.S_IMODE(info.st_mode)

            def stage():
                nonlocal allocated
                flags = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY
                with os.fdopen(os.open(staged, flags, 0o600, dir_fd=fd), 'wb') as out:
                    allocated = True
                    out.write(content)
                    out.flush()
                    os.fchmod(out.fileno(), mode)
                    os.fsync(out.fileno())

            def verify():
                if read_regular(fd, staged, len(content))[0] != content:
                    raise FileConflictError('Staged content changed.')

            def publish():
                nonlocal allocated
                os.replace(staged, path.name, src_dir_fd=fd, dst_dir_fd=fd)
                allocated = False

            def cleanup():
                if allocated:
                    try:
                        os.unlink(staged, dir_fd=fd)
                    except FileNotFoundError:
                        pass

            save_transaction(stage=stage, verify=verify, validate=validate, publish=publish, cleanup=cleanup)
