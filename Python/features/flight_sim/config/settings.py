"""Flight Sim settings read from the packaged defaults and their personal overrides."""

from pathlib import Path

from commonUtils.configuration.layered import effective_settings

CONFIG_FILE = Path(__file__).with_name('config.ini')


def configured_installation_path() -> str:
    """The X-Plane installation folder chosen in settings, or '' for the default location."""
    return effective_settings(CONFIG_FILE).get('XPlane', 'installation_path', fallback='')
