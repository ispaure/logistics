"""Catalogue of focused native probes: each probe's QA bundle, entry point and result file."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from typing import NamedTuple

STORAGE_QA_BUNDLE = 'io.github.ispaure.logisticsstorageqa'
NOTEBOOK_QA_BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
UNIFIED_PROGRESS_BUNDLE = 'io.github.ispaure.logisticsunifiedprogressqa'
BOOX_SD_WRITE_BUNDLE = 'io.github.ispaure.logisticssdqa'
# Probes may only replace one of these disposable identities, never the main app.
QA_BUNDLES = frozenset({
    STORAGE_QA_BUNDLE, NOTEBOOK_QA_BUNDLE, UNIFIED_PROGRESS_BUNDLE, BOOX_SD_WRITE_BUNDLE,
    'io.github.ispaure.logisticsloadingcancelqa', 'io.github.ispaure.logisticsnotesauditqa',
    'io.github.ispaure.logisticscreationqa', 'io.github.ispaure.logisticsrawinkqa',
    'io.github.ispaure.logisticscomicqa', 'io.github.ispaure.logisticsclipboardqa',
    'io.github.ispaure.logisticsfeaturesqa', 'io.github.ispaure.logisticsreaderspaceqa',
    'io.github.ispaure.logisticsviewerlayoutqa'})


def entry_point(module):
    """The importable entry point of a probe module in the native test package."""
    return 'tests.logisticsmobile.' + module


DEFAULT_ENTRY = entry_point('document_storage_probe')
DEFAULT_RESULT = 'document-storage-result.json'
UNIFIED_PROGRESS_ENTRY = entry_point('unified_progress_probe')
UNIFIED_PROGRESS_ANDROID_ENTRY = entry_point('unified_progress_android_probe')
UNIFIED_PROGRESS_VIDEO_ENTRY = entry_point('unified_progress_video_probe')
UNIFIED_PROGRESS_RESULT = 'unified-progress-result.json'
WORKSPACE_MOVE_ENTRY = entry_point('workspace_move_probe')
READER_APPEARANCE_ENTRY = entry_point('reader_appearance_probe')
BOOX_SD_WRITE_ENTRY = entry_point('boox_sd_write_probe')
NATIVE_SUITE_RESULT = 'logistics-native-ui-result.json'
NOTEBOOK_RESULT = 'notebook-result.json'
# These probes report a checkpoint, are restarted and must report again from a new process.
RESTARTING_PROGRESS_ENTRIES = (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY)


class Probe(NamedTuple):
    """Where a probe runs and where its app writes the final result."""
    entry_point: str
    result_name: str
    bundle: str = STORAGE_QA_BUNDLE

    def run_options(self, **extra):
        return dict(bundle=self.bundle, entry_point=self.entry_point, result_name=self.result_name, **extra)


def _probe(module, result_name, bundle=STORAGE_QA_BUNDLE):
    return Probe(entry_point(module), result_name, bundle)


def _notebook_qa(module, result_name):
    return _probe(module, result_name, NOTEBOOK_QA_BUNDLE)


RAPID_INK_PROBE = _notebook_qa('notebook_rapid_ink_probe', 'notebook-rapid-ink-result.json')

# Probes that run unchanged on iOS and Android, in the CLI's documented order.
SHARED_PROBES = {
    'comic-guidance': _probe('comic_guidance_probe', 'comic-guidance-result.json', 'io.github.ispaure.logisticscomicqa'),
    'workspace-edges': _notebook_qa('workspace_edges_probe', 'workspace-edges-result.json'),
    'loading-cancel': _probe('loading_cancel_probe', 'loading-cancel-result.json', 'io.github.ispaure.logisticsloadingcancelqa'),
    'mobile-feedback': _probe('mobile_feedback_probe', 'mobile-feedback-result.json'),
    'documents-search': _notebook_qa('documents_search_probe', 'documents-search-result.json'),
    'filename-search': _probe('filename_search_probe', 'filename-search-result.json'),
    'documents-hub': _notebook_qa('documents_hub_probe', 'documents-hub-result.json'),
    'file-transfer': _notebook_qa('file_transfer_probe', 'file-transfer-result.json'),
    'notes-dataview': _notebook_qa('dataview_probe', 'dataview-result.json'),
    'notes-kanban': _notebook_qa('kanban_probe', 'kanban-result.json'),
    'notes-audit': _probe('notes_audit_probe', 'notes-audit-result.json', 'io.github.ispaure.logisticsnotesauditqa'),
    'notes-library': _notebook_qa('notes_library_probe', 'notes-library-result.json'),
    'notes-workspace': _notebook_qa('notes_workspace_probe', 'notes-workspace-result.json'),
    'rclone-transfer': _notebook_qa('rclone_transfer_probe', 'rclone-transfer-result.json'),
    'markdown-typography': _probe('markdown_typography_probe', 'markdown-typography-result.json'),
    'chat-laptop': _probe('chat_laptop_probe', 'chat-laptop-result.json'),
    'chat-settings': _probe('chat_settings_probe', 'chat-settings-result.json'),
    'notes-search': _probe('notes_search_probe', 'notes-search-result.json'),
    'chat-notes-feedback': _probe('chat_notes_feedback_probe', 'chat-notes-feedback-result.json'),
    'notebook-laptop': _probe('notebook_laptop_probe', 'notebook-laptop-result.json'),
    'notebook-geometry': _notebook_qa('notebook_geometry_probe', 'notebook-geometry-result.json'),
    'editor-keyboard': _probe('editor_keyboard_probe', 'editor-keyboard-evidence/result.json'),
    'hardware-input': _probe('hardware_input_probe', 'hardware-input-result.json', 'io.github.ispaure.logisticsclipboardqa'),
    'storage': Probe(DEFAULT_ENTRY, DEFAULT_RESULT),
    'reader-space': _probe('reader_space_probe', 'reader-space-result.json', 'io.github.ispaure.logisticsreaderspaceqa'),
    'reader-appearance': Probe(READER_APPEARANCE_ENTRY, 'reader-appearance-result.json'),
    'skin-appearance': _probe('skin_appearance_probe', 'skin-appearance-result.json'),
    'viewer-layout': _probe('viewer_layout_probe', 'viewer-layout-result.json', 'io.github.ispaure.logisticsviewerlayoutqa'),
    'reader-title': _probe('reader_title_probe', 'viewer-layout-result.json', 'io.github.ispaure.logisticsviewerlayoutqa'),
    'unified-progress-video': Probe(UNIFIED_PROGRESS_VIDEO_ENTRY, UNIFIED_PROGRESS_RESULT, UNIFIED_PROGRESS_BUNDLE),
    'video-chapters': _probe('video_chapters_probe', 'video-chapters-result.json'),
    'recent-deletion': _probe('recent_deletion_probe', 'recent-deletion-result.json'),
    'notebook': _notebook_qa('notebook_probe', NOTEBOOK_RESULT),
    'documents': _notebook_qa('document_workspace_probe', 'document-workspace-result.json'),
    'localcrypt': _notebook_qa('localcrypt_probe', 'localcrypt-result.json'),
    'workspace-move': Probe(WORKSPACE_MOVE_ENTRY, 'workspace-move-result.json', NOTEBOOK_QA_BUNDLE),
    'notes-folders': _notebook_qa('notes_folders_probe', 'notes-folders-result.json'),
    'folder-feedback': _notebook_qa('folder_feedback_probe', 'folder-feedback-result.json'),
    'notes-markdown-feedback': _notebook_qa('notes_markdown_feedback_probe', 'notes-markdown-feedback-result.json'),
    'links-images-voices': _notebook_qa('links_images_voices_probe', 'links-images-voices-result.json'),
    'speech-playback': _notebook_qa('speech_playback_probe', 'speech-playback-result.json'),
    'playlist-speech': _notebook_qa('playlist_speech_probe', 'playlist-speech-result.json'),
    'native-suite': _notebook_qa('native_suite_probe', NATIVE_SUITE_RESULT),
    'rotation-crash': _notebook_qa('rotation_crash_probe', NATIVE_SUITE_RESULT),
    'first-tap': _notebook_qa('first_tap_probe', 'first-tap-result.json'),
    'storage-selector': _notebook_qa('storage_selector_probe', 'storage-selector-result.json'),
    'notes-fullscreen': _notebook_qa('notes_fullscreen_probe', 'notes-fullscreen-result.json'),
    'notes-drawers': _notebook_qa('notes_drawers_probe', 'notes-drawers-result.json'),
    'notes-header': _notebook_qa('notes_header_probe', 'notes-header-result.json'),
    'documentation-header': _notebook_qa('documentation_header_probe', 'documentation-header-result.json'),
    'android-header': _notebook_qa('android_header_probe', 'android-header-result.json'),
    'sync-status': _notebook_qa('sync_status_probe', 'sync-status-result.json'),
    'control-center': _notebook_qa('control_center_probe', 'control-center-result.json'),
    'creation': _probe('document_creation_probe', 'document-creation-evidence/result.json', 'io.github.ispaure.logisticscreationqa'),
    'features': _probe('features_probe', 'features-result.json', 'io.github.ispaure.logisticsfeaturesqa'),
    'pdf-annotation': _notebook_qa('pdf_annotation_probe', 'pdf-annotation-result.json'),
    'notebook-rapid-ink': RAPID_INK_PROBE,
}

# Probes whose entry point differs by platform.
PLATFORM_PROBES = {
    'unified-progress': dict(
        ios=Probe(UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_RESULT, UNIFIED_PROGRESS_BUNDLE),
        android=Probe(UNIFIED_PROGRESS_ANDROID_ENTRY, UNIFIED_PROGRESS_RESULT, UNIFIED_PROGRESS_BUNDLE)),
    'notebook-memory': dict(
        ios=_notebook_qa('notebook_apple_memory_probe', 'notebook-memory-result.json'),
        android=_notebook_qa('notebook_memory_probe', 'notebook-memory-result.json')),
}

# Probes that exist only on Android. Physical-device probes still need --device.
ANDROID_PROBES = {
    'notebook-input': _notebook_qa('notebook_input_probe', 'notebook-input-result.json'),
    'notebook-soak': _notebook_qa('notebook_soak_probe', 'notebook-memory-result.json'),
    'notebook-load': _notebook_qa('notebook_load_probe', 'notebook-memory-result.json'),
    'boox-raw-ink': _probe('boox_raw_ink_probe', 'boox-raw-ink-result.json', 'io.github.ispaure.logisticsrawinkqa'),
    'boox-preview': _probe('boox_preview_probe', 'boox-preview-result.json', 'io.github.ispaure.logisticsrawinkqa'),
    'boox-sd-write': Probe(BOOX_SD_WRITE_ENTRY, 'boox-sd-write-result.json', BOOX_SD_WRITE_BUNDLE),
}

# Android probe with its own host fixture server; the CLI runs it inside that fixture.
DOWNLOAD_RECOVERY_PROBE = _notebook_qa('download_recovery_probe', 'download-recovery-result.json')

PROBE_NAMES = (
    'comic-guidance', 'workspace-edges', 'loading-cancel', 'mobile-feedback', 'documents-search', 'filename-search',
    'documents-hub', 'file-transfer', 'notes-dataview', 'notes-kanban', 'notes-audit', 'notes-library',
    'notes-workspace', 'rclone-transfer', 'download-recovery', 'file-drag', 'markdown-typography', 'chat-laptop',
    'chat-settings', 'notes-search', 'chat-notes-feedback', 'notebook-laptop', 'notebook-geometry',
    'editor-keyboard', 'hardware-input', 'storage', 'reader-space', 'reader-appearance', 'skin-appearance', 'viewer-layout',
    'reader-title', 'unified-progress', 'unified-progress-video', 'video-chapters', 'recent-deletion', 'notebook',
    'documents', 'localcrypt', 'workspace-move', 'notes-folders', 'folder-feedback', 'notes-markdown-feedback',
    'links-images-voices', 'speech-playback', 'playlist-speech', 'native-suite', 'rotation-crash', 'first-tap',
    'storage-selector', 'notes-fullscreen', 'notes-drawers', 'notes-header', 'documentation-header',
    'android-header', 'sync-status', 'control-center', 'creation', 'features', 'pdf-annotation', 'notebook-input',
    'notebook-rapid-ink', 'notebook-memory', 'notebook-soak', 'notebook-load', 'boox-raw-ink', 'boox-preview',
    'boox-sd-write')


def probe_for(name, platform):
    """The catalogued probe for a CLI probe name on ``ios`` or ``android``."""
    if name in PLATFORM_PROBES:
        return PLATFORM_PROBES[name][platform]
    if name in SHARED_PROBES:
        return SHARED_PROBES[name]
    if platform == 'android' and name in ANDROID_PROBES:
        return ANDROID_PROBES[name]
    raise ValueError(f'No {platform} profile for the {name} probe.')


def is_probe(entry, *modules):
    """Whether an entry point names one of the given probe modules (``'lockscreen_probe'``)."""
    return entry.endswith(tuple('.' + module for module in modules))


def require_qa_bundle(bundle):
    if bundle not in QA_BUNDLES:
        raise ValueError('Use an isolated QA bundle; the main app is not a probe target.')
