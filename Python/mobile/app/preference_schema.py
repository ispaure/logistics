"""Serialized mobile preference defaults and validation, independent of INI I/O.

Feature-specific value rules stay with their owners. Preferences re-exports
DEFAULTS and exposes validate() for existing callers.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json

from services.appearance_palette import DEFAULT_ACCENT
from services.skins.media import MEDIA_ROLES, TREATMENTS
from services.skins.profile import CONTRAST, GHOST, PAPER_DEFAULTS, REFRESH, SIMULATE
from ..privacy.clipboard import KEY as CLIPBOARD_KEY

from ..reading.magnifier import DEFAULT_ZOOM, LEVELS, RANGE_ERROR
from features.reading.epub.reader.mobile.typography import DEFAULTS as READING_DEFAULTS, FONT_SIZES, validate as validate_reading
from features.notes_library.better_canvas.pens import read_pens
from features.notes_library.config.app_settings import BOARD_PENS, PEN_POINTS
from features.notebooks.ink.mobile.brush_presets import PREFERENCE as NOTEBOOK_BRUSH_PRESETS, read_presets

_BOOLEAN_VALUES = frozenset({'true', 'false'})

# The values and defaults are the strings stored in the INI.
WORKSPACE_LOCAL_GROUPS = ('Rclone', 'Others', 'External')
_SIMPLE_PREFERENCES = {
    **{f'media_{role}_str': ('skin', TREATMENTS.keys(), 'Invalid media treatment.') for role in MEDIA_ROLES},
    CONTRAST: ('system', {'system', 'standard', 'high-contrast'}, 'Invalid skin preference.'),
    SIMULATE: ('false', _BOOLEAN_VALUES, 'Invalid E Ink simulation preference.'),
    REFRESH: ('false', _BOOLEAN_VALUES, 'Invalid refresh simulation preference.'),
    GHOST: ('false', _BOOLEAN_VALUES, 'Invalid ghosting simulation preference.'),
    **{key: (str(default), {str(level) for level in range(101)}, 'Invalid E Ink paper setting.')
       for key, default in PAPER_DEFAULTS.items()},
    CLIPBOARD_KEY: ('false', _BOOLEAN_VALUES, 'Invalid protected clipboard preference.'),
    'transfer_system_notifications': ('false', _BOOLEAN_VALUES, 'Invalid transfer notification preference.'),
    'rclone_parallel_folder_downloads': ('true', _BOOLEAN_VALUES, 'Invalid parallel folder download preference.'),
    'session_trusted_wifi': ('false', _BOOLEAN_VALUES, 'Invalid trusted Wi-Fi session preference.'),
    'session_speech_when_locked': ('false', _BOOLEAN_VALUES, 'Invalid speech lock-screen preference.'),
    'playlist_speech_when_locked': ('false', _BOOLEAN_VALUES, 'Invalid speech lock-screen preference.'),
    'notebook_paper_preview': ('false', _BOOLEAN_VALUES, 'Invalid notebook preview preference.'),
    'notebook_paper_appearance': ('system', {'system', 'light', 'dark'}, 'Invalid notebook paper appearance.'),
    'pdf_paper_appearance': ('system', {'system', 'light', 'dark'}, 'Invalid PDF paper appearance.'),
    'platform_image_decoder': ('false', _BOOLEAN_VALUES, 'Invalid platform image decoder preference.'),
    'uikit_image_view': ('false', _BOOLEAN_VALUES, 'Invalid UIKit image view preference.'),
    'native_video_airplay': ('false', _BOOLEAN_VALUES, 'Invalid native video AirPlay preference.'),
    'seasonal_snow': ('true', _BOOLEAN_VALUES, 'Invalid seasonal snow preference.'),
    'android_eink': ('false', _BOOLEAN_VALUES, 'Invalid Android E Ink preference.'),
    'markdown_justify': ('false', _BOOLEAN_VALUES, 'Invalid Markdown justification preference.'),
    'notes_search_open': ('ask', {'ask', 'notes', 'viewer'}, 'Invalid Notes Library search opening preference.'),
    PEN_POINTS: ('false', _BOOLEAN_VALUES, 'Invalid board pen pointer preference.'),
    'document_restart': ('resume', {'home', 'resume', 'keep_open'}, 'Invalid document restart preference.'),
    'workspace_local_group': ('Others', set(WORKSPACE_LOCAL_GROUPS), 'Invalid local workspace tab.'),
    'workspace_folder_view': ('hierarchy', {'hierarchy', 'list'}, 'Invalid workspace folder view.'),
    'show_legacy': ('false', _BOOLEAN_VALUES, 'Invalid legacy folder preference.'),
    'epub_volume_pages': ('false', _BOOLEAN_VALUES, 'Invalid volume-button page preference.'),
    'comic_volume_pages': ('false', _BOOLEAN_VALUES, 'Invalid volume-button page preference.'),
    'epub_outer_cover': ('false', _BOOLEAN_VALUES, 'Invalid outer-display cover preference.'),
    'comic_outer_cover': ('false', _BOOLEAN_VALUES, 'Invalid outer-display cover preference.'),
    'comic_split_wide': ('true', _BOOLEAN_VALUES, 'Invalid wide comic page preference.'),
    'comic_layout': ('auto', {'single', 'auto', 'double'}, 'Invalid comic page layout.'),
}

DEFAULTS = {
    **{key: default for key, (default, _, _) in _SIMPLE_PREFERENCES.items()},
    BOARD_PENS: '[]',
    NOTEBOOK_BRUSH_PRESETS: '[]',
    'notes_library_migrated': 'true',
    'font_size': '16',
    'markdown_font_size': '16',
    'text_font_size': '16',
    'epub_font_size': '16',
    'accent_hue': str(DEFAULT_ACCENT[0]),
    'accent_saturation': str(DEFAULT_ACCENT[1]),
    'document_card_overview': 'false',
    'disabled_features': '[]',
    'sub_features': '{}',
    'trusted_wifi_networks': '[]',
    'approved_bluetooth_devices': '[]',
    'speech_voice': '',
    'magnifier_zoom': str(DEFAULT_ZOOM),
    'reading_margin': '16',
    'reading_theme': 'system',
    'remote_packages': '[]',
    **READING_DEFAULTS,
}


def validate(values):
    from services.mobile_features import disabled_features, sub_feature_choices
    if values.keys() != DEFAULTS.keys():
        raise ValueError('Unknown mobile preference.')
    from ..ui.palette import validate_accent
    validate_accent(values['accent_hue'], values['accent_saturation'])
    disabled_features(values['disabled_features'])
    sub_feature_choices(values['sub_features'])
    if values['notes_library_migrated'] != 'true':
        raise ValueError('Invalid Notes Library migration state.')
    from services.audio_output import approvals
    approvals(values['approved_bluetooth_devices'])
    if not isinstance(values['speech_voice'], str) or len(values['speech_voice']) > 1024 or any(c in values['speech_voice'] for c in '\r\n\x00'):
        raise ValueError('Invalid read-aloud voice.')
    from ..privacy.trusted_wifi import network_names
    network_names(values['trusted_wifi_networks'])
    for key, (_, allowed, message) in _SIMPLE_PREFERENCES.items():
        if values[key] not in allowed:
            raise ValueError(message)
    read_presets(values[NOTEBOOK_BRUSH_PRESETS])
    read_pens(values[BOARD_PENS])
    if any(values[key] not in FONT_SIZES for key in ('font_size', 'markdown_font_size', 'text_font_size', 'epub_font_size')):
        raise ValueError('Choose a supported font size.')
    if values['document_card_overview'] != 'false':
        raise ValueError('Invalid document overview preference.')
    if values['reading_margin'] not in {'8', '16', '24', '32'} or values['reading_theme'] not in {'system', 'light', 'dark', 'sepia', 'slate'}:
        raise ValueError('Invalid reader appearance preference.')
    validate_reading(values)
    if values['magnifier_zoom'] not in {str(value) for value in LEVELS}:
        raise ValueError(RANGE_ERROR)
    packages = json.loads(values['remote_packages'])
    if (not isinstance(packages, list) or len(packages) > 32 or any(
            not isinstance(item, dict) or set(item) != {'zip', 'remotes', 'session_only'}
            or not isinstance(item['zip'], str) or not 0 < len(item['zip']) <= 255
            or type(item['session_only']) is not bool or not isinstance(item['remotes'], list)
            or len(item['remotes']) > 256 or any(not isinstance(name, str) or not 0 < len(name) <= 80 for name in item['remotes'])
            for item in packages)):
        raise ValueError('Invalid remote credential associations.')
