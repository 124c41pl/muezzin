"""Editing one small piece of a YAML profile without wrecking the rest of it.

The web page changes one thing at a time: the calculation method, one speaker
entry, the clip that plays at Fajr. The obvious way to do that is
`yaml.safe_load` then `yaml.dump`, and the obvious way is wrong: a round-trip
keeps the data and throws away every comment in the file, and in a starter
profile the comments *are* the documentation - they are where someone who has
never seen the format learns that `isha_interval` exists.

So these helpers work on the text. They locate the top-level block named in the
request, rewrite that block (or one entry inside it), and hand back a file whose
other lines are byte-for-byte what they were, including the comments and the
blank lines between sections.

The safety net is not here: it is the caller. Anything produced by these
functions goes through `load_profile` before it reaches the file (see
`web.WebPanel.save_config`), so a mistake in this module surfaces as a visible
"that is not valid" reply, never as a profile the daemon refuses to start with.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

import yaml

# A top-level mapping key: `method:` at column zero. Comments and blank lines are
# not keys, which is what keeps a `# events` heading attached to the section below
# it rather than being swallowed by the section above.
_TOP_KEY = re.compile(r"^(?P<key>[A-Za-z_][A-Za-z0-9_-]*):(\s|$)")
# A block-sequence entry, at whatever indent the sequence happens to live at.
_ENTRY = re.compile(r"^(?P<indent>[ \t]*)-(?P<rest>([ \t].*)?)$")


def _split(text):
    return text.split("\n")


def find_block(text, key):
    """The LAST top-level match wins, which is what PyYAML means."""
    lines = _split(text)
    hit = None
    for i, line in enumerate(lines):
        match = _TOP_KEY.match(line)
        if not match or match.group("key").strip("\"'") != key:
            continue
        end = i + 1
        j = i + 1
        while j < len(lines):
            following = lines[j]
            if following[:1] in (" ", "\t") or following.startswith("-"):
                end = j + 1
            elif not following.strip():
                pass
            else:
                break
            j += 1
        hit = (i, end)
    return hit


def block_lines(text: str, key: str) -> list[str] | None:
    """The lines under a top-level key, without the `key:` line itself."""
    found = find_block(text, key)
    if found is None:
        return None
    start, end = found
    return _split(text)[start + 1:end]


def set_block(text, key, new_lines):
    """Keep the comment that sat behind `key:` on the key line."""
    found = find_block(text, key)
    lines = _split(text)
    head = lines[found[0]] if found else f"{key}:"
    tail = _TRAILING.search(head)
    header = f"{key}:" + (tail.group(1).rstrip() if tail else "")
    if found is None:
        body = text.rstrip("\n")
        added = "\n\n" + header
        for line in new_lines:
            added += "\n" + line
        return body + added + "\n"
    start, end = found
    return "\n".join(lines[:start] + [header] + list(new_lines) + lines[end:])


def entries(text, key):
    """An entry's span stops before the blank lines and comments that
    introduce the next entry, the way find_block does for whole blocks."""
    found = find_block(text, key)
    if found is None:
        return []
    start, end = found
    lines = _split(text)
    starts = []
    indent = None
    for j in range(start + 1, end):
        match = _ENTRY.match(lines[j])
        if not match:
            continue
        if indent is None:
            indent = match.group("indent")
            starts.append(j)
        elif match.group("indent") == indent:
            starts.append(j)
    out = []
    for n, s in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) else end
        while stop > s + 1 and (not lines[stop - 1].strip()
                                or lines[stop - 1].lstrip(" \t").startswith("#")):
            stop -= 1
        body = "\n".join(lines[s:stop])
        out.append({"index": n, "start": s, "end": stop,
                    "name": entry_scalar(body, "name") or entry_scalar(body, "at"),
                    "text": body})
    return out


def _entry_at(text, key, index):
    """One entry of `key` by position, counted the way `entries` numbers them.

    Every writer of one entry starts here, so the answer to an index that is not one of
    them is one answer: `IndexError("no such entry")`. An index out of range means the
    list the page was looking at is not the list in the file - somebody deleted an entry
    in another window, or the row the person clicked has already been written out from
    under them - and a writer that guessed on past the end would edit the entry beside
    the one they meant.
    """
    rows = entries(text, key)
    if not 0 <= index < len(rows):
        raise IndexError("no such entry")
    return rows[index]


def _key_indent(entry_text):
    """A comment line inside an entry does not set the key column."""
    lines = entry_text.split("\n")
    first = lines[0]
    match = _ENTRY.match(first)
    base = len(match.group("indent")) if match else 0
    for line in lines[1:]:
        if line.strip() and not line.lstrip(" \t").startswith("#"):
            return len(line) - len(line.lstrip(" \t"))
    return base + 2


def _own_field_lines(text: str, key: str) -> list[str] | None:
    """The lines setting fields directly on `key`, and not on something inside it.

    Indentation is the only thing that tells those apart, and counting a nested
    `dhuhr:` as a knob of `method:` would tell a person their timetable had an
    override they never wrote. None means there is no such block at all.
    """
    if find_block(text, key) is None:
        return None
    lines = block_lines(text, key) or []
    column = None
    for line in lines:
        if line.strip() and not line.lstrip(" \t").startswith("#"):
            column = len(line) - len(line.lstrip(" \t"))
            break
    if column is None:
        return []
    return [line for line in lines
            if line.strip() and not line.lstrip(" \t").startswith("#")
            and len(line) - len(line.lstrip(" \t")) == column]


def block_fields(text: str, key: str) -> list[str]:
    """Which fields a mapping block actually sets (a commented-out hint is not set)."""
    out = []
    for line in _own_field_lines(text, key) or []:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(\s|$)", line.strip())
        if match:
            out.append(match.group(1))
    return out


def _flow_fields(lines, start: int, end: int, key: str):
    """The fields of a block written on one line (`method: {preset: quiet}`), or None when the
    block is not written that way.

    Two readers ask the same question - the page has to see the preset in force and the hold
    list alike, whether the profile came from `muezzin init`, which writes the block on one
    line, or was typed by hand underneath the heading. Reading the line one way and the list
    the other would let the page say a preset is in force that the hold list contradicts.

    A one-line block that does not read back as a map is answered with None, the same answer
    as a block that is not written on one line; both readers then end up saying the field is
    not in the file, which is what an unreadable line says.
    """

    if not lines[start].split(":", 1)[1].strip().startswith("{"):
        return None
    try:
        parsed = yaml.safe_load("\n".join(lines[start:end])) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(parsed, dict):
        return None
    fields = parsed.get(key)
    return fields if isinstance(fields, dict) else {}


def block_value(text: str, key: str, field: str) -> str | None:
    """Read one field of a block, whether the block is written as lines or on one line.

    `method:` may be a block of knobs or the one-line map `muezzin init` used to
    write, and the page has to know which preset is in force either way.
    """
    here = _block_here(text, key)
    if here is None:
        return None
    lines, start, end = here
    flow = _flow_fields(lines, start, end, key)
    if flow is not None:
        value = flow.get(field)
        return None if value is None else str(value)
    for line in _own_field_lines(text, key) or []:
        name, _, rest = line.strip().partition(":")
        if name == field:
            return _value_of(rest)
    return None


def block_list(text: str, key: str, field: str) -> list[str] | None:
    """Read a list field of a block, however the list itself was written.

    `library:` holds back the names of recordings, and a list of names goes either
    between brackets on the field's line or one name to a line underneath it. The
    page has to see the same list either way, because someone who keeps a hold list
    by hand will write it the second way and then press the button on the page.

    None means the field is not in the file at all; an empty list means it is there
    and empty, which is a different thing to say.
    """
    here = _block_here(text, key)
    if here is None:
        return None
    lines, start, end = here
    flow = _flow_fields(lines, start, end, key)
    if flow is not None:
        value = flow.get(field)
        if value is None:
            return None
        return [str(v) for v in value if v not in (None, "")] if isinstance(value, list) else []
    own = None
    for i in range(start + 1, end):
        body = lines[i].lstrip(" \t")
        if not body or body.startswith("#"):
            continue                       # a commented field is not a field
        lead = len(lines[i]) - len(lines[i].lstrip(" \t"))
        if own is None:
            own = lead
        if lead != own or not re.match(_kpat(field) + r":(\s|$)", body):
            continue
        rest = body.split(":", 1)[1].strip()
        if rest.startswith("["):
            try:
                parsed = yaml.safe_load(re.split(r"\s+#", rest, maxsplit=1)[0])
            except yaml.YAMLError:
                return []
            return [str(v) for v in parsed if v not in (None, "")] if isinstance(parsed, list) else []
        return _dash_list(lines[i + 1:end], own)
    return None


_TRAILING = re.compile(r"([ \t]+#.*)$")


def _align_comments(lines, start, end, indent):
    """Put a block's own trailing comments back in one column.

    A comment that keeps the padding it was written with drifts the moment the value in
    front of it changes length, and `timezone: Asia/Tehran` is four characters shorter
    than `timezone: America/New_York`. That column is the only thing that makes a
    hand-written profile easy to scan, so a write that leaves it ragged makes the file
    look vandalised even though nothing in it is wrong.

    Comments move right and never left. The width someone chose for their own block is
    theirs; an editor that tightened it would turn a one-line change into a diff of the
    whole section.
    """
    notes = []
    for i in range(start + 1, end):
        line = lines[i].rstrip("\r\n")
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue                       # a comment of its own has no column to hold
        if len(line) - len(line.lstrip(" \t")) != len(indent):
            continue                       # nested lines belong to the block below
        tail = _TRAILING.search(line)
        if not tail:
            continue
        note = tail.group(1).lstrip()
        column = len(line) - len(note)
        notes.append((i, line[:column].rstrip(), note, column,
                      "\r\n" if lines[i].endswith("\r\n") else "\n"))
    if not notes:
        return
    column = max([c for _, _, _, c, _ in notes]
                 + [len(code) + 1 for _, code, _, _, _ in notes])
    for i, code, note, _, ending in notes:
        lines[i] = code + " " * (column - len(code)) + note + ending


def set_in_block(text, key, edits):
    """Only the block's own lines are fields of the block, and a field name may be quoted."""
    found = find_block(text, key)
    if not found:
        raise ValueError(f"the file has no {key}: section to write into")
    start, end = found
    lines = text.splitlines(keepends=True)
    inline = lines[start].split(":", 1)[1].strip()
    if inline.startswith("{"):
        try:
            parsed = yaml.safe_load(lines[start])
        except yaml.YAMLError as exc:
            raise ValueError(f"{key}: is written on one line but does not parse: {exc}")
        inner = parsed.get(key) if isinstance(parsed, dict) else None
        if not isinstance(inner, dict):
            raise ValueError(f"{key}: is not a set of fields on its line")
        inner.update(edits)
        body = yaml.safe_dump(inner, default_flow_style=True, sort_keys=False,
                              width=10 ** 6).strip()
        lines[start] = f"{key}: {body}" + ("\n" if lines[start].endswith("\n") else "")
        return "".join(lines)
    indent = "  "
    for i in range(start + 1, end):
        stripped = lines[i].strip()
        if stripped and not stripped.startswith("#"):
            lead = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            indent = lead or "  "
            break
    for field, value in edits.items():
        # A list goes on the field's own line, in brackets, the way this module
        # writes every other list it is handed. `scalar()` would render a Python
        # list with single quotes, which happens to parse but is not how a person
        # would ever write it, and breaks on a name that contains a quote.
        rendered = flow(value) if isinstance(value, (list, tuple)) else scalar(value)
        hit = hint = None
        for i in range(start + 1, end):
            line = lines[i]
            lead = len(line) - len(line.lstrip(" \t"))
            if lead != len(indent):
                continue                       # nested lines belong to the block below
            body = line.lstrip(" \t")
            commented = body.startswith("#")
            probe = body[1:].lstrip(" \t") if commented else body
            if not re.match(_kpat(field) + r":(\s|$)", probe):
                continue
            if commented:
                if hint is None:
                    hint = i
            else:
                hit = i
                break
        note = ""
        if hit is not None:
            tail = _TRAILING.search(lines[hit].rstrip("\r\n"))
            note = tail.group(1).rstrip() if tail else ""
            lines[hit] = f"{indent}{field}: {rendered}{note}\n"
            if isinstance(value, (list, tuple)):
                # The old value may have been the same list written one item to a
                # line. Those lines were the value, so they go with it; leaving
                # them behind would be a field with two values and a file the
                # loader refuses.
                j = hit + 1
                while j < end and lines[j].strip() and not lines[j].lstrip(" \t").startswith("#") \
                        and lines[j].lstrip(" \t").startswith("- ") \
                        and len(lines[j]) - len(lines[j].lstrip(" \t")) > len(indent):
                    del lines[j]
                    end -= 1
        elif hint is not None:
            lines.insert(hint, f"{indent}{field}: {rendered}\n")
            end += 1
        else:
            lines.insert(start + 1, f"{indent}{field}: {rendered}\n")
            end += 1
    _align_comments(lines, start, end, indent)
    return "".join(lines)


def _block_here(text: str, key: str):
    """Where a block lives, as lines: (the file split into lines, start, end), or None when
    the profile has no such block.

    Every edit that reaches into a section asks this question first, and each of them used to
    ask it by calling `find_block` and `_split` back to back. Splitting the text a different
    way from the way `find_block` counts its lines is the kind of mistake that points a writer
    at the wrong lines and rewrites a room name it was never asked about, so the pair stays
    together here.
    """

    found = find_block(text, key)
    if found is None:
        return None
    lines = _split(text)
    return lines, found[0], found[1]


def drop_block_field(text: str, key: str, field: str) -> str:
    """Take one field out of a block, and the block too if that field was all it held.

    A list that has run empty says only that nothing is held back, which is what no
    line at all already says. Left in place it is a line a person reads and cannot
    explain, and nothing on the page takes it away - on the household machine on
    2026-12-03, releasing the last recording that had been held out left `library:`
    sitting over `exclude: []` with no button anywhere to get back to the file as it
    started. So the field goes, and a block left with nothing of its own goes with it,
    heading and all, rather than leaving a word over an empty page. What a person
    annotated in that block stays: removing a field has never been permission to
    remove the words written around it, the same rule `drop_field` keeps nearby.

    A block written on one line (`library: {exclude: [x]}`) is re-rendered as lines
    when the field comes out of it, which is the shape the page writes anyway.
    """
    here = _block_here(text, key)
    if here is None:
        return text
    lines, start, end = here
    if lines[start].split(":", 1)[1].strip().startswith("{"):
        try:
            parsed = (yaml.safe_load("\n".join(lines[start:end])) or {}).get(key) or {}
        except yaml.YAMLError:
            return text
        if not isinstance(parsed, dict) or field not in parsed:
            return text
        rest = {name: value for name, value in parsed.items() if name != field}
        if not rest:
            return _drop_block_head(text, key)
        body = [f"  {name}: {scalar(value)}" for name, value in rest.items()]
        return "\n".join(lines[:start] + [lines[start].split(":", 1)[0] + ":"]
                         + body + lines[end:])
    own, at = None, None
    for i in range(start + 1, end):
        raw = lines[i]
        body = raw.lstrip(" \t")
        if not body.strip() or body.startswith("#"):
            continue                       # a commented field is not a field
        lead = len(raw) - len(body)
        if own is None:
            own = lead
        if lead == own and re.match(_kpat(field) + r":(\s|$)", body):
            at = i
            break
    if at is None:
        return text
    stop = at + 1
    while stop < end:
        body = lines[stop].lstrip(" \t")
        if not body.strip():
            stop += 1
            continue
        if not body.startswith("#") and len(lines[stop]) - len(body) <= own:
            break                          # the next field of the same block
        stop += 1                          # the value's own lines, and notes on them
    kept = "\n".join(lines[:at] + lines[stop:])
    if block_fields(kept, key):
        return kept
    return _drop_block_head(kept, key)


def _drop_block_head(text: str, key: str) -> str:
    """Take the block's own line out, and leave whatever a person wrote inside it.

    A heading with no field under it is a word pointing at an empty page, and that is
    exactly the line the household machine was left holding on 2026-12-03: `library:`
    over nothing once its only list had gone. Anything annotated in the block stays,
    because removing a field has never been permission to remove the words around it -
    the same rule `drop_field` already keeps, a few lines above.
    """
    here = _block_here(text, key)
    if here is None:
        return text
    lines, start, end = here
    body = lines[:start] + lines[start + 1:end] + lines[end:]
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body) + "\n"


def set_scalar(text, key, value):
    """Keep the trailing comment, the way set_in_block already does."""
    here = _block_here(text, key)
    if here is not None:
        lines, start, end = here
        if end > start + 1:
            raise ValueError(f"{key}: is a whole section, not a single value")
        tail = _TRAILING.search(lines[start])
        note = tail.group(1).rstrip() if tail else ""
        return "\n".join(lines[:start] + [f"{key}: {scalar(value)}{note}"]
                         + lines[start + 1:])
    tail_nl = "\n" if text.endswith("\n") else ""
    return text.rstrip("\n") + f"\n\n{key}: {scalar(value)}" + tail_nl


def _entry_text(entry) -> str:
    """Accept either the text of an entry or the row `entries()` handed back.

    Callers work with rows, and making every one of them remember to write
    `row["text"]` is a bug factory that would only show up on the rare path.
    """
    return entry["text"] if isinstance(entry, dict) else str(entry)


def _quoted_end(text: str) -> int | None:
    """Where the closing quote mark of a quoted scalar sits, or None if it never arrives.

    `text` starts with the opening quote. A backslash carries the next two characters,
    so an escaped quote does not end the scalar. Both readers below need this answer at
    exactly the same index: with the rule written out twice, one reader could find a
    quoted name's end and the other not, and the second would split a room name like
    `"Bedroom: upstairs"` at the colon inside the name and write a line that reads back
    as two rooms.
    """
    i = 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == text[0]:
            return i
        i += 1
    return None


def _value_of(raw: str) -> str | None:
    """One scalar from the text after `field:`, quoting and comments undone.

    The comment matters more than it looks: in the starter profile the line is
    `target: Study speaker   # muezzin devices lists names`, and a reader that
    kept the comment would go looking for a speaker called "Study speaker #
    muezzin devices lists names" and never find one.
    """
    raw = raw.strip()
    if not raw:
        return None
    if raw[0] in ("\"", "'"):
        end = _quoted_end(raw)
        if end is None:
            return strip_quotes(raw)      # unterminated: give back what is there
        return raw[1:end]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip() or None


def entry_scalar(entry, key):
    text = _entry_text(entry)
    column = _key_indent(text)
    for line in text.split("\n"):
        m = re.match(r"^(?P<pre>[ \t]*(?:-[ \t]+)?)" + _kpat(key) + r":[ \t]*(?P<val>.*)$", line)
        if m and len(m.group("pre")) == column:
            return _value_of(m.group("val"))
    return None


def entry_list(entry, key):
    """A flow list is read by yaml, not split on commas."""
    lines = _entry_text(entry).split("\n")
    column = _key_indent(_entry_text(entry))
    for i, line in enumerate(lines):
        m = re.match(r"^(?P<pre>[ \t]*(?:-[ \t]+)?)" + _kpat(key) + r":[ \t]*(.*)$", line)
        if not m or len(m.group("pre")) != column:
            continue
        own = column
        rest = m.group(2).strip()
        if rest.startswith("["):
            try:
                parsed = yaml.safe_load(rest)
            except yaml.YAMLError:
                parsed = None
            if isinstance(parsed, list):
                return [str(v) for v in parsed if v not in (None, "")]
            return []
        return _dash_list(lines[i + 1:], own)
    return None


def _dash_list(lines: list[str], own: int) -> list[str]:
    """The values of a list written as dash lines under a field.

    A hand-written profile puts `media:` items one per line, and the reading that turns
    them back into values has one rule worth stating once: every dash line sits at the
    same column as the first one, and a dash line indented differently is not a further
    item, it is somebody's continuation or a mistake, so the list ends there. A blank
    line or a comment in between is stepped over, and the first line that is not a dash
    item ends the list unless it is indented deeper than the field itself.
    """
    out: list[str] = []
    deeper = None
    for following in lines:
        body = following.lstrip(" \t")
        if not body or body.startswith("#"):
            continue
        col = len(following) - len(following.lstrip(" \t"))
        if body.startswith("- "):
            if deeper is None:
                deeper = col
            elif col != deeper:
                break
            value = _value_of(body[2:])
            if value:
                out.append(value)
        elif col > own:
            continue
        else:
            break
    return out


def _split_pair(body: str) -> tuple[str, str] | None:
    """Split `name: value` when the name may be quoted and the value may hold colons.

    A room's name in the Google Home app is "Kitchen speaker", but it can also be
    "Bedroom: upstairs", and the only safe reading of that line is the one that knows a
    quoted name ends at its own quote mark.
    """
    body = body.strip()
    if not body:
        return None
    if body[0] in ("\"", "'"):
        end = _quoted_end(body)
        if end is None:
            return None
        rest = body[end + 1:].lstrip()
        if not rest.startswith(":"):
            return None
        # The prefix is known to run from the opening quote to the closing one, so
        # the name is what sits between them; sending it through `_value_of` would
        # walk the same characters a second time to arrive at the same index.
        return body[1:end], rest[1:]
    name, sep, rest = body.partition(":")
    if not sep:
        return None
    return _value_of(name), rest


def strip_quotes(value: str) -> str:
    value = value.strip()
    if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) > 1:
        return value[1:-1]
    return value


# words a YAML reader turns into a boolean or a null, and shapes that read back
# as numbers: either one leaving here bare means the next read gets a different
# value than the one that went in, which is the sort of change nobody notices.
_YAML_WORDS = re.compile(r"y|yes|n|no|true|false|on|off|null", re.IGNORECASE)
_LOOKS_LIKE_A_NUMBER = re.compile(r"[+-]?(?:\d[\d_]*\.?[\d_]*(?:[eE][+-]?\d+)?|\.\d+)")


def scalar(value) -> str:
    """Render a scalar the way a person would have typed it where possible.

    Plain for the boring cases, JSON quoting otherwise, because a JSON string is
    a valid YAML double-quoted scalar and it keeps `volume: 0.35` looking like a
    number rather than a word.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if (re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\- /]*", text)
            and text == text.strip()
            and not _YAML_WORDS.fullmatch(text)
            and not _LOOKS_LIKE_A_NUMBER.fullmatch(text)):
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def flow(values: Iterable[str]) -> str:
    return "[" + ", ".join(scalar(v) for v in values) + "]"


def _splice(text: str, row: dict, replacement: list[str]) -> str:
    """Put a rewritten entry back where it was found.

    Every writer here takes one entry's lines out on its own, changes them, and has to
    put them back inside the file with everything around them as it was - the comments
    above, the blank lines, the next entry down. `row["start"]` and `row["end"]` are the
    place `entries` recorded when it found that entry, so rebuilding the text from
    anything else would move or drop what the person wrote around the one field they came
    to change.
    """
    lines = _split(text)
    return "\n".join(lines[:row["start"]] + replacement + lines[row["end"]:])


def edit_entry(text, key, index, edits, add_comment=None):
    row = _entry_at(text, key, index)
    indent = " " * _key_indent(row["text"])
    column = _key_indent(row["text"])
    out = row["text"].split("\n")
    for field, value in edits.items():
        rendered = flow(value) if isinstance(value, (list, tuple)) else scalar(value)
        hit = next((i for i, line in enumerate(out) if _at(line, field, column)), None)
        if hit is None:
            out.append(f"{indent}{field}: {rendered}"
                       + (f"  # {add_comment}" if add_comment else ""))
        else:
            dash = re.match(r"^([ \t]*)-[ \t]+", out[hit])
            prefix = dash.group(1) + "- " if dash else indent
            out[hit] = f"{prefix}{field}: {rendered}"
            if isinstance(value, (list, tuple)):
                while hit + 1 < len(out) and out[hit + 1].lstrip().startswith("- "):
                    del out[hit + 1]
    return _splice(text, row, out)


def edit_entry_map(text, key, index, field, name, value):
    """Set one name inside a nested mapping of one entry, or take that line out.

    This is how a room's level gets written: `- name: front-room` / `members:` /
    `Kitchen speaker: 0.6`. Passing None for the value deletes the name instead of
    writing `null`, because the profile's loader wants a number beside every name under
    `members:`, and a room that should follow the group's number is a room with no line
    of its own. If that was the only line, the now-empty `members:` goes too: an empty
    map is a sentence nobody wrote on purpose.
    """
    row = _entry_at(text, key, index)
    column = _key_indent(row["text"])
    indent = " " * column
    out = row["text"].split("\n")
    hit = next((i for i, line in enumerate(out) if _at(line, field, column)), None)
    if hit is not None:
        inline = out[hit].split(":", 1)[1].strip()
        if inline.startswith("{"):
            # The same bargain as append_entry makes for a one-line list: unpicking a
            # line somebody formatted themselves is not a small thing to do unsolved.
            raise ValueError(f"{field}: is written on one line; put its names one per line "
                             f"underneath it to change a level here")
    # The block under the field: names at one column deeper, and nothing else.
    deeper, mine, last = None, [], hit
    if hit is not None:
        for j, body, col in _indented_under(out, hit + 1, column):
            if deeper is None:
                deeper = col
            if col == deeper:
                last = j
                pair = _split_pair(body)
                if pair and pair[0] == name:
                    mine.append(j)
    if mine and value is None:
        # Take the name's line out, and the field's own line as well if nothing is
        # left under it. A comment on a line of its own stays: it is the person's, not
        # ours to delete. A note at the end of the line being taken out goes with it,
        # because it had nothing else it was written about.
        gone = set(mine)
        if not [i for i in range(hit + 1, last + 1) if i not in gone
                and out[i].strip() and not out[i].lstrip(" \t").startswith("#")
                and len(out[i]) - len(out[i].lstrip(" \t")) == deeper]:
            gone.add(hit)
        out = [line for i, line in enumerate(out) if i not in gone]
    elif mine:
        keep = mine[0]
        note = _TRAILING.search(out[keep])
        pad = " " * (deeper if deeper is not None else column + 2)
        out[keep] = (f"{pad}{scalar(name)}: {scalar(value)}"
                     + (f"  {note.group(1).lstrip()}" if note else ""))
        gone = set(mine[1:])           # a repeated name reads as the last one; keep one line
        out = [line for i, line in enumerate(out) if i not in gone]
    elif value is not None:
        pad = " " * (deeper if deeper is not None else column + 2)
        line = f"{pad}{scalar(name)}: {scalar(value)}"
        out = out[:last + 1] + [line] + out[last + 1:] if hit is not None \
            else out + [f"{indent}{field}:", line]
    return _splice(text, row, out)


def _entry_lines(fields: dict, comment: str | None = None) -> list[str]:
    """One entry, written the way a person would: dash on the first field."""
    lines = []
    if comment:
        lines.append("# " + comment)
    for i, (field, value) in enumerate(fields.items()):
        rendered = flow(value) if isinstance(value, (list, tuple)) else scalar(value)
        lines.append(f"{'- ' if i == 0 else '  '}{field}: {rendered}")
    return lines


def _indented(lines: list[str], prefix: str) -> list[str]:
    return [prefix + line if line.strip() else line for line in lines]


def append_entry(text: str, key: str, fields: dict, comment: str | None = None) -> str:
    """Add one entry to the end of a top-level list, matching the file's style.

    The new entry goes after the last existing one and is given that entry's dash
    indentation, so a profile written with two spaces keeps its two spaces.
    """
    rows = entries(text, key)
    lines = _split(text)
    found = find_block(text, key)
    if found is not None and lines[found[0]].split(":", 1)[1].strip().startswith("["):
        # `events: [ {name: ...}, ... ]` on one line: the entry could only be
        # added by unpicking that line, and silently re-writing a whole section
        # the person formatted themselves is not a small thing to do unsolved.
        raise ValueError(f"{key}: is written on one line; write it with one entry per "
                         f"line (the layout `muezzin init` gives you) to change it here")
    body = _entry_lines(fields, comment)
    if rows:
        dash = _ENTRY.match(rows[0]["text"].split("\n")[0])
        body = _indented(body, dash.group("indent") if dash else "")
        insert_at = rows[-1]["end"]
        # Slide above the blank line that trails the block, so the new entry does
        # not land between the last entry and the comment heading the next section.
        while insert_at > rows[-1]["start"] and not lines[insert_at - 1].strip():
            insert_at -= 1
        return "\n".join(lines[:insert_at] + body + lines[insert_at:])
    body = _indented(body, "  ")
    if found is None:
        tail = "\n" if text.endswith("\n") else ""
        return text.rstrip("\n") + f"\n\n{key}:\n" + "\n".join(body) + tail
    _, end = found
    return "\n".join(lines[:end] + body + lines[end:])


def delete_entry(text, key, index):
    row = _entry_at(text, key, index)
    lines = _split(text)
    start, end = row["start"], row["end"]
    while end < len(lines) and not lines[end].strip():
        end += 1
    return "\n".join(lines[:start] + lines[end:])


def drop_field(text, key, index, field):
    """Take one field's line out of one entry, and whatever was written under it.

    This is how "no drawing" and "no clip" leave the file: `random: 0` and
    `media: []` are lines that mean nothing to the loader, and a line that means
    nothing is noise the next person has to decode. The field's own line goes, and
    so does its block - the indented lines under a `media:` written one per line -
    because a block with no field above it is not a block, it is a leftover. A note
    at the end of the line being taken out goes with it, because it had nothing else
    it was written about; a comment on a line of its own belongs to the person who
    wrote it and stays where it was.
    """
    row = _entry_at(text, key, index)
    column = _key_indent(row["text"])
    out = row["text"].split("\n")
    hit = next((i for i, line in enumerate(out) if _at(line, field, column)), None)
    if hit is None:
        return text
    gone = {hit}
    for j, _body, _col in _indented_under(out, hit + 1, column):
        gone.add(j)
    out = [line for i, line in enumerate(out) if i not in gone]
    return _splice(text, row, out)


def _indented_under(out: list[str], start: int, column: int):
    """The lines that belong to the field sitting at `column`.

    Everything deeper than that column, from `start` down, and the first line that is
    not deeper ends the block: that line is the next field along. Blank lines and a
    comment on a line of its own are stepped over without ending the block and without
    being counted - the comment is the person's, and a blank line between two names
    under `members:` says nothing about where the block stops.
    """
    j = start
    while j < len(out):
        body = out[j].strip()
        if not body or body.startswith("#"):
            j += 1
            continue
        col = len(out[j]) - len(out[j].lstrip(" \t"))
        if col <= column:
            break
        yield j, body, col
        j += 1


def _at(line, field, column):
    """The field name must start at `column`, not at any indent."""
    m = re.match(r"^(?P<pre>[ \t]*(?:-[ \t]+)?)" + _kpat(field) + r":(\s|$)", line)
    if not m:
        return None
    return m if len(m.group("pre")) == column else None


def _kpat(field):
    """A field name may be quoted in the file."""
    return r"[\"']?" + re.escape(field) + r"[\"']?"


