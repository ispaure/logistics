"""Read one synthetic notebook over loopback through the installed test app."""

from hashlib import sha256
import json
import os
from pathlib import Path
import traceback
from zipfile import ZipFile

from commonUtils.testing.stages import TestStage
from commonUtils.testing.waiting import wait_until
from .fixtures import capture_window

TEST_STAGE = TestStage.REGRESSION
FOLDER, CHILD, BOOK = [f'10000000-0000-4000-8000-{i:012d}' for i in range(3)]


async def exercise_tablet(app):
    root = Path(app.paths.cache) / 'remarkable-workspace-proof'
    root.mkdir(exist_ok=True)
    report = {'passed': [], 'success': False}
    try:
        app.show_workspaces()
        app.change_folder_source('Network shares')
        restore = getattr(app, 'cloud_restore_task', None)
        if restore is not None:
            await restore
        owner = app.folder_controller()
        computer, tablet = owner.folder_server_tabs.children
        assert [computer.text, tablet.text] == ['Computer', 'reMarkable']
        assert app.folder_add_share_button in app.folder_source_actions.children
        report['passed'].append('computer_first')
        await capture_window(app, root / 'computer.png')
        tablet.on_press()
        panel = owner.tablet_panel
        panel.host.value, panel.port.value, panel.password.value = '127.0.0.1', '25222', 'incorrect'
        await panel.connect()  # The loopback driver checks the real fingerprint dialog.
        assert panel.snapshot is None and 'login failed' in panel.status.text, panel.status.text
        report['passed'].append('wrong_password')
        panel.password.value = 'fixture'
        await panel.connect()
        assert panel.snapshot is not None, panel.status.text
        assert panel.snapshot.children[''] == (FOLDER,)
        panel.navigate(FOLDER)
        assert panel.snapshot.children[FOLDER] == (CHILD,)
        panel.navigate(CHILD)
        assert panel.snapshot.children[CHILD] == (BOOK,)
        await panel.connect()
        assert panel.folder == CHILD and panel.snapshot is not None, panel.status.text
        report['passed'].append('nested_reconnect')
        if os.environ.get('LOGISTICS_REMARKABLE_CAPTURE') == '1':
            # PixelCopy can still contain the Loading frame immediately after render.
            await wait_until((root / 'notebook-visible').exists, timeout=30,
                             message='The native host did not see the nested notebook row.')
        await capture_window(app, root / 'notebook.png')
        commands = panel.menus[0].load_actions()
        assert [label for label, _ in commands] == ['Retrieve…']
        await commands[0][1]()
        picker = app.editor_picker()
        provider = next((name for name in picker.editor_storage_roots if name.startswith('On My ')), 'Local')
        picker.save_as_storage.value = provider
        await picker.refresh_editor_browser()
        report['destination'] = provider
        destination = picker.editor_provider(provider)
        await capture_window(app, root / 'destination.png')
        await picker.confirm_editor_file()
        with destination.open('Fixture notebook.rmdoc') as file, ZipFile(file) as archive:
            report['member_sha256'] = {name:sha256(archive.read(name)).hexdigest() for name in archive.namelist()}
        assert archive.namelist() and BOOK+'/ink.rm' in report['member_sha256']
        metrics = app.transfer_controller().state.metrics
        assert metrics['files'] == metrics['total_files'] == 1 and metrics['done'] == metrics['total'] > 0
        report['verified_bytes'] = metrics['done']
        report['passed'].append('verified_retrieval')
        panel.disconnect()
        assert panel.pin is panel.session is panel.snapshot is None
        assert panel.password.value == ''
        report['passed'].append('disconnect')
        report['success'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    finally:
        (root / 'result.json').write_text(json.dumps(report, indent=2))
