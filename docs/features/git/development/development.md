# Git workspace

The Git workspace coordinates repository reads, reviewed commands and retained
previews. Git executes repository operations; Logistics owns their UI, expected
repository context, serialization and result presentation.

Requires Git 2.40+. See [authentication and usage](../user/user.md) and [mobile availability](../user_mobile/user_mobile.md).

## Trace a diff preview

Selecting a changed file in **File status** reaches
`Python/features/git/changes/diff_view.py:present_diff`. Text and binary changes have
different formatted presentations, while **Raw** retains Git's original patch.
Use the synthetic diff fixtures to check that distinction:

```sh
python3 dev.py test desktop --exact-file Python/features/git/tests/desktop/test_git_diff_view.py
```

| Change | Owner under `Python/features/git/` |
| --- | --- |
| Workspace and shared diff preview | `desktop/page.py` and `desktop/repository_view.py` own the workspace. The repository view moves the same `changes/desktop/preview.py` widget between File status, History and Search. |
| File status, History and Search panels | `desktop/layout.py` assembles the views built by `changes/desktop/working_tree.py`, `history/desktop/commit_history.py` and `history/desktop/search.py`. |
| History, paging, graph | `history/desktop/controller.py`, `history/graph.py` |
| Forms, capture, dispatch, execution | `repository/desktop/commands/forms.py`, `repository/desktop/commands/requests.py`, `desktop/jobs.py`, `repository/operations.py` (with `commit_history.py`, `configuration.py` and `text_review.py`), `repository/command_arguments.py`, `repository/runner.py` |
| Conflict review and working-file editing | `repository/desktop/commands/working_copy.py` |
| Repository and application settings | `repository/desktop/settings.py` (repository dialog), `desktop/settings_page.py` (Settings panel), `config/config.ini` (packaged defaults; personal overrides keep `configuration/features/git/config.ini`), `config/settings.py` (fields, defaults and validation), `config/options.py` (validated options and Git defaults), `config/preferences.py` (saved preferences), `repository/accounts.py` |

Capture repository and expected branch before modal input and recheck at dispatch and execution. One worker serializes jobs per pane. Refresh after failed writes and wait for worker retirement on close. Preserve draft vetoes.

The runner uses literal pathspecs, clears inherited repository location, suppresses terminal prompts and rejects embedded URL credentials. Keep credential-helper input on stdin and suppress its capture. Machine output fails above 8 MiB. Preview limits indicate truncation. Push uses the configured upstream refspec without automatic tag following. Force-with-lease requires opt-in and confirmation of a specific remote tip. A failed push leaves the commit. Stash commands from the sidebar verify the displayed stash commit before using its reflog position.

History search uses bounded native Git queries and NUL-delimited paths. Date
filters traverse through commits with older timestamps before filtering the
results. Commit file lists compare against the first parent.

Remote editors display the configured URL and verify the saved URL list before
changing it. Browser links use Git's effective URL. Tracking uses full refs to
distinguish symbolic remote aliases from similarly named branches. Automatic
refresh watches each worktree's Git directory and the shared refs directory.

Check complete current patches before hunk mutations. Conflict review carries the repository and displayed branch from the read request into the save command. Merge saves atomically after checking for concurrent edits, then rechecks saved bytes and index stages before optional staging. Binary, delete/modify, symlink, submodule and conversion-filter conflicts require manual handling. Working-file opens route to the [IDE](../../ide/development/ide.md#implemented-contracts) or Text Editor. A Text Editor save refreshes the pane if the saved path belongs to its current repository.

Keep-backup discard verifies revisions, digests and flushed copies before publishing `paths.json`. Abort on cancellation or change. Checks are point-in-time. Repository config edits can partially apply and linked worktrees share config. Personal JSON detects concurrent writes and broadcasts the new baseline to retained panes. INI and JSON save separately. Reopen after a conflict. For focused tests under `Python/features/git/tests/desktop/`, use `test_git_backend.py`, `test_git_merge.py`, `test_git_commands.py` and `test_git_preferences.py`.
