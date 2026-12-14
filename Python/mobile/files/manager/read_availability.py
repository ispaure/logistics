"""Whether offline file reads may run while cloud or transfer work holds the host."""


def local_read_available(app, *, private=True):
    """Offline reads may share a managed transfer; credential operations still wait."""
    return (app.active_host and not getattr(app, '_storage_changing', False) and (not private or not getattr(app, 'cloud_busy', False)
            or getattr(app, 'transfer_busy', False) or getattr(app, 'remote_read_busy', False)))


def ordinary_local_copies(copies):
    from services.documents.mobile_reading import reading_capabilities
    capabilities = reading_capabilities(copies)
    return capabilities.offline and not capabilities.private and not capabilities.remote
