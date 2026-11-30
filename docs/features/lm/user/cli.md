# Delegate a task from the command line

With a prepared desktop checkout and a configured LM Chat conversation, a script
can send a UTF-8 prompt while Logistics is closed. From the checkout root run

```sh
printf '%s\n' 'Suggest a shorter title for “Meeting notes from Tuesday”.' | ./logistics lm
```

On Windows use `py logistics lm`. The launcher uses the checkout's desktop
environment. The default request contains the saved system instructions and
your stdin prompt. It uses the selected conversation's profile, model, sampling
settings and token limits. Earlier installations without a saved selection use
the most recently saved conversation with a configured local model. Use
`--conversation ID` to choose the settings from a particular conversation.
Its draft, history, screenshots and Code mode permissions stay local.

The command flushes one JSON notice to stderr before reading the prompt. It
shows the run ID, model, destination and effective file permissions. Stdout
receives one JSON result. A parent process that supplies a session token can
pass an inherited pipe using `--token-fd FD`, with FD 3 or higher. Send the
token through the pipe and close its write end. LM Chat's desktop session token
lives in the desktop process, so a separate CLI process needs its own token.

## Grant a script access

Put your approvals in `delegation.json` beside LM Chat's `profiles.json`.
The LM folder is under `~/Library/Application Support/Logistics` on macOS,
`$XDG_CONFIG_HOME/logistics` (normally `~/.config/logistics`) on Linux and
`%APPDATA%\Logistics` on Windows. Keep the file and its containing directory
under your control. On POSIX the file must be owned by you and writable only
by you. The CLI reads grants from this location. Give a delegated caller
permission to invoke the CLI and keep approval-file writes with the user.

For example, the following grant lets a caller attach meeting notes and
propose changes to a specific document and source file. Substitute the
profile ID and exact API base URL from your saved profiles, and the absolute
path of your folder.

```json
{
  "grants": {
    "review": {
      "profile_id": "local",
      "base_url": "http://localhost:1234/v1",
      "root": "/absolute/path/to/project",
      "text": ["meeting.md"],
      "edit": ["summary.md", "src/title.py"]
    }
  }
}
```

Select those permissions with `./logistics lm --grant review`. The host checks
the paths and destination. Omitted permissions are off.

| Grant field | What the selected model receives |
| --- | --- |
| `read: true` | Tools to list, search and read within the root. Project text files have a 256 KiB limit. Each read returns at most 200 lines and 10,000 characters. |
| `text` | Only the named UTF-8 attachments. The prompt, labels and attached text share a 64 KiB budget. |
| `images` | Only the named raster images. LM Chat accepts up to four and encodes them as bounded PNGs. |
| `edit` | Permission to read the named existing UTF-8 files and propose exact replacements. The files stay at their original revisions during generation. |
| `project_id` | Load the registered IDE project's path and glob exclusions. Its current root must match the approved `root`. Folder-only grants use the default IDE exclusions. |
| `remote: true` | Permission to send this grant's request to its exact saved remote profile and base URL. A LAN server counts as remote. Use HTTPS for authenticated remote profiles. |

Use canonical relative file names inside the grant and an absolute root
with all symlinks resolved. File operations require no-follow directory
descriptors, available on macOS and Linux. The host rejects path escapes,
symbolic links, multiply linked files, Git metadata, and scopes overlapping
Logistics' private app data. Windows supports prompt-only requests.
For an IPv6-only loopback server, save a profile using `[::1]`.
`localhost` uses IPv4 loopback.

## Review, apply and undo

A proposal returns `status: "preview"`, a local unified diff in `diff_ref`,
the proposed relative paths and a `preview_digest`. The digest binds the run,
scope, original byte revisions and proposed changes. Read the diff before
authorizing a write. Close any unsaved editors for the target files. The CLI
checks disk revisions and has no access to another process's editor buffers.

1. In the same approval file, add a top-level `"apply"` object that maps the
   returned run ID to its preview digest. Keep the original named grant.
2. Run `./logistics lm apply RUN_ID`. It checks every file first, rechecks
   each revision at publication and reports the paths it changed.
3. To undo this run, add its ID and digest to a separate top-level `"undo"`
   object, then run `./logistics lm undo RUN_ID`. Undo matches the saved
   hunks against current text. It preserves unrelated edits and reports a
   conflict when a hunk has changed or has multiple possible matches.

For example, the extra top-level member for step 1 looks like
`"apply": {"RUN_ID": "PREVIEW_DIGEST"}` with both placeholders replaced.
Each run holds one reply. A repeated apply or undo skips completed files.
Both commands operate locally and preserve the Git index.
You can authorize undo after revoking the model's grant. The original folder
and, for an IDE project, its registration must still match.

## Read a result or cancel a run

`result` contains the final reply or a diagnostic, capped at 1,600 characters
for a model reply. `usage` reports final-response token counts when the server
provides them. `changed_paths` lists completed writes from the current
command. The complete request, response and tool evidence stay under
`LM/cli-runs/RUN_ID/`. The caller can read the diff independently.

Successful statuses are `complete`, `preview`, `applied` and `undone`.
`denied` reports a permission refusal, `model_error` reports a server or
generation failure, and `conflict` identifies a revision or undo conflict.
`partial_write` means publication stopped after one or more files changed.
Inspect the paths before retrying. Ctrl+C cancels generation and retains its
partial reply locally. A cancelled command exits with 130. Other failures
exit nonzero and return a JSON diagnostic.
