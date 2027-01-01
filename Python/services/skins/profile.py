"""A skin profile and the options it supports on any host."""

from dataclasses import dataclass


CONTRAST = 'skin_contrast_str'
SIMULATE = 'simulate_eink_bool'
REFRESH = 'simulate_refresh_bool'
GHOST = 'simulate_ghosting_bool'


@dataclass(frozen=True)
class Profile:
    high_contrast: bool = False
    simulation_requested: bool = False
    refresh_requested: bool = False
    ghost_requested: bool = False

    @property
    def simulate(self):
        return self.high_contrast and self.simulation_requested

    @property
    def refresh(self):
        return self.simulate and self.refresh_requested

    @property
    def ghost(self):
        return self.simulate and self.ghost_requested

    @classmethod
    def read(cls, get, *, legacy_contrast=False):
        choice = get(CONTRAST, 'system')
        return cls(choice == 'high-contrast' or (choice == 'system' and legacy_contrast),
                   get(SIMULATE, 'false') == 'true', get(REFRESH, 'false') == 'true',
                   get(GHOST, 'false') == 'true')

    @classmethod
    def mobile(cls, values):
        return cls.read(values.get, legacy_contrast=values.get('android_eink') == 'true')
