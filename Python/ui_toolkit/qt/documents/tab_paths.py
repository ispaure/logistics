"""Desktop path actions for tabs that expose a public local resource."""

from pathlib import Path

from commonUtils.ui import pyside as qt


def local_tab_path(path, provider=None):
    """Resolve only public local identities for tab clipboard and reveal commands."""
    if not path or getattr(provider, 'private', False) or getattr(provider, 'remote_storage', False):
        return None
    path = Path(path)
    if not path.is_absolute():
        from commonUtils.runtime.resources.local import LocalFiles
        if not isinstance(provider, LocalFiles):
            return None
        try:
            path = provider.root / provider.relative(path)
        except (OSError, TypeError, ValueError):
            return None
    return path


def copy_local_path(path):
    if path is not None:
        qt.QApplication.clipboard().setText(str(path))


def local_tab_actions(resolve_path, parent):
    """Recheck storage admission when a popup action is actually invoked."""
    if resolve_path() is None:
        return ()

    def reveal():
        path = resolve_path()
        if path is not None:
            from commonUtils.ui import desktop_actions
            try:
                desktop_actions.reveal(path)
            except (OSError, RuntimeError) as error:
                qt.QMessageBox.warning(parent, 'Reveal in Browser', str(error))

    return (('Reveal in Browser', reveal), ('Copy Path', lambda: copy_local_path(resolve_path())))
