"""Bounded IDE queries. No Qt widgets or project code execution."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import os
import re
from threading import Lock
from features.ide.projects.registrations import is_excluded

# Jedi's caches are process-global; different projects must serialize requests.
_analysis_lock = Lock()


def analyze(project, path, code, line, column, kind='definition'):
    try:
        import jedi
    except ImportError as error:
        raise RuntimeError('Python intelligence is unavailable. Synchronize the application dependencies; text editing remains available.') from error
    if len(code) > 1024 * 1024:
        raise ValueError('Analysis is limited to 1,048,576 source characters.')
    with _analysis_lock:
        context = jedi.Project(str(project.root), added_sys_path=project.sources(),
                               environment_path=project.environment(), load_unsafe_extensions=False)
        script = jedi.Script(code=code, path=str(path), project=context)
        automatic = kind == 'navigate'
        if automatic:
            declarations = script.get_names(all_scopes=True, definitions=True, references=False)
            lines = code.splitlines()
            kind = 'usages' if any(
                name.type in ('function', 'class') and name.line == line
                and re.fullmatch(r'\s*(?:async\s+)?(?:def|class)\s+', lines[line - 1][:name.column])
                and name.column <= column <= name.column + len(name.name)
                for name in declarations) else 'definition'
        if kind == 'usages':
            names = script.get_references(line, column, include_builtins=False, scope='project')
            names = [name for name in names if not name.is_definition()
                     and name.module_path and usage_in_project(project, name.module_path)]
        elif kind == 'symbols':
            names = script.get_names(all_scopes=True, definitions=True, references=False)
        elif kind == 'completion':
            return [(name.name, name.complete) for name in script.complete(line, column)][:100]
        elif kind == 'help':
            return '\n\n'.join(name.docstring() for name in script.infer(line, column))[:12000]
        else:
            names = script.goto(line, column, follow_imports=True, follow_builtin_imports=False)
            if not names:
                names = script.infer(line, column)
        targets = list(dict.fromkeys(
            (str(name.module_path), name.line or 1, name.column or 0, name.name)
            for name in names if name.module_path))[:200]
        return {'kind': kind, 'targets': targets} if automatic else targets


def usage_in_project(project, path):
    """Only display references within this project and outside configured exclusions."""
    try:
        relative = Path(path).resolve().relative_to(project.root.resolve())
    except ValueError:
        return False
    return not is_excluded(relative, project.excluded_paths, project.excluded_patterns)


def project_files(project, query='', *, cancelled=lambda: False, limit=500):
    results = []
    visited = 0
    exclusions = project.excluded_paths, project.excluded_patterns
    for root, directories, files in os.walk(project.root, followlinks=False):
        visited += 1
        if visited >= 100000 or cancelled():
            break
        relative = Path(root).relative_to(project.root)
        directories[:] = [name for name in directories if not is_excluded(relative / name, *exclusions)
                          and not (Path(root) / name).is_symlink()]
        for name in files:
            visited += 1
            path = relative / name
            if not is_excluded(path, *exclusions) and query.casefold() in str(path).casefold():
                results.append(str(path))
                if len(results) >= limit:
                    return results
            if visited >= 100000 or cancelled():
                return results
    return results
