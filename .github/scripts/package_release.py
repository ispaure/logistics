"""Package tracked source and pinned recursive submodules without Git metadata."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import zipfile

FILE_CHUNK_SIZE = 1024 * 1024

EXCLUDED_DIRS = {
    '.git', '.github', '__pycache__', '.venv', 'venv', 'env', 'ENV',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.idea', '__MACOSX',
    'build', 'dist', 'htmlcov', 'test-results', 'node_modules', '.gradle', 'DerivedData',
    'mobile-evidence',
}
REQUIRED = {
    'build-project.json', 'logistics_build/manager_bridge.py', 'logistics_build/tooling_bootstrap.py',
    'logistics_build/native_tooling.py', 'logistics_build/native_tooling.json',
    'logistics_build/device_workspace_paths.py', 'logistics_build/locations.py',
    'logistics_build/install_build_manager.py', 'build-manager-dependency.json',
    'logistics_build/__init__.py', 'logistics_build/source_layout.py',
    'logistics_build/build_project.py', 'logistics_build/build_snapshots.py',
    'logistics_build/mobile_runtime_tools.json', 'logistics_build/build_manager_tools.json',
    'README.md', 'LICENSE.md', 'docs/docs.md', 'docs/user/user.md', 'docs/user/configuration.md', 'launch_config.ini',
    'LaunchLogistics_MAC.command', 'LaunchLogistics_WIN.bat',
    'LaunchLogistics_LINUX_UV.sh', 'Python/launch.py',
    'Python/pyproject.toml', 'Python/uv.lock',
    'Python/commonUtils/launchers/LaunchPythonProject_MAC.command',
    'Python/commonUtils/launchers/LaunchPythonProject_WIN.bat',
    'Python/commonUtils/launchers/LaunchPythonProject_LINUX_UV.sh',
}


def included(name):
    path = PurePosixPath(name)
    return (not path.is_absolute() and '..' not in path.parts
            and not any(p in EXCLUDED_DIRS or p.endswith('.egg-info') for p in path.parts)
            and path.name not in {'.DS_Store', 'Thumbs.db', 'Desktop.ini', '.coverage', 'release.zip'}
            and not path.name.startswith('._')
            and path.suffix.lower() not in {'.pyc', '.pyo', '.pem', '.key', '.pfx', '.jks',
                                            '.keystore', '.keychain-db', '.p8', '.p12',
                                            '.mobileprovision', '.apk', '.aab', '.ipa'}
            and path.name != 'secrets.json'
            and not path.name.startswith(('secrets.local.', 'service-account'))
            and not any(part.endswith(('.xcarchive', '.dSYM')) for part in path.parts)
            and not (len(path.parts) > 1 and path.parts[0] in {'mobile_build', 'Mobile'}
                     and path.parts[1] in {'payload', 'logs', '.tools', '.briefcase',
                                           '.deploy-workspaces', '.android-beta', '.testflight-keys',
                                           '.device.json', '.testflight-auth.json'})
            and path.parts[0] not in {'Temp', 'temp', 'tmp', 'Software', 'Credentials', 'RemoteCredentials', 'Addons', 'pyCharmProjects'}
            and not any(part == '.env' or part.startswith('.env.') for part in path.parts))


def tracked_files(root):
    status = subprocess.check_output(
        ['git', 'submodule', 'status', '--recursive'], cwd=root, text=True)
    for line in status.splitlines():
        if not line.startswith(' '):
            raise RuntimeError(f'Submodule is missing, conflicted or differs from its pinned commit: {line}')
    data = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--recurse-submodules', '-z'], cwd=root)
    return sorted({os.fsdecode(name) for name in data.split(b'\0') if name})


def build_identity(root, revision):
    timestamp = subprocess.check_output(['git', 'show', '-s', '--format=%cI', revision],
                                        cwd=root, text=True).strip()
    tag = os.environ.get('GITHUB_REF_NAME', '')
    if tag.startswith('v'):
        tagged_revision = subprocess.check_output(['git', 'rev-parse', tag + '^{commit}'],
                                                  cwd=root, text=True).strip()
        if tagged_revision != revision:
            raise RuntimeError('Release tag differs from the packaged commit')
    else:
        result = subprocess.run(['git', 'describe', '--tags', '--exact-match', revision],
                                cwd=root, capture_output=True, text=True)
        tag = result.stdout.strip() if result.returncode == 0 else ''
    return dict(schema=1, tag=tag, revision=revision, committed_at=timestamp)


def write_regular_file(archive, source, target):
    info = zipfile.ZipInfo.from_file(source, target)
    info.compress_type = zipfile.ZIP_DEFLATED
    windows_script = source.suffix.lower() in {'.bat', '.cmd'}
    if windows_script:
        # ZIP chooses the header size before writing. CRLF conversion can
        # at most double the size, and closing the entry records its actual size.
        info.file_size *= 2
    digest = hashlib.sha256()
    with source.open('rb') as stream, archive.open(info, 'w') as entry:
        while chunk := stream.read(FILE_CHUNK_SIZE):
            if windows_script:
                # Let the next chunk normalize a CRLF split across reads.
                if chunk.endswith(b'\r') and stream.peek(1).startswith(b'\n'):
                    chunk = chunk[:-1]
                # cmd.exe's CALL/GOTO label scanning requires CRLF.
                chunk = chunk.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
            entry.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def package(root, output, names=None, required=REQUIRED):
    root, output = Path(root).resolve(), Path(output).resolve()
    explicit_names = names is not None
    names = [name for name in (tracked_files(root) if names is None else names) if included(name)]
    missing = required.difference(names)
    if missing:
        raise RuntimeError(f'Missing required release files: {sorted(missing)}')
    output.parent.mkdir(parents=True, exist_ok=True)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip() if not explicit_names else 'fixture'
    manifest = {'format': 1, 'revision': revision, 'files': {}}
    if not explicit_names:
        manifest['commonUtils_revision'] = subprocess.check_output(
            ['git', 'ls-tree', revision, 'Python/commonUtils'], cwd=root, text=True).split()[2]
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            source = root / name
            target = 'Logistics/' + name
            # Never dereference a symlink into local resources outside the checkout.
            if source.is_symlink():
                info = zipfile.ZipInfo(target)
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, os.fsencode(os.readlink(source)))
            elif source.is_file():
                manifest['files'][name] = write_regular_file(archive, source, target)
            else:
                raise RuntimeError(f'Tracked release file is unavailable: {name}')
        if not explicit_names:
            data = (json.dumps(build_identity(root, revision), indent=2) + '\n').encode('utf-8')
            archive.writestr('Logistics/.app-version.json', data)
            manifest['files']['.app-version.json'] = hashlib.sha256(data).hexdigest()
        archive.writestr('Logistics/.app-install.json', json.dumps(manifest, indent=2))
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('Release ZIP integrity check failed')
    print(f'Packaged {len(names)} files into {output} under Logistics/')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    package(args.root, args.output)
