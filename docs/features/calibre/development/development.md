# Calibre library and export development

The integration discovers Calibre libraries in local workspaces, opens them
in the external Calibre application and mirrors selected book formats to an
export folder. Review shows the filenames and planned additions or removals
before the export writes to the destination. See the
[desktop guide](../user/user.md) and [mobile availability](../user_mobile/user_mobile.md).

## Follow an export name

Use **Workspaces → Calibre → Export books… → Review export** with a disposable
library and destination. `Python/features/reading/subfeatures/calibre/export/opf_names.py:get_metadata_book_name`
combines book metadata into the proposed name. The fixture suite covers series
names, volume normalization and avoiding duplicate volume labels:

```sh
python3 dev.py test desktop --exact-file Python/features/reading/subfeatures/calibre/tests/desktop/test_calibre.py
```

## Discovery and publication

`library/detection.py` scans immediate Local children for `metadata.db`. `library/launching.py` owns native/Flatpak Linux, bundled Windows and install/launch macOS paths.

`export/mirror.py` plans a one-way mirror of existing formats. Review rejects overlapping paths, links and equivalent names. Missing or malformed OPF falls back to a sanitized folder name. Apply rechecks revisions and needs space to stage all changed copies before atomic per-file replacement and pruning, including obsolete files of other extensions. Stage failure preserves the export. Interrupted publication can leave a partial mirror. Reconnect or fix the destination and review again. **Echo EPUBs to BOOX-SD** prefills the mounted path. Mounted export and Calibre launch require local acceptance.
