"""Better Canvas boards (.bettercanvas): the zip package around a JSON Canvas board.

``package.py`` reads and writes the archive and keeps an open board's members;
``members.py`` is the only place that rewrites a package on disk, one change at a
time, so a board window and an attachment edited elsewhere never overwrite each
other; ``sub_boards.py`` handles boards inside boards and ``embedded_notebooks.py``
edits notebooks stored in a board. The editor page itself is shared with plain
``.canvas`` files and lives in ``canvas/``.
"""
