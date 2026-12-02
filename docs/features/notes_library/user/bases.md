# Tables and properties in a base

Open a `.base` file in Notes Library, or choose **New Document → Base**. The view picker opens the first named view. Each row represents a file in the admitted library. Select its filename to open that file in the usual Notes pane. Use **Refresh** under **View settings** to include changes made outside Logistics.

## Sort, filter and choose columns

- Select a column header to sort ascending. Select it again to reverse direction. The arrow and number in each sorted header show its direction and priority.
- Open **View settings → Sort rows** to add secondary keys, change direction, move keys up or down, or remove them. Sorting applies to the selected view.
- Open **Filters**, choose **This view** or **All views**, select a property, condition and value, then save. Both scopes apply to the displayed rows. **Edit filter expressions** accepts a single expression or YAML groups containing `and`, `or` and `not`. Clear a scope's expression to remove its filter.
- Under **View settings → Columns**, hide a property, show another or move a column with the arrow buttons. Existing display names and column widths appear in the table.
- **New view** creates another named table. **Rename view** changes the selected view's name. Switching views and paging through results leave the file as saved.

A file can appear in several views. Editing **Sort rows**, **Filters**, **Columns** or **Base YAML** saves the view configuration to the base. Selecting an editable cell opens a separate form for the underlying Markdown property. Use **Text** for literal text or choose the typed option for numbers, checkboxes, ISO dates or simple lists. **Remove this property** deletes the field from that note. File metadata, calculated cells and complex YAML are read-only.

A save checks the source revision. If another app or pane has changed the file, your edit stays open with an error. Cancel the edit and use **Refresh** to load the current version before reapplying your change.

## Keyboard and touch

Use **Tab** to reach the view picker, settings or a cell. Within a table use the arrow keys to move between cells, **Home** or **End** to move across a row, and **Enter** on a button to activate it. In an edit form, **Ctrl+S** or **Cmd+S** saves and **Escape** cancels. On a phone, swipe within the table to reach more columns. The view picker and settings stay above the table.

## Compatibility

The table evaluates note properties, file metadata and a bounded subset of formula functions. Common examples include folder checks, path prefixes, comparisons, link membership, numeric arithmetic and conditional values. Dates can be sorted or compared. Duration arithmetic, date formatting and higher-order list functions report a diagnostic. Folder, tag and link queries use the Notes Library index. In a Canvas file card, `this.file.folder` identifies the embedding Canvas folder. A standalone base uses its own folder. [Bases syntax](https://obsidian.md/help/bases/syntax) · [Official functions](https://obsidian.md/help/bases/functions)

A view can group rows by one property, set the group direction, specify a manual order for populated groups and limit the results. List and card layouts show property values. Cover images, column summaries, empty group headings and layout-specific styling have limited presentation in Logistics. Map, Kanban and community layouts open as tables. Unsupported filter expressions report a diagnostic. **Edit base YAML** exposes the configuration and retains other fields when you edit a supported setting. YAML aliases require source repair before structured editing. [Official views](https://obsidian.md/help/bases/views)
