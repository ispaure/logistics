"""Reader settings: the packaged defaults in config.ini, the shared reading font and their stores."""

from pathlib import Path

from commonUtils.configuration.settings import get_setting

from ..epub.reader.themes import THEMES

CONFIG_FILE = Path(__file__).with_name('config.ini')

APPEARANCE_KEYS = {'font_family': ('Styling', 'reading_font_family_str'),
                   'font_size': ('Styling', 'reading_font_size_int'),
                   'line_spacing': ('Reader', 'line_spacing_int'),
                   'reading_width': ('Reader', 'reading_width_int'),
                   'theme': ('Reader', 'theme_mode')}


def appearance_store(key):
    from feature_registry.settings import settings_store
    from commonUtils.configuration.layered import shared_settings
    return shared_settings() if key in ('font_family', 'font_size') else settings_store(CONFIG_FILE)


def defaults():
    def read(key, fallback, **bounds):
        return get_setting('Reader', key, fallback, path=CONFIG_FILE, **bounds)
    theme = read('theme_mode', 'sepia')
    return dict(font_size=get_setting('Styling', 'reading_font_size_int', 10, minimum=7, maximum=24),
                font_family=get_setting('Styling', 'reading_font_family_str', 'Arial'),
                theme=theme if theme in THEMES else 'sepia', remember=read('remember_position_bool', True),
                reading_width=read('reading_width_int', 820, minimum=480, maximum=1400),
                line_spacing=read('line_spacing_int', 150, minimum=100, maximum=220))
