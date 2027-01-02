# Mobile settings

| I want to… | Go to |
| --- | --- |
| Change text size or contrast | [Appearance](#appearance-and-e-ink-status) |
| Show or hide a tool, or change its settings | [Features](#features) |
| Choose what reopens at launch | [Document restoration](#document-restoration) |
| Understand capture and clipboard controls | [Screen privacy](#screen-privacy-and-platform-limits), [clipboard](#clipboard-in-protected-sessions) |
| Change storage or remove data | [File storage](#file-storage), [reset and cleanup](#reset-and-cleanup) |
| Read Help offline | [Mobile documentation](#mobile-documentation) |
| Add cloud remotes, network shares or tablets | [Connections](#connections) |

## Categories and adaptive layout

Settings lists general categories first (**App**, **Appearance**, **Read
aloud**, **Workspaces**, **Privacy & Security**), then **Features**, then
**Connections**, **Help** and **About**. **Reset**, in red, is always last.
Desktop Settings uses the same order.

Tap a category to open its options. Use **Back** to return to the list on a
phone, or choose another category from the sidebar on a wide window.
Preferences save as you change them. **↶** beside a value appears only once you
have chosen that value yourself, even if it matches the default; tap it to go
back to the default. While a value follows its default, the **↶** space stays
empty, so nothing moves. Every setting with a default has one: switches,
choices, numbers and sliders, including text sizes, the reader and magnifier
options, Read aloud, Privacy & Security, rclone and each feature
page. A feature's switch shows **↶** while the feature is off, since on is its
default. On **reMarkable**, **↶** appears beside an address or port you saved,
even one equal to the USB default, and sets it back to the USB value.
**Show Legacy** has none: it lasts only until the app
closes. Lists you build yourself (trusted Wi-Fi networks, approved audio
outputs) and LM Chat's settings, which save with **Save settings**, have no **↶**.

## Appearance and E Ink status

With **Simulate E Ink** on, use **Texture** for the strength of the paper grain
and **Paper tone** to make the background lighter or darker. The controls work
independently in light and dark appearance.

**Follow skin** uses original media colors in the standard skin and softens
thumbnails, images and pages in High Contrast. Use **Media appearance** to
select Original, Softened or Grayscale for each role. Inline video supports
these controls. Source files and exports keep their colors.

Use **Settings → Appearance → Accent color** to preview Hue and Saturation.
Release the slider to save, or tap **↶** beside **Accent color** to return
both to the default blue.
Turn off **Seasonal snow** to hide the animation. Snow pauses while reading
and editing. It also follows **Reduce Motion** on iPhone and iPad and stops
when Android's system animation duration scale is off.

### Interface size on phones and tablets

Use Android's system **Display size** for the interface and **Font size** for
text. On BOOX, adjust the device's per-app DPI setting and reopen Logistics.
Document font size is separate: **Appearance → Markdown** and **Appearance →
Text** while Text Editor or Notes Library is on, and **Features → Books &
Comics → EPUB books** for books.

### Contrast

Enable **Appearance → High Contrast** for stronger outlines and inverted
selection states in system light or dark mode. iOS keeps rounded, flat controls.
Android uses squarer corners. **Simulate E Ink** gives the page, sections and
reader backgrounds the same paper tone with fine grain. The media treatment
also applies to notebook pages, images, PDFs and board previews.

**Simulate refresh** gives changed marks a short, stepped redraw.
**Simulate ghosting** leaves a faint trace of outgoing marks that fades over
about 20 seconds or clears with the next captured change. Both are optional
and respect reduced motion. Page turns and input respond immediately.

## Features

**Settings → Features** lists every tool. A tool that is off shows **· Off**
after its name. Tap a tool to open its page: its switch is at the top and its
settings follow while it is on. All supported features start on.

Turning a feature off hides its launchers, settings and recent documents.
Files, conversations and preferences stay on the device. Close that feature's
documents in every window and finish its active work before turning it off.
**Enable all features** turns every feature back on. Built-in Help stays
available.

### Sub-features

Some feature pages list **Sub-features**: parts with their own switch, such as
**Obsidian compatibility** on the **Notes Library** page. Each starts on unless
its guide says otherwise. Turning one off removes only what it adds, and the
feature keeps working; turning the feature off turns its sub-features off too.
**↶** beside a sub-feature appears while you have stored your own choice and
returns it to the default. The same parts have the same switches on desktop.

| Feature page | Settings |
| --- | --- |
| **Notes Library** | Where notes found by search open |
| **Notebooks** | **Muted Paper Pro colors** |
| **Reading** | **EPUB books** (font, size, spacing, width, margins, theme), **Comics & PDFs** magnifier zoom, **Outer display** cover on iPhone Duo |
| **Video Player** | **Native AirPlay video** on iPhone and iPad |
| **LM Chat** | **Server & generation settings** |
| **rclone** | A pointer to **Connections** |

### Comic and PDF magnifier

Use **Features → Reading → Comic & PDF magnifier zoom** or the magnifier's
**−** and **+**. Both save the same setting, from
150% to 300% in 25-percentage-point steps, with 200% as the default.

### Video

On iPhone and iPad, turn on **Features → Video Player → Native AirPlay video**
before opening a compatible local video. See [watching on a
TV](../../features/video/user_mobile/controls.md#watching-on-a-tv-with-iphone-or-ipad).

## Document restoration

Choose **On restart** under **Settings → App**.

- **Start at Home** closes saved documents and shows Home.
- **Reopen last document** opens the document you were using and closes the
  other saved documents: text, Markdown, notes and boards in a Notes Library,
  books, comics, PDFs and notebooks. This is the default.
- **Start at Home, keep documents open** keeps restorable sessions marked
  **Open** in **Documents → Recent**. Recent can also reopen files whose
  readers only stay open for the current app session.

The line under the choice describes the selected option.

Saved files stay where they are. Recoverable unsaved drafts stay in
**Documents → Recent** with every option. See [recovering a
draft](../documents/workflows.md#recover-a-draft) if a file has changed or
its source is unavailable.

## Screen privacy and platform limits

Protected sessions lock when interrupted or sent to the background. Android
secure windows block ordinary screenshots and nonsecure capture. iOS shields
protected content during app-switcher and background transitions and detected
screen recording or mirroring. iOS still allows screenshots of visible
content. Session-only credentials do not turn on a Siri restriction. Where
**Siri → Excluded Apps** is available, system Settings lets you limit app
access for Siri, Search and suggestions. Apple also offers Visual Intelligence
on screenshots, and this setting's effect on that path is unverified.
[iPhone Siri settings](https://support.apple.com/en-euro/guide/iphone/iphc28624b81abc/27/ios/27)
· [iPad Siri settings](https://support.apple.com/guide/ipad/change-siri-settings-ipade5045bb1abc/ipados)
· [Visual Intelligence](https://support.apple.com/en-gb/guide/iphone/iph12eb1545e/ios)

Ordinary local files and readable exports stay readable after
credentials lock. See [resuming a locked session](../../features/rclone/user_mobile/connections.md#resuming-a-locked-session).

## Clipboard in protected sessions

Enable **Privacy & Security → Restrict clipboard in protected sessions** on
Android, iPhone or iPad to block supported Cut, Copy and Paste commands in native
text controls, embedded readers and editors, and Chat. The setting is off by
default. When enabled, it applies to all Logistics windows while any session-only
credentials or retained protected content remain. A resume lock keeps the
restriction active. Clipboard commands return after the last credential and
retained owner are gone. The switch takes effect immediately.

The setting leaves existing clipboard contents in place. System clipboard
history, device sync, other apps, and keyboard clipboard tools that insert
text remain under system control. On iPhone and iPad, WebKit's native link
and image previews have separate actions. Android WebView coverage depends on
the installed WebView's selection command paths. File Browser moves and
Notebooks' internal ink and image actions use their own commands.

## Trusted Wi-Fi session resume

Open **Privacy & Security → Skip session password on trusted Wi-Fi** and add
an exact network name in **Trusted Wi-Fi networks**. **Add current network**
requires precise foreground location access. Use **Add network name** to type
the SSID instead.

Returning from sleep or another app on a listed network can skip the repeat
password prompt for an already-unlocked session-only package. An outstanding
prompt, manual lock or app restart still requires the password. Unavailable
network information keeps the prompt. Duplicate SSIDs are possible, so use
this setting only where that convenience is appropriate.

## File storage

Under **Workspaces → Local**, **On My Phone** or **On My Tablet** holds
ordinary files and incoming shares. **Rclone Copies** holds managed copies.
To browse a USB drive or copy a file to a card, use
[External storage](../folder_hub/folder_hub.md#use-a-connected-drive).
You can leave the collection drive unchanged.

- **iPhone and iPad.** In Apple's Files app, open **On My iPhone/iPad →
  Logisticks**. Ordinary files sit in this folder and managed readable copies
  in **Rclone Copies**. Finder and Apple Devices expose the same files. Keep a
  separate backup because the shared root is excluded from device backup.
  Encrypted copies and credentials stay in private app storage. If migration
  reports a conflict, resolve it before reopening Logistics.
- **Android.** Open **Settings → Workspaces → File storage** to review exact
  paths, change drives or remove old copies. Android 11 and newer can use
  shared-drive folders after granting **All files access**. Android 7–10 use
  app-owned folders, which are removed by uninstall or app data reset.

| Action | What happens |
| --- | --- |
| **Copy and switch** | Verify a copy of all three collections before switching. Original files stay at the old location. Conflicts stop the copy. |
| **Use these files** | Reconnect an existing collection without copying or merging. Check that it is the copy you want, since this does not verify file contents. |
| **Start empty and switch** | Select empty collection folders. The old location and private app data stay in place. |
| **Delete files…** | Permanently remove the displayed collections at an inactive location. The active location is protected. |

Finish transfers and close provider readers before switching. Reopen Logistics
after a successful switch. If a selected card is missing, reinsert it or
restore permission. LocalCrypt still needs its matching credentials.

On Android, open **Other storage options → Check storage usage…** to compare
the selected volume’s reported usage with allocated space in accessible
files and folders. Run the scan with transfers idle. If the scan detects changes,
it omits the difference. The scan reports entries that disappeared, entries
blocked by permissions and storage I/O errors individually. Filesystem metadata
and folders Android hides can contribute to a difference across idle scans.
Open **SD card repair help** for a shortcut to Android storage settings to
safely eject the card. On a Mac, select the card’s volume in Disk Utility and
run First Aid.

## Connections

**Settings → Connections** groups accounts and storage access. On Android
it appears when rclone or Notebooks is on.

- **External Storage** (iPhone and iPad) lists folders you have allowed in
  Files. **Browse external storage** opens the [live drive list](../folder_hub/folder_hub.md#use-a-connected-drive).
  **Forget** removes saved access in Logistics, including when the drive is
  offline. Save edits first. Files on the drive stay in place.
- **rclone** (with rclone): **rclone connections** imports and unlocks
  credential ZIPs. **Parallel folder downloads** copies up to 10 files at once.
- **SMB shares** (with rclone): **SMB connections** lists direct shares and
  lets you browse or remove each one, lock the session and troubleshoot. **Add
  SMB connection…** opens the connection form. See [managing SMB
  connections](../../features/rclone/user_mobile/connections.md#manage-and-remove-smb-connections).
- **reMarkable** (with Notebooks): **Tablets & passwords** holds the tablet
  address, SSH port and one saved root password per verified tablet.
  Workspaces uses these settings to connect without asking. See [setting up
  your tablets](../../features/notebooks/user_mobile/user_mobile.md#set-up-your-tablets).

## Cache and history

Open **Settings → Reset → Cache & history** to see every location, each with a
line saying what it keeps:

- **On this device**: **On My Phone** (or **On My Tablet**), the files shown under
  that Workspaces tab with their subfolders, and each rclone copy kept on the
  device, listed by its folder name.
- **LocalCrypt**: each LocalCrypt connection and session-only connection.
- **Server**: network shares on your computer.
- **Rclone Remotes**: other rclone remotes.

Tap a location to open its page. It lists the location's cache (Neural view
cache, Folder listing cache, Library cache) and reading history (reading
positions, bookmarks, recent files, favourites), with switches and **Delete…**.
Deleting a cache entry never changes your files or libraries, and no password is
needed, even for a locked location.

The main page holds the actions for every location: clearing saved positions,
recent files and favourites, **Delete neural view cache…**, **Delete library
cache…** and **Delete all cache and history…**. A session-only connection's
encrypted recent files are counted and deleted with that connection.

With **Workspaces → Show Legacy** on, legacy connections are listed and **From
earlier versions** appears while encrypted data saved by an earlier version is
not sorted by location yet. Unlocking a connection, or opening Cache & history,
sorts it for every connection that is unlocked now, including session-only ones,
and refreshes the list. The rest is sorted when you next open those documents,
and **Delete unsorted data…** removes it. Going back to the list refreshes its
counts. Files, settings, bookmarks, favourites and credentials are kept unless
you choose them. See [cache and history](../../user/saved-data.md).

## Erase all app data

To reset the entire app, finish active work, close other Logistics windows
and export anything you need. Open **Settings → Reset → Erase all app data…**
and type **ERASE** to confirm. This permanently deletes private app data,
credentials, drafts and app-owned storage. On iOS it also deletes the whole
**On My iPhone/iPad → Logisticks** folder.

Public Android shared-drive collections outside app-owned storage and files on
remote servers remain. Reset removes their saved mappings and credentials.
To reopen retained LocalCrypt files, keep the original credential ZIPs and
passwords. Android closes the app and clears permissions. On iOS, fully close
Logistics from the app switcher and reopen to complete **Erase on next launch…**.
If Keychain access blocks erasure, unlock the device and reopen.

## About

Open **Settings → About** or **Help → About** for the installed version and
source information. **Open-source licenses** supports search and works offline.

## Mobile documentation

Open **Settings → Help → Mobile documentation**. See [Using documentation](../documentation/documentation.md)
for offline browsing and search. On Android,
**Help → More → Android Developer Settings** opens system developer options.

## Speech while locked

Use the speaker in a reader or Help to start read-aloud. Choose a voice in
**Settings → Read aloud → Read-aloud voice**. Load installed voices for offline
options. A missing saved voice falls back to the system offline voice.

Started Markdown and EPUB speech can continue under the lock-screen media
controls. Private readers display **Read aloud** there. Document passages stay
out of media metadata. **Privacy & Security** offers separate, default-off
settings for **Playlist speech while locked** and **Session-only speech while
locked**. Protected speech can finish prepared notes while locked. Unlock to
read the next protected note. Closing the document or replacing credentials
stops its playback.

## Reset and cleanup

Open **Settings → Reset**, the last category, and choose the scope to clear.

- **Cache & history** holds the cache and reader history of every location: it
  clears saved reading/video positions or recent-file lists, for one location or
  all of them. Files are kept. See [cache and history](../../user/saved-data.md)
  and [reader history](../../user/reader-history.md).
- **Cached documents** opens a review of cached copies of imports. Tap a copy to
  delete it on its own. **Delete unneeded cached copies…** removes verified
  duplicates and their import reading records. It keeps originals, unsaved
  drafts, changed copies and copies whose originals cannot be verified.
- Use [Erase all app data](#erase-all-app-data) for the full reset.

## Audio playback

Use **Privacy & Security → Protected audio outputs** to manage approved
Bluetooth devices. See [audio playback](audio-playback.md).
