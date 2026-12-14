"""Synthetic local rclone cloud/crypt fixture: never uses user accounts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager, ExitStack
from io import BytesIO
from functools import lru_cache
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest import SkipTest
from unittest.mock import patch
from PIL import Image
from commonUtils.archives.zip_access import open_archive
from commonUtils.integrations.wrappers.cmdShellWrapper.binary import run_bytes
from features.rclone.remote import executable
from features.rclone.credentials import application_session as session
from features.rclone.localcrypt import backend as local_crypt
from features.rclone.localcrypt import mapping as copy_mapping
from features.rclone.transfers import actions
from features.rclone.transfers import sync
from features.rclone.localcrypt import storage_locations as storage


def require_pinned_rclone() -> Path:
    """Resolve the installed fixture binary using the test coverage policy."""
    binary = executable.get_rclone_path()
    if binary.is_file():
        return binary
    if os.environ.get('LOGISTICS_REQUIRE_LOCALCRYPT_TESTS'):
        raise RuntimeError(f'Required pinned rclone is missing: {binary}')
    raise SkipTest(f'Pinned rclone executable not installed: {binary}')


@lru_cache(maxsize=4)
def obscured_password(binary):
    return run_bytes([str(binary), 'obscure', 'synthetic-crypt-password']).decode().strip()


@lru_cache(maxsize=1)
def fixture_assets():
    image = BytesIO()
    Image.new('RGB', (24, 32), 'red').save(image, 'PNG')
    archives = []
    for name, password in [('plain.cbz', None), ('encrypted.cbz', 'synthetic-archive-password')]:
        output = BytesIO()
        with open_archive(output, 'w', password=password) as archive:
            archive.writestr('page.png', image.getvalue())
        archives.append((name, output.getvalue()))
    return image.getvalue(), tuple(archives)


@contextmanager
def crypt_fixture(root, binary, *, crypt_settings=None, state_password=None, pull=True):
    root = Path(root).resolve()
    plain, cloud = root / 'plain', root / 'cloud'
    plain.mkdir()
    cloud.mkdir()
    original = b'# Private fixture\n\nOriginal note.\n\n![page](page.png)\n'
    (plain / 'note.md').write_bytes(original)
    (plain / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password=synthetic-archive-password\n')
    image, archives = fixture_assets()
    (plain / 'page.png').write_bytes(image)
    for name, data in archives:
        (plain / name).write_bytes(data)
    obscured = obscured_password(str(binary))
    package = root / 'Accounts.zip'
    with open_archive(package, 'w', password='synthetic-package-password') as archive:
        archive.writestr('Cloud.txt', '[Cloud]\ntype=local\n')
        extra = ''.join(f'{key}={value}\n' for key, value in (crypt_settings or {}).items())
        archive.writestr('Secret.txt', f'[Secret]\ntype=crypt\nremote=Cloud:{cloud}\npassword={obscured}\n' + extra)
    context = root / 'Accounts.session'
    actual_sync = sync.rclone_sync
    def transfer(source, destination, **options):
        options.update(wait_for_output=True, executable_path=binary)
        return actual_sync(source, destination, **options)
    with ExitStack() as patches:
        patches.enter_context(patch.object(local_crypt.rclone_conf, 'get_credential_config_path', return_value=root / 'Accounts.conf'))
        patches.enter_context(patch.object(storage, 'application_root', return_value=root / 'Application Support/Logistics'))
        patches.enter_context(patch.object(actions.config, 'LogisticsConfig', return_value=SimpleNamespace(server_path=root / 'Server', path_remote_local=root / 'Server/Local')))
        patches.enter_context(patch.object(sync, 'rclone_sync', side_effect=transfer))
        patches.enter_context(patch.object(sync.executable, 'ensure_rclone', return_value=binary))
        patches.callback(session.forget, context)
        session.remember(context, session.read_package(package, 'synthetic-package-password'), package_path=package,
                         state_password=state_password, state_identity=__import__('hashlib').sha256(package.read_bytes()).hexdigest())
        environment, source, destination = session.launch(context, plain, 'Secret:')
        run_bytes([str(binary), '--config', session.NULL_CONFIG, 'copy', str(source), str(destination)], environment=environment, max_output=0)
        item = copy_mapping.connection(context, 'Secret')
        if pull:
            assert actions.pull_encrypted_copy('Secret', context)
        else:
            # Reader/editor tests need real ciphertext and an independent mapping,
            # not another transfer review. Transfer tests keep the real pull path.
            item.publish()
            shutil.copytree(cloud, item.data, dirs_exist_ok=True)
        provider = local_crypt.CryptResources(item, binary=binary)
        patches.callback(provider.close)
        yield SimpleNamespace(root=root, plain=plain, cloud=cloud, package=package, context=context,
                              item=item, provider=provider, original=original, image=image)
