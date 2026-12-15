"""What the Maintenance sub-feature of System Tools declares, with the callbacks it binds."""

from commonUtils.runtime.platform import OS, get_os

from feature_registry.contributions import DebugActionContribution, Feature, SettingsContribution
from features.system_tools.config.settings import CONFIG_FILE

from . import FEATURE_LABEL
from .commands import actions


def declare() -> Feature:
    current_os = get_os()

    return Feature(
        id='system_tools.maintenance', label=FEATURE_LABEL,
        # The drive setting keeps the System Tools defaults file and its personal copy.
        settings=[SettingsContribution('Configuration', 'system_tools_config', config_files=(CONFIG_FILE,))],
        debug_actions=[
            DebugActionContribution(
                name='Windows System Files Repair',
                callback=actions.run_repair_windows_script,
                description='Run DISM, SFC and AppX re-registration in an administrator console.',
                destructive=True,
                enabled=current_os == OS.WIN,
                order=10
            ),
            DebugActionContribution(
                name='Repair configured NTFS drive',
                callback=actions.run_repair_ntfs_on_d,
                description='Run CHKDSK /f /r in an administrator console for the drive selected in feature settings.',
                destructive=True,
                enabled=current_os == OS.WIN,
                order=20
            ),
            DebugActionContribution(
                name='Disable macOS Lid Sleep',
                callback=actions.disable_macos_lid_sleep,
                description='Disable battery-powered lid sleep on macOS.',
                destructive=True,
                enabled=current_os == OS.MAC,
                order=30
            ),
            DebugActionContribution(
                name='Enable macOS Lid Sleep',
                callback=actions.enable_macos_lid_sleep,
                description='Restore battery-powered lid sleep settings on macOS.',
                destructive=True,
                enabled=current_os == OS.MAC,
                order=40
            ),
        ]
    )
