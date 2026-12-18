"""Names of the evidence files each probe leaves in its app cache, copied out after every run."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .probes import BOOX_SD_WRITE_ENTRY, READER_APPEARANCE_ENTRY, UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_ENTRY

NATIVE_UI_TIMINGS = 'logistics-native-ui-timings.json'
# Written by the shared native UI harness for every probe that uses it.
NATIVE_UI_EVIDENCE = (
    'pdf-edge-left.png', 'pdf-edge-right.png', NATIVE_UI_TIMINGS, 'logistics-native-ui-error.txt',
    'logistics-native-ui-webview-counts.json', 'notes-discovery.png', 'notes-file-hold.png',
    'notes-compact-files.png', 'logistics-native-ui-fault.log', 'chat-laptop.png', 'reader-space.png',
    'notes-landing.png', 'notes-fullscreen.png', 'notes-reading-portrait.png', 'notes-reading-landscape-left.png',
    'notes-links-landscape-left.png', 'notes-links-portrait.png', 'notes-files-landscape-left.png',
    'notes-files-portrait.png', 'sync-portrait.png', 'sync-landscape-left.png')

SYNC_STATUS_SCREENSHOTS = tuple(
    f'sync-{orientation}-{destination}.png'
    for orientation in ('portrait', 'landscape-left')
    for destination in ('files-rclone', 'files-Network-shares', 'files-Local', 'progress')) + (
        'sync-landscape-right-progress.png',)


def _comic_guidance_evidence():
    directions = ('ltr', 'rtl')
    return NATIVE_UI_EVIDENCE + (
        'comic-guidance-progress.json', 'comic-guidance-failure.png',
        'comic-guidance-reduced-motion.png', 'comic-guidance-eink.png') + tuple(
        f'comic-guidance-{direction}-{theme}-{orientation}-{mode}.png'
        for direction in directions for theme in ('light', 'dark')
        for orientation in ('portrait', 'landscape-left') for mode in ('normal', 'full')) + tuple(
        f'comic-guidance-{direction}-frame-{frame}.png'
        for direction in directions for frame in ('start', 'end')) + tuple(
        f'comic-guidance-bitmap-{direction}-{mask}-{boundary}{suffix}.png'
        for direction in directions for mask in ('00', '10', '01', '11')
        for boundary in (-1, 1) for suffix in ('', '-thumbnail')) + tuple(
        f'comic-guidance-layout-{direction}-{part}{suffix}.png'
        for direction in directions for part in ('half-0', 'half-1', 'spread-0')
        for suffix in ('', '-thumbnail')) + tuple(
        f'comic-guidance-external-{direction}-{phase}.png'
        for direction in directions for phase in ('before', 'during')) + (
        'comic-guidance-os-static-ltr.png', 'comic-guidance-os-static-rtl.png',
        'comic-guidance-scene-return.png', 'comic-guidance-fold-portrait.png',
        'comic-guidance-fold-landscape-left.png')


def _documents_hub_evidence():
    return NATIVE_UI_EVIDENCE + (
        'documents-hub-header-collision.png', 'documents-hub-library-browser.png',
        'documents-hub-explorer-completion-list.png', 'documents-hub-explorer-completion-tiles.png',
        'documents-folder-portrait.png', 'documents-folder-landscape-left.png', 'workspaces-folder-heading.png',
        'documents-notes-library.png', 'workspaces-notebook-open.png') + tuple(
        f'documents-browser-search-{embedded}-{orientation}.png'
        for embedded in (True, False) for orientation in ('portrait', 'landscape-left', 'landscape-right')) + tuple(
        f'documents-hub-{orientation}-{panel}.png'
        for orientation in ('portrait', 'landscape-left')
        for panel in ('home', 'files', 'documents', 'libraries', 'search', 'settings'))


def _lockscreen_evidence():
    poses = ('portrait', 'landscape-left', 'landscape-right', 'portrait')
    names = [*(f'{index}-{pose}{suffix}' for index, pose in enumerate(poses) for suffix in ('', '-keyboard')),
             'unlock-keyboard']
    return tuple('lock-' + name + '.png' for name in names)


def _with_native_ui(*names):
    return NATIVE_UI_EVIDENCE + names


def _grid(pattern, **choices):
    """Every name ``pattern`` formats from the cartesian product of ``choices``, in nested order."""
    rows = [{}]
    for key, values in choices.items():
        rows = [dict(row, **{key: value}) for row in rows for value in values]
    return tuple(pattern.format(**row) for row in rows)


PORTRAIT_AND_LEFT = ('portrait', 'landscape-left')

# Evidence of probes identified by their exact entry point.
_EVIDENCE_BY_ENTRY = {
    BOOX_SD_WRITE_ENTRY: ('boox-sd-progress.json',),
    READER_APPEARANCE_ENTRY: ('reader-appearance-progress.json',) + _grid(
        'appearance-{provider}-{kind}.png', provider=('local', 'localcrypt'), kind=('comic', 'epub', 'pdf')),
    UNIFIED_PROGRESS_ANDROID_ENTRY: ('progress-fixture-epub-before.png', 'progress-fixture-epub-after.png'),
    UNIFIED_PROGRESS_ENTRY: _grid('progress-{document}-{phase}.png', phase=('before', 'after'),
                                  document=('fixture-cbz', 'fixture-zip', 'fixture-pdf')),
}

# Evidence of probes identified by their module name, whatever package holds them.
_EVIDENCE_BY_MODULE = {
    'video_chapters_probe': ('chapter-timeline.png',),
    'rotation_crash_probe': _with_native_ui('logistics-native-ui-rotation-trace.jsonl'),
    'comic_guidance_probe': _comic_guidance_evidence(),
    'drawer_privacy_probe': _grid('drawer-privacy-{side}-{phase}.png', side=('files', 'links'),
                                  phase=('open', 'returned', 'wrong', 'reopened')),
    'notes_rows_performance_probe': _with_native_ui('notes-performance-progress.json',
                                                    'notes-performance-window.json'),
    'speech_playback_probe': _with_native_ui('feedback-progress.json', 'speech-initialization.jsonl',
                                             'feedback-speech-complete.png', 'feedback-speech-failure.png'),
    'android_header_probe': _with_native_ui('android-header-startup.json'),
    'notes_markdown_feedback_probe': _with_native_ui('notes-markdown-progress.json', 'notes-markdown-tasks.json',
                                                     'notes-markdown-startup.log'),
    'folder_feedback_probe': _with_native_ui('folder-feedback-startup.json', 'folder-feedback-tasks.txt'),
    'lockscreen_probe': _lockscreen_evidence(),
    'links_images_voices_probe': _with_native_ui('feedback-progress.json', *(
        'feedback-' + name + '.png' for name in (
            '15-outgoing', '15-loading', '15-backlinks', '15-landscape-left', '15-portrait', '16-list',
            '16-tiles', '16-information', '16-landscape-left', '17-settings', 'failure'))),
    'notes_search_probe': _with_native_ui(*_grid('notes-search-{pose}-{scope}.png', pose=PORTRAIT_AND_LEFT,
                                                 scope=('names', 'documents'))),
    'chat_settings_probe': _with_native_ui('chat-settings-hidden.png', *_grid(
        'chat-settings-{pose}-{panel}.png', pose=PORTRAIT_AND_LEFT, panel=('server', 'limits', 'device'))),
    'mobile_feedback_probe': _with_native_ui(*(f'feedback-{name}.png' for name in (
        'notes-portrait', 'notes-landscape-left', 'help', 'more', 'about-loading', 'about-ready', 'licenses',
        'licenses-landscape'))),
    'documents_search_probe': _with_native_ui(*_grid('documents-search-{pose}.png', pose=PORTRAIT_AND_LEFT)),
    'documents_hub_probe': _documents_hub_evidence(),
    'file_transfer_probe': _with_native_ui('file-transfer-progress.png'),
    'document_creation_probe': _with_native_ui('creation-landscape-left.png', 'creation-portrait.png', *_grid(
        'creation-{panel}-{pose}.png', panel=('formats', 'name', 'change-format', 'locations', 'location', 'folders'),
        pose=('portrait', 'landscape-left', 'landscape-right'))),
    'sync_status_probe': _with_native_ui(*SYNC_STATUS_SCREENSHOTS),
}
# This probe runs the Chat settings and Notes search probes in one app.
_EVIDENCE_BY_MODULE['chat_notes_feedback_probe'] = tuple(dict.fromkeys((
    *_EVIDENCE_BY_MODULE['chat_settings_probe'], *_EVIDENCE_BY_MODULE['notes_search_probe'],
    'chat-settings-result.json', 'notes-search-result.json')))


def expected_evidence(entry):
    """Every evidence file the probe at ``entry`` may write into its app cache."""
    if entry in _EVIDENCE_BY_ENTRY:
        return _EVIDENCE_BY_ENTRY[entry]
    module = entry.rpartition('.')[2] if '.' in entry else None
    return _EVIDENCE_BY_MODULE.get(module, NATIVE_UI_EVIDENCE)
