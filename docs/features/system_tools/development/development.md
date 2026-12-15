# System Tools development

System Tools (`Python/features/system_tools/`) is a bundle: its own
declaration contributes nothing, and each helper is a
[sub-feature](../../../development/architecture/features.md#sub-features) in
`subfeatures/` with its own switch, tests and declaration. System Tools never
imports them, so any one can be turned off or removed.

| Sub-feature | Id | Folder | Guide |
| --- | --- | --- | --- |
| Maintenance | `system_tools.maintenance` | `subfeatures/maintenance/` | [Maintenance commands](maintenance.md) |
| File Tools | `system_tools.file_tools` | `subfeatures/file_tools/` | [File Tools actions](file-tools.md) |
| Bulk Rename | `system_tools.bulk_rename` | `subfeatures/bulk_rename/` | [Bulk Rename integration](../../bulk_rename/development/development.md) |

The Maintenance drive setting keeps the bundle's `config/config.ini` and
`config/settings.py`, so its personal copy stays at
`configuration/features/system_tools/config.ini`. Earlier releases had
separate `system_tools`, `file_tools` and `bulk_rename` features;
`feature_registry/migrations.py` moves a stored choice for each to its
sub-feature on the next start.

```sh
python3 dev.py test desktop --exact-file Python/features/system_tools/tests/desktop/test_system_tools_bundle.py
```
