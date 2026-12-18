"""Comic-guidance probe scopes, the OS settings each scope needs, and its driver requests."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from math import isfinite
import subprocess

from .probes import is_probe

COMIC_SCOPES = ('matrix', 'basic', 'lifecycle', 'library', 'readers', 'windows', 'fold', 'reduced-motion')
IOS_ACTIONS = ('background', 'native-tap', 'native-swipe')
ANDROID_ACTIONS = ('background', 'reduce-motion-on', 'reduce-motion-off')
REQUEST = 'comic-guidance-request.json'
DONE = 'comic-guidance-done'


def comic_guidance_action(raw, *, android=False):
    """The action a comic request asks for, or None while the request is absent or half-written."""
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    action = value.get('action') if isinstance(value, dict) else None
    if action not in (ANDROID_ACTIONS if android else IOS_ACTIONS):
        raise ValueError('Unexpected comic guidance driver action')
    if action in ('native-tap', 'native-swipe'):
        points = value.get('points')
        count = 2 if action == 'native-tap' else 4
        if (not isinstance(points, list) or len(points) != count
                or any(type(point) not in (int, float) or point < 0
                       or (isinstance(point, float) and not isfinite(point)) for point in points)):
            raise ValueError('Native comic touch requires flat finite nonnegative points.')
    return action


def validate_comic_scope(entry, scope, *, platform, family=None, pose=None):
    """Reject a comic scope that the selected probe, platform or device cannot run."""
    if scope is None:
        return
    if not is_probe(entry, 'comic_guidance_probe') or scope not in COMIC_SCOPES:
        raise ValueError('--comic-scope requires the comic-guidance probe and a supported scope.')
    if scope == 'windows' and (platform != 'ios' or family != 'iPad'):
        raise ValueError('The windows comic scope requires iOS --family iPad.')
    if scope == 'fold' and (platform != 'ios' or family != 'iPhone Duo' or pose != 'partial'):
        raise ValueError('The fold comic scope requires iOS --family "iPhone Duo" --pose partial.')


def scope_marker(scope):
    """The scope value the probe reads: ``basic`` runs the matrix with a basic marker."""
    return 'matrix' if scope == 'basic' else scope


def ios_scope_environment(env, scope):
    """Simulator child environment that tells the iOS probe which scope to run."""
    env = dict(env)
    env.pop('SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_BASIC', None)
    env['SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_SCOPE'] = scope_marker(scope)
    if scope == 'basic':
        env['SIMCTL_CHILD_LOGISTICS_COMIC_GUIDANCE_BASIC'] = '1'
    return env


def prepare_comic_ios(client, device, output, scope):
    """Warm Preferences and apply Reduce Motion on the owned simulator before install."""
    # A cold Preferences launch can outlast the short guidance cue.
    if scope in ('matrix', 'lifecycle', 'reduced-motion'):
        client.invoke('launch', device, 'com.apple.Preferences')
    if scope == 'reduced-motion':
        client.invoke('spawn', device, 'defaults', 'write', 'com.apple.Accessibility',
                      'ReduceMotionEnabled', '-int', '1')
        value = client.invoke('spawn', device, 'defaults', 'read',
                              'com.apple.Accessibility', 'ReduceMotionEnabled')
        (output / 'ios-os-reduced-motion.json').write_text(json.dumps(dict(value=value, device=device)))
        if value.strip() != '1':
            raise RuntimeError('iOS Reduce Motion could not be enabled.')


def prepare_comic_android(emulator, serial, bundle, output, env, scope):
    """Write the scope marker into the installed QA app and apply reduced motion if asked."""
    emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'mkdir', '-p', 'cache')
    # adb shell forwards stdin to tee; quoting shell redirection is unnecessary.
    subprocess.run([str(emulator.adb), '-s', serial, 'shell', 'run-as', bundle,
                    'tee', 'cache/comic-guidance-scope'], input=scope_marker(scope).encode(),
                   env=env, capture_output=True, check=True, timeout=15)
    if scope == 'basic':
        emulator.invoke('-s', serial, 'shell', 'run-as', bundle, 'touch', 'cache/comic-guidance-basic')
    if scope == 'reduced-motion':
        emulator.invoke('-s', serial, 'shell', 'settings', 'put', 'global', 'animator_duration_scale', '0')
        value = emulator.invoke('-s', serial, 'shell', 'settings', 'get', 'global', 'animator_duration_scale')
        (output / 'android-os-reduced-motion.json').write_text(json.dumps(dict(value=value, device=serial)))
        if value.strip() not in ('0', '0.0'):
            raise RuntimeError('Android reduced motion could not be enabled.')
