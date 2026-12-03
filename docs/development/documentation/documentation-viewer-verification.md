# Documentation viewer checks

## Check a documentation edit

Run from the repository root.

```sh
python3 dev.py test desktop test_documentation_layout.py
```

The suite checks wiki ownership, landing pages, headings, links and anchors,
including links against the staged offline Help tree. It also checks the
desktop feature guide routes and compatibility links.

## Check the desktop and mobile viewers

Run these when changing Help entry points, navigation or packaging.

```sh
python3 dev.py test desktop test_documentation_viewer.py --profile full
python3 dev.py test mobile 'test_documentation_*.py'
python3 dev.py test mobile test_packaged_startup.py --profile full
```

The Qt tests cover Help entry points, feature Settings and scope history.
Mobile host tests cover the Settings entry, search, speech and adaptive
layout. Packaged-startup checks the offline Help payload in an isolated
process.

For a desktop click-through, open **File Browser → Help → File Browser Guide**.
Select **Logistics documentation**, then open the developer guide and its
setup walkthrough. Use **Back** and **Forward**. The article and highlighted
tree row should change together.

## Native layout

Mobile Help keeps Back/Forward and speech in the article command row. Android
also puts Actions there. Apple keeps Browse and Actions beside the title. The
command row follows the article when the tree moves between overlay and pinned
layouts.

Use `document_storage_tools ios --probe documentation-header` and the
corresponding `android` command for native Help. The iOS `--family all` option
covers iPhone, iPad and Duo poses. On Android, add `--android-tablet` for wide
layout. The probe opens Settings → Help, rotates the app, measures titles and
tree labels, and captures the article and browser. Review native layout and
interaction separately from host checks. See [local validation artifacts](../testing/validation-artifacts.md)
for disposable workspaces and evidence.
