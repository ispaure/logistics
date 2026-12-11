"""Kanban boards: Markdown lists and cards that round-trip exactly.

A board is a Markdown note whose frontmatter has ``kanban-plugin``. Level-two
headings are lists, top-level list items are cards, and an optional ``***``
separator introduces the ``## Archive`` list. The ``%% kanban:settings`` footer,
the frontmatter and any text before the first list are kept verbatim. Lists that
an edit does not touch keep their original bytes; touched lists are rendered in
the board's own spacing.
"""

from dataclasses import dataclass, field
from hashlib import sha256
import re

from commonUtils.formats.markdown import parse_properties, split_frontmatter

KANBAN_KEY = "kanban-plugin"
COMPLETE = "**Complete**"
ARCHIVE = "Archive"
MAX_TEXT = 64 * 1024
MAX_TITLE = 512
NEW_KANBAN = (
    "---\nkanban-plugin: board\n---\n\n"
    "## To do\n\n"
    "## In progress\n\n"
    "## Done\n\n" + COMPLETE + "\n\n"
    '%% kanban:settings\n```\n{"kanban-plugin":"board","list-collapse":[false,false,false]}\n```\n%%\n'
).encode("utf-8")

_HEADING = re.compile(r"^##[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_ITEM = re.compile(r"^[-*+][ \t]+(?:\[(.)\][ \t]+)?")
_FENCE = re.compile(r"^(```|~~~)")


def is_kanban(text):
    """Whether Markdown source is a Kanban board."""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text[:65536]).decode("utf-8-sig", "replace")
    if not text.lstrip("﻿").startswith("---"):
        return False
    try:
        value = parse_properties(split_frontmatter(text.lstrip("﻿"))).get(KANBAN_KEY)
    except (ValueError, TypeError):
        return False
    return isinstance(value, str) and bool(value.strip())


def _blank(line):
    return not line.strip()


def _indented(line):
    return line[:1] in (" ", "\t")


@dataclass
class Card:
    raw: str  # item lines through its last content line
    gap: str = ""  # blank lines after the card

    @property
    def lines(self):
        return self.raw.splitlines()

    @property
    def checked(self):
        match = _ITEM.match(self.lines[0])
        return bool(match and match.group(1) and match.group(1) not in " ")

    @property
    def task(self):
        match = _ITEM.match(self.lines[0])
        return bool(match and match.group(1) is not None)

    @property
    def indent(self):
        for line in self.lines[1:]:
            if not _blank(line):
                return line[: len(line) - len(line.lstrip(" \t"))] or "    "
        return "    "

    @property
    def text(self):
        lines = self.lines
        first = lines[0][_ITEM.match(lines[0]).end():]
        rest = lines[1:]
        width = min((len(l) - len(l.lstrip(" \t")) for l in rest if not _blank(l)), default=0)
        return "\n".join([first] + [l[width:] if not _blank(l) else "" for l in rest])

    @classmethod
    def build(cls, text, *, checked=False, task=True, indent="    "):
        text = _clean_text(text)
        lines = text.split("\n")
        marker = ("- [x] " if checked else "- [ ] ") if task else "- "
        body = [marker + lines[0]] + [indent + line if line.strip() else "" for line in lines[1:]]
        return cls("\n".join(body) + "\n")

    def edited(self, text):
        return Card.build(text, checked=self.checked, task=self.task, indent=self.indent)

    def with_checked(self, checked):
        first = self.lines[0]
        match = _ITEM.match(first)
        if not match.group(1):
            return Card.build(self.text, checked=checked, task=True, indent=self.indent)
        start, end = match.span(1)
        return Card(first[:start] + ("x" if checked else " ") + first[end:] + self.raw[len(first):], self.gap)


@dataclass
class Lane:
    heading: str  # the "## Title" line, newline included
    intro: str = ""  # lines between the heading and the first card
    cards: list = field(default_factory=list)
    tail: str = ""  # trailing blank lines of an empty list (cards carry their own gaps)
    prefix: str = ""  # the archive's "***" separator lines
    archive: bool = False
    modified: bool = False

    @property
    def title(self):
        match = _HEADING.match(self.heading.rstrip("\n"))
        return match.group(1) if match else self.heading.strip()

    @property
    def complete(self):
        return any(line.strip() == COMPLETE for line in self.intro.splitlines())

    @property
    def intro_lines(self):
        return [line for line in self.intro.splitlines() if line.strip()]

    @property
    def trailing(self):
        """The blank lines that end this list in its source."""
        if self.cards:
            return self.cards[-1].gap
        return self.tail

    def raw(self):
        return self.prefix + self.heading + self.intro + "".join(c.raw + c.gap for c in self.cards) + self.tail

    def render(self, separator, trailing):
        """Canonical text in the board's spacing for a list an edit touched."""
        out = self.prefix + self.heading + "\n"
        intro = self.intro_lines
        if intro:
            out += "\n".join(intro) + "\n"
            if self.cards and separator:
                out += separator
        for i, card in enumerate(self.cards):
            out += card.raw if card.raw.endswith("\n") else card.raw + "\n"
            if i < len(self.cards) - 1:
                out += separator
        if self.cards or intro:
            out += trailing
        else:
            out += trailing[1:] if trailing.startswith("\n") else trailing
        return out


class Board:
    def __init__(self, source):
        if len(source) > 16 * 1024 * 1024:
            raise ValueError("This board is too large to edit.")
        self.newline = "\r\n" if "\r\n" in source else "\n"
        text = source.replace("\r\n", "\n")
        self.bom = "﻿" if text.startswith("﻿") else ""
        text = text[len(self.bom):]
        self.frontmatter = ""
        if text.startswith("---"):
            try:
                self.frontmatter = split_frontmatter(text).prefix or ""
            except (ValueError, TypeError, AttributeError):
                self.frontmatter = ""
        body = text[len(self.frontmatter):]
        self.final_newline = body.endswith("\n") or not body
        lines = body.splitlines(keepends=True)
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        footer_at = self._footer_index(lines)
        self.footer = "".join(lines[footer_at:])
        lines = lines[:footer_at]
        starts = self._list_starts(lines)
        self.preamble = "".join(lines[: starts[0][0]] if starts else lines)
        self.lanes, self.archive = [], None
        for n, (start, prefix_at) in enumerate(starts):
            end = starts[n + 1][1] if n + 1 < len(starts) else len(lines)
            lane = self._lane(lines[prefix_at:end], start - prefix_at)
            if lane.archive:
                self.archive = lane
            else:
                self.lanes.append(lane)
        self.separator = self._separator()

    @staticmethod
    def _footer_index(lines):
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].startswith("%% kanban:settings"):
                return i
        return len(lines)

    @staticmethod
    def _list_starts(lines):
        """(heading index, block start index): the archive block starts at its separator."""
        starts, fenced = [], False
        for i, line in enumerate(lines):
            if _FENCE.match(line):
                fenced = not fenced
            if fenced or not _HEADING.match(line.rstrip("\n")):
                continue
            prefix_at = i
            title = _HEADING.match(line.rstrip("\n")).group(1)
            if title == ARCHIVE:
                j = i - 1
                while j >= 0 and _blank(lines[j]):
                    j -= 1
                if j >= 0 and lines[j].strip() == "***" and (not starts or j > starts[-1][0]):
                    prefix_at = j
            starts.append((i, prefix_at))
        return starts

    @staticmethod
    def _lane(block, offset):
        prefix = "".join(block[:offset])
        heading = block[offset]
        lane = Lane(heading=heading, prefix=prefix, archive=bool(prefix))
        body = block[offset + 1:]
        i = 0
        while i < len(body) and not _ITEM.match(body[i]):
            i += 1
        if i == len(body):
            content = len(body)
            while content and _blank(body[content - 1]):
                content -= 1
            lane.intro, lane.tail = "".join(body[:content]), "".join(body[content:])
            return lane
        lane.intro = "".join(body[:i])
        while i < len(body):
            start, i = i, i + 1
            while i < len(body):
                line = body[i]
                if _ITEM.match(line):
                    break
                if _blank(line):
                    j = i
                    while j < len(body) and _blank(body[j]):
                        j += 1
                    if j < len(body) and (_indented(body[j]) or not _ITEM.match(body[j])):
                        i = j + 1
                        continue
                    break
                i += 1
            gap_start = i
            while gap_start > start + 1 and _blank(body[gap_start - 1]):
                gap_start -= 1
            gap_end = i
            while gap_end < len(body) and _blank(body[gap_end]):
                gap_end += 1
            lane.cards.append(Card("".join(body[start:gap_start]), "".join(body[gap_start:gap_end])))
            i = gap_end
        return lane

    def _separator(self):
        counts = {}
        for lane in self.lanes + ([self.archive] if self.archive else []):
            for card in lane.cards[:-1]:
                counts[card.gap] = counts.get(card.gap, 0) + 1
        return max(counts, key=counts.get) if counts else ""

    # Rendering -------------------------------------------------------------

    def source(self):
        lanes = self.lanes + ([self.archive] if self.archive else [])
        out = self.preamble
        for i, lane in enumerate(lanes):
            follows = i < len(lanes) - 1 or bool(self.footer)
            if lane.modified:
                piece = lane.render(self.separator, lane.trailing or ("\n" if follows else ""))
            else:
                piece = lane.raw()
                # A new or rewritten neighbour needs a blank line before it.
                if i < len(lanes) - 1 and lanes[i + 1].modified and not piece.endswith("\n\n"):
                    piece += "\n"
            out += piece
        text = out + self.footer
        if not self.final_newline and text.endswith("\n"):
            text = text[:-1]
        text = self.bom + self.frontmatter + text
        return text.replace("\n", self.newline) if self.newline != "\n" else text

    # Model -----------------------------------------------------------------

    def model(self):
        def lane_model(lane, index):
            return {
                "index": index,
                "title": lane.title,
                "complete": lane.complete,
                "cards": [{"text": c.text, "checked": c.checked, "task": c.task} for c in lane.cards],
            }

        return {
            "preamble": self.preamble.strip(),
            "lanes": [lane_model(lane, i) for i, lane in enumerate(self.lanes)],
            "archive": lane_model(self.archive, -1) if self.archive else None,
        }

    # Edits -----------------------------------------------------------------

    def lane(self, index):
        if index == -1 and self.archive is not None:
            return self.archive
        if type(index) is not int or not 0 <= index < len(self.lanes):
            raise ValueError("This list no longer exists. Refresh the board.")
        return self.lanes[index]

    def card(self, lane, index):
        lane = self.lane(lane)
        if type(index) is not int or not 0 <= index < len(lane.cards):
            raise ValueError("This card no longer exists. Refresh the board.")
        return lane, lane.cards[index]

    def _touch(self, *lanes):
        for lane in lanes:
            lane.modified = True

    def add_card(self, lane_index, text, *, top=False):
        lane = self.lane(lane_index)
        card = Card.build(text, checked=lane.complete)
        lane.cards.insert(0 if top else len(lane.cards), card)
        self._touch(lane)

    def edit_card(self, lane_index, index, text, target_index=None):
        lane, card = self.card(lane_index, index)
        lane.cards[index] = card.edited(text)
        self._touch(lane)
        if target_index is not None and target_index != lane_index:
            self.move_card(lane_index, index, target_index, len(self.lane(target_index).cards))

    def check_card(self, lane_index, index, checked):
        lane, card = self.card(lane_index, index)
        lane.cards[index] = card.with_checked(bool(checked))
        self._touch(lane)

    def move_card(self, lane_index, index, target_index, position):
        lane, card = self.card(lane_index, index)
        target = self.lane(target_index)
        if type(position) is not int or position < 0:
            raise ValueError("Choose where to place the card.")
        lane.cards.pop(index)
        position = min(position, len(target.cards))
        if target is not lane and card.task and target.complete != lane.complete:
            card = card.with_checked(target.complete)
        target.cards.insert(position, card)
        self._touch(lane, target)

    def delete_card(self, lane_index, index):
        lane, _ = self.card(lane_index, index)
        lane.cards.pop(index)
        self._touch(lane)

    def archive_card(self, lane_index, index):
        lane, card = self.card(lane_index, index)
        if lane.archive:
            raise ValueError("This card is already archived.")
        if self.archive is None:
            self.archive = Lane(heading="## " + ARCHIVE + "\n", prefix="***\n\n", archive=True)
        lane.cards.pop(index)
        self.archive.cards.append(card)
        self._touch(lane, self.archive)

    def restore_card(self, index, target_index):
        if self.archive is None:
            raise ValueError("This board has no archive.")
        self.move_card(-1, index, target_index, len(self.lane(target_index).cards))

    def add_lane(self, title):
        lane = Lane(heading="## " + _clean_title(title) + "\n", modified=True)
        self.lanes.append(lane)

    def rename_lane(self, index, title):
        lane = self.lane(index)
        if lane.archive:
            raise ValueError("The archive cannot be renamed.")
        lane.heading = "## " + _clean_title(title) + "\n"
        self._touch(lane)

    def set_complete(self, index, complete):
        lane = self.lane(index)
        lines = [line for line in lane.intro_lines if line.strip() != COMPLETE]
        if complete:
            lines.append(COMPLETE)
        # The marker only affects cards moved in or out later.
        lane.intro = "\n".join(lines) + "\n" if lines else ""
        self._touch(lane)

    def move_lane(self, index, position):
        lane = self.lane(index)
        if lane.archive or type(position) is not int or not 0 <= position < len(self.lanes):
            raise ValueError("Choose where to place the list.")
        self.lanes.pop(index)
        self.lanes.insert(position, lane)
        self._touch(*self.lanes)

    def delete_lane(self, index):
        lane = self.lane(index)
        if lane.archive:
            self.archive = None
        else:
            self.lanes.pop(index)


def _clean_text(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ValueError("Card text exceeds the editing limit.")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    lines = [line.rstrip() for line in text.split("\n")]
    if not lines[0].strip():
        raise ValueError("Enter the card text.")
    lines[0] = lines[0].strip()
    return "\n".join(lines)


def _clean_title(title):
    if not isinstance(title, str):
        raise ValueError("Enter a list name.")
    title = " ".join(title.split())
    if not title or len(title) > MAX_TITLE:
        raise ValueError("Enter a list name.")
    return title


def stamp(text):
    return sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:24]


EDITS = {
    "addCard": lambda b, a: b.add_card(a.get("lane"), a.get("text"), top=a.get("top") is True),
    "editCard": lambda b, a: b.edit_card(a.get("lane"), a.get("card"), a.get("text"), a.get("toLane")),
    "checkCard": lambda b, a: b.check_card(a.get("lane"), a.get("card"), a.get("checked") is True),
    "moveCard": lambda b, a: b.move_card(a.get("lane"), a.get("card"), a.get("toLane"), a.get("position")),
    "deleteCard": lambda b, a: b.delete_card(a.get("lane"), a.get("card")),
    "archiveCard": lambda b, a: b.archive_card(a.get("lane"), a.get("card")),
    "restoreCard": lambda b, a: b.restore_card(a.get("card"), a.get("toLane")),
    "addLane": lambda b, a: b.add_lane(a.get("title")),
    "renameLane": lambda b, a: b.rename_lane(a.get("lane"), a.get("title")),
    "completeLane": lambda b, a: b.set_complete(a.get("lane"), a.get("complete") is True),
    "moveLane": lambda b, a: b.move_lane(a.get("lane"), a.get("position")),
    "deleteLane": lambda b, a: b.delete_lane(a.get("lane")),
}


def edit(source, action, args):
    """Apply one board command to Markdown source and return the new source."""
    if action not in EDITS:
        raise ValueError("Unknown board command.")
    board = Board(source)
    EDITS[action](board, args)
    return board.source()
