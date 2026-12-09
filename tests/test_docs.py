"""What the published documents are allowed to contain about the author.

The reporting route for this project is GitHub, so every address in it should be
a URL on github.com. A personal inbox is easy to write back into a "report a
problem" section by reflex, and once a document is published the address is
effectively public forever: it is the one part of a release that cannot be
un-published by deleting a file.

The second guard is about other people's products: these files describe what this
program does, so the name of another product should not appear anywhere in the
published tree - not in a document, and not in a comment either.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Written by hand for a person to read, as opposed to code that a machine runs.
DOCS = [
    "README.md", "SECURITY.md", "THIRD-PARTY.md", "LICENSE",
    "docs/HOW-IT-WORKS.md", "config/README.md", "media/README.md",
    "pyproject.toml", "Dockerfile", "docker-compose.yml",
]

# Free mailboxes, i.e. the ones a maintainer does not want printed here. A URL on
# github.com is fine on purpose: that is where the reporting route points.
PERSONAL_MAIL = ("gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
                 "yahoo.com", "proton.me", "protonmail.com", "icloud.com")


def test_no_document_prints_a_personal_mailbox():
    hits = []
    for name in DOCS:
        text = (REPO / name).read_text(encoding="utf-8")
        for domain in PERSONAL_MAIL:
            if domain in text.lower():
                hits.append(f"{name}: {domain}")
    assert not hits, "a personal address in a published document: " + ", ".join(hits)


def test_the_security_document_points_at_github():
    """A reporting route that goes through someone's inbox is a route that stops
    working the day the inbox changes. The private advisory form is the one that
    keeps a vulnerability off the public issue list without needing a person."""
    text = (REPO / "SECURITY.md").read_text(encoding="utf-8")
    assert "security/advisories/new" in text, "no private reporting route"
    assert "124c41pl/muezzin/issues" in text, "no route for ordinary bugs"


# Built from pieces so this file does not match its own pattern. Matching is over
# the whole file, not one line at a time: the mention that survived an earlier
# version of this test was the name split by a line break in a docstring, `Smart`
# at the end of one line and the rest at the start of the next.
OTHER_PRODUCT = re.compile("(?is)" + "smart" + ".?" + "azan")

# Text files are the ones that get read. Private working notes, the research
# folder, unpacked installers and the developer's own configs are not published
# here, and are not this test's business.
SKIP_TOP = {"out", "notes", "research", "tools", "extracted", "extracted2",
            "issdir", "media", "__pycache__"}
TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".txt", ".cfg", ".ini",
                 ".html", ".in"}

# What a Windows build leaves behind, at any depth: its own work folder, its own
# output folder, the staging folder an installer is assembled in. On 2026-12-08 those
# folders held 362 paths naming the account of whoever last ran the build - the linker's
# cross-reference page and its warning list - none of them written by a person, none of
# them published, and git does not track any of them. A guard that reads them fails on a
# build rather than on a document, so the next one to package this on their own machine
# would be told their own folder name was a finding.
BUILD_DIRS = {"build", "dist", "stage"}


def _hand_written():
    """Every text file a person wrote in this tree, as the guards below read them.

    .github is the one hidden directory that is published, so it is read like the
    rest; the others are this machine's working files. A top-level .yaml is the
    developer's own untracked profile.
    """
    for path in sorted(REPO.rglob("*")):
        rel = path.relative_to(REPO)
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if rel.parts[0] in SKIP_TOP or any(
                part.startswith(".") and part != ".github" for part in rel.parts):
            continue
        if any(part in BUILD_DIRS for part in rel.parts[:-1]):
            continue          # a build's own working files, which nobody published
        if len(rel.parts) == 1 and path.suffix.lower() == ".yaml":
            continue          # the developer's own untracked profile
        yield path, rel


def test_no_published_file_names_another_vendor():
    """muezzin describes what it does; it does not describe anyone else's product,
    and it does not name it in order to say so. The claim "these times are
    computed from your coordinates and your angles" stands on its own, and a
    document that leans on a competitor's name reads like advertising and goes
    stale the day that product changes.

    That includes the code: a device is driven because it advertises muezzin's own
    protocol, so there is no place in the program that needs another product's
    service type either.
    """
    hits = []
    for path, rel in _hand_written():
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in OTHER_PRODUCT.finditer(text):
            n = text.count("\n", 0, m.start()) + 1
            hits.append(f"{rel.as_posix()}:{n}: {m.group(0)!r}")
    assert not hits, "published files name another product:\n" + "\n".join(hits[:10])


def test_the_vendor_guard_catches_a_name_split_across_a_line():
    """That is exactly the spelling that got past the line-by-line version of this
    test, so the test that proves the guard is whole-file lives here."""
    split = "the Smart" + chr(10) + "Azan flow"
    assert OTHER_PRODUCT.search(split), "the split spelling slipped through"
    assert not OTHER_PRODUCT.search("an adhan, said well")


# What a high byte turns into when UTF-8 is read as CP1252 and written out again: the
# em dash U+2014 is the bytes E2 80 94, and read that way it comes back as three
# characters - a-circumflex, euro, right-double-quote - which is what a reader then
# sees. docs/UAT-CHECKLIST.md carried 151 of these on 2026-12-07, all of them in that
# one file, so the header every release points people at read as "Part A
# a-circumflex euro right-double-quote the container".
# Every byte at or above 0x80, decoded the way a Windows shell decodes it when it is
# handed UTF-8: five of the 0x80-0x9F positions (81, 8D, 8F, 90, 9D) are undefined in
# CP1252, so "ignore" drops them and what is left is exactly what a stray high byte
# turns into. A lead byte from UTF-8 (C2, C3 or E2) sitting beside one of those is the
# signature: the em dash pair E2 80 reads as a-circumflex then euro, and the middle dot
# pair C2 B7 reads as A-with-circumflex then a middle dot.
CP1252_HIGH = "".join(bytes([b]).decode("cp1252", "ignore") for b in range(0x80, 0x100))
MOJIBAKE = re.compile("[\u00c2\u00c3\u00e2][" + re.escape(CP1252_HIGH) + "]")


def test_no_published_file_carries_double_encoded_punctuation():
    """The ledger and the documents are the record: a release note that quotes a row
    quotes the bytes, and nobody can search this file for a dash they cannot type. The
    damage happens when a shell writes a file rather than an editor, and the file still
    reads like English to whoever wrote it, which is why it took a release to notice."""
    hits = []
    for path, rel in _hand_written():
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in MOJIBAKE.finditer(text):
            n = text.count("\n", 0, m.start()) + 1
            hits.append(f"{rel.as_posix()}:{n}: {m.group(0)!r}")
    assert not hits, "double-encoded punctuation, put there by a shell and not a " \
                     "person:\n" + "\n".join(hits[:10])


def test_the_encoding_guard_names_the_sequence_that_was_actually_found():
    """The one in the ledger was an em dash gone wrong; a guard that only matches a
    spelling nobody would ever write is not a guard."""
    broke = "Part A " + "\u00e2" + "\u20ac" + "\u201d" + " the container"
    assert MOJIBAKE.search(broke), "the em dash that was really there slipped through"
    dotted = "muezzin 0.1.6-r8 " + "\u00c2" + "\u00b7" + " MIT"
    assert MOJIBAKE.search(dotted), "the middle dot that was really there slipped through"
    assert not MOJIBAKE.search("Part A - the container, said plainly")

