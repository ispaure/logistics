"""Generate synthetic desktop-rclone ciphertext for native LocalCrypt tests.

Run with the desktop test environment and PYTHONPATH=Python:Python/tests. All
passwords are public fixture values; no user credentials or documents are read.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from commonUtils.archives.zip_access import open_archive

DEFAULT_DESTINATION = Path(__file__).resolve().parents[2] / 'native_tests/tests/logisticsmobile/localcrypt_fixture.json'
# Fixture document names; each copy's key is its 1-based position, as 32 hex digits.
ENCRYPTED_COPIES = ('note.md', 'text.txt', 'plain.cbz', 'encrypted.cbz', 'book.epub', 'protected.epub')


def password_protected_zip(archive_bytes, password):
    """Rewrite every member of a plain ZIP into a password-protected ZIP and return its bytes."""
    output = BytesIO()
    with ZipFile(BytesIO(archive_bytes)) as source, open_archive(output, 'w', password=password) as target:
        for member in source.infolist():
            target.writestr(member.filename, source.read(member))
    return output.getvalue()


def encrypted_package(package, password='synthetic-package-password'):
    """Base64 of the credential ``package`` ZIP re-encrypted with ``password``."""
    return base64.b64encode(password_protected_zip(package, password)).decode()


def stage_encrypted_package(source, destination, password):
    """Write the fixture's credential package, encrypted with ``password``, as base64 to ``destination``."""
    fixture = json.loads(Path(source).read_text())
    Path(destination).write_text(encrypted_package(base64.b64decode(fixture['package']), password))


def _credential_package(settings):
    """ZIP of a memory remote plus the crypt remote ``settings``, in the app's credential layout."""
    package = BytesIO()
    with ZipFile(package, 'w') as archive:
        archive.writestr('Cloud.txt', '[Cloud]\ntype=memory\n')
        archive.writestr('Secret.txt', '[Secret]\n' + ''.join(f'{key}={value}\n' for key, value in settings.items()))
    return package.getvalue()


def _upload_documents(provider, make_book):
    """Upload the text, EPUB and password-protected EPUB documents through the crypt remote."""
    provider.command('rcat', 'text.txt', input_data=b'\xef\xbb\xbfNative text\r\n', limit=0)
    book = BytesIO()
    make_book(book)
    provider.command('rcat', 'book.epub', input_data=book.getvalue(), limit=0)
    protected = password_protected_zip(book.getvalue(), 'synthetic-archive-password')
    provider.command('rcat', 'protected.epub', input_data=protected, limit=0)


def generate(destination):
    """Write the LocalCrypt fixture JSON (credential packages and ciphertext copies) to ``destination``."""
    from features.rclone.remote import executable
    from features.rclone.credentials import application_session as session
    from tests.support.local_crypt_fixture import crypt_fixture
    from tests.mobile_runtime.books_fixture import make_book

    with TemporaryDirectory() as directory, crypt_fixture(directory, executable.get_rclone_path()) as fixture:
        settings = dict(session.credentials(fixture.context)['Secret'], remote='Cloud:native-fixture')
        package = _credential_package(settings)
        identity = sha256(json.dumps(settings, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        _upload_documents(fixture.provider, make_book)
        copies = {}
        for index, name in enumerate(ENCRYPTED_COPIES):
            encrypted = fixture.provider.encrypted_path(name)
            copies[name] = dict(key=f'{index + 1:032x}', ciphertext=base64.b64encode(encrypted.read_bytes()).decode(),
                record=dict(remote='Secret', encrypted_path=encrypted.name, identity=identity))
        destination.write_text(json.dumps(dict(package=base64.b64encode(package).decode(),
            encrypted_package=encrypted_package(package), copies=copies), indent=2) + '\n')


if __name__ == '__main__':
    generate(DEFAULT_DESTINATION)
