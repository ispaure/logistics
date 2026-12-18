"""Stage the Python app, the native test package and probe fixtures into a QA shell."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from importlib.metadata import distribution
from importlib.util import find_spec
import os
import shutil
import subprocess
import sys

from . import REPO
from .probes import (DEFAULT_ENTRY, READER_APPEARANCE_ENTRY, UNIFIED_PROGRESS_ANDROID_ENTRY,
                     UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY, is_probe)

APP_PACKAGES = ('features', 'services', 'commonUtils', 'mobile', 'logisticsmobile')
# Cached native shells can predate these pure-Python dependencies; supply the declared pins.
PACKAGING_PIN = ('packaging', '26.3')
RUAMEL_YAML_PIN = ('ruamel.yaml', '0.19.1')
_ENCRYPTED_PROGRESS_ENTRIES = (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_ANDROID_ENTRY,
                               UNIFIED_PROGRESS_VIDEO_ENTRY, READER_APPEARANCE_ENTRY)


def run_logged(args, log, *, cwd=None, env=None, timeout=1200):
    """Run a build command into ``log``; on failure raise with the log's last lines."""
    print('Running ' + str(args[0]) + '; log: ' + str(log), flush=True)
    with log.open('w') as stream:
        result = subprocess.run(list(map(str, args)), cwd=cwd, env=env, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(str(log) + '\n' + '\n'.join(log.read_text(errors='replace').splitlines()[-20:]))


def stage_progress_credentials(folder):
    """Encrypt the synthetic LocalCrypt fixture beside the native tests for progress probes."""
    # The desktop environment owns the project's WinZip AES dependency.
    python = sys.executable if find_spec('pyzipper') else REPO / '.venv/bin/python'
    subprocess.run([python, '-c',
                    'import sys; from mobile_build.validation.fixture_generators.localcrypt '
                    'import stage_encrypted_package; stage_encrypted_package(*sys.argv[1:])',
                    str(folder / 'localcrypt_fixture.json'), str(folder / 'unified-progress-credentials.b64'),
                    'synthetic-session-password'],
                   cwd=REPO, env=dict(os.environ, PYTHONPATH=os.pathsep.join((str(REPO / 'Python'), str(REPO)))),
                   check=True, capture_output=True, timeout=30)


def _copy_pinned_distribution(pin, package_path, target, message, **copy_options):
    name, version = pin
    dependency = distribution(name)
    if dependency.version != version:
        raise ValueError(message)
    shutil.copytree(dependency.locate_file(package_path), target / package_path, dirs_exist_ok=True,
                    **copy_options)


def _stage_progress_movies(fixtures, *, android_video):
    """Loop the bundled synthetic movie long enough that it never qualifies as finished."""
    from features.video.tests.desktop.video_fixtures import bundled_movie, multitrack_movie
    source = bundled_movie('h264-aac.mp4', fixtures)
    long_source = fixtures / 'long.mp4'
    codec = ['-c', 'copy']
    if android_video:
        # The goldfish H.264 decoder has stalled on cold input in the
        # disposable emulator. Keep the real VLC acceptance independent
        # from that codec-specific emulator failure.
        codec = ['-c:v', 'mpeg4', '-threads', '1', '-q:v', '4', '-c:a', 'copy']
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-stream_loop', '14', '-i', str(source), *codec, str(long_source)],
                   check=True, capture_output=True, timeout=30)
    multitrack_movie(fixtures, long_source)
    for temporary in (source, long_source, fixtures / 'tracks.srt'):
        temporary.unlink()


def _stage_video_fixtures(tests, entry, *, android):
    if entry in (UNIFIED_PROGRESS_ENTRY, UNIFIED_PROGRESS_VIDEO_ENTRY):
        _stage_progress_movies(tests / 'video-fixtures',
                               android_video=android and entry == UNIFIED_PROGRESS_VIDEO_ENTRY)
    if is_probe(entry, 'video_chapters_probe'):
        from features.video.tests.desktop.video_fixtures import chapter_playback_fixtures
        chapter_playback_fixtures(tests / 'chapter-fixtures', android_emulator=android)
    if is_probe(entry, 'viewer_layout_probe', 'control_center_probe'):
        from features.video.tests.desktop.video_fixtures import codec_matrix
        codec_matrix(tests / 'video-fixtures', duration=60)


def stage_probe_app(payload, target, *, entry=DEFAULT_ENTRY, android=False, source_root=REPO,
                    extra_files=None):
    """Copy the staged payload and native tests into ``target`` and start the app at ``entry``.

    ``extra_files`` maps paths relative to ``target`` to bytes written after staging,
    for synthetic fixtures a caller generates per run.
    """
    for name in APP_PACKAGES:
        shutil.rmtree(target / name, ignore_errors=True)
        shutil.copytree(payload / name, target / name)
    tests = target / 'tests/logisticsmobile'
    shutil.copytree(source_root / 'mobile_build/native_tests/tests', target / 'tests', dirs_exist_ok=True)
    if entry in _ENCRYPTED_PROGRESS_ENTRIES:
        stage_progress_credentials(tests)
    _copy_pinned_distribution(PACKAGING_PIN, 'packaging', target,
                              'The probe requires the declared packaging==26.3 dependency.')
    if is_probe(entry, 'notes_library_probe', 'notes_workspace_probe'):
        # The cached test shell may predate the Bases YAML dependency.
        _copy_pinned_distribution(RUAMEL_YAML_PIN, 'ruamel/yaml', target,
                                  'The Notes probe requires ruamel.yaml==0.19.1.',
                                  ignore=shutil.ignore_patterns('__pycache__'))
    _stage_video_fixtures(tests, entry, android=android)
    (target / 'logisticsmobile/__main__.py').write_text(f'from {entry} import main\nmain().main_loop()\n')
    for relative, data in (extra_files or {}).items():
        (target / relative).write_bytes(data)
