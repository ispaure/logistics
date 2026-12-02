"""One link spelling, precedence and ambiguity policy for navigation/connections."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import posixpath
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from commonUtils.formats.markdown import link_path_names
from commonUtils.runtime.operations import check_cancelled


class AmbiguousLink(ValueError):
    """Multiple existing files match one short link."""


def resolve_link(current, target, *, root, contained, exists, suffix_matches,
                 cancelled=lambda: False):
    """Resolve against live probes or a detached inventory, without choosing I/O."""
    check_cancelled(cancelled)
    link = urlsplit(target)
    if link.scheme or link.netloc or link.query or link.path.startswith(('/', '\\')) or '\\' in link.path:
        raise ValueError('Choose a note inside this Notes Library.')
    current = contained(current)
    if not link.path:
        return current, link.fragment
    for name in link_path_names(link.path):
        explicit = any(part in {'.', '..'} for part in name.split('/'))
        suffix = PurePosixPath(name).suffix
        names = [name] if suffix.lower() in {'.md', '.markdown'} else [name, name + '.md', name + '.markdown']
        for lookup in names:
            candidates = [contained(posixpath.normpath(posixpath.join(posixpath.dirname(current), lookup)))]
            if not explicit:
                candidates.append(contained(posixpath.normpath(posixpath.join(root, lookup))))
            for candidate in dict.fromkeys(candidates):
                check_cancelled(cancelled)
                if exists(candidate):
                    return candidate, link.fragment
        if explicit:
            continue
        for lookup in (names if suffix else names[1:]):
            matches = list(dict.fromkeys(suffix_matches(lookup)))
            check_cancelled(cancelled)
            if len(matches) == 1:
                return contained(matches[0]), link.fragment
            if matches:
                raise AmbiguousLink('Several notes match this link. Use a path from the Notes Library root.')
    raise ValueError('Note not found in this Notes Library.')
