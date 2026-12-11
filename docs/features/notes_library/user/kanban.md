# Kanban boards

Notes Library shows Kanban notes as boards instead of plain text. A board is a Markdown note with `kanban-plugin: board` (or `basic`) in its frontmatter. Each `## Heading` is a list, and each top-level `- [ ]` item under it is a card. Indented lines under an item belong to that card. To start a new board, choose **New Document → Kanban**. It creates a `.md` file with **To do**, **In progress** and **Done** lists.

## Cards

- To add a card, choose **+ Add card** at the bottom of a list. The first line is the card title. Indented `- ` lines become details. Check **Add to the top of the list** to insert it first. Ctrl+Enter or ⌘+Enter saves.
- Select a card to edit its Markdown. Choose another **List** to edit and move it in one step. Choose **Archive** to keep it out of the board, or **Delete** and then **Confirm delete** to remove it.
- The checkbox marks a card done and saves at once.
- Long cards show their first lines. **Show more** expands them.
- Card titles and details show links, `[[wikilinks]]`, **bold**, *italic*, `code`, ==highlights==, #tags and `@{dates}`. Selecting a wikilink opens the note through the library's usual link resolver. Web links open in the system browser.
- **Filter cards** hides cards whose text does not match. On narrow screens, tap **Filter** to show the box.

## Move cards

On desktop, drag a card with the mouse, including by its title link. A dashed slot shows where it will land, and the board scrolls when you reach an edge. Press Esc to cancel. With a card selected, Alt+↑ and Alt+↓ reorder it, and Alt+← and Alt+→ move it to the neighboring list. A vertical mouse wheel over list headers or empty board space scrolls sideways.

On a phone or tablet, a swipe still scrolls the board. Press and hold a card until it lifts, then drag it with your finger. Release it over the slot to place it. Each list scrolls on its own, and the board snaps to lists on narrow screens.

The edit dialog's **List** field moves a card without dragging.

To reorder lists, drag a list by its header, or press and hold the header on a touch screen.

**Undo** in the toolbar, or Ctrl+Z / ⌘+Z, reverses your latest changes to this board, one at a time, while it stays open.

## Lists

Each list's **⋯** menu offers **Add card**, **Rename**, **Move left**, **Move right** and **Delete list**. Choose **Add list** in the toolbar, or in the **⋯** board menu on narrow screens, to add one at the end.

**Mark cards done here** adds a `**Complete**` marker line under the list heading. Cards moved into that list are checked, and cards moved out are unchecked. Cards already in the list keep their state. A ✓ next to the title identifies these lists.

## Archive and Markdown

Archived cards go to an `## Archive` section after a `***` separator. The board menu's **Show archive** displays them as an extra list. Select an archived card to **Restore** it into a list.

Choose **Edit board Markdown** in the board menu to edit the whole file, including text before the first list. That text also appears above the board. The `%% kanban:settings` block and the frontmatter are kept as written. Lists you do not change keep their exact text.

## Edits from other apps

Every change saves the file immediately. The board also reloads the file when you return to it after a few seconds away. If another app changed only other lists, your change still applies to the newer file. If it changed a list your change touches, the change is not applied; the board reloads, and you can repeat it. Undo also stops at a change made elsewhere. **Refresh** in the board menu reloads the file at any time. Read-only libraries show the board without editing controls.

Board settings in the `%% kanban:settings` block, such as list widths, remain in the file. Notes Library does not apply them.
