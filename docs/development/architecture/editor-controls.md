# Editor control placement

Every editor and viewer places its controls by the same rules on desktop (Qt),
iOS and Android, inside the Notes Library and in its own window. Source paths
are relative to `Python/`.

## Kinds of control

| Kind | Examples | Owner |
| --- | --- | --- |
| Document | Close, Save, Share or Export, Save a copy, View/Edit, Formatted/Source, Find, Pages overview, ⋯ | The host. These act like system buttons and look the same in every editor |
| View | Zoom −, level, +, Fit, Jump | The editor. They change how the document is shown, never the document |
| History | Undo, Redo | The editor, next to the tools they undo |
| Tool | Bold, Heading, Insert table, Add card, Brush, Colour, Width, Eraser | The editor |
| Navigation | Back, Forward, Up, breadcrumbs | The host (Notes Library, readers) |

Contextual actions are not a row. Examples are the canvas card bar, brush
sheets and popups. They float beside what they act on.

## Where each kind goes

| Kind | Desktop | iOS | Android | Boox (no native bar) |
| --- | --- | --- | --- | --- |
| Document | Always in the menu bar (`CommandMenus`). Save also shows once on screen, at the end of the topmost row of the document area | Native navigation-bar items: Close leads, Save is the pinned checkmark, then as many document buttons as fit beside the file name, and ⋯ comes last. An upright phone keeps one, wider bars up to three, and the iPhone Duo's vertical side rail shows every one (`document_chrome.trailing_capacity`). ⋯ lists only what the bar leaves out, in sections | Action bar, same order | In-page header row |
| Tool and History | One docked row at the top of the document area, history first | Drawing and board editors (notebook, canvas): the top row, with history after the tools as in the notebook editor. Typing editors (formatted Markdown): a tray at the bottom that rides above the virtual keyboard and stays at the bottom with a hardware keyboard | Same as iOS | Same as iOS |
| View | A footer for Canvas, Better Canvas, PDF and reMarkable documents. Other viewers can use a floating pill | A floating pill at the bottom centre | Same | Same |

Save shows only by the shared rule `services/documents/storage.py:shows_save`.
It is hidden where the library saves documents itself.

## Keyboard shortcuts

An editor or viewer keeps its command bindings in the owning package's
`keymaps.ini`. The `[qt]` section uses Qt key sequences. `@Undo` and similar
names expand to `QKeySequence.StandardKey` bindings, and `|` separates
alternatives. The `[web]` section uses DOM key names. `Mod` accepts either
Control or Command, and `code:` matches a physical key position. The shared
Notebook and Canvas pages load these values before attaching their handlers.
The macOS desktop's `desktop/keymaps.ini` routes physical Control+Z and
Control+Shift+Z through the focused widget's normal Undo or Redo action.

## Notes Library rows

The library stacks up to three rows above a document, the same way on desktop
and mobile:

1. **Title row.** Desktop: the document tabs. Mobile: the Files and Links pane
   buttons, the file name and Close.
2. **Navigation row.**
   - Contents: Back, Forward and Up, then the breadcrumb. On desktop, the
     panel's `document_actions_button` (⋯) and **Links** end this row for each
     document. Markdown keeps its other document buttons on line 3.
   - Desktop ⋯: the editor's File commands, then the Files tree's Rename, Move
     To, Copy To, reveal and Delete for this file (`DocumentPresentation.fill_document_menu`,
     `LibraryPanels.add_entry_actions`). Links stays at the far end
     of the navigation row. While editing Markdown,
     the viewer's properties commands (Add property, Edit YAML) join this ⋯ in
     place of its own "…" button, so the row has one ⋯.
   - Mobile: **Note actions** ends the breadcrumb row. When UIKit draws the
     iPhone Duo's vertical rail, the native ⋯ bubble goes there
     (`header.py:BrowserHeader.native_note_buttons`). Links stays in the title area.
   - Mobile ⋯ sections, in the same order as a document's own ⋯: this document's
     commands, saving, the file's actions, then Browse parent folder and Library
     settings.
   - A document can contribute `Control` entries through `document_actions()`.
     Both hosts use `services/editor_controls.py` to order the menu sections and
     `file_commands/commands.py` for the Notes Library file mutations and labels.
     On mobile, controls in the `saving` group join the host's Save section.
     Embedded RMDOC editors use this menu for their notebook commands.
3. **Document row.** The controls of that document type:
   - Markdown's Edit/View, Contents and Find. Desktop uses the Markdown
     viewer's row for these and its editing controls. Mobile shows Read aloud
     in reading mode, uses Find and replace while editing, and keeps its formatting
     tray at the keyboard. The pending Save checkmark is a system-bar item;
   - a PDF's Find control. Desktop puts page navigation and zoom in its footer;
     mobile puts the PDF page field on this row;
   - a board's tool row (in the page);
   - a Kanban board's or base's header (in the page);
   - the Neural view's filter, Nodes and Settings (desktop `tools_bar`, mobile
     `document_row` in `features/notes_library/browser/mobile/header_layout.py`).

   The Neural view is not a file, so it has no ⋯.

On iOS the library's title and navigation controls are 44pt high. The title
can use the free space beside the system status area. The navigation row starts
as soon as that area is clear. In mobile Notes Library, Find in this page opens
immediately above the Markdown page so the navigation and document commands
keep their positions. Opening a Files or Links drawer keeps the open
document's header mounted behind it. In a wide layout, the Files pane slides in
as the document receives a narrower viewport. Markdown reflows to the new width,
page readers use their active fit mode, and Canvas keeps its horizontal focal
point and zoom. The library's native header rows use the
same `alternate` background as its Files pane. The navigation buttons and
breadcrumb share a height (`_fit_breadcrumb_row`). Each line of the board's tool
row is 44px. Its coarse-pointer buttons are 42px with 1px of padding above and
below. The library's status line (`NoticeLabel`) has no height while it is empty. Toga
Pack still lays out `display: none` widgets, so a row that must collapse needs
a height of 0 or must be removed from its parent.

## Look

- Use the shared document tool row on both standalone and embedded documents.
  It centers the controls in the space the host provides, uses the window
  background, and shares the standard icon size with web editors. The Qt
  adapter is `commonUtils.ui.readers.reader_chrome.document_tool_row`, the Toga
  adapter is `commonUtils.ui.native.presentation.document_tool_row`, and web
  editors use `ec-tools`. Navigation, titles and footers have their own layout.
- Docked rows, trays, and footers omit trim lines and shadows. Short vertical
  dividers can separate groups.
- **Floating pieces carry a surface:** the view pill, option palettes, card bars,
  menus and sheets. They have a surface fill, a 1px control border, a 10px radius
  and a soft shadow.
- Buttons in a docked row show only their pressed and hover states. A row that
  sits on the paper hovers with the palette `--hover`, not the paper colour.
- Keep related tools together. Canvas and reMarkable editors wrap groups as
  needed to fit the available width beside a mobile rail. On desktop, Canvas
  can put less-used card tools into the Add menu.
- BetterCanvas groups card actions into Writing, Files and Links, and Board
  Layout in short mobile viewports. In wider landscape views it fits card actions
  into the width left by the pen controls and Undo/Redo, grouping as needed.
  Tool panels and dialogs use the space beside the system rail.

### Button or icon

Decide each control's look by what it does, not by where its code lives. Most
controls are plain: an icon or word that is a button, with no tile or outline.
Few controls look like buttons, so those that do stand out.

| Look | When | Examples |
| --- | --- | --- |
| Plain icon or word | Any command in lines 1–3, a tool row, a pane toolbar, a panel header or a floating pill; list rows | Back, Forward, Up, ⋯, PDF page arrows, the Files pane's New document, New folder, Collapse and Neural view, canvas tools, Filter, Sort, View settings, Add list, the zoom pill's − + Fit, Neural view node rows |
| Selection fill | A toggle while it is on, or the chosen tool | Edit while editing, an open side pane, the Neural view's Nodes, the kanban Filter while its field is open, the chosen canvas tool |
| Plain accent word | Closing a panel or sheet | The Neural view panels' Done |
| Outlined button | A command that commits or confirms, in a dialog, a settings panel or an inline form; an empty state's actions | Cancel, Unlock PDF, Refresh library, Reset settings, Add color group, Open Document |
| Filled accent button | The one main action of a dialog or step | Save in a dialog, Next, Create here |
| Field outline | Text, number and search inputs | Filter cards, Find a node, the page number box |

- Use an icon when a common glyph says it; otherwise a short word. Do not put a
  word in a tile to make it findable: its place in the row already says it acts.
- A picker that names the current view reads as the title: plain bold text and
  its chevron (the base's view picker).
- A floating group carries one surface (`ec-float`); the controls inside it are
  plain.
- The close button in the iOS title row keeps its round glass surface, as the
  system draws it.
- Web rows get this from `editor_chrome.css`: direct `button` and `summary`
  children of `.ec-row` are plain, `aria-pressed="true"` gives the selection
  fill, and `ec-commit` keeps an outline. A page's own ID rule outranks the
  shared rule, so such a rule drops its outline itself (`#menu summary`). Qt
  uses `setAutoRaise(True)`, as `reader_button` does; a menu button uses
  `plain_menu_button` and a mode picker `plain_picker`. Toga uses
  `presentation.surface(..., background='transparent', outlined=False)`;
  `icon_button` alone starts with a filled tile.

## Document area

Below its rows, every document route has one **document area**: the box the
document type mounts its content in. Declare it with
`services/documents/mobile_views.py:document_area(box)`; the box keeps its
ordinary Box API. The Notes Library article, the source and formatted text
editor, the Markdown preview and the documentation guide each have one.
A new document type mounted in an existing area needs no layout code.

The area owns the display-edge rule, in `mobile/documents/area.py`:

- When the area is the bottom of its route, the route reaches the display
  edge, beneath the iOS Home indicator. Every scrolling surface along that edge
  (the document, and side lists such as a contents pane) gets the covered
  height as a bottom scroll inset. The last line rests above the indicator, and
  text scrolls beneath it.
- A WebView keeps WebKit's own safe-area inset; the area adds only what is left,
  such as a floating bar. Native scrollers and text views get the whole inset.
- An area that ends in a fixed control, or sits above a status line, footer or
  margin, keeps the safe area. Put host rows and status lines **above** the area
  so the document can be the route's bottom.
- Neural view and board pages place their controls from `--edge-*` insets and notebooks
  from their own viewport insets (`mobile/reading/reader_edges.py`). They count as
  edge documents too: `edge_document(view)` answers for all three.
- Side panes that keep their own bottom policy (`_bottom_scrolls`, such as the
  Notes Files drawer and its footer) receive the indicator or system-bar height
  through the route's `_reader_bottom_extension`, which is
  `extend_files_bottom(extension, clearance)` for Notes.
- Paged readers (PDF, EPUB, comics) keep `ReadingFrame` and its page footer, which
  already owns their bottom edge.
- Android applies the same rule through `document_area.android_route`, which
  `appearance.reserve_navigation` calls on every route change and resize.
  `SystemChrome.java` normally gives the app a bottom margin of the system-bar
  height. While the visible route ends in a document area and no bottom
  destination bar is shown, Python calls `SystemChrome.setDocumentBottom(true)`.
  The margin then drops to 0 and the route draws beneath the gesture or
  3-button bar. Every other route keeps the margin, Boox included.
- On Android the covered height comes from `SystemChrome.bottomInset`. It is 0
  while the keyboard is open, because the keyboard already lifts the route. The
  route's own bottom margin drops to 0 while it reaches the edge, and returns
  when it no longer does.
  Native scrollers and text views get the height as bottom padding. A scroll
  container uses `setClipToPadding(false)`, so content scrolls beneath the bar.
  A text view (`EditText` is not a `ViewGroup`) always clips its text above its
  padding, so its background reaches the edge and its text stops above the bar.
  WebViews get a `--document-bottom-inset` CSS variable, because Android System
  WebView reports `env(safe-area-inset-bottom)` as 0 for an app-drawn edge. A
  document-start script sets the variable again after every load or reload.
  The page then adds the variable below its last line: `READING_CSS` for
  Markdown pages, guides and previews, and `EDITOR_CSS` for the formatted
  editor, where it also lifts the formatting row. Pages that do not read the
  variable (boards, kanban, Neural view) keep their fixed height. Neural view and board
  pages still use their `--edge-*` insets.
- commonUtils' Android navigation adapter pads its root only by the software
  keyboard's overlap (`update_keyboard_inset`), never by the navigation bar, so
  a route that reaches the edge is not lifted again.
- On Android phones the documentation guide opens under Settings, with the
  bottom destination bar visible. That bar is the route's bottom, so the guide
  keeps the margin there. Its area reaches the edge where no bottom bar is
  shown: tablets with the rail, or routes that hide the destination tabs.
- `mobile_build/native_tests/tests/logisticsmobile/document_edge_hold.py` holds
  these routes open in the test-mode app (`LOGISTICS_DOCUMENT_EDGE_HOLD=1`). It
  reports their geometry, so a host driver can pair each screenshot with
  measurements under gesture and 3-button navigation.

## Shared helpers

| Helper | Use |
| --- | --- |
| `services/web_assets/editor_chrome.css` through `editor_chrome_css()` | Web editors inline it, like `smooth_zoom_script()`. Classes: `ec-dock` (flat container), `ec-row` (flat top row), `ec-tray` (flat bottom tray), `ec-group`, `ec-divider`, `ec-spacer`, `ec-float` (floating surface) and `ec-view` (bottom-centre pill that honours the `--edge-*` insets). The row classes set only the look; each page keeps its own layout, spacing and show/hide rules |
| `services/editor_controls.py` | Portable declarations: `Control(id, label, kind, run, icon, group, shortcut, primary, menu_only, in_menu, visible, enabled, menu)` and `place(controls, touch=, typing=)`, which returns a `Placement` (leading, trailing, overflow, tools, view, navigation, `tools_at`) |
| `mobile/documents/chrome.py:DocumentChrome` | Turns declared document controls into the view's `_reader_close_button`, `_native_reader_buttons` and one ⋯ `FeatureCommands` menu, feeding `workspace_navigation.sync_reader_toolbar`. It keeps buttons per id and rebuilds the menu only when its entries change. `reader_chrome.reader_buttons` passes the bar's measured room (`bar_room`: width and side rail), so buttons that do not fit move to ⋯. A divider falls in ⋯ wherever a control's `group` changes |
| `services/documents/mobile_views.py:document_area` and `mobile/documents/area.py` | Declare a document type's content box; the shell gives every area the [display-edge rule](#document-area) |
| `ui_toolkit/qt/menus/commands.py:commands_from` | The same declarations as desktop `Command`s, in their kind's menu |
| `ui_toolkit/qt/menus/commands.py:fill_command_menu` | Fills a row's ⋯ menu from `Command`s, grouped by separators |

To add an editor, declare its document actions as `Control`s and hand them
to `DocumentChrome` on mobile and to `commands_from` on desktop. Mark its web
page's docked rows `ec-row`, `ec-dock` or `ec-tray` and its floating pieces `ec-float`,
and drop any fill or border the page gave those rows.

## Editors

Mobile Canvas, Better Canvas, PDF and notebook view controls use `services/web_assets/view_controls.js` for a three-second idle timeout and an opacity transition. Each view decides which gestures reveal its controls.

| Editor | State |
| --- | --- |
| Canvas and `.bettercanvas` | Mobile groups related card commands into anchored menus when direct buttons would overflow and keeps drawing tools and history together when they fit. On iPhone Duo the tint extends behind the vertical system buttons while the controls stay clear. Desktop uses a single row with Add (+) for overflow and shows **Draw** if the drawing tools need a floating bar. A second press on the selected brush opens its options. **Point and pan** returns to the pointer. The mobile view pill is `ec-float ec-view`; Save follows the host document rules |
| Kanban, Bases | Flat headers and pager; the status lines have no trim. Header commands and the pager are plain words; the base's view picker reads as its title. **Deferred:** a base window on its own has only File › Save; it needs a host row to show Save on screen |
| Neural view | The view pill floats at the bottom centre (`ec-float`). Its panels have plain node rows and pager and an accent Done; settings commands keep their outline. Desktop and mobile controls are on the document row, at their own width. On mobile the filter field stays at the top of the page |
| Notebook (`.rmdoc`) | Desktop header and footer are flat; on mobile the tool header is a flat, centred row in every layout (`theme.css`), with plain brush buttons. Lasso and Images open small popups (`toolMenu` in `assets/mobile.js`). A hidden icon button stays hidden (`.icon-button[hidden]`), so Save shows only in the notebook's own window, from the first render. The standalone iOS and Android buttons are declared through `DocumentChrome` (`features/notebooks/documents/mobile/workspace.py:install_notebook_controls`). In a mobile library the title row names the notebook and the page shows no title of its own (`_notebook_title_layout = 'native'`). **Deferred:** restructuring the in-page tool rows, which another change to the notebook toolbar owns. That change also decides the look of Capture and Pages Overview, still outlined in desktop rows |
| Markdown, mobile formatted editor | The bottom formatting tray is flat. It keeps its CSS in `markdown_style.py`, because the DOM tests load that module on its own. **Deferred:** moving the keyboard-following behaviour into a shared script |
| Markdown, desktop viewer | Lives in commonUtils. Its Format menu and document options use `plain_menu_button`, and the Formatted/Source picker uses `plain_picker`. In Notes Library the host mounts its own breadcrumbs row above the viewer's tools. |
| PDF reader | Already flat. Desktop keeps its zoom footer. In the library, its controls row is the document row |
| Text editor, provider Markdown (mobile) | Already flat. **Deferred:** declaring their native buttons through `DocumentChrome`. Their Save, Preview and Find swap with the editor state and the adaptive two-pane layout, so they move together in a later change |
| Notes Library text page | Shares the navigation row's Save; its own row holds only Find, since the breadcrumb names the file |
| Notes Library on iOS | The title and navigation rows stay in the content. Note actions uses the vertical rail when UIKit shows one and ends the breadcrumb row in other layouts |

## Checks

- `Python/features/text_editor/tests/desktop/test_editor_chrome.py` reads each assembled page and fails if a
  docked row gets a fill, trim line or shadow.
- `Python/tests/ui_toolkit/test_editor_controls.py` covers `place()` and `commands_from`.
- `mobile_build/tests/mobile_host/native/test_document_chrome.py` covers the native adapter
  with stand-in buttons and menus.
- `mobile_build/tests/mobile_host/native/test_document_area.py` covers which routes reach the
  display edge and the insets their surfaces receive.
- The Notes Library row placement is covered by `test_notes_library_tabs.py`
  (desktop), `test_notes_library_host.py` and `test_neural_view_mobile.py` (mobile).
