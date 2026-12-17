# Neural view

1. In **Files**, choose the Neural view icon to the right of the folder toggle.
   The Neural view opens in place of the current document. Other split groups on
   desktop stay as they are.

   The Neural view is a page in your note history, like any document. Its header
   shows **Neural view** with the usual **Back** and **Forward** buttons.
   On desktop, the Neural view filter, **Nodes** and **Settings** sit on the
   right. On mobile, **Nodes** and **Settings** sit at the end of **Filter Neural view**.
2. Drag empty space, drag with the right or middle mouse button, or scroll
   with two fingers on a trackpad to pan. Pinch, turn a mouse wheel or use
   **+** and **−** to zoom. Choose **Fit** to see all visible nodes. Labels
   appear as you zoom in. On desktop, **−**, **+** and **Fit** sit at the right of
   the status line at the bottom of the window, as in boards and notebooks.
3. Drag a node to move it. Its linked notes follow closely, notes linked
   to those follow loosely, and the rest of its cluster drifts along. The
   cluster stays where you leave it. On a touch screen, hold a node still for half a second, then
   drag it. A quick swipe still pans.
4. Select a node to highlight its connections, then choose **Open file** beside
   the filename at the bottom of the Neural view.
   The file opens in place of the Neural view, and **Back** returns to the Neural view.

With keyboard focus on the Neural view, use the arrow keys to pan, hold **Shift**
to move farther, press **Home** to fit, and press **Enter** to open the
selection.

The Neural view connects files through wikilinks, Markdown links and embeds in
the note body or YAML properties. Repeated links from one file to the same
destination share a line. Enable **Link arrows** to see the direction.

The Neural view remembers each library between sessions. When you reopen it, the
points start where they settled last time and only notes changed since then
are read again, so a large library appears in its previous arrangement much
sooner. This memory is kept in the app's own private storage, not in the
library folder. Encrypted and other protected libraries are always read
fresh.

**Nodes** gives you a searchable, paged list of the visible points. Select one to reveal its path and opening action. Expand **Selected node’s connections** to browse up to 24 neighbors. This list also works with a screen reader or when the device cannot draw the GPU plot.

## Filter files and connections

Use **Filter Neural view** to narrow the files with search expressions such as these.

| Filter | What it shows |
| --- | --- |
| `path:"Field notes" -file:Draft` | Files in matching paths whose filename omits “Draft” |
| `tag:#field` | Notes tagged `#field` or a nested tag such as `#field/birds` |
| `(content:"spring survey" OR [status:active])` | Files containing the phrase or carrying the matching property value |
| `task-todo:(photograph nest)` | Notes with both terms in the same unchecked task |
| `section:(robin thrush)` | Notes with both terms between the same pair of Markdown headings |
| `[rating:>=3] -[archived]` | Notes with a qualifying numeric rating and no archived property |

Spaces combine terms. Use uppercase `OR` for alternatives, `-` to exclude a term and parentheses to group terms. Wrap phrases in double quotes and regular expressions in slashes. Use `match-case:` or `ignore-case:` to change matching within an expression. Other scopes include `line:`, `block:`, `task:` and `task-done:`. Property searches use Notes Library’s parsed frontmatter values. Filename and path searches also work on attachments. Their contents stay unopened.

Under **Settings → Filters**, enable **Tags** for tag nodes and **Attachments** for other files. **Existing files only** hides missing link destinations. **Orphans** shows files with no displayed connections around the linked clusters. **Local view** centers the scope on the note that was open when you entered the Neural view. **Link depth** follows incoming and outgoing connections for one to eight hops.

The Neural view respects the vault’s excluded-file patterns. Add temporary
exclusions under **Excluded paths**, one vault-relative path, wildcard or
`/regular expression/` per line. Use **Refresh library** to pick up outside edits.

While the Neural view opens or refreshes, its status shows the current step and the number of files, links and tags found so far. On mobile the status sits below **Filter Neural view**; on desktop it sits at the left of the status line at the bottom of the window. Afterwards that place shows the nodes and links visible with your current filters.

## Color and layout

Under **Color groups**, add a search and choose its color. The first matching group wins. **Display** controls arrows, zoom-dependent labels, node size and line thickness. **Pause layout** holds the positions while you pan and zoom. When the Neural view opens, the layout eases to a stop over a few seconds and the view then glides to fit it, unless you have already panned or zoomed. **Play creation history** shows files in creation order when the provider supplies dates.

Under **Forces**, adjust how strongly nodes move toward the center, push apart or follow their links, and choose their preferred link distance. **Reset settings** restores the initial filters, styles and forces. Leaving the Neural view discards its settings and search text.
