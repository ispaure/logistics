# Developing FUSE mounts

FUSE integration opens a saved rclone remote as a mounted desktop folder. It is
the `rclone.fuse` [sub-feature](../../../development/architecture/features.md#sub-features)
in `Python/features/rclone/subfeatures/fuse/`: rclone never imports it, so
turning it off or removing the folder leaves rclone working.
Logistics offers the action for eligible Cloud entries, then checks the
remote, mount location and readiness when the user invokes it.

## Trace mount admission

Selecting a saved remote in **Workspaces → Cloud** asks
`Python/features/rclone/subfeatures/fuse/declaration.py:_get_actions` for **Open Mount Folder**.
The focused fixtures check that discovery does not mount anything and that
invocation captures the intended remote and configuration:

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/subfeatures/fuse/tests/desktop/test_fuse.py
```

`mounts/` holds the FUSE code: `detection.py` (platform dependencies), `commands.py` (mount arguments and probes), `bindings.py`, `manager.py` (mounting and unmounting) and `actions.py` (the folder actions). Mount only on invocation. macOS needs macFUSE, Windows WinFsp and Linux `/dev/fuse` plus fusermount. Pinned installers require consent; retry after OS installation. [Software manifest](../../../../Python/software_manifest.json?checkout)

Use bounded readiness probes, contained mount names and empty ordinary directories. `MountBindings` ties reuse to config identity and live access. Explicitly unmount inherited or mismatched mounts before reuse. Unix recovery unmounts a matching stale mount before retry and stops on unmount failure. Windows lacks automatic stale-mount recovery. The desktop GUI excludes `.session` credentials. [Setup and recovery](../user/fuse.md)
