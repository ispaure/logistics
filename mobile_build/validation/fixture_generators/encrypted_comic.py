"""Generate public standalone encrypted-comic fixtures, without remote credentials."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from commonUtils.archives.zip_access import open_archive

NATIVE_TESTS = Path(__file__).resolve().parents[2] / 'native_tests/tests/logisticsmobile'
DEFAULT_DESTINATION = NATIVE_TESTS / 'comic_fixture.json'
PASSWORD = 'synthetic-comic-password'
COMIC_INFO = b'<ComicInfo><Title>Standalone encrypted comic</Title><Manga>YesAndRightToLeft</Manga></ComicInfo>'


def _native_fixture_helpers():
    """Load the native tests' fixture helpers by path; they are not an importable package here."""
    spec = importlib.util.spec_from_file_location('native_comic_fixtures', NATIVE_TESTS / 'fixtures.py')
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    return helpers


def _aes_comic(members):
    """WinZip AES archive of ``members``."""
    encrypted = BytesIO()
    with open_archive(encrypted, 'w', password=PASSWORD) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return encrypted.getvalue()


def _legacy_comic(members):
    """Legacy ZipCrypto archive of ``members``, written by the host ``zip`` tool."""
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for name, content in members.items():
            (root / name).write_bytes(content)
        subprocess.run(['zip', '-q', '-P', PASSWORD, 'legacy.cbz', *members], cwd=root, check=True)
        return (root / 'legacy.cbz').read_bytes()


def generate(destination):
    """Write the AES and legacy encrypted comic fixture JSON to ``destination``."""
    image = _native_fixture_helpers().png_page()
    members = {'page10.png': image, 'page2.png': image, 'ComicInfo.xml': COMIC_INFO}
    aes = _aes_comic(members)
    legacy = _legacy_comic(members)
    destination.write_text(json.dumps(dict(password=PASSWORD, page=base64.b64encode(image).decode(),
        aes=base64.b64encode(aes).decode(), legacy=base64.b64encode(legacy).decode()), indent=2)+'\n')


if __name__ == '__main__':
    generate(DEFAULT_DESTINATION)
