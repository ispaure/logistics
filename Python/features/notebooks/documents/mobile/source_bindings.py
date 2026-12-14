"""Phone-storage view of notebook source bindings: relocated ordinary references and remembered sources."""


def notebook_binding(recovery, key):
    from features.notebooks.documents.source_binding import binding_path
    return binding_path(recovery, key)


def notebook_source_binding(recovery, key):
    """Ordinary recovery references only; private sessions never call this adapter."""
    from pathlib import Path
    from features.notebooks.documents.source_binding import read_binding
    value = read_binding(recovery, key)
    if value is None:
        return None, None
    source_root = value['root']
    relative = Path(value['path'])
    from services.documents.phone_storage_paths import split_alias
    from services.documents.progress_identity import local_document_path
    private_root = Path(recovery.root).parent
    if split_alias(source_root) is not None:
        return local_document_path(private_root, source_root), value
    original = Path(source_root) / relative
    relocated = local_document_path(private_root, original)
    if relocated == original:
        return Path(source_root), value
    from services.documents.phone_storage_paths import enabled, storage_reference
    from services.documents.migrations.mobile_layout import legacy_reference
    if enabled(private_root) and split_alias(storage_reference(private_root, relocated)) is not None:
        from commonUtils.filesystem.snapshots import file_revision
        _, binding = legacy_reference(private_root, relocated.resolve())
        if binding is not None and value.get('revision') == binding[0]:
            current = list(file_revision(relocated))
            if current[:4] == binding[1][:4]:
                value = dict(value, revision=current)
    relocated_root = local_document_path(private_root, source_root)
    if relocated.is_relative_to(relocated_root):
        return relocated_root, dict(value, path=relocated.relative_to(relocated_root).as_posix())
    return relocated.parent, dict(value, path=relocated.name)


def remember_notebook_resource(document):
    """Publish ordinary references and return a rollback for this exact write."""
    from pathlib import Path
    from features.notebooks.documents.source_binding import remember_source
    from services.documents.phone_storage_paths import storage_reference
    return remember_source(document, lambda root: storage_reference(Path(document.recovery.root).parent, root))
