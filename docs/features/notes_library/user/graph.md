# Library graph

1. On desktop, choose **Library graph** at the bottom of the Notes sidebar.
   On mobile, open **Files** and choose the graph icon.
2. Drag to pan. Pinch, scroll or use **+** and **−** to zoom. Choose **Fit**
   to see all visible nodes. Labels appear as you zoom in.
3. Select a node to highlight its connections, then choose **Open file**.
   On mobile, use the graph's **Back** button to return to Notes.

With keyboard focus on the graph, use the arrow keys to pan, hold **Shift**
to move farther, press **Home** to fit, and press **Enter** to open the
selection.

The graph connects files through wikilinks, Markdown links and embeds in
the note body or YAML properties. Repeated links from one file to the same
destination share a line. Enable **Link arrows** to see the direction.

**Nodes** gives you a searchable, paged list of the visible points. Select one to reveal its path and opening action. Expand **Selected node’s connections** to browse up to 24 neighbors. This list also works with a screen reader or when the device cannot draw the GPU plot.

## Filter files and connections

Use **Filter graph** to narrow the files. These examples use the search syntax documented by Obsidian. [Official search syntax](https://obsidian.md/help/plugins/search)

| Filter | What it shows |
| --- | --- |
| `path:"Field notes" -file:Draft` | Files in matching paths whose filename omits “Draft” |
| `tag:#field` | Notes tagged `#field` or a nested tag such as `#field/birds` |
| `(content:"spring survey" OR [status:active])` | Files containing the phrase or carrying the matching property value |
| `task-todo:(photograph nest)` | Notes with both terms in the same unchecked task |
| `section:(robin thrush)` | Notes with both terms between the same pair of Markdown headings |
| `[rating:>=3] -[archived]` | Notes with a qualifying numeric rating and no archived property |

Spaces combine terms. Use uppercase `OR` for alternatives, `-` to exclude a term and parentheses to group terms. Wrap phrases in double quotes and regular expressions in slashes. Use `match-case:` or `ignore-case:` to change matching within an expression. Other scopes include `line:`, `block:`, `task:` and `task-done:`. Property searches use Notes Library’s parsed frontmatter values. Filename and path searches also work on attachments. Their contents stay unopened.

Under **Settings → Filters**, enable **Tags** for tag nodes and **Attachments** for other files. **Existing files only** hides missing link destinations. **Orphans** shows files with no displayed connections around the linked clusters. **Local graph** centers the scope on the note that was open when you entered the graph. **Link depth** follows incoming and outgoing connections for one to eight hops.

The graph respects the vault’s excluded-file patterns. Add temporary
exclusions under **Excluded paths**, one vault-relative path, wildcard or
`/regular expression/` per line. Use **Refresh library** to pick up outside edits. [Obsidian graph settings](https://obsidian.md/help/plugins/graph)

While the graph opens or refreshes, the status below **Filter graph** shows the current step and the number of files, links and tags found so far. The counts at the bottom show the nodes and links visible with your current filters.

## Color and layout

Under **Color groups**, add a search and choose its color. The first matching group wins. **Display** controls arrows, zoom-dependent labels, node size and line thickness. **Pause layout** holds the positions while you pan and zoom. **Play creation history** shows files in creation order when the provider supplies dates.

Under **Forces**, adjust how strongly nodes move toward the center, push apart or follow their links, and choose their preferred link distance. **Reset settings** restores the initial filters, styles and forces. Leaving the graph discards its settings and search text.
