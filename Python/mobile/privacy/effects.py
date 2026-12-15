"""Named feature effects at the host privacy boundary; no permission decisions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


def retire_stale_content(app):
    """Retire revoked sources; dirty drafts retain their own protected lifetime."""
    from ..hubs.controls import refresh_private_card_artwork
    refresh_private_card_artwork(app, visible=False)
    hub = getattr(app, '_hub_controller', None)
    if hub is not None:
        hub.credentials_changed()
    output = getattr(app, 'audio_output', None)
    if output is not None:
        # Publication may be a queued startup/metadata update after a fresh Play.
        # Reject stale consent; current scope/locks/outputs and revoked sources
        # decide whether playback must stop. Do not pause by notification alone.
        output.invalidate(pause=False)
    video = getattr(app, 'video_player', None)
    if video is not None:
        video.retire_stale()
    from features.notebooks.documents.mobile.workspace import retire_stale_notebooks
    retire_stale_notebooks(app)
    app.credential_document_lists.refresh()
    app.retire_private_comic_batch(stale_only=True)
    private = getattr(app, 'private_sessions', None)
    if private is not None:
        private.revoke_stale()
    if hasattr(app, 'cloud_view'):
        app.clear_private_catalog()
        app.cloud_rows = {}
        app.cloud_entries.items = []
        app.cloud_open_remote = None
        app.cloud_location.value = app.cloud_path = ''
    app.refresh_folder_actions()
    from features.reading.speech.mobile.media.controls import enforce_privacy
    enforce_privacy(app)
    if not getattr(getattr(app, 'screen_privacy', None), 'folder_work_paused', False):
        refresh_private_card_artwork(app, visible=True)


def dismiss_floating_panels(app):
    """Remove native windows before updating the authentication root."""
    for overlay in tuple(getattr(app, '_speech_overlays', ())):
        # Retiring overlays still own visible native surfaces during animation.
        # Detach first, before owner callbacks can reenter layout or navigation.
        overlay.close()
        if getattr(overlay.panel, 'overlay', None) is overlay:
            overlay.panel.hide()
