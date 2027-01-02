# Configuration and resources

Open **Logistics Settings** from the rail or floating Settings button. The
sidebar lists **General** first, then **Features** (a checkbox per feature
turns it on or off), then **Connections**, **About** and, in red at the
bottom, **Reset**. Mobile Settings uses the same order.

On desktop, press **⌘F** on Mac or **Ctrl+F** on Windows and Linux to find a
setting or feature. Try **snow**, **sidebar**, **preview** or **wheel**.
Click a matching name or press **Enter** to open the first match. **Escape**
clears the search. Selecting a feature by name leaves its checkbox unchanged.
General preferences apply to Logistics, including the controls shared by
multiple tools.

| I want to… | Go to |
| --- | --- |
| Enable a tool | Tick it under **Features** and see the [feature catalog](../features/features.md) |
| Turn one part of a tool on or off | Its page under **Features**, see [Sub-features](#sub-features) |
| Manage cloud credentials, SMB servers or the reMarkable address | [Connections](#connections) |
| Change fonts, colors or the startup layout | [Appearance and workspace layout](#appearance-and-workspace-layout) |
| Set previews or animate the storage map | **File browser** |
| Change folder scans or index updates | **File indexing** |
| Adjust wheel or trackpad page turns | **Page turning** |
| Restrict the clipboard in protected sessions | **Privacy & Security** |
| Change update channels | [Logistics updates](#logistics-updates) |
| Set up tools, local folders or credentials | [Configuration files](#configuration-layers), [resource directories](#private-resource-directories) |
| Clear recent files or saved positions | **Reset → Cache & history**, see [Reader history](reader-history.md) |
| Delete the neural view cache, the file index or all cache and history | **Reset → Cache & history**, see [Cache and history](saved-data.md) |
| Return to the default settings | [Software defaults and personal settings](#software-defaults-and-personal-settings) |

## Sub-features

Some features have parts with their own switch, listed under **Sub-features**
on the feature's page in **Settings → Features**: for example **FUSE** under
rclone, **Maintenance**, **File Tools** and **Bulk Rename** under System Tools,
and **Obsidian compatibility** under Notes Library. Each part has one checkbox
and starts on unless the feature's guide says otherwise (FUSE starts off).

Turning a part off removes only what it adds; the feature keeps working.
Turning the feature off turns its parts off too, and their checkboxes wait
greyed out until it is back on. **↶** beside a part appears while you have
stored your own choice and returns it to the default. **Use Default Features**
on the **Reset** page returns parts to their defaults as well.

## Connections

**Connections** collects sign-in material on one page, with a tab for each
part. It appears when rclone or Notebooks is on.

- **Cloud credentials** imports, unlocks, locks and forgets rclone credential
  packages for cloud remotes and LocalCrypt copies.
- **Servers** lists saved SMB connections. Add, connect, disconnect or forget
  them here or from Workspaces.
- **reMarkable** sets the tablet address and SSH port that new connections
  start from. Over USB the tablet is `10.11.99.1`. **↶** beside the address or
  port removes your saved value so the USB default applies. OpenSSH handles
  keys and password prompts, so no password is stored.

## Software defaults and personal settings

**Personal Settings** writes only overrides. **↶** appears beside a value only
while you have stored your own choice, even one that matches the default, and
removes it so the software value applies again. While a value follows its
default, its **↶** space stays empty, so nothing shifts. **Default Software
Configuration**, where available, edits the tracked defaults shown above the
fields. Save explicitly. Settings that save at once, such as **Seasonal snow**
and the clipboard restriction under **Privacy & Security**, follow the same rule:
their **↶** returns to the default immediately.

The **Reset** page has two tabs. **Settings** holds **Reset All Personal
Settings…**, which removes overrides and unsaved personal configuration edits
across all categories, including which features are on, and **Use Default
Features**, which only returns every feature to its software default. Both keep
documents, accounts, workspaces, reading progress and Blender presets. Launcher
changes take effect on the next launch. **Cache & history** clears
history, neural views and the file index.

## Appearance and workspace layout

Turn on **High Contrast** for clearer focus, stronger outlines and distinct
selection states in light and dark appearance. **Simulate E Ink** switches the
page, panels and reading background to one paper tone, with fine texture and
muted color. Use **Texture** to adjust the paper grain and **Paper tone** to make
it lighter or darker. **Simulate refresh** briefly redraws changed marks.
**Simulate ghosting** fades outgoing marks over about 20 seconds. Either effect
can be enabled on its own.

**Follow skin** uses original media colors in the standard skin and softens
thumbnails, images and pages in High Contrast. Set any role to **Original**,
**Softened** or **Grayscale** for a different treatment. When enabled, the paper
simulation also applies to displayed media. Inline video and compatibility
playback support the media treatment. Files and exports retain their source
colors.

In **Appearance → Theme and effects**, choose the theme, accent color and
dark surface tint. **Choose…** opens a color picker. The swatch shows the
pending color. **Seasonal snow → Show falling snow** saves immediately and
runs from December 15 to January 2 unless high contrast is on.

Use **Appearance → Fonts** for the interface, file browser, reading and code
fonts. Choose **Automatic** to follow the default for that role. Preview your
changes and choose **Save Settings** to apply theme, color and font edits.

On desktop, scroll bars follow your system setting. With macOS **Show scroll
bars** set to **Automatically** (with a trackpad) or **When scrolling**, or
Windows 11 with **Always show scrollbars** off, they float over the content and
appear while you hover a view or scroll. Otherwise they stay visible. Changes
apply when you return to Logistics.

Under **Workspaces & menus**, **Show sidebar on launch** controls
the next workspace you open. The Home shortcut opens this category directly.
Choose **Open full hub with sidebar** to restore
the rail from a focused workspace. On macOS, you can also choose where menus
appear. **Show Legacy** applies only until you quit Logistics.

## Logistics updates

In **Settings → Updates**, turn update checks on or off
and choose **main**, **beta**, or **alpha**. The default checks published main
releases. **Update Logistics** appears on the landing page when a release is
available. It runs the normal close and save flow before restarting. Local
changes or file collisions can stop the update. Git checkouts need clean
tracked files and initialized submodules. Older extracted releases may need
a fresh extraction.

## Editing in the application

Use **Settings → Advanced** for **Paths and exclusions**, **Folder safety**
and **Launcher**. Select **Save Settings** on each page you change. Launcher
edits apply at the next start. Manage generated rclone configurations from **Settings → Features → rclone**.
Use **About** in Settings to read installed open-source notices offline.

## Configuration layers

| File | What it controls |
| --- | --- |
| [launch_config.ini](../../launch_config.ini?checkout) | Launcher and startup paths |
| [Python/configFile.ini](../../Python/configFile.ini?checkout) | Managed folders, resource paths and exclusions |
| `Python/features/<feature>/config/config.ini` | Defaults for that feature (Blender keeps one `config-<version>.ini` per release there) |
| remoteConfig.ini in a managed folder | Settings for that integration or folder |
| [Python/software_manifest.json](../../Python/software_manifest.json?checkout) | Pinned public software downloads |

Each feature defines how its folder settings apply. See
[Archives](../features/archives/user/user.md) and
[Comics](../features/reading/user/comics.md) for archive passwords.

## Feature INI settings

Edit feature options under the feature's Settings page and choose **Save
Settings**. Invalid values or concurrent changes can block a save. Reopen
the settings after a conflict to see the current file. See the
[typed INI reference](../development/architecture/configuration-and-data.md#typed-ini-settings)
when editing the file directly.

## Managed data paths

**DirectoryStructure** in **Python/configFile.ini** selects the platform
server root and the Local and NetworkMount subfolders. Defaults put local
copies under **~/Server/Local** and mounts under **~/Server/NetworkMount**,
grouped by credential configuration and remote. Update the launcher's
**ensure_user_dir** too if you change which directory it creates.

**Folders** exclusions are comma-separated and case-insensitive. Exact remote
names hide remote entries. Folder suffixes apply to both local and remote
entries. The filters keep files on disk.

## Private resource directories

Software and rclone credentials normally use **Software/** and
**Credentials/rclone/**. Under **Resources**, set **software_path** or
**credentials_path** independently to use another location. Relative paths
start at the checkout root. **blender_addons_path** can point to an optional
read-only library of provided ZIPs.

A saved rclone config uses the ZIP's base name. Use distinct names for
distinct configurations. Keep credentials and passwords in private locations,
outside tracked example INIs.

## Tools and integrations

See [rclone credentials](../features/rclone/user/user.md#set-up-credentials),
[rclone download versions](../features/rclone/user/download-versions.md),
[FUSE mount setup](../features/rclone/user/fuse.md) and
[Text Editor preferences](../features/text_editor/user/preferences.md).

## Destructive folder tools

**Python/maintenance.ini → FolderSafety** controls protection for WEBP and
PYC maintenance. System and application folders are protected by default,
including when a recursive selection contains one. Add paths through
**additional_protected_paths**. A missing policy file blocks these tools.
