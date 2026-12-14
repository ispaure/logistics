"""Exercise actual Foundation migration APIs on a disposable native fixture."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace


def exercise_ios_storage(app):
    from services.documents.migrations.ios_storage import prepare_for_app
    from services.documents.collection_drive import collection_path, _shared_local_roots
    from services.documents.phone_storage_paths import COPIES, ENCRYPTED_COPIES, _enabled
    root = app.private_root / 'ios-storage-probe'
    documents = root / 'Documents'
    (documents / 'LocalFiles').mkdir(parents=True)
    (documents / 'LocalFiles/native.txt').write_bytes(b'ordinary native fixture')
    (documents / 'Credentials').mkdir()
    (documents / 'Credentials/probe.bin').write_bytes(b'wrapped native fixture')
    paths = SimpleNamespace(data=documents, config=root / 'Library/Application Support/Config')
    private = paths.config.parent / 'Logistics'
    try:
        assert prepare_for_app(SimpleNamespace(paths=paths)) == private
        local = documents / COPIES
        assert collection_path(private) == local
        # Untracked legacy LocalFiles entries become Files documents.
        assert (documents / 'native.txt').read_bytes() == b'ordinary native fixture'
        assert not (local / 'native.txt').exists()
        assert not (documents / 'Credentials').exists()
        assert (private / 'Credentials/probe.bin').read_bytes() == b'wrapped native fixture'
        assert prepare_for_app(SimpleNamespace(paths=paths)) == private
        assert collection_path(private, True) == private / ENCRYPTED_COPIES
        assert (documents / 'native.txt').read_bytes() == b'ordinary native fixture'
        assert not (documents / 'Local').exists()
        assert not (documents / 'LocalFiles').exists()
        print('LOGISTICS_NATIVE_IOS_STORAGE=private-migration-and-shared-local-verified', flush=True)
    finally:
        _shared_local_roots.pop(private, None)
        _enabled.discard(private)
