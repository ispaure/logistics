"""Real native widgets + compiled crypt bridge, using desktop-made ciphertext."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage
from commonUtils.testing.waiting import wait_until

TEST_STAGE = TestStage.REGRESSION
import asyncio
import base64
import json
import os
from pathlib import Path
from time import monotonic
from .settings import READER_READY_TIMEOUT


async def _check_wrong_archive_password(app, name):
    """Reject the fixture password and acknowledge the actual native alert."""
    from unittest.mock import patch
    from commonUtils.archives.zip_access import ArchivePasswordError
    from commonUtils.runtime.platform import get_os, OS
    from .timings import section

    app.crypt_password.value = 'wrong'
    original_dialog = app.main_window.dialog
    original_open = app.crypt_copies.open
    acknowledged = []
    phases = {}
    started = monotonic()

    def mark(phase):
        phases[phase] = round(monotonic() - started, 6)

    def observe_acquisition(*args, **kwargs):
        mark('acquisition_started')
        try:
            return original_open(*args, **kwargs)
        except ArchivePasswordError:
            mark('archive_password_rejected')
            raise

    async def acknowledge_password_error(dialog):
        mark('dialog_entered')
        assert dialog.kind == 'info', 'Unexpected native password-error dialog'
        task = asyncio.create_task(original_dialog(dialog))
        try:
            if get_os() is OS.IOS:
                from .dialog_driver import presented_ios_dialog, respond_ios_dialog
                native = await presented_ios_dialog(dialog)
                mark('dialog_presented')
                assert str(native.title) == 'Could not open document'
                message = str(native.message)
                assert native.presentingViewController is not None
                await respond_ios_dialog(dialog, None)
            else:
                await asyncio.sleep(.2)
                from java import jclass
                native = dialog.native
                assert native.isShowing()
                mark('dialog_presented')
                message = str(native.findViewById(jclass('android.R$id').message).getText())
                native.getButton(-1).performClick()
            mark('dialog_answered')
            assert 'password' in message.lower(), message
            acknowledged.append(message)
            result = await asyncio.wait_for(task, 5)
            mark('dialog_task_returned')
            return result
        finally:
            if not task.done():
                task.cancel()

    with section(app, 'localcrypt-wrong-password', format=Path(name).suffix[1:], phases_s=phases):
        with patch.object(app.main_window, 'dialog', side_effect=acknowledge_password_error), \
                patch.object(app.crypt_copies, 'open', side_effect=observe_acquisition):
            mark('open_requested')
            await asyncio.wait_for(app.open_crypt(), 30)
            mark('open_returned')
        assert len(acknowledged) == 1, 'Wrong password did not show its native error'
        assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None) is None, 'Metadata save removed inner ZIP password'
        assert 'password' in app.cloud_status.value.lower()


async def exercise_localcrypt(app, passed, *, notebook_images=None):
    def canvas(owner):
        spread = getattr(owner, 'provider_spread', None)
        return spread.canvases[0] if spread is not None else owner.crypt_image
    async def book_text(expected):
        view = app.provider_sessions().active.provider_epub_view
        if not hasattr(view, 'webview'):
            assert expected in view.text.value
            return
        last = ''
        for _ in range(200):
            last = await view.webview.evaluate_javascript('document.body ? document.body.textContent : ""')
            if expected in str(last):
                return
            await asyncio.sleep(.1)
        raise AssertionError(f'Private EPUB did not render {expected!r}: {last!r}')
    fixture = json.loads(Path(__file__).with_name('localcrypt_fixture.json').read_text())
    app.show_cloud()
    if getattr(app, 'cloud_restore_task', None):
        await app.cloud_restore_task
    assert not app.cloud_busy
    app.cloud_client.request('import', package=fixture['package'], password='synthetic-session-password', package_name='Synthetic.zip', session_only=True)
    app.crypt_copies.client = app.cloud_client
    for item in fixture['copies'].values():
        folder = app.crypt_copies.root / item['key']
        folder.mkdir()
        (folder / 'data').write_bytes(base64.b64decode(item['ciphertext']))
        (folder / 'record.json').write_text(json.dumps(item['record']))
    await app.refresh_crypt()
    assert len(app.crypt_labels) == len(fixture['copies']), app.cloud_status.value

    async def close_copy():
        from unittest.mock import AsyncMock, patch
        owner = app.provider_sessions().active
        dirty = owner.private_dirty()
        # These cases test private-session lifetime, not native dialog taps.
        # Complete Cancel explicitly instead of leaving a modal over later cases.
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='cancel')) as decision:
            assert app.close_crypt()
            # An in-flight page operation can defer close first. Closing can
            # then flush native Markdown input and save the final reading position.
            for task_name in ('_exit_task', '_markdown_close_task', '_progress_close_task'):
                pending = getattr(owner, task_name, None)
                if pending is not None:
                    await asyncio.wait_for(asyncio.shield(pending), 60)
            pending = getattr(app, '_document_close_tasks', {}).get(owner.session.id)
            if pending is not None:
                await asyncio.wait_for(asyncio.shield(pending), 60)
                decision.assert_awaited_once()
            if not dirty:
                # The accepted request can defer another close step while a
                # native callback finishes. Observe removal from the registry.
                def close_state():
                    progress = getattr(owner, '_provider_progress', None)
                    write_status = getattr(getattr(progress, 'state', None), 'write_status', None)
                    return (f'Clean private reader did not close: {owner.session.title}; '
                            f'operation_busy={owner.operation_busy}; '
                            f'progress_pending={getattr(progress, "pending", None) is not None}; '
                            f'progress_status={write_status}; close_dialogs={decision.await_count}')

                await wait_until(lambda: owner.session.id not in app.private_sessions.controllers,
                                 timeout=READER_READY_TIMEOUT, message=close_state)
        # UIKit restores retained folder rows after a reader pop. Finish that
        # navigation before starting another listing on the same browser.
        pending = app.routes.folders.task
        if pending is not None and not pending.done():
            await asyncio.wait_for(asyncio.shield(pending), 60)

    async def open_copy(name, password=''):
        key = fixture['copies'][name]['key']
        app.crypt_selector.value = next(label for label, value in app.crypt_labels.items() if value == key)
        app.crypt_password.value = password
        await app.open_crypt()
        assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None) is not None, app.cloud_status.value
        assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).name == name
        assert app.crypt_password.value == ''
        # Allow native layout/image decoding to complete on its own event loop.
        await asyncio.sleep(.1)
        # Native layout can trigger a real page reload after open returns.
        # Metadata and close actions are disabled until that operation ends.
        deadline = asyncio.get_running_loop().time() + 60
        owner = app.provider_sessions().active
        while owner.cloud_busy:
            assert asyncio.get_running_loop().time() < deadline, ('Private reader reload did not settle', name)
            await asyncio.sleep(.05)
        return (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None)

    # A fresh iOS picker must select a newly inserted private location before
    # opening its CBZ; the old backend displayed that label but still read row 0.
    from tempfile import TemporaryDirectory
    from features.rclone.localcrypt.mobile.resources import CryptFiles
    with TemporaryDirectory(dir=app.private_root) as directory:
        provider = CryptFiles(Path(directory), app.cloud_client, 'Secret')
        provider._physical('plain.cbz').write_bytes(base64.b64decode(fixture['copies']['plain.cbz']['ciphertext']))
        drawer = app.adaptive.browser('documents')
        assert await drawer.show_main_browser('LocalCrypt: Native check', provider=provider)
        assert drawer.storage.value == 'LocalCrypt: Native check'
        assert drawer.provider is provider
        assert await drawer.open_file({'path': 'plain.cbz'}), drawer.status.text
        owner = app.private_sessions.active
        assert owner is not None and owner.crypt_reader.name == 'plain.cbz'
        assert canvas(owner).image.width == 24
        await close_copy()
        # Read collection configuration through the same encrypted provider.
        from io import BytesIO
        provider.create_file('remoteConfig.ini', BytesIO(b'[LogisticsZIP]\narchive_password=synthetic-archive-password\n'))
        provider._physical('encrypted.cbz').write_bytes(base64.b64decode(fixture['copies']['encrypted.cbz']['ciphertext']))
        assert await drawer.show_main_browser('LocalCrypt: Native check', provider=provider)
        assert await drawer.open_file({'path': 'encrypted.cbz'}), 'Configured fixture did not open'
        owner = app.private_sessions.active
        assert owner is not None and canvas(owner).image.width == 24
        await close_copy()

        from .obsidian_checks import exercise_obsidian
        await exercise_obsidian(app, provider)
        passed.append('native_obsidian_vault')

    for name in ('note.md', 'text.txt'):
        await open_copy(name)
        if name == 'note.md':
            assert not hasattr(app.provider_sessions().active.crypt_view, '_workspace_frame')
            assert not hasattr(app.provider_sessions().active.crypt_view, '_workspace_menu_button')
        assert app.provider_sessions().active.crypt_text.value
        await close_copy()
    for name, password in (('plain.cbz', ''), ('encrypted.cbz', 'synthetic-archive-password')):
        await open_copy(name, password)
        assert canvas(app.provider_sessions().active).image.width == 24
        from .reader_checks import assert_comic_centered
        owner = app.private_sessions.active
        assert owner.crypt_bookmark_button not in owner.crypt_tools_view.content.children
        assert owner.crypt_bookmark_selector not in owner.crypt_tools_view.content.children
        for _ in range(2):
            app.show_settings()
            await asyncio.sleep(.1)
            owner.resume_crypt()
            # Leaving the reader releases its decoded pixels. Resume schedules
            # a reload, so wait for the actual canvas before sending input.
            try:
                await assert_comic_centered(lambda: canvas(owner), fullscreen=True)
            except AssertionError as error:
                task = getattr(owner, '_resume_page_task', None)
                document = owner.provider_document()
                raise AssertionError(dict(comic=name, suspended=owner.page_suspended,
                    busy=owner.cloud_busy, resume=('none' if task is None else
                        'cancelled' if task.cancelled() else 'done' if task.done() else 'pending'),
                    task_error=repr(task.exception()) if task is not None and task.done() and not task.cancelled() else None,
                    current=document.capture()(), can_start=document.can_start(),
                    destination=app.native_host.state.destination, active=owner.manager.active is owner,
                    displayed=owner.crypt_view in app.body.children,
                    spread=hasattr(owner, 'provider_spread'), title=owner.crypt_title.text)) from error
            assert owner.crypt_immersive
            canvas(owner).toggle_controls()
            assert not owner.crypt_immersive
            await assert_comic_centered(lambda: canvas(owner))
            canvas(owner).toggle_controls()
            assert owner.crypt_immersive
            await assert_comic_centered(lambda: canvas(owner), fullscreen=True)
            assert not owner.crypt_bookmarks
        await close_copy()
        assert not owner.crypt_bookmarks
    for name, password in (('book.epub', ''), ('protected.epub', 'synthetic-archive-password')):
        await open_copy(name, password)
        await book_text('First chapter')
        app.provider_sessions().active.crypt_page.value = (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).labels[1]
        await app.read_crypt_page()
        await book_text('Second chapter')
        owner = app.private_sessions.active
        owner.toggle_private_bookmark()
        assert owner.epub_session_bookmarks == {(1, owner.provider_epub_view.offset)}
        app.save_workspace()
        manifest = (app.private_root / 'workspace.json').read_text()
        assert 'crypt_bookmarks' not in manifest and 'epub_session_bookmarks' not in manifest and owner.session.id not in manifest
        await close_copy()
    passed.append('native_localcrypt_reading')

    await open_copy('note.md')
    privacy = app.screen_privacy
    privacy.conceal()
    if privacy.backend.startswith('toga_iOS.'):
        assert privacy.shield is not None
        parent = privacy.shield.superview()
        native_window = app.main_window._impl.native
        assert parent is not None and parent.ptr.value == native_window.ptr.value, f'Snapshot shield parent {parent!r}; window {native_window!r}'
        from .fixtures import capture_window
        await capture_window(app, app.private_root / 'localcrypt-privacy-shield.png')
    privacy.reveal()
    if privacy.backend.startswith('toga_iOS.'):
        assert privacy.shield is None
    assert app.main_window.content is privacy.lock_view
    privacy.lock_password.value = 'wrong-password'
    await privacy.unlock()
    assert app.main_window.content is privacy.lock_view
    def lock_state():
        gates = privacy.gates()
        return dict(inactive=privacy.inactive, interrupted=privacy.interrupted,
                    unlock_busy=privacy.unlock_busy, lifecycle_revision=privacy.wifi_revision,
                    gates=[dict(identity=id(gate), locked=gate.locked, revision=gate.revision,
                                reason=gate.reason, configured=gate.proof is not None)
                           for gate in gates])

    privacy.lock_password.value = 'synthetic-session-password'
    before_unlock = lock_state()
    input_accepted = privacy.lock_password.value == 'synthetic-session-password'
    await privacy.unlock()
    assert app.main_window.content is not privacy.lock_view, dict(
        before=before_unlock, after=lock_state(), input_accepted=input_accepted,
        status=privacy.lock_status.text)
    assert app.provider_sessions().active.crypt_reader.name == 'note.md'
    passed.append('native_localcrypt_resume_password_lock')
    passed.append('native_localcrypt_snapshot_shield')
    first = app.private_sessions.active
    first.crypt_text.value = 'First native memory-only draft'
    await open_copy('text.txt')
    second = app.private_sessions.active
    second.crypt_text.value = 'Second native memory-only draft'
    await app.show_files()
    app.show_settings()
    await open_copy('note.md')
    assert app.private_sessions.active is first
    assert app.provider_sessions().active.crypt_text.value == 'First native memory-only draft'
    assert second.crypt_text.value == 'Second native memory-only draft'
    assert len(app.private_sessions.controllers) == 2
    app.memory_pressure.release()
    await asyncio.sleep(.1)
    assert first.crypt_text.value == 'First native memory-only draft'
    assert second.crypt_text.value == 'Second native memory-only draft'
    from unittest.mock import AsyncMock, patch
    decision_ready, release_decision = asyncio.Event(), asyncio.Event()
    async def cancel_dialog(dialog):
        decision_ready.set()
        await release_decision.wait()
        return 'cancel'
    with patch.object(app.main_window, 'dialog', new=AsyncMock(side_effect=cancel_dialog)) as decision:
        app.request_close_session(first.session.id)
        await asyncio.wait_for(decision_ready.wait(), timeout=30)
        pending = app._document_close_tasks[first.session.id]
        release_decision.set()
        await pending
        decision.assert_awaited_once()
    assert not app.close_session(first.session.id, choice='cancel')
    first.resume_crypt()
    await app.clear_cloud()
    assert len(app.private_sessions.controllers) == 2
    assert first.crypt_text.value == 'First native memory-only draft'
    app.save_workspace()
    manifest = (app.private_root / 'workspace.json').read_text()
    assert 'provider-session' not in manifest and 'native memory-only draft' not in manifest
    token = app.workspace.token(second.session.id)
    assert app.clear_private_reader(discard=True)
    assert not app.workspace.accepts(token)
    assert first.crypt_text.value == second.crypt_text.value == ''
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None) is None
    # A real ciphertext open can complete after the user starts writing again.
    # Keep the loaded provider session available without changing that selection.
    from threading import Event
    started, release = Event(), Event()
    original_open = app.crypt_copies.open
    def delayed_open(*args, **kwargs):
        started.set()
        if not release.wait(10):
            raise RuntimeError('Native provider fixture was not released')
        return original_open(*args, **kwargs)
    app.new_document()
    app.show_documents(destination='documents')
    writer = app.editor_view
    app.show_cloud()
    key = fixture['copies']['note.md']['key']
    with patch.object(app.crypt_copies, 'open', side_effect=delayed_open):
        task = asyncio.create_task(app.open_crypt(copies=app.crypt_copies, key=key))
        try:
            deadline = asyncio.get_running_loop().time() + 30
            while asyncio.get_running_loop().time() < deadline:
                if started.is_set() or task.done():
                    break
                await asyncio.sleep(.01)
            assert started.is_set(), ('Private-opening worker did not start',
                task.result() if task.done() else 'pending', app.cloud_busy, app.cloud_status.value)
            app.show_documents(destination='documents')
            app.editor.value = 'Native ordinary draft during private opening'
            body = app.body
            release.set()
            assert await task
            assert app.native_host.state.destination == 'documents'
            assert app.body is body and app.editor_view is writer
            assert app.workspace.active == writer.session.id
            assert app.editor.value == 'Native ordinary draft during private opening'
            loaded = next(owner for owner in app.private_sessions.controllers.values()
                          if owner.session.title == 'note.md')
            assert loaded.crypt_reader.text
            assert app.private_sessions.activate(loaded.session.id)
            assert app.provider_sessions().active.crypt_text.value == loaded.crypt_reader.text
            await close_copy()
        finally:
            release.set()
            await task
    passed.append('native_private_workspace')

    for name in ('note.md', 'text.txt'):
        reader = await open_copy(name)
        app.provider_sessions().active.crypt_text.value = '# Native LocalCrypt edited sentinel\n'
        await close_copy()
        assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None) is reader and app.private_dirty()
        await app.save_crypt()
        assert 'Saved locally' in app.provider_sessions().active.crypt_title.text, app.provider_sessions().active.crypt_title.text
        assert not app.private_dirty()
        ciphertext = (app.crypt_copies.root / fixture['copies'][name]['key'] / 'data').read_bytes()
        assert b'Native LocalCrypt edited sentinel' not in ciphertext
        await close_copy()
        updated = await open_copy(name)
        assert updated.text == '# Native LocalCrypt edited sentinel\n'
        if name == 'text.txt':
            assert updated.data == b'\xef\xbb\xbf# Native LocalCrypt edited sentinel\r\n'
        await close_copy()
    passed.append('native_localcrypt_text_editing')

    for name, password in (('plain.cbz', ''), ('encrypted.cbz', 'synthetic-archive-password'),
                           ('book.epub', ''), ('protected.epub', 'synthetic-archive-password')):
        print('LOGISTICS_NATIVE_METADATA=' + name + ':open', flush=True)
        reader = await open_copy(name, password)
        before_page = reader.page(0)
        app.edit_crypt_metadata()
        key = 'title' if name.endswith('.epub') else 'Title'
        assert key in app.provider_sessions().active.crypt_metadata_fields
        app.provider_sessions().active.crypt_metadata_fields[key].value = 'Native LocalCrypt metadata sentinel'
        await close_copy()
        assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None) is reader and app.private_dirty()
        app.edit_crypt_metadata()
        # Re-presenting the retained metadata screen can schedule a native
        # reader reload. The real Save button is disabled until that work ends.
        await asyncio.sleep(.1)
        owner = app.provider_sessions().active
        await asyncio.wait_for(owner.operation_idle.wait(), 60)
        print('LOGISTICS_NATIVE_METADATA=' + name + ':save', flush=True)
        await app.save_crypt_metadata()
        assert app.provider_sessions().active.crypt_metadata_status.text == 'Metadata saved encrypted locally.', app.provider_sessions().active.crypt_metadata_status.text
        assert not app.private_dirty()
        await close_copy()
        updated = await open_copy(name, password)
        value = updated.book.values('title')[0] if updated.book else updated.comic.info.get_field('Title')
        assert value == 'Native LocalCrypt metadata sentinel'
        assert updated.page(0) == before_page
        await close_copy()
        if password:
            print('LOGISTICS_NATIVE_METADATA=' + name + ':wrong-password', flush=True)
            await _check_wrong_archive_password(app, name)
        print('LOGISTICS_NATIVE_METADATA=' + name + ':complete', flush=True)
    passed.append('native_localcrypt_metadata')

    reader = await open_copy('note.md')
    original = (app.crypt_copies.root / reader.key / 'data').read_bytes()
    app.provider_sessions().active.crypt_text.value = 'unsaved private edit'
    # A concurrent file change must fail without publishing over the original.
    # Exercise the native error UI with a normal draft; oversized inputs belong
    # in core tests, not in a platform text widget's layout engine.
    target = app.crypt_copies.root / reader.key / 'data'
    stamp = target.stat()
    os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
    await app.save_crypt()
    assert app.private_dirty() and 'failed' in app.provider_sessions().active.crypt_title.text.lower()
    assert (app.crypt_copies.root / reader.key / 'data').read_bytes() == original
    assert await app.discard_crypt(), 'Stale LocalCrypt draft did not discard'
    await app.clear_cloud()
    await app.refresh_crypt()
    assert all('Locked copy' in label for label in app.crypt_labels)
    for file in app.crypt_copies.root.rglob('*'):
        if file.is_file():
            content = file.read_bytes()
            assert b'Native LocalCrypt edited sentinel' not in content
            assert b'Native LocalCrypt metadata sentinel' not in content
    passed.append('native_localcrypt_failure_and_lock')

    # Exercise actual native folder controls and the shared move engine.
    app.cloud_client.request('import', package=fixture['package'], password='synthetic-session-password', package_name='Synthetic.zip', session_only=True)
    await app._load_crypt_remote_names()
    # A loaded remote alone is no longer a local storage location. Seed an
    # actual encrypted fixture folder before exercising destination mutations.
    from features.rclone.localcrypt.mobile.resources import CryptFiles
    remote = fixture['copies']['note.md']['record']['remote']
    provider = CryptFiles(app.private_root / 'LocalCryptFolders', app.cloud_client, remote)
    provider.mkdir('fixture-seed')
    await app.show_files()
    from services.documents.locations import collection_path
    local = collection_path(app.private_root)
    (local / 'source').mkdir()
    (local / 'source/empty').mkdir()
    (local / 'source/note.md').write_bytes(b'# Native folder transfer')
    assert await app.browser_file_location(('Local files', '')), app.file_status.value
    def select(path):
        matches = [label for label, row in app.file_rows.items() if row['path'] == path]
        assert matches, f'{path}: {app.file_status.value}; entries={list(app.file_rows)}'
        app.file_selection.value = matches[0]
    select('source')
    crypt_labels = [label for label, location in app.file_roots.items() if location == remote]
    assert len(crypt_labels) == 1, dict(remote=remote, roots=list(app.file_roots))
    crypt_label = crypt_labels[0]
    assert crypt_label == f'{remote} - Encrypted Copy', crypt_label
    app.file_destination.value = crypt_label
    app.file_target.value = 'imported'
    await app.move_file()
    assert not (local / 'source').exists(), app.file_status.value
    # Await navigation before selecting rows; on_change listings are asynchronous.
    assert await app.browser_file_location((crypt_label, '')), app.file_status.value
    select('imported')
    app.file_name.value = 'renamed'
    await app.rename_file()
    select('renamed')
    app.file_name.value = 'destination'
    await app.new_file_folder()
    select('renamed')
    app.file_destination.value = crypt_label
    app.file_target.value = 'destination/moved'
    await app.move_file()
    assert 'failed' not in app.file_status.value.lower(), app.file_status.value
    assert await app.browser_file_location((crypt_label, 'destination/moved')), app.file_status.value
    select('destination/moved/note.md')
    await app.read_managed_file()
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).text == '# Native folder transfer'
    app.provider_sessions().active.crypt_text.value = '# Edited after native move'
    await app.save_crypt()
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).text == '# Edited after native move', app.provider_sessions().active.crypt_title.text
    await app.show_crypt_save_as()
    app.save_as_storage.value = crypt_label
    app.save_as_name.value = 'saved-as.md'
    await app.save_text_destination()
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).key == 'saved-as.md', app.save_as_status.value
    await app.show_crypt_save_as()
    app.save_as_name.value = 'local-copy.md'
    app.save_as_storage.value = 'Local'
    original_dialog = app.main_window.dialog
    answered = []
    async def answer_confirmation(dialog, *, title, answer):
        from commonUtils.runtime.platform import get_os, OS
        assert dialog.kind == 'confirm'
        task = asyncio.create_task(original_dialog(dialog))
        try:
            await asyncio.sleep(.2)
            native = dialog.native
            if get_os() is OS.IOS:
                from .dialog_driver import presented_ios_dialog
                native = await presented_ios_dialog(dialog)
                assert str(native.title) == title
                from .dialog_driver import respond_ios_dialog
                await respond_ios_dialog(dialog, answer)
            else:
                assert native.isShowing()
                if answer:
                    from java import jclass
                    message = native.findViewById(jclass('android.R$id').message)
                    assert 'decrypted copy' in str(message.getText())
                native.getButton(-1 if answer else -2).performClick()
            answered.append(title)
            return await asyncio.wait_for(task, 5)
        finally:
            if not task.done():
                task.cancel()
    async def accept_decrypted_copy(dialog):
        return await answer_confirmation(dialog, title='Save to unencrypted storage?', answer=True)
    with patch.object(app.main_window, 'dialog', side_effect=accept_decrypted_copy):
        await asyncio.wait_for(app.save_text_destination(), 30)
    assert answered == ['Save to unencrypted storage?']
    assert (local / 'local-copy.md').read_bytes() == b'# Edited after native move', app.save_as_status.value
    app.provider_sessions().active.crypt_text.value = '# Local save after Save As'
    await app.save_crypt()
    assert (local / 'local-copy.md').read_bytes() == b'# Local save after Save As'
    await app.show_crypt_save_as()
    app.save_as_storage.value = crypt_label
    app.save_as_name.value = 'saved-as.md'
    # Existing destinations now require native replacement confirmation. Cancel
    # it and verify both the current document and encrypted bytes stay intact.
    from features.rclone.localcrypt.mobile.resources import encrypted_copies
    destination_before = encrypted_copies(provider).open('saved-as.md').data
    async def cancel_replacement(dialog):
        return await answer_confirmation(dialog, title='Replace “saved-as.md”?', answer=False)
    answered.clear()
    with patch.object(app.main_window, 'dialog', side_effect=cancel_replacement):
        await asyncio.wait_for(app.save_text_destination(), 30)
    assert answered == ['Replace “saved-as.md”?'], 'Replacement did not show the native confirmation'
    assert encrypted_copies(provider).open('saved-as.md').data == destination_before
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).key == 'local-copy.md'
    app.cancel_text_destination()
    await close_copy()
    # The unified editor chooser uses the same decoded directory model as files.
    await app.show_editor_open()
    app.save_as_storage.value = crypt_label
    app.picker_folder.value = 'destination/moved'
    await app.refresh_editor_browser()
    app.picker_entries.value = next(label for label, row in app.editor_picker_rows.items() if row['name'] == 'note.md')
    await app.select_editor_item()
    await app.confirm_editor_file()
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).key == 'destination/moved/note.md', app.cloud_status.value
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).text == '# Edited after native move'
    await close_copy()
    # Ordinary draft -> encrypted editor must scrub recovery and hidden widgets.
    app.new_document()
    app.editor.value = 'private handoff native sentinel'
    source = app.current
    await app.show_document_save_as()
    app.save_as_storage.value = crypt_label
    app.save_as_name.value = 'private-handoff.txt'
    await app.save_text_destination()
    assert (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None).text == 'private handoff native sentinel', app.save_as_status.value
    assert app.provider_sessions().active.crypt_view in app.body.children, 'Saved editor must actually be visible'
    assert app.editor.value == source.snapshot.text
    assert 'private handoff native sentinel' not in app.store.path(source.id, '.json').read_text()
    await close_copy()
    assert await app.show_files(location=(crypt_label, '')), app.file_status.value
    select('destination')
    app.file_destination.value = 'Local files'
    app.file_target.value = 'exported'
    with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)) as confirm:
        await app.move_file()
        confirm.assert_awaited_once()
    assert (local / 'exported/moved/note.md').read_bytes() == b'# Edited after native move'
    assert (local / 'exported/moved/empty').is_dir()
    from commonUtils.runtime.resources.local import LocalFiles
    from commonUtils.runtime.resources.mutations import delete_resource
    await asyncio.to_thread(delete_resource, LocalFiles(local), 'exported')
    assert not (local / 'exported').exists()
    await app.clear_cloud()
    # Shared native presentation and a file exceeding the former 32 MiB cap.
    # Favourite rows need the document-state key issued by a password-protected
    # credential ZIP. Both fixtures contain the same synthetic rclone config.
    package, password = (('encrypted_package', 'synthetic-package-password') if notebook_images is not None
                         else ('package', 'synthetic-session-password'))
    app.cloud_client.request('import', package=fixture[package], password=password,
                             package_name='Synthetic.zip', session_only=True)
    await app._load_crypt_remote_names()
    await app.show_files()
    from zipfile import ZipFile
    from features.rclone.localcrypt.mobile.resources import ManagedCopies
    from commonUtils.runtime.resources.mutations import move_resource
    from commonUtils.runtime.resources.local import LocalFiles
    plain_copy = app.crypt_copies.open(fixture['copies']['plain.cbz']['key'])
    image = plain_copy.page(0)[1]
    big = local / 'large-browser.cbz'
    with ZipFile(big, 'w') as archive:
        archive.writestr('page.png', image)
        with archive.open('payload.bin', 'w') as payload:
            for _ in range(40):
                payload.write(b'x' * 1024 * 1024)
    provider = app.file_provider_for(crypt_label)
    provider.mkdir('navigation')
    from io import BytesIO
    provider.create_file('navigation/nested-search.md', BytesIO(b'nested search'))
    await asyncio.to_thread(move_resource, LocalFiles(local), big.name, provider, big.name)
    assert not big.exists()
    copies = ManagedCopies(provider)
    reader = await asyncio.to_thread(copies.open, 'large-browser.cbz')
    assert reader.streaming and reader.page(0)[1] == image
    updated = await asyncio.to_thread(copies.save_metadata, reader, {'Title': 'Large native browser sentinel'})
    assert updated.comic.info.get_field('Title') == 'Large native browser sentinel'
    await app.show_files()
    assert await app.browser_file_location((crypt_label, '')), app.file_status.value
    browser = app.file_browser
    assert browser.entries and browser.mode == 'List'
    browser.show_tiles()
    assert browser.mode == 'Tiles' and browser.buttons
    entry = next(entry for entry in browser.entries if entry.label == 'large-browser.cbz')
    # Contextual selection requests metadata; a file tap deliberately skips it.
    await browser.select(entry)
    await asyncio.gather(*tuple(browser.tasks))
    assert app.selected_file()[1] == 'large-browser.cbz'
    fields = [child.text for child in browser.info.children if hasattr(child, 'text')]
    assert 'Title: Large native browser sentinel' in fields, fields
    from .browser_thumbnail_checks import cached, preview_attached, wait_for
    # An encrypted cover is rendered on its live tile without entering the
    # ordinary thumbnail cache.
    await wait_for(lambda: entry.identity in browser._tile_previews and preview_attached(browser, entry.identity),
                   'The large encrypted comic did not attach its cover preview')
    assert not cached(browser, entry.label), 'Encrypted cover leaked into the thumbnail cache'
    await browser.activate_entry(entry)
    assert app.private_sessions.active.crypt_reader.name == 'large-browser.cbz'
    await app.show_files()
    assert app.file_browser is browser
    browser.show_list()
    assert browser.mode == 'List'
    browser.sort.value = 'Name Z–A'
    assert browser.entries[0].container
    folder_parent = browser.widget.parent
    browser.search_button.on_press()
    search = browser._search_navigation
    assert search is not None and search.active
    assert search.view in app.routes.body('files').children
    assert browser.widget.parent is search.view and browser.search_panel.parent is browser.widget
    assert browser.search_open
    browser.search.value = 'nested-search'
    while browser.tasks:
        await asyncio.gather(*tuple(browser.tasks))
    assert [item.label for item in browser.entries] == ['nested-search.md']
    assert [item.payload['path'] for item in browser.entries] == ['navigation/nested-search.md']
    await browser.activate_entry(browser.entries[0])
    assert app.selected_file()[1] == 'navigation/nested-search.md'
    owner = app.private_sessions.active
    assert owner is not None and owner.crypt_reader.key == 'navigation/nested-search.md', app.file_status.value
    assert app.routes.back()
    await wait_for(lambda: app.routes.body('files').children[0] is search.view and search.active,
                   'Returning from the file lost the retained search')
    assert browser.search.value == 'nested-search'
    browser.search.value = 'LARGE-BROWSER'
    while browser.tasks:
        await asyncio.gather(*tuple(browser.tasks))
    assert [item.label for item in browser.entries] == ['large-browser.cbz']
    browser.search.value = 'nothing-matches'
    while browser.tasks:
        await asyncio.gather(*tuple(browser.tasks))
    assert browser.entries == []
    try:
        app.selected_file()
    except ValueError:
        pass
    else:
        raise AssertionError('Hidden filtered selection remained actionable')
    search.close_button.on_press()
    while browser.tasks:
        await asyncio.gather(*tuple(browser.tasks))
    assert browser.search.value == '' and not browser.search_open
    assert browser.search_panel.parent is None
    assert not search.active and browser.widget.parent is folder_parent
    # Start a fresh navigation case and exercise the visible header control.
    # The generic history button is detached from this browser's presentation.
    # Earlier reader cases leave routes underneath the browser; enter from
    # Workspaces explicitly before asserting that root Back returns there.
    app.show_locations()
    assert await app.show_files(location=(crypt_label, '')), app.file_status.value
    browser = app.file_browser
    browser.history.clear()
    async def folder_back():
        import inspect
        result = browser.location_bar.parent_button.on_press()
        if inspect.isawaitable(result):
            await result
        if app.routes.back_task is not None:
            await app.routes.back_task
    folder = next(item for item in browser.entries if item.label == 'navigation')
    await browser.activate_entry(folder)
    assert app.file_path == 'navigation'
    await folder_back()
    assert app.file_path == '' and app.file_storage.value == crypt_label
    await folder_back()
    assert not app.routes.screens['files']
    # The editor picker uses the same shared folder gestures and history.
    await app.show_editor_open()
    editor = app.editor_browser
    app.save_as_storage.value = crypt_label
    await app.refresh_editor_browser()
    folder = next(item for item in editor.entries if item.label == 'navigation')
    await editor.activate_entry(folder)
    assert app.picker_folder.value == 'navigation'
    await editor.back_button.on_press()
    assert app.picker_folder.value == ''
    await editor.back_button.on_press()
    assert app.save_as_storage.value == 'Local'
    from .mirror_checks import exercise_crypt_mirror
    await exercise_crypt_mirror(app, fixture)
    passed.append('native_localcrypt_read_during_download')
    passed.append('native_localcrypt_folder_pull_push')
    from .review_checks import exercise_reviews
    await exercise_reviews(app)
    passed.append('native_shared_transfer_reviews')
    from .file_mutation_checks import exercise_file_mutations, exercise_cross_storage
    from features.rclone.localcrypt.mobile.resources import CryptFiles
    provider = CryptFiles(app.private_root / 'NativeMutationCrypt', app.cloud_client, 'Secret')
    await exercise_file_mutations(app, provider)
    await exercise_cross_storage(app, provider)
    # The normal suite supplies its required, bounded image stage while Secret
    # is still live. Focused LocalCrypt-only probes retain their original scope.
    if notebook_images is not None:
        await notebook_images()
        assert any(record.get('document_cache_id') for record in app.cloud_client.package_records)
        from .browser_thumbnail_checks import exercise_locked_thumbnails
        await exercise_locked_thumbnails(app, app.file_provider_for(crypt_label), crypt_label, fixture)
    await app.clear_cloud()
    assert not browser.icons and not browser.info.children and not browser.entries
    passed.append('native_localcrypt_file_management')
