# LM feature implementation

LM Chat stores conversations locally and uses the selected profile and model
to generate a reply. Desktop and mobile have their own conversation controls
and storage adapters. They share the coordinator that publishes the user's
turn before starting a request and the decoder that assembles streamed
replies. Desktop Code mode can also use an IDE project as context and apply
edits when enabled.

## Follow a message from Send to reply

On desktop, **Send** passes the draft through `LMPage.send` in
`Python/features/lm/desktop/page.py`. It prepares the request with the selected
profile and model, then `GenerationCoordinator.start` saves the user turn
and pending response. Once the save succeeds, the page clears the draft
and the coordinator starts the client. The generation tests use a mock
client to check the order and to make sure a failed save leaves the draft
editable. A failed client start leaves the saved turn available to retry.

```sh
python3 dev.py test desktop --exact-file Python/features/lm/tests/desktop/test_lm_generation.py
```

## Desktop conversation and context

`register` lazily exposes `lm.chat`. Under `Python/features/lm/`, topics hold the code: `conversations/` (records, storage, sessions and the conversation views), `generation/` (requests, streaming, transports, model choice and server profiles), `agent/` (project tools, changes, undo and the desktop edit and context helpers), `delegation/` and `execution/`; `desktop/` and `mobile/` keep the page, layout, menus, chat screen, controller and settings. `desktop/page.py` and `conversations/desktop/composer.py` own input, `conversations/desktop/tree.py`, `view.py` and `actions.py` own history and presentation, `generation/desktop/profiles.py` owns server settings, and `conversations/records.py`, `storage.py` and `session.py` own records and leases. `agent/desktop/attachments.py` checks containment, exclusions and the 64 KiB draft cap before inserting reviewable attachments. `agent/desktop/ide_context.py` snapshots editors on the GUI thread.

`conversations/desktop/tree.py` projects the desktop inventory and restores folder
expansion and selection during refresh. `LMPage` coordinates opening and saving
through the session, then asks the tree to restore the active row if a switch fails.

For composer layout, start with `LMPage.fit_composer`. A long draft grows to
half the chat area before it scrolls. Replacing it with one line shrinks the
composer again. The appearance suite checks this behavior and transcript
padding without a model connection.

```sh
python3 dev.py test desktop --exact-file Python/features/lm/tests/desktop/test_lm_appearance.py
```

## Mobile ownership

`ChatController.show_chat_configuration` opens `mobile/chat_settings.py:ChatSettingsPanel` from Chat or Settings and returns to the originating destination. `mobile/chat_screen.py:ChatUI` owns the Chat screen and its controls, with `mobile/chat_layout.py` (workspace layout), `mobile/chat_conversations.py` (conversation inventory and drafts) and `mobile/chat_transcript.py` (transcript rendering); `conversations/mobile/presentation.py` the transcript and `mobile/laptop.py` reserved-region layout. `mobile/chat_fixture.py:fixture_server` is a loopback-only synthetic server for portable and native chat checks; it ships in the mobile app so on-device probes can start it. Retain draft and transcript across resizing. [Mobile server setup](lm.md#mobile-server-setup)

`ChatController` holds one operation and client until model lookup or reply
generation finishes. Stop applies to generation, and the host can cancel either
client during retirement. A generation checkpoints its original conversation
after retirement. Widget updates require the originating host to remain active.

## Shared desktop and mobile generation

`GenerationCoordinator` publishes the pending user turn before dispatch. Publication failure restores editable state. Startup failure retains the turn and records failure. Keys stay in memory. Pass `session.response_token` to delta and terminal callbacks to reject stale responses. Retirement cancels and awaits workers. Preserve partial replies and any new draft, and surface save failures for retry/export.

`streaming.StreamDecoder` owns bounded SSE/JSON response policy, tool fragments and usage. Reasoning is separately bounded, saved with optional elapsed timing in version-one records and excluded from follow-up context. Desktop renders expandable reasoning; mobile shares the decoder.

## Code mode and optional direct edits

Version-one records accept additive `mode`, `project_id` and `allow_edits`. Project tools enforce contained, nonlinked paths, exclusions, regular UTF-8 files (256 KiB), bounded reads/search and six rounds/24 calls. Opt-in edits require a prior read revision and unique exact replacement. `agent/desktop/project_edits.py` checks live buffers and pending autosaves on the GUI thread, then publishes through the expected-byte writer and updates buffers with undo. Preserve permissions, BOM, line endings and Git index. Stop retains committed writes.

### Persisted changes for each response

`agent/changes.py` tracks net patches from each file's first baseline to its last saved edit. Checkpoint the assistant message after each write. A failed checkpoint stops generation and retains edits and in-memory patches for export or retry.

### Guarded Undo

`agent/undo.py` reverse-applies unique exact hunks against the original project registration. Preflight every file, then recheck each write. Conflicts or checkpoint failures stop the remaining writes. Persist `undone=true` per file so retry skips completed entries. A crash can leave disk ahead of the checkpoint; strict matching guards retry.

## Choose a focused check

The checkout's `logistics lm` launcher enters `delegation/command.py` with a
Qt core event loop. It loads the desktop selection, builds a fresh one-turn
request and uses `AgentClient` for authenticated streaming and bounded tool
rounds. The CLI bypasses network proxies, pins `localhost` to loopback and
uses the desktop client's manual redirect policy.

`delegation/scope.py` resolves the user's exact profile and file grant.
`ScopedTools` uses the project tool limits and exact replacement rules.
`delegation/files.py` walks directory descriptors without following links.
For publication it binds staging and rename to the same checked directory
and uses the shared verified save transaction. `delegation/runs.py` checks
the preview, its original byte revisions and the separate action approval.
It checkpoints each write with before/after digests and uses LM Chat's
reverse patch matching for undo. A retry reconciles an interrupted save
only when one of those byte revisions still matches.

Run `python3 dev.py test desktop --exact-file Python/features/lm/tests/desktop/test_lm_delegation.py`
for subprocess checks with generated home directories, profiles, credentials,
project registrations, files and a loopback HTTP peer. The suite also injects
a publication failure to exercise checkpoint recovery. See the
[CLI guide](../user/cli.md) for the grant format and JSON results.

Use `python3 dev.py test desktop --exact-file` with paths under `Python/features/lm/tests/desktop/`. Select `test_lm_session.py` or `test_lm_generation.py` for publication, `test_lm_streaming.py` for decoding, or `test_lm_edits.py`, `test_lm_changes.py` and `test_lm_undo.py` for writes. `test_lm_ui.py` includes loopback HTTP. See [LM Chat integration](lm.md) for mobile and record checks.

## Configuration

`config/config.ini` holds the chat and connection defaults shown in the feature's settings. `config/settings.py` reads the response notification switch and validates edits (`validate`) before they are saved; `domain.py` and `transport.py` read the chat values and the inactivity timeout from the same file. Personal overrides keep the file name `configuration/features/lm/config.ini`.
