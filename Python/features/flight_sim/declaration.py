"""What the Flight Simulator feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import DebugActionContribution, Feature, SettingsContribution
from pathlib import Path
from features.flight_sim.xplane import preferences as actions


def declare() -> Feature:
    """Declare what Flight Simulator contributes to the app."""

    return Feature(
        id='flight_sim', label='X-Plane Presets',
        settings=[SettingsContribution('Installation', 'installation', config_files=(Path(__file__).with_name('config') / 'config.ini',))],
        debug_actions=[
            DebugActionContribution(
                name='X-Plane 12: M3 Max Standalone',
                callback=actions.set_xp12_m3_max_standalone,
                destructive=True,
                order=10
            ),
            DebugActionContribution(
                name='X-Plane 12: M3 Max Flight Desk [Internal ON]',
                callback=actions.set_xp12_m3_max_flight_desk_internal,
                destructive=True,
                order=20
            ),
            DebugActionContribution(
                name='X-Plane 12: M3 Max Office',
                callback=actions.set_xp12_m3_max_office,
                destructive=True,
                order=30
            ),
        ]
    )
