"""What the published documents are allowed to contain about the author.

The reporting route for this project is GitHub, so every address in it should be
a URL on github.com. A personal inbox is easy to write back into a "report a
problem" section by reflex, and once a document is published the address is
effectively public forever: it is the one part of a release that cannot be
un-published by deleting a file.

The second guard is about other people's products: these files describe what this
program does, so the name of another product should not appear anywhere in the
published tree - not in a document, and not in a comment either.

The third guard is about this machine. The test ledger quotes what a console
printed, and a console prints the machine it was typed on, so a path under one
person's account can ride into a published document inside a quotation. Same
shape as the first guard: harmless to the person writing it, public for as long
as the document is up.

The fourth guard is about the ledger's evidence rather than its author. Part B records
what was pressed and what came back, and it records it by quotation, so a row whose
finding is a sentence the program refused with stops being evidence the moment that
sentence changes. Those sentences are pinned from both sides: the ledger has to still
quote them, and the code has to still print them.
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
                 ".html", ".in", ".sh", ".ps1", ".iss", ".xml"}

# The four suffixes added at the end are the published ones that used to be left out:
# the script the container starts with, the scripts that build and stage the Windows
# install, the installer's own script, and the service definition the wrapper reads.
# Measured before they were added, none of them carries a finding - seven em dashes in
# the installer's comments and five in the service definition, every one of them proper
# UTF-8. That is the reason to read them rather than leave them: double-encoded
# punctuation and account paths arrive through a shell, and a shell writes these files
# as much as it writes a document.

# Two published files have no suffix at all for the list above to match, and both are
# prose a person wrote: the recipe for the image, and the licence it ships under.
PLAIN_NAMED = {"Dockerfile", "LICENSE"}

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
    developer's own untracked profile. A file with no suffix has to be named to be
    read at all, which is how the image recipe and the licence are in here and the
    installer's icon is out.
    """
    for path in sorted(REPO.rglob("*")):
        rel = path.relative_to(REPO)
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in PLAIN_NAMED:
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


# A drive letter, a colon, the folder that holds everybody's account, and then a name
# that belongs to one person. Written as a bracket expression on purpose, so that this
# file does not match its own pattern the way the product-name guard above is built not
# to. What stays legal: the shared folder the program owns, an elided root (a drive
# letter, a colon and three dots), and the Raspberry Pi's own account, which is the
# board's default rather than somebody's.
UNDER_AN_ACCOUNT = re.compile(r"[A-Za-z]:[\\/]{1,2}[Uu]sers[\\/]")


def test_no_published_file_prints_a_path_under_somebody_s_account():
    """A row of the test ledger quotes what a console printed, and on 2026-12-08 three
    of those quotations carried a path through this maintainer's own account folder,
    in the middle of sentences about a missing media file and a mistyped command. None
    of the three needed it: the same rows write every other path as the shared folder
    the program owns or as an elided root, and the finding in each row is what came out
    of the end of the path, not whose laptop it was on.

    It is worth a guard rather than one edit because the ledger is the part of a
    release that grows: every round of pressing buttons adds quotations, and a
    quotation carries the machine with it.
    """
    hits = []
    for path, rel in _hand_written():
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in UNDER_AN_ACCOUNT.finditer(text):
            n = text.count("\n", 0, m.start()) + 1
            hits.append(f"{rel.as_posix()}:{n}: {text[m.start():m.start() + 44]!r}")
    assert not hits, "a path under one person's account, published:\n" + "\n".join(hits[:8])


def test_the_account_path_guard_names_the_shape_that_was_actually_found():
    """What was really in the ledger was a quoted console line and a quoted command, so
    the guard has to catch both of those shapes, including the doubled backslashes a
    command carries inside a JSON-ish string - and has to leave alone the two shapes the
    documents use on purpose."""
    bs = chr(92)
    console = "it exited 2 with can't open file 'C:" + bs + "Users" + bs + "someone" \
              + bs + "out'"
    assert UNDER_AN_ACCOUNT.search(console), "the console line slipped through"
    command = 'the service reads "C:' + bs * 2 + "Users" + bs * 2 + "someone" \
              + bs * 2 + 'muezzin.yaml"'
    assert UNDER_AN_ACCOUNT.search(command), "the doubled backslashes slipped through"
    for fine in ("C:" + bs + "ProgramData" + bs + "muezzin" + bs + "muezzin.yaml",
                 "C:" + bs + "..." + bs + "out" + bs + "bpart" + bs + "media",
                 "/home/pi/muezzin/.venv/bin/muezzin box --name attic-pi"):
        assert not UNDER_AN_ACCOUNT.search(fine), f"{fine!r} is documentation, not a leak"


# The sentences the ledger quotes because the refusal is the finding. A row reading "the
# panel would not write, and here is what it said instead" is worth exactly as much as
# the sentence at the end of it, and nothing today connects the two files. Each of these
# appears in a row of the ledger and in the code that prints it.
LEDGER = REPO / "docs" / "UAT-CHECKLIST.md"

QUOTED_PROMISES = [
    # a panel that will serve times but change nothing
    "this panel is read-only; restart without --read-only",
    "the machine will not let muezzin write in the folder",
    # a press naming a speaker nobody on the network can find, and what it was offered
    "no Cast device or group named",
    "Seen on this LAN",
    # the difference between "it played" and "I asked it to stop"
    "because you asked it to",
    "nothing was playing",
    "never reported playing",
    "was left paused through",
    "if the speaker stayed silent",
    # refusals that stop one press walking on another
    "a test is still playing; wait for it to finish",
    "is disabled, so it has no player to send to",
    # a box that will not fetch a URL it was never told to trust
    "this box will not fetch URLs",
    "refusing to fetch from",
    # a level dial on a machine that has no level to set
    "is ignored. muezzin sets a level only",
    # the note that lets a row prove the sound left early rather than on time
    "handed to the speakers",
]


def test_the_ledger_s_quoted_sentences_are_still_the_ones_the_program_prints():
    """Both directions matter on their own. Code that stops printing a quoted sentence
    turns a published finding into a story somebody once told; a ledger that stops
    quoting a sentence the code still prints means the row behind it was rewritten
    without anyone checking what the console actually said."""
    ledger = LEDGER.read_text(encoding="utf-8")
    code = "\n".join(path.read_text(encoding="utf-8")
                     for path in sorted((REPO / "src" / "muezzin").glob("*.py")))
    gone = [sentence for sentence in QUOTED_PROMISES if sentence not in code]
    assert not gone, ("the ledger quotes these as what the program said, and this code "
                      "no longer says them: " + " | ".join(repr(s) for s in gone)
                      + " -- keep the sentence, or rewrite the rows that quote it")
    unquoted = [sentence for sentence in QUOTED_PROMISES if sentence not in ledger]
    assert not unquoted, ("the program prints these and no ledger row quotes them any "
                          "more: " + " | ".join(repr(s) for s in unquoted))


def test_each_pinned_quotation_is_a_sentence_rather_than_a_word():
    """A pin of two or three words matches half of both files, and then the guard above
    passes without proving anything about the row it came from."""
    short = [sentence for sentence in QUOTED_PROMISES if len(sentence) < 15]
    assert not short, "too short to carry a finding: " + ", ".join(repr(s) for s in short)
    assert len(QUOTED_PROMISES) >= 12, (
        f"only {len(QUOTED_PROMISES)} sentences are pinned; the guard has been "
        "trimmed down to the point where it proves nothing")


def test_the_ledger_s_upload_row_still_names_the_limit_the_code_holds():
    """The A8 row closes by saying "/api/state carries max_upload 67108864, so the page
    can say the limit before anyone tries". That figure was read off a running daemon, so
    it is not a second fact sitting in a document: it is the panel's own recording cap, the
    number the upload handler drains a request against, and now the number the Sound card
    states under its file box.

    Nothing joined the published figure to the constant holding it, and the join matters in
    both directions. Move the cap - a longer recording, a different drain - and the row goes
    on quoting a limit no build ever had while the line beside the box quietly says the new
    one. Drop the sentence explaining why the number is carried and a later reader is left
    with a field that appears to answer nobody, which is exactly how max_upload came within
    one pass of being deleted from the payload."""
    # The number belongs to the panel, so the row is checked against the code that holds
    # it rather than against a second figure typed into this file.
    from muezzin.web import MAX_UPLOAD

    ledger = LEDGER.read_text(encoding="utf-8")
    figure = re.search(r"max_upload (\d+)", ledger)
    assert figure, ("the upload row no longer states the byte limit it was measured "
                    "against, so there is nothing here left to check against the code")
    assert int(figure.group(1)) == MAX_UPLOAD, (
        f"the ledger says a recording cap of {figure.group(1)} bytes and the code holds "
        f"{MAX_UPLOAD}; one of the two is wrong, and only one of them is published")
    assert "the page can say the limit before anyone tries" in ledger, \
        "the reason that number is carried has gone out of the row that carries it"


# A stated size limit, and the words standing in front of the comparison. The noun is the
# half that says which piece of the program the limit belongs to: "the page refuses a
# profile over 64 KB" and "reads no request body past 256 KB" are different protections
# even though both are kilobytes, and a sentence can keep its number and lose which one it
# was talking about.
CAP_CLAIM = re.compile(r"(?i)\b([a-z][a-z ]{2,40}?)\s+(?:over|past|beyond|up to|at)\s+"
                       r"(\d+)\s+(KB|MB)\b")


def _cap_claims(text: str):
    """Every size cap a document states, keyed by figure and unit, with its noun."""
    return {(m.group(2), m.group(3).upper()): m.group(1).strip().lower()
            for m in CAP_CLAIM.finditer(text)}


def test_the_size_caps_the_security_document_names_are_the_ones_the_code_holds():
    """The security document is the one a person reads when deciding what this program
    protects them from, and it states its caps as figures the code holds rather than as
    behaviour. That is the useful form and the fragile one at the same time: the figure is
    checkable, and a figure detached from its constant is a promise nothing enforces.

    The bullet about hostile YAML said "a request body is capped at 64 KB". Two caps sit
    near each other in that code and the sentence took the number from the wrong one: 64 KB
    is the profile text the page will save, and the body a request may carry is capped
    higher, at 256 KB. A reader of that document would have believed a 100 KB edit never
    reaches the parser, when in fact it is read and answered on its contents.

    So each figure has to travel with the noun it caps, and both ends have to still be
    there: a cap in the document that no constant holds trips, and a cap stated far away
    from the thing it caps trips, because that is a number that has come loose."""
    from muezzin import box
    from muezzin.web import MAX_CONFIG_BYTES, MAX_UPLOAD, _Handler

    held = {(str(MAX_CONFIG_BYTES // 1024), "KB"): "profile",
            (str(_Handler.MAX_BODY // 1024), "KB"): "request body",
            (str(MAX_UPLOAD // 1024 // 1024), "MB"): "upload",
            (str(box.MAX_BODY_BYTES // 1024 // 1024), "MB"): "play"}
    claims = _cap_claims((REPO / "SECURITY.md").read_text(encoding="utf-8"))
    assert claims, ("the security document states no size cap that this pattern can read, so "
                    "there is nothing left to pair against the code")
    for (figure, unit), noun in sorted(claims.items()):
        want = held.get((figure, unit))
        assert want is not None, (f"SECURITY.md caps '{noun}' at {figure} {unit}, and no "
                                  "constant in this code refuses at that figure")
        assert want in noun, (f"SECURITY.md states the {figure} {unit} cap as '{noun}', but "
                              f"that is the cap held for the {want}")


def test_the_cap_guard_catches_the_sentence_that_was_actually_published():
    """The sentence this guard was written for, rebuilt from pieces so this file cannot
    match the pattern it is testing. It named the request body, and it printed the number
    the profile cap holds, which is exactly the crossing the guard above refuses."""
    sentence = ("YAML that is hostile rather than wrong. Aliases and merge keys are refused "
                "before parsing, and a request body is capped at " + "64" + " KB")
    claims = _cap_claims(sentence)
    assert claims, "the published sentence no longer reads as a size cap, so the guard is blind"
    assert ("64", "KB") in claims, f"the figure was not picked up out of {claims}"
    noun = claims[("64", "KB")]
    assert "request body" in noun, \
        f"the sentence no longer attaches the figure to a body: {noun!r}"
    assert "profile" not in noun, \
        "the shape this guard exists for now reads as a profile cap, so the pairing " \
        "check has stopped seeing it"


PUBLISHED_WITH_KNOBS = [
    "README.md", "SECURITY.md", "config/README.md", "docker-compose.yml", "Dockerfile",
    "docs/HOW-IT-WORKS.md", "docs/UAT-CHECKLIST.md",
    "packaging/windows-service/README.md", "packaging/windows-service/muezzin-setup.iss",
    "packaging/windows-service/muezzin-service.xml",
]


def test_the_environment_knobs_are_the_names_the_program_reaches_for():
    """An environment knob has two ends, and nothing joined them. The program reads a
    variable by spelling its name inside a string; the documents tell a person that name,
    and two of the published files - the service definition and the compose file - do not
    merely describe these names, they set them.

    So a rename is silent in both directions. A name left in the docs or in the Windows
    service definition is a switch a person pushes and nothing answers to, and on an
    installed machine that means the daemon quietly falls back to its own default while the
    install's own file says it was moved. A name the code reads and the profile's document
    never offers is the same mistake arriving from the other side: the knob exists, works,
    and nobody reaches for it because the page standing where a person would look for it
    says nothing about it."""
    source = "\n".join(path.read_text(encoding="utf-8")
                       for path in sorted((REPO / "src" / "muezzin").glob("*.py")))
    read = set(re.findall(r'"(MUEZZIN_[A-Z_]+)"', source))
    assert read, "this code reads no environment variable, so every name below is a story"

    written = {name: set(re.findall(r"MUEZZIN_[A-Z_]+",
                                    (REPO / name).read_text(encoding="utf-8")))
               for name in PUBLISHED_WITH_KNOBS}
    offered = set().union(*written.values())
    phantom = sorted(offered - read)
    assert not phantom, ("these are named as switches in the published files, and nothing in "
                         "this code reads them: " + ", ".join(phantom))

    undocumented = sorted(read - written["config/README.md"])
    assert not undocumented, ("the program reads these and the profile's own document never "
                              "offers them: " + ", ".join(undocumented))


# A count of the suite, and the moment it was taken. The two belong together or the
# number is a story: "650 tests" reads as a fact about the program, and the next test
# anyone writes makes it false.
SUITE_SIZE = re.compile(r"(?i)\b\d[\d,]{1,6}\s+(tests?|passed|failing|skipped)\b")

# A line that says when it was read. A date, or a clock time: the ledger quotes
# consoles, and a console prints the time it printed at.
MEASURED_ON = re.compile(r"20\d\d-\d\d-\d\d|\b\d{1,2}:\d{2}(:\d{2})?\b")


def _published_prose():
    """The documents a person reads, not the code a machine runs.

    A count in a code comment is a note about how many tests carry one claim, which is
    a different thing: it moves together with the tests it is describing, and the file
    describing them lands in the same commit. A count in a document is a claim about
    the project's size, addressed to whoever has not seen the project lately.

    The folder holding the recordings is a folder of recordings to the walker in this
    file, so it yields nothing at all for that folder. Its one tracked text file is
    published prose, and the mailbox guard at the top of this file already reads it as
    one, so this walk picks that file back up and leaves the recordings alone.
    """
    for path, rel in _hand_written():
        if path.suffix.lower() in {".md", ".yml"}:
            yield path, rel
    media_readme = REPO / "media" / "README.md"
    if media_readme.is_file():
        yield media_readme, media_readme.relative_to(REPO)


def test_a_suite_size_is_never_printed_without_the_reading_it_came_from():
    """Every other number published here is a claim about behaviour, and it goes wrong
    the day the behaviour changes. A suite size is the one number that goes wrong by
    itself: it is false the moment anyone adds a test, which is to say the next commit
    anyone makes.

    The section telling a developer how to check the engine carried `# 650 tests` for
    that long. Measured on 2026-12-11 the suite read 704 passed and 2 skipped, 54
    readings past what the section printed as standing fact, and nothing in the tree
    could tell the person reading it that the number was a leftover rather than a
    measurement.

    The UAT ledger is the opposite case and stays as it is: it is a record of sittings,
    and every size in it names the moment that suite was run, which is why the rule is
    not "no counts in documents" but "a count travels with the reading it came from".
    A dated reading stays true forever; an undated one starts decaying immediately.
    """
    undated = []
    for path, rel in _published_prose():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for hit in SUITE_SIZE.finditer(line):
                if not MEASURED_ON.search(line):
                    undated.append(f"{rel.as_posix()}:{n}: {hit.group(0)!r}")
    assert not undated, ("a suite size stated as a standing fact, with no reading attached "
                         "to say when it was taken:\n" + "\n".join(undated))


def test_the_size_guard_catches_the_count_that_was_actually_written_there():
    """A guard that passes on the fixed file has to be shown to have caught the line it
    was written for, or it is only as specific as the fix it was handed. This is the
    line that was in docs/HOW-IT-WORKS.md, rebuilt from pieces so this file does not
    match its own pattern."""
    line = "pytest -q                        # " + "65" + "0 tests"
    hit = SUITE_SIZE.search(line)
    assert hit, "the count this project published no longer trips the size pattern"
    assert hit.group(0) == "650" + " tests"
    assert not MEASURED_ON.search(line), ("the line this guard exists for now carries a "
                                          "timestamp, so the guard would let it through")


# The seconds a document spends on a speaker scan, however they are written: the figure a
# whole scan is worth and the figure one rescan is worth are the same kind of sentence, and
# both state how long a piece of this program waits for a network that is not answering.
SCAN_FIGURE = re.compile(r"(?i)\b(\w+) seconds? of (?:mDNS|broadcasts)\b")
RESCAN_FIGURE = re.compile(r"(?i)\brescans for (\w+) seconds? before telling you a "
                           r"speaker is gone\b")

# Spelled-out figures, because prose writes "ten seconds" where the code writes 5.0.
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3,
                "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
                "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
                "nineteen": 19, "twenty": 20}


def _figure(word: str, where: str) -> int:
    """A figure a sentence writes as a word, or as digits."""
    word = word.lower()
    if word.isdigit():
        return int(word)
    assert word in NUMBER_WORDS, (f"{where} says {word!r}, a number this test cannot read: "
                                  "count the wait out of the code and add the word here only "
                                  "if the code agrees with it")
    return NUMBER_WORDS[word]


def _scan_claims(text: str, where: str):
    """Every sentence in this file that states how long a look at the network takes.

    Which look the figure belongs to is read off the words around it, not off the number:
    "of mDNS" or "of broadcasts" is a whole scan, and "rescans ... before telling you a
    speaker is gone" is the second time a playback asks for one name. Both waits are
    seconds and both are small, so the words are the only thing keeping a figure attached
    to the wait it came from, and that crossing is what this guard is for.

    The file is read onto one line first, because these documents wrap at 90 columns and
    the number and the noun it belongs to land on opposite sides of a break, and the break
    in a comment - in the page's own script, and in a markdown heading - puts a marker
    where the sentence's next word goes.
    """
    flat = " ".join(text.split())
    flat = re.sub(r"(?://|#)\s+", "", flat)
    found = [("scan", _figure(m.group(1), where), m.group(0))
             for m in SCAN_FIGURE.finditer(flat)]
    found += [("rescan", _figure(m.group(1), where), m.group(0))
              for m in RESCAN_FIGURE.finditer(flat)]
    return found


def _code_waits():
    """What the code waits for each look, in whole seconds, measured out of backends.py.

    A whole-network scan browses one service type per `browse_service` call and passes
    its own default to each of them, so the count of those calls is the number of rounds
    the scan pays for.
    """
    from muezzin import backends

    source = (REPO / "src" / "muezzin" / "backends.py").read_text(encoding="utf-8")
    rounds = re.findall(r'browse_service\("([^"]+)"', source)
    assert rounds, ("nothing in backends.py browses a service type by name, so the seconds "
                    "these documents state cannot be measured out of the code")
    whole = backends.SCAN_SECONDS * len(rounds)
    rescan = backends.SECOND_LOOK_SECONDS
    assert whole == int(whole) and rescan == int(rescan), (
        f"the code now waits {whole} s for a scan and {rescan} s for a rescan, and every "
        "published sentence states whole seconds; write the documents out again before this "
        "test can read them")
    return {"scan": int(whole), "rescan": int(rescan)}, len(rounds)


def _spelled_out(value: int) -> str:
    """The word for a figure, so a fixture can be written the way prose writes it."""
    for word, number in NUMBER_WORDS.items():
        if number == value:
            return word
    raise AssertionError(f"this test cannot spell {value}; add the word only if a sentence "
                         "in this tree would ever say it")


def _scan_figure_verdicts(text: str, where: str, waits) -> list:
    """Every scan figure in this file that disagrees with what the code waits."""
    return [f'{where}: "{said}" says {figure} seconds, the code waits {waits[kind]}'
            for kind, figure, said in _scan_claims(text, where)
            if figure != waits[kind]]


def test_the_scan_seconds_the_documents_state_are_the_ones_the_code_waits():
    """Four documents and one docstring tell a reader how long a look at the network
    takes, in seconds, and until today none of those seconds came from anywhere.

    Measured out of the code on 2026-12-11: `scan_speakers` carries a 5.0 s default and
    hands it to both discovery helpers, one round of mDNS each, so a scan is two rounds of
    five before a single HTTPS round trip has started; `find_cast`, which is what a
    playback runs when it looks one name up, gives 4.0 s to its first look and 9.0 s to its
    second. Those two figures are restated six times - HOW-IT-WORKS.md:40 and :824,
    web.py:1742 and :1781, page.py:1483 and the docstring of a scan test - and the 9 sat
    inside a conditional expression with nothing near it.

    So a reader is told the program is patient in figures, and the patience is a number
    nobody holds. Move the rescan - a slower call to get out of, a shorter lead time - and
    every one of those sentences goes on promising a patience no build ships, which is the
    same class of finding as the size caps above: a published figure detached from its
    constant. Read the other way, `scan_speakers`' default is what the scan's figure is:
    add a third service type to the scan and that sentence quietly becomes wrong.

    The figures are therefore computed from the code here, for both looks, and every
    sentence in the tree that states one has to agree with the wait it names. The words
    around the number are part of the check on purpose: today the two waits are 10 and 9,
    and a sentence that keeps its seconds and loses which look they belonged to is the
    fault, not a difference of one."""
    from muezzin import backends

    waits, rounds = _code_waits()
    assert backends.SECOND_LOOK_SECONDS > backends.FIRST_LOOK_SECONDS, (
        "find_cast calls its second look the longer one and it is not longer now, so the "
        "sentence telling a reader muezzin is patient before it says a speaker is gone is "
        "describing a wait the code stopped making")

    told, bad = set(), []
    for path, rel in _hand_written():
        name = rel.as_posix()
        text = path.read_text(encoding="utf-8")
        for kind, _, _ in _scan_claims(text, name):
            told.add(kind)
        bad += _scan_figure_verdicts(text, name, waits)
    assert not bad, ("a stated scan time disagrees with the wait it describes "
                     f"({rounds} rounds of {backends.SCAN_SECONDS} s make the scan's "
                     f"{waits['scan']} s, and the rescan is {waits['rescan']} s):\n"
                     + "\n".join(bad))
    assert told == {"scan", "rescan"}, (
        f"these files now state {sorted(told) or 'nothing'} about how long a look at the "
        "network takes, so the sentence that joins a figure to the wait it names has gone "
        "out of the documents and the figure has stopped being checkable")


def test_the_scan_guard_catches_a_figure_taken_from_the_other_look():
    """The crossing this guard exists for, rebuilt from pieces so this file does not match
    its own patterns. The sentence keeps its shape, keeps its noun and keeps the word
    "seconds"; the only thing wrong with it is that it borrows the first look of a
    playback, which is a different wait than the rescan the sentence is describing.

    The second half is the looser version of the same mistake: a figure that has come
    loose from its sentence entirely and is now describing a whole scan of the network."""
    from muezzin import backends

    waits, _ = _code_waits()
    first = str(int(backends.FIRST_LOOK_SECONDS))
    assert int(first) != waits["rescan"], \
        "the two looks are the same length now, so there is no crossing left to catch"
    sentence = "which is why muezzin rescans for " + first + " seconds before telling you " \
               "a speaker is gone"
    claims = _scan_claims(sentence, "docs/HOW-IT-WORKS.md")
    assert [kind for kind, _, _ in claims] == ["rescan"], \
        f"the rebuilt sentence no longer reads as a rescan: {claims}"
    verdicts = _scan_figure_verdicts(sentence, "docs/HOW-IT-WORKS.md", waits)
    assert len(verdicts) == 1, f"the borrowed figure was not caught: {verdicts}"

    loose = "One is " + first + " seconds of mDNS and a few HTTPS round trips"
    assert _scan_figure_verdicts(loose, "docs/HOW-IT-WORKS.md", waits), \
        "a whole scan stated at the first look's shorter figure now reads as true"


def test_the_scan_pairing_moves_with_the_wait_it_is_paired_to():
    """A guard that only ever accepts 9 and 10 is a ban on two numbers, not a pairing. So
    the same sentences are handed a wait the code does not have today - in digits, and
    spelled out the way prose spells it - and each one is accepted, and then refused again
    the moment the wait behind it is put back where the code keeps it. What moved is the
    wait, and nothing else."""
    today, _ = _code_waits()
    moved = dict(today, rescan=today["rescan"] + 3)
    sentence = "muezzin rescans for " + str(moved["rescan"]) + " seconds before telling you " \
               "a speaker is gone"
    assert not _scan_figure_verdicts(sentence, "fixture", moved), \
        "the sentence and the wait agree and the guard still refused it"
    assert _scan_figure_verdicts(sentence, "fixture", today), \
        "the moved figure reads as today's wait, so this fixture proves nothing"

    wider = dict(today, scan=today["scan"] + 5)      # a longer round, or a third service
    word = _spelled_out(wider["scan"])
    spelled = "One is " + word[:3] + word[3:] + " seconds of broadcasts and a few rounds"
    assert not _scan_figure_verdicts(spelled, "fixture", wider), \
        "a scan spelled out in words and agreeing with the wait was still refused"
    assert _scan_figure_verdicts(spelled, "fixture", today), \
        "the same sentence reads as today's scan, so it is the figure being checked here"


# The head start each kind of output gets before the moment: one sentence in
# HOW-IT-WORKS.md gives a figure for every kind of output, the CLI prints a figure beside
# every event it plans, and the figure itself is a class attribute (`lead_seconds`) on the
# backend that drives that kind. Nothing in this repo joined the three: the only other test
# that says the word "twelve" is a docstring.
LEAD_ZERO = {"nothing": 0, "none": 0, "zero": 0}
# Longest word first, so "nineteen seconds" cannot be read as nine of something.
LEAD_FIGURE = r"(?:\d+|" + "|".join(sorted({**LEAD_ZERO, **NUMBER_WORDS},
                                           key=len, reverse=True)) + r")"
LEAD_CLAIM = re.compile(r"(?i)\b(" + LEAD_FIGURE + r")(?: seconds?)? for a "
                        r"(cast speaker|Pi box|computer's own speakers"
                        r"(?: or a file output)?)\b")

# What each phrase in that sentence is about. One phrase speaks for two kinds because the
# sentence gives them the same figure in one clause, and the phrase for the network box is
# the name the documents use rather than the name the profile key uses.
LEAD_KINDS = {"cast speaker": ("google_cast",),
              "pi box": ("lan_box",),
              "computer's own speakers": ("pc_speakers",),
              "computer's own speakers or a file output": ("pc_speakers", "file")}


def _lead_figure(word: str, where: str) -> int:
    """A head start written as a word, as digits, or as the word for no wait at all."""
    word = word.lower()
    if word in LEAD_ZERO:
        return LEAD_ZERO[word]
    return _figure(word, where)


def _lead_claims(text: str, where: str):
    """Every sentence here that states how early one kind of output gets the recording.

    Read off one line, for the reason the scan figures above are: the sentence is wrapped,
    and a figure and the kind it belongs to can land on opposite sides of the break.
    """
    flat = " ".join(text.split())
    flat = re.sub(r"(?://|#)\s+", "", flat)
    found = []
    for m in LEAD_CLAIM.finditer(flat):
        phrase = m.group(2).lower()
        kinds = LEAD_KINDS.get(phrase)
        assert kinds, f"{where}: {m.group(0)!r} names a kind this test cannot map"
        for kind in kinds:
            found.append((kind, _lead_figure(m.group(1), where), m.group(0)))
    return found


def _code_leads():
    """The head start each kind of output gets, read off the class that drives it."""
    from muezzin import backends

    return {kind: float(cls.lead_seconds) for kind, cls in backends.KINDS.items()}


def _lead_verdicts(text: str, where: str, leads) -> list:
    """Every head start stated in this file that the class it names does not carry."""
    verdicts = []
    for kind, figure, said in _lead_claims(text, where):
        if kind not in leads:
            verdicts.append(f'{where}: "{said}" promises a head start to {kind}, which is '
                            "no longer a kind of output this program has")
        elif float(figure) != leads[kind]:
            verdicts.append(f'{where}: "{said}" says {figure} for {kind}, and that class '
                            f"carries {leads[kind]}")
    return verdicts


def test_the_head_start_the_documents_promise_is_the_one_the_class_carries():
    """The documents tell a reader how early each kind of speaker gets the recording, in
    seconds, and those seconds were not the seconds the program starts with.

    Measured out of the code on 2026-12-11: `KINDS` maps four kinds to four classes and
    their `lead_seconds` read 12.0 for a network speaker that has to be found and woken, 1.0
    for a box that takes one request, and 0.0 for the machine's own speakers and for a file
    output. HOW-IT-WORKS.md states all four in one sentence, a test docstring restates the
    twelve, and `muezzin next` prints the figure beside every event it plans, so the
    sentence is what a person checks the schedule against.

    The documents already know how this goes wrong. A later section records that a Cast
    output "now starts twelve seconds before the moment instead of eight", which is a change
    to one class attribute - and every sentence stating the older figure stayed published
    with the older number until someone remembered to rewrite it. Nothing in this repo made
    anyone notice, which is the same finding as the scan seconds above in a different
    sentence: a published figure with no constant behind it.

    So the figures come from the classes here, and every sentence in a published file that
    attaches one to a kind has to agree with the class for that kind. The set of kinds is
    part of the check: add a fifth kind to `KINDS` and this test fails until the sentence
    says what it costs, and take one away and a document promising it a head start fails too.
    """
    from muezzin import backends

    leads = _code_leads()
    assert leads, "KINDS is empty, so there is no figure for a document to be paired with"

    told, bad = set(), []
    for path, rel in _hand_written():
        name = rel.as_posix()
        text = path.read_text(encoding="utf-8")
        for kind, _, _ in _lead_claims(text, name):
            told.add(kind)
        bad += _lead_verdicts(text, name, leads)
    assert not bad, ("a published head start disagrees with the class it names "
                     f"({leads}):\n" + "\n".join(bad))
    assert told == set(backends.KINDS), (
        f"the files state a head start for {sorted(told)} and the program has kinds "
        f"{sorted(backends.KINDS)}, so the sentence that pairs a figure to a kind no longer "
        "covers every kind it used to, and one of these figures has stopped being checkable")


def test_the_lead_guard_catches_a_figure_left_behind_by_a_moved_default():
    """The fault this document admits to, rebuilt from pieces so this file cannot match its
    own pattern: a Cast output's head start went from eight seconds to twelve, and a
    sentence that kept eight stayed published. The sentence is intact - same shape, same
    kinds named, same word "seconds" - and only one of its figures describes an older build.

    The second half is the same mistake on a shorter figure, where the sentence does not
    even have the word "seconds" to lose: the network box's one second, moved to three.
    """
    from muezzin import backends

    leads = _code_leads()
    stale = _spelled_out(int(leads["google_cast"]) - 4)
    box = _spelled_out(int(leads["lan_box"])) if leads["lan_box"] else "nothing"
    instant = _spelled_out(int(leads["pc_speakers"])) if leads["pc_speakers"] else "nothing"
    assert _lead_figure(stale, "fixture") != leads["google_cast"], \
        "this fixture is only worth having while it disagrees with the class"
    assert leads["lan_box"] != 3.0, \
        "the box already carries the figure this fixture moves its sentence to"

    sentence = ("How early is what that kind of speaker costs: " + stale + " seconds for a "
                "Cast " + "speaker - " + box[:2] + box[2:] + " for a Pi " + "box, "
                + instant[:2] + instant[2:] + " for a computer's own speakers "
                + "or a file output, which start instantly.")
    claims = _lead_claims(sentence, "docs/HOW-IT-WORKS.md")
    assert [kind for kind, _, _ in claims] == ["google_cast", "lan_box", "pc_speakers",
                                               "file"], \
        f"the rebuilt sentence no longer reads as the four kinds: {claims}"
    verdicts = _lead_verdicts(sentence, "docs/HOW-IT-WORKS.md", leads)
    assert len(verdicts) == 1 and backends.KINDS["google_cast"].kind in verdicts[0], \
        f"the figure left behind was not the one and only thing caught: {verdicts}"

    later = box[:1] + box[1:] + " for a Pi " + "box"
    assert len(_lead_verdicts(later, "fixture", dict(leads, lan_box=3.0))) == 1, \
        "a box that now takes three seconds reads as a box that takes its old figure"


def test_the_lead_pairing_moves_with_the_default_it_is_paired_to():
    """This is a pairing, not a ban on the number twelve: the same sentences are handed a
    head start the code does not have today, spelled the way prose spells it, and are
    accepted - and refused again the moment the figure is measured off today's classes.

    The last case is the clause that gives two kinds one figure. Both are instant today, so
    the clause is true today; give the file output a head start of its own and the clause
    has to be written out again, which is what it means for one figure to stand for two
    kinds."""
    today = _code_leads()
    moved = dict(today, google_cast=today["google_cast"] + 5.0)
    word = _spelled_out(int(moved["google_cast"]))
    sentence = "How early: " + word[:3] + word[3:] + " seconds for a Cast " + "speaker"
    assert not _lead_verdicts(sentence, "fixture", moved), \
        "the sentence and the class agree and the guard still refused it"
    assert _lead_verdicts(sentence, "fixture", today), \
        "the moved figure reads as today's default, so this fixture proves nothing"

    shared = "nothing " + "for a computer's own speakers " + "or a file output"
    assert not _lead_verdicts(shared, "fixture", today), \
        "today both kinds are instant and the clause that says so was refused"
    slower = dict(today, file=2.0)
    verdicts = _lead_verdicts(shared, "fixture", slower)
    assert len(verdicts) == 1 and "file" in verdicts[0], \
        f"a file output that has to wait did not break the clause: {verdicts}"


# The comment above a Cast output's `lead_seconds` spends the head start: one figure for
# the browse that finds the speaker's name, and a range for the hand-off that follows it.
# Measured out of the code on 2026-12-11, the browse figure is `FIRST_LOOK_SECONDS`
# (backends.py:1710), the time `find_cast` gives the first time it asks for one name, and
# no test or comment joined the two - the scan guard above misses this sentence because it
# looks for a figure attached to mDNS or to broadcasts, and this one is attached to a name.
# The hand-off range is a measurement, not a wait the program holds, so there is no
# constant to read it from; what it has instead is the lead, which is the budget the whole
# hand-off is paid out of.
BROWSE_CLAIM = re.compile(r"(?i)\b(\w+|\d+) seconds? if it answers? slowly\)")
HANDOFF_CLAIM = re.compile(r"(?i)\bmeasured on a warm LAN that is (\w+|\d+) to "
                           r"(\w+|\d+) seconds\b")


def _cost_claims(text: str, where: str):
    """Every sentence here that states what a hand-off to a network speaker costs.

    One line again, because the comment is wrapped and a range can straddle the break.
    """
    flat = " ".join(text.split())
    flat = re.sub(r"(?://|#)\s+", "", flat)
    found = [("browse", _figure(m.group(1), where), None, m.group(0))
             for m in BROWSE_CLAIM.finditer(flat)]
    found += [("hand-off", _figure(m.group(1), where), _figure(m.group(2), where), m.group(0))
              for m in HANDOFF_CLAIM.finditer(flat)]
    return found


def _cost_budget():
    """What the code actually spends on a hand-off, in whole seconds.

    `browse` is the wait a playback's first look at the network is given; `lead` is the
    head start the Cast class carries, which is what pays for the browse, the handshake and
    the launch together.
    """
    from muezzin import backends

    look = float(backends.FIRST_LOOK_SECONDS)
    lead = float(backends.KINDS["google_cast"].lead_seconds)
    assert look == int(look) and lead == int(lead), (
        f"the code spends {look} s on a browse and {lead} s on a lead, and the sentence "
        "that breaks the head start down states whole seconds; write it out again before "
        "this test can read it")
    return {"browse": int(look), "lead": int(lead)}


def _cost_verdicts(text: str, where: str, budget) -> list:
    """Every hand-off figure stated here that the code does not spend."""
    verdicts = []
    for kind, low, high, said in _cost_claims(text, where):
        if kind == "browse":
            if low != budget["browse"]:
                verdicts.append(f'{where}: "{said}" says the browse takes {low} seconds, '
                                f"and a playback gives its first look {budget['browse']}")
            elif low > budget["lead"]:
                verdicts.append(f'{where}: "{said}" spends {low} seconds of a browse on a '
                                f"head start of {budget['lead']} seconds in total")
        elif low >= high:
            verdicts.append(f'{where}: "{said}" is not a range: it runs from {low} down '
                            f"to {high}")
        elif high >= budget["lead"]:
            verdicts.append(f'{where}: "{said}" leaves a hand-off that reaches {high} '
                            f"seconds against a head start of {budget['lead']} seconds, so "
                            "the sound starts at or after the moment the adhan was for")
    return verdicts


def test_the_hand_off_a_cast_output_describes_is_paid_for_by_its_own_lead():
    """The comment above `CastBackend.lead_seconds` is the only place in this tree that
    explains where a network speaker's twelve seconds go, and both of its figures were
    free-standing.

    Measured on 2026-12-11: the browse it names is `FIRST_LOOK_SECONDS`, 4.0, which
    `find_cast` hands the first time it asks for one name (:1882) - so the sentence was
    stating a wait the code does hold, with nothing saying so. The hand-off range, two to
    eight seconds, is a LAN measurement, and the code has no number for it; the number it
    does have is the lead, 12.0, and the comment's own argument is that the lead covers the
    hand-off, including for a target that turns out to be a lone speaker, because the lead
    is paid before anybody knows which it is. Cut the lead and that sentence is not out of
    date, it is arithmetically false: the adhan starts after the moment it was scheduled
    for, which is the whole reason the lead exists.

    So the browse figure is paired with the constant it names, and the range with the budget
    it has to fit inside. Both figures are required to appear somewhere in the tree: if
    either sentence goes away, the other one stops being checkable too, and the guard says
    so rather than passing quietly."""
    budget = _cost_budget()
    assert budget["browse"] < budget["lead"], (
        f"the first look of a playback ({budget['browse']} s) is no longer shorter than a "
        f"Cast output's whole head start ({budget['lead']} s), so the breakdown this test "
        "reads has nothing left to spend on the handshake and the launch")

    told, bad = set(), []
    for path, rel in _hand_written():
        name = rel.as_posix()
        text = path.read_text(encoding="utf-8")
        for kind, _, _, _ in _cost_claims(text, name):
            told.add(kind)
        bad += _cost_verdicts(text, name, budget)
    assert not bad, ("a stated hand-off cost disagrees with the code that pays for it "
                     f"({budget}):\n" + "\n".join(bad))
    assert told == {"browse", "hand-off"}, (
        f"the tree states {sorted(told)} about what a hand-off costs, so one half of the "
        "breakdown has left the comment and the remaining figure is no longer checkable "
        "against the budget it belongs to")


def test_the_hand_off_guard_catches_a_lead_cut_below_the_cost_it_states():
    """The fault, rebuilt from pieces so this file cannot match its own patterns. The lead
    is cut - a shorter wait before the prayer, a tighter schedule - and the sentence that
    breaks it down stays published with the old measurement in it. Nothing about the
    sentence has changed, and that is the point: it reads as true and it is not.

    The second half is the browse figure left behind when the first look is moved, which is
    the sentence the scan guard above does not read as a scan figure at all."""
    budget = _cost_budget()
    cut = budget["lead"] - 4
    assert cut >= 1, "this fixture needs a lead long enough to cut"

    word = _spelled_out(budget["browse"])
    browse = "a browse of the network for its name (" + word + " seconds if it answers slow"
    sentence = browse + "ly), a handshake with the receiver, then the launch of the file"
    claims = _cost_claims(sentence, "fixture")
    assert [kind for kind, _, _, _ in claims] == ["browse"], \
        f"the rebuilt browse clause no longer reads as one: {claims}"

    low, high = 2, budget["lead"] - 2
    range_sentence = ("Measured on a warm LAN that is " + _spelled_out(low) + " to "
                      + _spelled_out(high) + " seconds, which is the difference between an "
                      "adhan that lands on the time and one that lands after it")
    kinds = [kind for kind, _, _, _ in _cost_claims(range_sentence, "fixture")]
    assert kinds == ["hand-off"], \
        f"the rebuilt range no longer reads as a hand-off: {range_sentence}"
    assert not _cost_verdicts(sentence + ". " + range_sentence, "fixture", budget), \
        "the two figures as the tree writes them today were refused"

    smaller = dict(budget, lead=cut)
    verdicts = _cost_verdicts(range_sentence, "fixture", smaller)
    assert len(verdicts) == 1 and str(high) in verdicts[0], \
        f"a lead cut from {budget['lead']} to {cut} left the range it no longer covers: " \
        f"{verdicts}"

    moved = dict(budget, browse=budget["browse"] + 2)
    stale = browse.replace(word, _spelled_out(budget["browse"])) + "ly)"
    verdicts = _cost_verdicts(stale, "fixture", moved)
    assert len(verdicts) == 1 and str(_figure(word, "fixture")) in verdicts[0], \
        f"a browse of {budget['browse']} s reads as true next to a first look of " \
        f"{moved['browse']} s: {verdicts}"


def test_the_hand_off_pairing_moves_with_the_lead_it_is_paired_to():
    """A pairing, not a ban on the number twelve. The same two sentences are handed a
    budget and a first look the code does not have today, and each one is accepted - and
    refused again the moment the figure is measured off today's code.

    The range case is the honest one to carry through, and it only runs one way: the guard
    asks that a measurement fit inside the lead, so a longer measurement is accepted the
    moment the lead grows with it, and a shorter lead never needs the sentence rewritten to
    be true. What moved below is the hand-off the LAN reports and the budget that pays for
    it, together, and nothing else."""
    today = _cost_budget()
    reached = today["lead"] + 4           # a slower LAN than the one measured
    wider = dict(today, lead=today["lead"] + 6)
    range_sentence = ("Measured on a warm LAN that is two to " + _spelled_out(reached)
                      + " seconds on a LAN with more rooms in it")
    assert not _cost_verdicts(range_sentence, "fixture", wider), \
        "a longer head start was refused for a range it now covers"
    assert _cost_verdicts(range_sentence, "fixture", today), \
        "the moved range reads as today's budget, so this fixture proves nothing"

    later = dict(today, browse=today["browse"] + 3)
    browse = ("a browse of the network for its name (" + _spelled_out(later["browse"])
              + " seconds if it answers slow" + "ly)")
    assert not _cost_verdicts(browse, "fixture", later), \
        "a first look of three more seconds refused the sentence written for it"
    assert _cost_verdicts(browse, "fixture", today), \
        "the moved browse figure reads as today's first look"


# A group of speakers is argued about by number in four sentences of `backends.py`, and the
# argument is arithmetic: ask four of them one after another and the lead is four seconds
# poorer, because a room that is awake answers in a second. Measured out of the
# code on 2026-12-11, the constant the whole argument is priced against is
# `CastBackend.MEMBER_SECONDS` (6.0), the answer deadline, and the level round actually
# waits `MEMBER_SECONDS + 2.0` out of a twelve-second head start. None of those sentences
# named the constant, and nothing checked that the four of them still describe the same
# group, or that a measured second is still shorter than the deadline it justifies.
COUNT_FIGURE = r"(?:\d+|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"
GROUP_ASKED = re.compile(r"(?i)\b(" + COUNT_FIGURE + r") (rooms?|speakers?) asked\b")
GROUP_OF = re.compile(r"(?i)\bgroup of (" + COUNT_FIGURE + r")\b")
SERIAL_ARITHMETIC = re.compile(r"(?i)\b(" + COUNT_FIGURE + r") rooms? asked one after "
                               r"another is (" + COUNT_FIGURE + r") seconds?\b")
ANSWER_MEASURE = re.compile(r"(?i)\banswers? in about ("
                            + r"|".join(sorted({"a": 1, **{w: n for w, n in NUMBER_WORDS.items()
                                                          if n <= 6}},
                                               key=len, reverse=True))
                            + r") second\b")


def _answer_figure(word: str, where: str) -> int:
    """A measured second written as a word, or as the article that means one of them."""
    if word.lower() == "a":
        return 1
    return _figure(word, where)


def _group_claims(text: str, where: str):
    """What this file says about how many rooms a group has, and what it does with them.

    Counts are collected per file on purpose: a single-speaker test in test_web.py says the
    lone thing it is about, and that is a different fact from the four-room group the Cast
    comments argue from, so this guard is about a file disagreeing with itself.
    """
    flat = re.sub(r"(?://|#)\s+", "", " ".join(text.split()))
    counts = [_figure(m.group(1), where) for m in GROUP_ASKED.finditer(flat)]
    counts += [_figure(m.group(1), where) for m in GROUP_OF.finditer(flat)]
    arithmetic = [(_figure(m.group(1), where), _figure(m.group(2), where))
                  for m in SERIAL_ARITHMETIC.finditer(flat)]
    answers = [_answer_figure(m.group(1), where) for m in ANSWER_MEASURE.finditer(flat)]
    return counts, arithmetic, answers


def _group_budget():
    """What the code waits for a room, and what it can afford to wait."""
    from muezzin import backends

    member = float(backends.CastBackend.MEMBER_SECONDS)
    source = (REPO / "src" / "muezzin" / "backends.py").read_text(encoding="utf-8")
    addends = [float(m.group(1)) for m in
               re.finditer(r"self\.MEMBER_SECONDS \+ ([\d.]+)", source)]
    assert addends, ("nothing in backends.py waits `MEMBER_SECONDS + ...` any more, so the "
                     "room round has stopped being the thing these sentences price")
    return {"member": member, "round": member + max(addends),
            "lead": float(backends.CastBackend.lead_seconds)}


def _group_verdicts(text: str, where: str, budget) -> list:
    """Every group figure in this file the code does not support."""
    verdicts = []
    counts, arithmetic, answers = _group_claims(text, where)
    for rooms, seconds in arithmetic:
        if rooms != seconds:
            verdicts.append(f'{where}: the file says {rooms} rooms asked one after another '
                            f"is {seconds} seconds, and the same comment prices a round "
                            "trip at one second of its own")
    if arithmetic and len(set(counts)) > 1:
        verdicts.append(f"{where}: the sentences in this file count the group "
                        f"{sorted(set(counts))}, so one argument is now about two "
                        "different groups")
    for figure in answers:
        if figure >= budget["member"]:
            verdicts.append(f'{where}: a room measured at {figure} second answers no '
                            f"faster than the {budget['member']} s deadline the code waits "
                            "for it, so a working room would be written off")
    if budget["round"] > budget["lead"]:
        verdicts.append(f"{where}: the round that asks every room costs "
                        f"{budget['round']} s, over the {budget['lead']} s head start a "
                        "Cast output is given, so the asks cannot finish before the call")
    return verdicts


def test_the_group_the_cast_comments_argue_from_is_one_group_and_one_arithmetic():
    """Four sentences in `backends.py` price a group by how many rooms are in it, and a
    fifth measures how long one room takes to answer. Today they agree, and nothing kept
    them agreeing.

    Measured on 2026-12-11: `MEMBER_SECONDS` is 6.0 and its comment says an awake room
    answers "in about a second, so this is mostly room for a speaker that is there but
    slow" - a justification, not a fact about the code, and it stops being true the moment
    the constant is cut to a second or two. The level round waits `MEMBER_SECONDS + 2.0`
    and the membership round `+ 1.0`, out of a twelve-second head start, so the round is
    inside the lead today and the comment's arithmetic - one round trip is a second of its
    own, so N rooms in series is N seconds - is what makes that lead look generous.

    So every count in a file that makes the serial argument has to be one count, the serial
    sentence has to multiply by the price it states, and a measured answer time has to stay
    under the deadline that measures it. The budget checks - the round inside the lead - are
    read out of the code here rather than out of prose, because that part is arithmetic the
    code can get wrong on its own."""
    budget = _group_budget()
    assert budget["member"] < budget["round"] <= budget["lead"], (
        f"the room round waits {budget['round']} s and the head start is {budget['lead']} "
        f"s, with {budget['member']} s for one answer; the sentences below are being read "
        "against a shape the code no longer has")

    told, bad = [], []
    for path, rel in _hand_written():
        name = rel.as_posix()
        text = path.read_text(encoding="utf-8")
        counts, arithmetic, answers = _group_claims(text, name)
        if counts or arithmetic or answers:
            told.append((name, sorted(set(counts)), arithmetic, answers))
        bad += _group_verdicts(text, name, budget)
    assert not bad, ("a group figure in these files disagrees with the code or with itself:"
                     "\n" + "\n".join(bad))
    assert any(answers for _, _, _, answers in told), (
        "no file measures how long a room takes to answer any more, so the comment that "
        "justifies MEMBER_SECONDS as generous has left the tree")
    assert any(arithmetic for _, _, arithmetic, _ in told), (
        "no file states the serial cost of asking rooms one after another any more, which "
        "is the sentence that makes the one-thread-per-room pool worth having")


def test_the_group_guard_catches_a_count_left_behind_and_moves_with_the_deadline():
    """The fault, rebuilt from pieces so this file cannot match its own patterns: one
    sentence of the argument is rewritten for a bigger group and the other three are left
    where they were. Every sentence still reads as English and only one of them is now
    about five rooms.

    Then the two directions of the deadline pairing. A deadline cut below the measurement
    is refused, because the comment it justifies says the opposite of what the code does;
    and a deadline raised is accepted for the same measurement, which is what makes this a
    pairing rather than a rule about the number six."""
    budget = _group_budget()
    rooms = 4
    five, four = _spelled_out(rooms + 1), _spelled_out(rooms)
    serial = (five + " rooms asked one after another is " + four + " seconds of a lead")
    _, arithmetic, _ = _group_claims(serial, "fixture")
    assert arithmetic == [(rooms + 1, rooms)], f"the rebuilt sentence is not read: {arithmetic}"
    verdicts = _group_verdicts(serial, "fixture", budget)
    assert any(str(rooms + 1) in v and str(rooms) in v for v in verdicts), \
        f"a serial sentence whose arithmetic does not multiply was let through: {verdicts}"

    both = (five + " rooms asked one after another is " + five + " seconds of a lead, and "
            + five + " rooms asked at once cost one round trip")
    assert not _group_verdicts(both, "fixture", budget), \
        f"a self-consistent five-room argument was refused: {both}"

    one_second = "an awake one answers in about a " + "second"
    assert not _group_verdicts(one_second, "fixture", budget), \
        "the measurement as the tree writes it today was refused"
    assert _group_verdicts(one_second, "fixture", dict(budget, member=1.0)), \
        "a deadline equal to the answer it is supposed to leave room for reads as generous"
    assert not _group_verdicts(one_second, "fixture", dict(budget, member=budget["member"]
                                                           + 4.0)), \
        "a longer deadline was refused for the same measurement"

    wide = dict(budget, round=budget["lead"] + 4.0)
    assert _group_verdicts("", "fixture", wide), \
        "a room round that no longer fits inside the head start was not noticed"


def _commands_cli_builds() -> set:
    """Every subcommand the parser offers, read off cli.py as it builds them."""
    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8")
    return set(re.findall(r'sub\.add_parser\(\s*"([a-z][a-z-]*)"', source))


def _commands_a_fenced_block_shows(text: str) -> set:
    """The commands a reader can copy out of this document.

    Only fenced blocks carry copyable text, and only the ones tagged bash: an
    untagged block holds what the program printed, and its first line begins
    with the word muezzin for a different reason - "muezzin could not save the
    profile" is an error the reader reads, not something they type."""
    shown, inside, tag = set(), False, ""
    for line in text.splitlines():
        fence = re.match(r"^```(\w*)\s*$", line.strip())
        if fence:
            inside, tag = not inside, fence.group(1)
            continue
        if not inside or tag != "bash":
            continue
        typed = re.match(r"(?:\$ |PS> )?muezzin ([a-z][a-z-]*)", line.strip())
        if typed:
            shown.add(typed.group(1))
    return shown


def test_the_commands_the_documents_show_are_commands():
    """Both long documents walk a reader through the program by example, so their
    fenced blocks name the subcommands by hand: `muezzin where --write orlando`,
    `muezzin next`, `muezzin box`. A command renamed or dropped in cli.py leaves the
    copy-pasteable line pointing at nothing, and the sentence around it still reads
    fine, so the mistake survives review.

    The two sets are read from their own sources: the commands from the parser as it
    builds them, and the shown commands from the bash fences only."""
    built = _commands_cli_builds()
    assert built, "cli.py no longer builds subparsers in a shape this test can read"
    for rel in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / rel).read_text(encoding="utf-8")
        shown = _commands_a_fenced_block_shows(text)
        assert len(shown) >= 2, f"{rel} no longer shows commands inside bash fences"
        stale = sorted(shown - built)
        assert not stale, (
            f"{rel} shows {' and '.join(stale)} in a block a reader copies, and the "
            f"parser offers {', '.join(sorted(built))}: the example names no command")


def test_a_shown_command_only_has_to_be_one_the_parser_builds():
    """The guard is not a fixed list of commands the documents are stuck with. A
    command added to the parser is welcome in a fence, and a fence may show one
    command and not another. Built from pieces so this file cannot match its own
    patterns."""
    doc = "```bash\nmuezzin " + "web" + " -c muezzin.yaml\n```\n"
    assert _commands_a_fenced_block_shows(doc) == {"web"}
    assert not (_commands_a_fenced_block_shows(doc) - {"web", "times"}), \
        "a command the parser does build was refused in a fence"
    stale = "```bash\nmuezzin " + "ring" + " -c muezzin.yaml\n```\n"
    assert _commands_a_fenced_block_shows(stale) - {"web", "times"}, \
        "a command nobody builds was copied out of a fence unnoticed"
    quote = "```\nmuezzin " + "could not" + " save the profile\n```\n"
    assert not _commands_a_fenced_block_shows(quote), \
        "an untagged block quoting what the program printed read as a typed command"


def _flags_the_parser_declares() -> dict:
    """Which flags each subcommand answers to, read off cli.py.

    The flags a block adds are the ones it declares itself plus the ones a shared
    helper adds on its behalf: times, next, where, daemon, web and play-now all
    ask for the profile through one helper rather than repeating the option."""
    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8")
    FLAG = r'add_argument\(\s*"(-{1,2}[a-z][a-z-]*)"'
    helpers = {}
    for hit in re.finditer(r"(?m)^( *)def (add_\w+)\((\w+)\):", source):
        indent, name = hit.group(1), hit.group(2)
        body = []
        for line in source[hit.end():].splitlines()[1:]:
            if line.strip() and not line.startswith(indent + " "):
                break
            body.append(line)
        helpers[name] = set(re.findall(FLAG, "\n".join(body)))
    blocks = {}
    starts = [(hit.group(1), hit.start())
              for hit in re.finditer(r'sub\.add_parser\(\s*"([a-z][a-z-]*)"', source)]
    for index, (command, start) in enumerate(starts):
        part = source[start:starts[index + 1][1] if index + 1 < len(starts) else len(source)]
        flags = set(re.findall(FLAG, part))
        for name, shared in helpers.items():
            if re.search(rf"\b{name}\(\w+\)", part):
                flags |= shared
        blocks[command] = flags
    return blocks


def test_the_flags_the_documents_type_belong_to_the_command_they_are_typed_with():
    """A flag is not a global: `--write` belongs to `where`, `--days` to `times` and
    `next`, and argparse refuses a flag it has not attached to the command typed. So a
    document that types `muezzin times --write rome` prints a usage error at a reader
    who copied the line exactly, and the sentence next to it still reads correctly.

    Both sides are read from their sources: the flags from the subparser blocks as
    cli.py builds them, including what a shared helper attaches, and the typed lines
    from the bash fences."""
    declared = _flags_the_parser_declares()
    assert len(declared) >= 8, f"cli.py now builds {len(declared)} subparser blocks"
    checked = 0
    for rel in ("README.md", "docs/HOW-IT-WORKS.md"):
        for line in _lines_typed_in_bash((REPO / rel).read_text(encoding="utf-8")):
            hit = re.match(r"(?:\$ |PS> )?muezzin ([a-z][a-z-]*)(.*)", line)
            if not hit:
                continue        # a fence also holds the cp and mkdir that set the house up
            command, rest = hit.group(1), hit.group(2)
            typed = set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", rest))
            assert command in declared, (
                f"{rel} shows {command}, which the parser has no block for")
            stray = sorted(typed - declared[command])
            assert not stray, (
                f"{rel} types {' and '.join(stray)} with `muezzin {command}`, which answers "
                f"to {', '.join(sorted(declared[command])) or 'no flags at all'}: the copied "
                "line would stop with a usage error")
            checked += len(typed)
    assert checked >= 6, f"only {checked} typed flags were checked, so this guard is hollow"


def _lines_typed_in_bash(text: str) -> list:
    """Every line a reader could copy, in a bash-tagged fence."""
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(r"^```bash\s*$", line.strip()):
            inside = True
            continue
        if re.match(r"^```\s*$", line.strip()):
            inside = False
            continue
        if inside and line.strip():
            lines.append(line.strip())
    return lines


def test_the_flag_guard_follows_a_renamed_flag():
    """Renaming a flag is allowed; what is not allowed is a document left typing the
    old one. Built from pieces so this file cannot match its own patterns."""
    where = "where", {"-c", "--" + "write"}
    doc = "```bash\nmuezzin " + "where --write rome\n```\n"
    typed = re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", doc.splitlines()[1])
    assert typed == ["--write"]
    assert not set(typed) - where[1], "a flag the command answers to was refused"
    moved = "muezzin " + "where --save rome"
    assert set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", moved)) - where[1], \
        "the old flag was still accepted after the command stopped answering to it"
    wrong = "muezzin " + "times --write rome"
    assert set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", wrong)) - {"-d", "--days"}, \
        "a flag typed with the wrong command went unnoticed"


PROFILE_NAMES = {"location", "method", "outputs", "events", "library", "out_dir",
                 "media_dir", "http_port", "hijri_offset", "attribution", "adjustments",
                 "map_tiles"}


def _yaml_fences(text: str) -> list:
    """Every fenced block in a document with its tag, walked line by line so a closing
    fence never pairs with the next opening one and sweeps prose into the block."""
    blocks, tag, buf, inside = [], None, [], False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            if inside:
                blocks.append((tag, "\n".join(buf)))
                buf = []
            else:
                tag = stripped.strip("`").strip() or "untagged"
            inside = not inside
            continue
        if inside:
            buf.append(line)
    return blocks


def _profile_fragments_a_document_shows(text: str) -> list:
    """The yaml fences that are pieces of a daemon profile, as opposed to a compose file
    or an event payload: the ones whose top-level keys are names a profile writes."""
    shown = []
    for tag, body in _yaml_fences(text):
        if tag != "yaml":
            continue
        tops = {line.split(":")[0].strip() for line in body.splitlines()
                if line.strip() and not line.startswith((" ", "#")) and ":" in line}
        if tops & PROFILE_NAMES:
            shown.append(body)
    return shown


def test_the_profile_fragments_the_documents_show_use_names_the_loader_reads():
    """Six of the yaml blocks in README and HOW-IT-WORKS are pieces of a profile a person
    is invited to copy: a method block twice, a method block listing every angle, an
    outputs block with a Cast speaker, an outputs block with a LAN box, and a
    four-section excerpt. Each one names knobs the loader in config.py reads, and the
    example profile and `muezzin init`'s starter are already pinned to it - these six
    were not, so a knob renamed in the loader would keep being taught in the long
    document, at full sentence length, while doing nothing in the file it was copied into.

    Measured on 2026-12-12: all six write only names the loader reads, at the depth it
    reads them, so this lands a pairing rather than a fix. Depth is what makes it a
    pairing and not a name ban - `isha_angle` inside `method:` is accepted there and
    would be refused at the top. Keys deeper than that (a `members:` block's speaker
    names) are the reader's own words and stay unexamined."""
    from test_config import _keys_a_profile_writes, _names_read_by_the_loader

    top, deep = _names_read_by_the_loader()
    assert {"location", "method", "outputs"} <= top, (
        f"the loader is no longer read the way the config tests read it: {sorted(top)}")

    fragments = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        found = _profile_fragments_a_document_shows(
            (REPO / doc).read_text(encoding="utf-8"))
        assert found, f"{doc} no longer shows any piece of a profile"
        fragments += [(doc, body) for body in found]
    assert len(fragments) >= 4, (
        f"only {len(fragments)} profile fragments left in the documents: the guard has "
        "nothing to read and would pass on an empty set")

    stray = []
    for doc, body in fragments:
        for depth, name in _keys_a_profile_writes(body):
            if (depth == 0 and name not in top) or (0 < depth < 2 and name not in deep):
                stray.append((doc, depth, name))
    assert not stray, (
        f"the documents write {sorted(set(stray))}, which the loader never reads at that "
        "depth: the line reads as a knob in the prose and changes nothing in the profile")


def test_the_fragment_guard_follows_a_renamed_knob():
    """The guard does not freeze any knob name. A fragment and the loader moved to the new
    name read as one thing; a fragment left teaching the old name does not. Built from
    pieces so this file cannot match its own patterns."""
    from test_config import _keys_a_profile_writes as written

    deep = {"preset", "ish" + "a_angle", "fajr" + "_angle"}
    moved = "meth" + "od:\n  preset: moonsighting\n  isha_angle: 15.0\n"
    assert all(name in deep for depth, name in written(moved) if depth > 0), (
        "a fragment using the loader's own names was refused")
    behind = "meth" + "od:\n  preset: moonsighting\n  isha" + "_delay: 15.0\n"
    assert [name for depth, name in written(behind) if depth > 0 and name not in deep] \
        == ["isha_delay"], (
        "a fragment still teaching a name the loader stopped reading went unnoticed")
    upside = "isha_angle: 15.0\n"
    assert [d for d, name in written(upside) if name == "isha_angle"] != [1], (
        "the guard stopped caring about the depth a name is written at")


def _compose_fences(text: str) -> list:
    """The yaml fences that are compose files, as opposed to pieces of a profile."""
    return [body for tag, body in _yaml_fences(text)
            if tag == "yaml" and re.search(r"(?m)^services:", body)]


def test_the_ports_a_compose_example_publishes_are_ports_the_container_answers_on():
    """The published mapping in the README's compose example is two numbers with a colon
    between them: the port you dial on the machine, and the port the container answers on.
    Only the right half has to be a port the container actually stands on, and today the
    example gets it from two different places - `--web 8020` written in its own `command:`,
    and 8010, which the example never mentions and which is only there because that is what
    the media server falls back to.

    Measured on 2026-12-12 both halves agree with the program, so this lands a pairing
    rather than a fix. Unpaired, either half drifting leaves a mapping docker accepts
    happily and that forwards to a port nothing listens on: the panel page never loads,
    and speakers stop being able to fetch their files, with no error anywhere that names
    the mapping as the cause.

    The left half is deliberately unconstrained: it is the reader's own choice of port on
    their own machine, which is exactly what the surrounding prose tells them to move."""
    import re
    from dataclasses import fields

    from muezzin.config import Profile

    blocks = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        blocks += [(doc, body) for body in _compose_fences((REPO / doc).read_text(
            encoding="utf-8"))]
    published = [(doc, body) for doc, body in blocks
                 if re.search(r'(?m)^\s*-\s*"[^"]*:\d+"', body)]
    assert published, "no compose example in the documents publishes a port any more"

    recordings = next(f.default for f in fields(Profile) if f.name == "http_port")
    page_default = int(re.search(r'default=(\d+) if web_env is None',
                                (REPO / "src" / "muezzin" / "cli.py").read_text(
                                    encoding="utf-8")).group(1))

    checked = 0
    wrong = []
    for doc, body in published:
        page_named = re.findall(r'"--web",\s*"(\d+)"', body) + re.findall(
            r'MUEZZIN_WEB_PORT:\s*"?(\d+)"?', body)
        media_named = re.findall(r'MUEZZIN_HTTP_PORT:\s*"?(\d+)"?', body)
        page = int(page_named[0]) if page_named else page_default
        media = int(media_named[0]) if media_named else recordings
        for mapping in re.findall(r'(?m)^\s*-\s*"([\d.:\[\]]+:\d+)"', body):
            container = int(mapping.rsplit(":", 1)[1])
            checked += 1
            if container not in {page, media}:
                wrong.append((doc, mapping, container))
    assert checked >= 2, (
        f"only {checked} published mapping read: the guard is about to pass on almost "
        "nothing")
    assert not wrong, (
        f"{wrong}: the documents publish a container port that example's own container does "
        f"not answer on - it stands on {page} for the page and {media} for the recordings")


def test_the_published_port_guard_moves_with_the_container():
    """Nothing here insists on 8020 or 8010. A mapping whose container half was never
    written down stays accepted while it equals what the example's container stands on, and
    moves with the example when the example moves. Built from pieces so this file cannot
    match its own patterns."""
    import re

    def stands_on(block, fallback=8020):
        named = re.findall(r'"--web",\s*"(\d+)"', block)
        page = int(named[0]) if named else fallback
        mapping = re.findall(r'(?m)^\s*-\s*"([\d.:\[\]]+:\d+)"', block)
        assert mapping, "the fixture block publishes nothing"
        return [int(m.rsplit(":", 1)[1]) for m in mapping], page

    moved = ('services:\n  hall:\n    ports:\n      - "80' + '80:8123"\n'
             '    command: ["daemon", "--web", "8123"]\n')
    containers, page = stands_on(moved)
    assert containers == [8123] and page == 8123, (
        "a mapping matched to the port the example's command names was refused")
    left = re.findall(r'(?m)^\s*-\s*"(\d+):\d+"', moved)
    assert left == ["8080"] and 8080 != page, (
        "the guard started holding the port the reader dials on their own machine")
    behind = ('services:\n  hall:\n    ports:\n      - "80' + '80:8020"\n'
              '    command: ["daemon", "--web", "8123"]\n')
    containers, page = stands_on(behind)
    assert containers != [page], (
        "a mapping still pointing at the old container port read as current")
    unspoken = ('services:\n  hall:\n    ports:\n      - "80' + '80:8020"\n'
                '    command: ["daemon", "--web"]\n')
    containers, page = stands_on(unspoken)
    assert containers == [page], (
        "a block that names no port stopped falling back to the program's own")


def test_the_ports_the_long_document_describes_are_the_ports_the_program_stands_on():
    """HOW-IT-WORKS explains the two ports a running muezzin holds - "port 8010, which
    `http_port:` in the profile moves", "the page on 8020", "the clip a speaker pulls on
    8010" - and its wire-protocol example hands a box
    `http://192.168.0.5:8010/fajr.mp3`. Every one of those numbers is a copy of a default in
    config.py or cli.py, and none of them had been read back: the image's `EXPOSE`, the
    firewall rules and the compose example are pinned elsewhere, so this document was the
    remaining place a moved default could go unmentioned while the sentence around it still
    read perfectly - a person aiming a speaker at the port the prose names getting nothing.

    Measured on 2026-12-12 the document agrees with the program, so this lands a pairing.
    The port a profile is told to move is the document's own example value, not a rule:
    8010 is what the program falls back to when `http_port:` is absent, and that is exactly
    what the sentence says."""
    import re
    from dataclasses import fields

    from muezzin.config import Profile

    flat = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8").split())
    recordings = next(f.default for f in fields(Profile) if f.name == "http_port")
    page = int(re.search(r'default=(\d+) if web_env is None',
                         (REPO / "src" / "muezzin" / "cli.py").read_text(
                             encoding="utf-8")).group(1))

    anchors = {"the media server's own sentence": r"port (\d+), which `http_port:`",
               "the page the panel is served on": r"for the page on (\d+)",
               "the clip a speaker is handed": r"a speaker pulls on (\d+)",
               "the wire-protocol example": r"http://[\d.]+:(\d+)/fajr\.mp3"}
    read = {}
    for what, anchor in anchors.items():
        hit = re.findall(anchor, flat)
        assert hit, f"HOW-IT-WORKS no longer says which port is {what}: {anchor}"
        read[what] = [int(n) for n in hit]

    media = read["the media server's own sentence"] + read["the clip a speaker is handed"] \
        + read["the wire-protocol example"]
    assert set(media) == {recordings}, (
        f"HOW-IT-WORKS describes the media port as {sorted(set(media))} and the profile "
        f"stands on {recordings}")
    assert read["the page the panel is served on"] == [page], (
        f"HOW-IT-WORKS puts the page on {read['the page the panel is served on']} and the "
        f"parser falls back to {page}")


def test_the_document_port_guard_follows_a_moved_default():
    """No number is frozen here. A default moved in the program and re-described in the
    document reads as one thing to this test. Built from pieces so this file cannot match
    its own patterns."""
    import re

    moved = "port " + "8123" + ", which `http_port:`"
    assert re.findall(r"port (\d+), which `http_port:`", moved) == ["8123"], (
        "a sentence re-described for a moved default was refused")
    behind = "port " + "8010" + ", which `http_port:`"
    assert re.findall(r"port (\d+), which `http_port:`", behind) != ["8123"], (
        "the document still describing the old port read as current")


def test_the_box_paths_the_document_lists_are_the_paths_the_box_answers():
    """docs/HOW-IT-WORKS.md hands a reader a curl-shaped block for the wire protocol between
    the daemon and a `muezzin box` speaker - `GET /ping`, `GET /status`, `POST /play` - and
    says it is there so the protocol can be pressed by hand. Those paths are a copy of the
    branches in box.py, and nothing read them back. Measured on 2026-12-12 the block named
    three of the four paths the box answers: `/stop` was missing, which is the one the daemon
    itself uses (backends.py posts it when the page's **stop** is pressed), so the document
    that promises a protocol you can test by hand left out the half of it people actually
    reach for when a room will not go quiet.

    Both directions are held, so this is a pairing rather than a list of today's names: a
    path the box stops answering has to leave the block, and a path the box starts answering
    has to appear in it."""
    import re

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    block = re.search(r"(?m)^```[^\n]*\n((?:GET|POST)[^\n]*\n(?:[^\n`]*\n)*?)```", doc)
    assert block, (
        "HOW-IT-WORKS no longer carries the wire-protocol block, which is the only place a "
        "person learns they can press a box with curl"
    )
    listed = re.findall(r"(?m)^(GET|POST)\s+(/[a-z]+)", block.group(1))
    assert listed, "the wire-protocol block names no path at all"

    box = (REPO / "src" / "muezzin" / "box.py").read_text(encoding="utf-8")
    answered = set(re.findall(r'self\.path\s*[!=]=\s"(/[a-z]+)"', box))
    assert answered, "box.py no longer routes by comparing self.path, so this guard is blind"

    missing = sorted(answered - {path for _, path in listed})
    stale = sorted({path for _, path in listed} - answered)
    assert not missing and not stale, (
        "the box's wire protocol and the block that tells a reader what to curl no longer "
        "agree: "
        + (f"the box answers {' '.join(missing)} and the block is silent on them" if missing
           else "")
        + (f"; the block names {' '.join(stale)} and the box answers none of them" if stale
           else "")
    )


def test_the_box_path_guard_follows_a_path_the_project_renamed():
    """No path name is frozen here. A path renamed in box.py and re-listed in the document in
    one change reads as one thing, and a document left on the old name does not. Built from
    pieces so this file cannot match the patterns it reads."""
    import re

    listed = re.findall(r"(?m)^(GET|POST)\s+(/[a-z]+)",
                        "GET  " + "/stat" + "us  -> {}\nPOST " + "/pl" + "ay -> {}")
    assert [path for _, path in listed] == ["/status", "/play"], (
        "the block reader could not read a plain protocol block")
    answered = set(re.findall(r'self\.path\s*[!=]=\s"(/[a-z]+)"',
                              'if self.path == "' + "/stat" + 'us":\n'
                              'if self.path != "' + "/pl" + 'ay":'))
    assert answered == {"/status", "/play"}, "the box reader could not read a plain router"

    assert sorted(answered - {p for _, p in listed}) == [], (
        "a block that lists what the box answers was refused")
    moved_box = set(re.findall(r'self\.path\s*[!=]=\s"(/[a-z]+)"',
                               'if self.path == "' + "/state" + '":'))
    assert "/status" not in moved_box, "the rename did not take in the fixture"
    assert sorted(moved_box - {p for _, p in listed}) == ["/state"], (
        "a path renamed in the program alone went unnoticed")
    moved_doc = re.findall(r"(?m)^(GET|POST)\s+(/[a-z]+)", "GET  " + "/state" + "  -> {}")
    assert sorted(moved_box - {p for _, p in moved_doc}) == [], (
        "the same rename carried through the document still reads as a gap")


def _firewall_rules_the_two_paths_put_up():
    """The add-rule lines the setup program runs, and the manual helper's whole text.
    The .iss is saved with a byte-order mark by Inno, hence utf-8-sig."""
    iss = (REPO / "packaging" / "windows-service" / "muezzin-setup.iss").read_text(
        encoding="utf-8-sig")
    helper = (REPO / "packaging" / "windows-service" / "install.ps1").read_text(
        encoding="utf-8")
    return [ln for ln in iss.splitlines() if "firewall add rule" in ln], helper


def test_the_way_the_two_firewall_paths_scope_their_rules_is_the_way_the_document_says():
    """HOW-IT-WORKS makes three claims about the two ways muezzin opens the firewall, in
    one paragraph: the setup program's rules are "keyed to the installed exe rather than to
    a port", the manual helper "scopes each of its rules to its port as well", and "both
    paths scope to the local subnet (`remoteip=localsubnet`, any profile) rather than to the
    *Private* profile". Every one of those is a fact about a token in a shipping file, and
    none of it had been read back. The other firewall guards hold names and counts steady;
    this one holds the scoping, which is the half that decides who can reach the speakers.

    Unpaired, the drift is invisible from either side. A rule widened to the whole network -
    `remoteip` dropped, or `profile=private` typed in - leaves a household install working
    perfectly, so nothing about the machine says the sentence above has become a promise
    about a firewall that no longer exists: the document keeps telling the next reader that
    a shared flat is protected, and SECURITY.md points at that paragraph to read the rules
    back. The reverse drift is just as bad - a rule narrowed to one adapter strands every
    speaker on a network Windows files as Public, which is the failure the paragraph exists
    to warn about."""
    import re

    flat = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8").split())
    up, helper = _firewall_rules_the_two_paths_put_up()
    assert len(up) >= 2, f"only {len(up)} add-rule lines in the setup program"

    claim = re.search(r'scope to the local subnet \(`([^`]+)`, (\w+) profile\)', flat)
    assert claim, (
        "HOW-IT-WORKS no longer spells out how the two firewall paths scope their rules: "
        "the paragraph that reads them back has been reworded and this guard has to follow")
    token, profile = claim.group(1), claim.group(2)

    subnet = token.split("=", 1)[1].lower()
    for line in up:
        netsh = dict(re.findall(r'(\w+)=([^\s"]+)', line))
        assert netsh.get("remoteip", "").lower() == subnet, (
            f"the setup program puts up a rule scoped to {netsh.get('remoteip')!r} while "
            f"HOW-IT-WORKS says {token!r}: {line.strip()}")
        assert netsh.get("profile", "").lower() == profile, (
            f"the setup program puts up a rule on the {netsh.get('profile')} profile while "
            f"HOW-IT-WORKS says {profile} profile: {line.strip()}")
    helper_subnet = re.findall(r"-RemoteAddress\s+(\S+)", helper)
    assert helper_subnet and all(v.lower() == subnet for v in helper_subnet), (
        f"the manual helper scopes to {helper_subnet} while HOW-IT-WORKS says {token!r}")
    helper_profile = re.findall(r"-Profile\s+(\w+)", helper)
    assert helper_profile and all(v.lower() == profile for v in helper_profile), (
        f"the manual helper opens on {helper_profile} profile while HOW-IT-WORKS says "
        f"{profile} profile")

    if "rather than to a port" in flat:
        for line in up:
            assert "program=" in line, f"the setup program keys a rule to nothing: {line}"
            assert "localport=" not in line, (
                f"the setup program scopes by port while HOW-IT-WORKS says it keys to the "
                f"exe rather than to a port: {line.strip()}")
    if "its rules to its port" in flat:
        assert "-LocalPort" in helper, (
            "HOW-IT-WORKS says the manual helper scopes each rule to its port and it no "
            "longer carries -LocalPort")


def test_the_firewall_scoping_guard_follows_a_narrowed_rule():
    """Nothing here insists on localsubnet or on `any`. A path narrowed to one subnet, with
    the document saying the same thing about it, reads as one thing to this guard; a path
    narrowed while the document still promises the subnet stays out. Built from pieces so
    this file cannot match its own patterns."""
    import re

    def scoped(line, helper_line, doc):
        claim = re.search(r'scope to the local subnet \(`([^`]+)`, (\w+) profile\)', doc)
        token, profile = claim.group(1), claim.group(2)
        subnet = token.split("=", 1)[1].lower()
        netsh = dict(re.findall(r'(\w+)=([^\s"]+)', line))
        helper_net = re.findall(r"-RemoteAddress\s+(\S+)", helper_line)
        helper_pro = re.findall(r"-Profile\s+(\w+)", helper_line)
        return (netsh.get("remoteip", "").lower() == subnet
                and netsh.get("profile", "").lower() == profile
                and bool(helper_net) and all(v.lower() == subnet for v in helper_net)
                and bool(helper_pro) and all(v.lower() == profile for v in helper_pro))

    doc = ("Both paths scope to the local subnet (`remoteip=localsub" + "net`, any profile)")
    moved = ('name="x" dir=in action=allow program="a" enable=yes profile=an' + 'y '
             'remoteip=10.0.0.0/24')
    helper_moved = "-Profile An" + "y -RemoteAddress 10.0.0.0/24"
    retyped = doc.replace("localsub" + "net", "10.0.0.0/24")
    assert scoped(moved, helper_moved, retyped), (
        "a subnet both paths agree on and the document names was refused")
    assert not scoped(moved, helper_moved, doc), (
        "the document still promising the old subnet read as current")
    widened = ('name="x" dir=in action=allow program="a" enable=yes profile=an' + 'y '
               'remoteip=an' + 'y')
    assert not scoped(widened, "-Profile An" + "y -RemoteAddress LocalSub" + "net", doc), (
        "a rule opened to the whole network passed a document promising the subnet")


def _commands_a_container_example_starts_with():
    """The `command: [...]` arrays inside the compose examples, as the argument list the
    container will actually be started with."""
    found = []
    for rel in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / rel).read_text(encoding="utf-8")
        for body in _compose_fences(text):
            for inside in re.findall(r'(?m)^\s*command:\s*\[(.*?)\]', body, flags=re.DOTALL):
                args = re.findall(r'"([^"]*)"', inside)
                if args:
                    found.append((rel, args))
    return found


def test_the_arguments_a_container_is_started_with_belong_to_the_command_it_names():
    """A compose `command:` array is a command line the reader never types, which is exactly
    why nothing caught it: the bash-fence guard reads the lines a reader would copy, and this
    is not one of them. Measured on 2026-12-12 all five examples name `daemon` and every flag
    they carry belongs to it, so this lands a pairing rather than a fix.

    Reading the flags meant fixing the helper that answers which flags a subcommand has. It
    took the flags a block declares itself plus the ones a shared helper adds on its behalf,
    but its scan of a helper's body stopped at the first line that was not a flag - and the
    shared panel knobs are introduced by a paragraph of comment. So `--read-only`,
    `--allow-host` and `-c` landed in no subcommand at all, while the HOW-IT-WORKS example
    carries `--read-only` and every example carries `-c`. Written against that mapping, this
    guard would have reported a correct document as broken."""
    declared = _flags_the_parser_declares()
    examples = _commands_a_container_example_starts_with()
    assert len(examples) >= 3, f"only {len(examples)} command arrays read from the examples"

    wrong_command = [(rel, args[0]) for rel, args in examples if args[0] not in declared]
    assert not wrong_command, (
        f"{wrong_command}: a container example starts with something the parser does not "
        "build, so the container exits on a usage error at start")
    misplaced = []
    for rel, args in examples:
        own = declared.get(args[0], set())
        for flag in [a for a in args[1:] if a.startswith("-")]:
            if flag not in own:
                misplaced.append((rel, args[0], flag))
    assert not misplaced, (
        f"{misplaced}: argparse refuses a flag it has not attached to the command typed, so "
        "these containers exit on a usage error the moment they start")
    shared = [flag for _, args in examples for flag in args
              if flag in ("--read-only", "--allow-host")]
    assert shared, (
        "no example carries an option the shared helper attaches, so this guard no longer "
        "proves that helper is read at all")


def test_a_shared_helper_option_lands_on_every_subcommand_that_asks_for_it():
    """The panel knobs are said once, in `add_panel_knobs`, and both `daemon` and `web` ask
    for them, which is how the two subcommands cannot disagree about what the page takes.
    Whoever reads cli.py on the test's behalf has to follow that indirection, and a scan that
    follows it only halfway reports a documented flag as belonging to nothing."""
    declared = _flags_the_parser_declares()
    for knob in ("--read-on" + "ly", "--allow-ho" + "st"):
        for command in ("daemon", "web"):
            assert knob in declared[command], (
                f"{knob} is attached by a shared helper but the scan says {command} does "
                "not answer to it")
    assert "--choose" not in declared["daemon"] and "--web" not in declared["where"], (
        "the scan is handing every subcommand every flag, which makes the guard above vacuous")


def test_the_container_command_guard_follows_a_renamed_flag():
    """No flag name is frozen here. A command array carrying a flag the parser stopped
    building is refused, and the same array carrying a name the parser does build is
    accepted. Built from pieces so this file cannot match its own patterns."""
    def accepts(args, declared):
        own = declared.get(args[0], set())
        return args[0] in declared and all(f in own for f in args[1:] if f.startswith("-"))

    parser = {"daemon": {"-c", "--w" + "eb", "--read-on" + "ly"}}
    assert accepts(["daemon", "-c", "/app/config/muezzin.yaml", "--w" + "eb", "8020",
                    "--read-on" + "ly"], parser), "a valid container command was refused"
    assert not accepts(["daemon", "--re" + "ad-only", "--al", "x"], parser), (
        "a flag the parser does not build read as fine")
    assert not accepts(["daemo" + "ns", "-c", "x"], parser), (
        "a command the parser does not build read as fine")
    assert accepts(["daemon", "--web", "8123"], {"daemon": {"--web"}}), (
        "a shorter command line on the same command was refused")


def _the_commands_this_repository_ships() -> list:
    """The muezzin command lines that start the program on somebody else's machine without
    anyone reading them: the image's CMD and the service definition's <startarguments>."""
    import json
    import xml.etree.ElementTree as ET

    found = []
    docker = (REPO / "Dockerfile").read_text(encoding="utf-8")
    launched = re.search(r"(?m)^CMD (\[.*\])$", docker)
    if launched:
        found.append(("Dockerfile CMD", json.loads(launched.group(1))))
    definition = ET.fromstring(
        (REPO / "packaging" / "windows-service" / "muezzin-service.xml").read_text(
            encoding="utf-8")).find("startarguments")
    if definition is not None and (definition.text or "").strip():
        pairs = re.findall(r'"([^"]*)"|(\S+)', definition.text.strip())
        found.append(("startarguments",
                      [part for pair in pairs for part in pair if part]))
    return found


def _the_profile_each_setup_says_it_wrote() -> dict:
    """Where each platform's own setup puts the profile, read off that setup: the container
    entrypoint writes the starter it then starts against, and install.ps1 builds the folder
    it lays the profile into out of two pieces."""
    entrypoint = (REPO / "docker-entrypoint.sh").read_text(encoding="utf-8")
    written = re.search(r"(?m)^CONFIG=(\S+)$", entrypoint)
    installer = (REPO / "packaging" / "windows-service" / "install.ps1").read_text(
        encoding="utf-8-sig")
    folder = re.search(r'\$data = Join-Path \$env:ProgramData "([^"]+)"', installer)
    leaf = re.search(r'\$configPath = Join-Path \$data "([^"]+)"', installer)
    out = {}
    if written:
        out["Dockerfile CMD"] = written.group(1)
    if folder and leaf:
        out["startarguments"] = "%ProgramData%\\" + folder.group(1) + "\\" + leaf.group(1)
    return out


def test_the_commands_this_repository_ships_start_a_command_the_parser_builds():
    """Two command lines decide how muezzin runs on machines nobody here is sitting at: the
    image's CMD, used when a container starts without one, and the Windows service
    definition's <startarguments>. Neither is typed by a reader and neither sits in a fence,
    so the guards over documents never reach them. Measured on 2026-12-12 both name `daemon`
    and both carry only flags it answers to, so this lands a pairing.

    The other half is the profile each one points at. The entrypoint tests for a file at one
    path, writes a starter there, then execs the daemon the CMD names; install.ps1 builds the
    path from two pieces while the service definition hands WinSW a spelled-out one. If those
    spellings part, the container writes a starter the daemon never reads and comes up on a
    usage error, or the service starts against a profile no install ever created - and the
    message blames a missing file rather than the drift."""
    declared = _flags_the_parser_declares()
    shipped = _the_commands_this_repository_ships()
    assert len(shipped) == 2, f"only these shipped commands read back: {shipped}"
    written = _the_profile_each_setup_says_it_wrote()
    assert set(written) == {where for where, _ in shipped}, (
        "a setup stopped naming the profile it writes, so its path cannot be checked")

    for where, args in shipped:
        assert args, f"{where} is empty, so nothing starts there"
        assert args[0] in declared, (
            f"{where} runs {args[0]!r}, which the parser does not build: whatever starts it "
            "gets a usage error, an exited service or a restarting container")
        own = declared[args[0]]
        stray = [a for a in args[1:] if a.startswith("-") and a not in own]
        assert not stray, (
            f"{where} carries {stray}, which {args[0]} does not answer to, and argparse "
            "refuses a flag it has not attached to the command typed")
        assert "-c" in args, (
            f"{where} names no profile with -c, so it reads whatever the working directory "
            "happens to hold")
        path = args[args.index("-c") + 1]
        assert path == written[where], (
            f"{where} reads its profile at {path!r} while the setup writes it at "
            f"{written[where]!r}: the starter lands where the daemon will not look")


def test_the_shipped_command_guard_follows_a_moved_profile_path():
    """Nothing here freezes a path or a flag. A shipped command pointing at the folder its
    own setup moved to is accepted, and one still dialling the old place is refused. Built
    from pieces so this file cannot match its own patterns."""
    def agrees(command_path, written_path, args, declared):
        own = declared.get(args[0], set())
        return (args[0] in declared
                and all(a in own for a in args[1:] if a.startswith("-"))
                and args[args.index("-c") + 1] == command_path == written_path)

    parser = {"daemon": {"-c", "--w" + "eb"}}
    line = ["daemon", "-c", "/app/conf" + "ig/muezzin.yaml", "--w" + "eb"]
    assert agrees("/app/conf" + "ig/muezzin.yaml", "/app/conf" + "ig/muezzin.yaml",
                  line, parser), "a command and a setup naming the same place were refused"
    assert not agrees("/app/conf" + "ig/muezzin.yaml", "/srv/conf" + "ig/muezzin.yaml",
                      line, parser), (
        "the command still dialling the old folder passed a setup that moved it")
    assert not agrees("/app/conf" + "ig/muezzin.yaml", "/app/conf" + "ig/muezzin.yaml",
                      ["daemon", "-c", "/app/conf" + "ig/muezzin.yaml", "--we" + "b"],
                      {"daemon": {"-c"}}), (
        "a flag the command's own subcommand does not build read as fine")


def _the_stop_a_wrapper_says_the_program_makes() -> dict:
    """What each file wrapping the daemon tells its reader about how the program stops.
    The comment is read as running prose, not line by line: the sentence a reader follows
    wraps across lines, and a claim cut at a line break is a claim the guard would miss."""
    entry = (REPO / "docker-entrypoint.sh").read_text(encoding="utf-8")
    definition = (REPO / "packaging" / "windows-service" / "muezzin-service.xml").read_text(
        encoding="utf-8")
    hash_comments = " ".join(line.lstrip("#").strip()
                             for line in entry.splitlines() if line.lstrip().startswith("#"))
    blocks = [re.sub(r"<!--| -->", " ", block) for block in re.findall(
        r"<!--.*?-->", definition, flags=re.DOTALL)]
    where = {}
    for name, prose in (("docker-entrypoint.sh", hash_comments),
                        ("muezzin-service.xml", " ".join(blocks))):
        flat = " ".join(prose.split())
        if "sigterm" in flat.lower():
            where[name] = flat
    return where


def test_what_the_wrappers_say_about_stopping_matches_the_signal_the_code_hands_out():
    """Two files explain the stop to whoever reads them: the container entrypoint, whose
    whole point is that the signal reaches the daemon, and the WinSW definition, whose reason
    for existing is how a Windows service is stopped. Both were still telling readers that
    muezzin ignores SIGTERM long after cli.py began installing a handler for it, and the
    definition was pointing at HOW-IT-WORKS for a sentence that document never contained.
    Measured and rewritten on 2026-12-12; what lands is the pairing.

    Each comment has to name the function that handles the signal, and that name has to be a
    function in cli.py which actually installs one. So a wrapper still saying "no handler"
    after one was added is refused, and so is one citing a handler the code stopped building -
    the same drift from the other side, and the reason this is not a rule against rewording."""
    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8")
    pattern = re.compile(r"signal\.signal\(\s*signal\.SIGTERM")
    installs = [hit.start() for hit in pattern.finditer(source)]
    starts = [(hit.start(), hit.group(1)) for hit in re.finditer(r"(?m)^def (\w+)\(", source)]
    handlers = []
    for position, name in starts:
        inside = [spot for spot in installs if position < spot]
        if inside and not any(position < other < min(inside) for other, _ in starts):
            handlers.append(name)
    installed = bool(installs)
    defined = [name for _, name in starts if "sig" in name.lower()]

    said = _the_stop_a_wrapper_says_the_program_makes()
    assert len(said) == 2, f"only these files still explain the stop: {sorted(said)}"

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    doc_says_it = bool(re.search(r"SIGTERM|docker stop", doc))

    for name, claim in said.items():
        cited = [word for word in defined if word in claim]
        assert bool(cited) == installed, (
            f"{name} {'names ' + '/'.join(cited) if cited else 'names no handler'} for SIGTERM "
            f"while cli.py {'installs one in ' + handlers[0] if handlers else 'installs none'}")
        if installed and cited:
            assert all(word in handlers for word in cited), (
                f"{name} names {'/'.join(cited)}, which is not the function that installs the "
                "SIGTERM handler in cli.py")
        if "HOW-IT-WORKS" in claim:
            assert doc_says_it, (
                f"{name} sends the reader to HOW-IT-WORKS for a stop claim that document "
                "does not make")


def test_the_stop_claim_guard_follows_a_handler_that_went_away():
    """Nothing freezes a handler or its name: a comment counts as current exactly while the
    function it names is one the code installs a signal handler in. Built from pieces so this
    file cannot match its own patterns."""
    def current(comment, defined_names, installs_a_handler):
        cited = [name for name in defined_names if name in comment]
        return bool(cited) == installs_a_handler

    keeper = "stop_on_sig" + "term"
    assert current("the daemon answers the signal via " + keeper, [keeper], True), (
        "a comment naming the handler that exists was refused")
    assert not current("no part of muezzin traps the signal", [keeper], True), (
        "a comment denying the handler read as current while the code installs one")
    assert current("no part of muezzin traps the signal", [keeper], False), (
        "the same comment was refused on a program with no handler")
    assert not current("the daemon answers via " + keeper, [keeper], False), (
        "a comment promising a handler read as current while none is installed")


def _the_versions_the_licence_table_names() -> dict:
    """Which versions THIRD-PARTY.md says this program was tested against.

    The table's second column is a claim about an environment, not about a
    range: "14.1.1", "0.154.0", "6.0.3". The rows are matched by their
    link-then-number shape so prose tables elsewhere in the file, which name
    people rather than releases, do not read as version claims."""
    text = (REPO / "THIRD-PARTY.md").read_text(encoding="utf-8")
    return {hit.group(1): hit.group(3) for hit in re.finditer(
        r"\[([\w._-]+)\]\(([^)]+)\) \| ([\w.+-]+) \|", text)}


def test_the_licence_table_names_the_versions_this_environment_ran():
    """A licence table's version column is the row that goes stale first.

    THIRD-PARTY.md says which release of each dependency this was tested
    against, and what its licence asks for if you redistribute the two
    together. pyproject floors those packages (">=13.0"), so a bump - a base
    image rebuilt, a fresh venv on a contributor's machine, a security fix
    installed by hand - moves the version every installed copy runs on and
    leaves the table naming a version nobody has run since. The one reading
    that table most carefully is whoever is deciding whether they may ship the
    image with LGPL zeroconf inside it, and they are making that judgement
    about a release that no longer exists here.

    The same table has to cover every runtime requirement: a fifth dependency
    lands with a licence nobody has written down, and the file that answers the
    redistribution question stays silently incomplete. Nothing else in the
    suite reads this file's rows."""
    import sys
    import tomllib
    from importlib import metadata

    rows = _the_versions_the_licence_table_names()
    assert rows, "no version row was read out of the licence table"
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    def requirement_name(spelling: str) -> str:
        return re.split(r"[;>=<!\[]", spelling.strip(), maxsplit=1)[0].strip()

    def distribution_behind(label: str):
        """The distribution a table row's package name refers to. The table names
        projects the way their authors do, so `python-zeroconf` is the row and
        `zeroconf` is what pip installed."""
        for guess in (label, re.sub(r"(?i)^python-", "", label)):
            try:
                return guess, metadata.version(guess)
            except metadata.PackageNotFoundError:
                continue
        return None

    rows = _the_versions_the_licence_table_names()
    assert rows, "no version row was read out of the licence table"
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    resolved = {label: distribution_behind(label) for label in rows}
    named = {found[0].casefold() for found in resolved.values() if found}
    for requirement in project["dependencies"]:
        if requirement_name(requirement).casefold() not in named:
            raise AssertionError(
                f"{requirement_name(requirement)} is a runtime requirement and THIRD-PARTY.md "
                "never names it, so the licence table this project answers redistribution "
                "questions with is incomplete")

    floored = {requirement_name(r).casefold() for r in project["dependencies"] if "win32" in r}
    drifted = []
    for label, claimed in rows.items():
        found = resolved[label]
        if found is None:
            if label.casefold() in floored and "win32" not in sys.platform:
                continue
            raise AssertionError(
                f"{label} is in the licence table but this environment installs no such "
                "distribution, so its version is nothing to compare against")
        dist, running = found
        if running != claimed:
            drifted.append(f"{dist}: the table says {claimed}, this environment runs {running}")
    assert not drifted, (
        "the licence table stopped describing what this environment runs: "
        + ", ".join(drifted))

    dev = project.get("optional-dependencies", {}).get("dev", [])
    oracle = next((r for r in dev if requirement_name(r).casefold() == "adhan"), "")
    for name, claimed in rows.items():
        if name.casefold() == "adhan":
            assert f"=={claimed}" in oracle, (
                f"the table says the oracle was tested at {claimed} while pyproject pins "
                f"{oracle or 'nothing'}")


def test_the_licence_table_guard_follows_a_version_the_project_moved():
    """Carrying the bump through both sides passes, so the table is a pairing
    and not a freeze on the five numbers written today."""

    def current(table: dict, running: dict, requirements: list) -> bool:
        named = {name.casefold() for name in table}
        if any(re.split(r"[;>=<!\[]", r.strip(), maxsplit=1)[0].strip().casefold() not in named
               for r in requirements):
            return False
        return all(claimed == running[name]
                   for name, claimed in table.items() if name in running)

    package = "py" + "chromecast"
    older, newer = "14.1.1", "14.2.0"
    deps = [package + ">=13.0"]
    assert current({package: older}, {package: older}, deps), (
        "a table agreeing with the environment was refused")
    assert not current({package: older}, {package: newer}, deps), (
        "a dependency moved under a table that still names the old release and the guard "
        "let it pass")
    assert current({package: newer}, {package: newer}, deps), (
        "the bump carried through the table and the environment was refused, which would "
        "make the table a frozen number rather than a record")
    assert not current({package: older}, {package: older}, deps + ["zeroconf>=0.130"]), (
        "a runtime dependency with no licence row read as complete")


ORACLE_CLAIMS = ["docs/HOW-IT-WORKS.md", "tests/crosscheck.py"]


def _the_oracle_release_the_documents_name() -> dict[str, str]:
    """Which release of the oracle package each piece of prose names.

    The version is doing work in both sentences rather than decorating them: the
    reason the oracle runs at western longitudes only is a bug in one release of
    `adhan`, so the release named is the reason the check is shaped as it is. The
    shape requires the package name and the number to sit next to each other, so
    the licence table's `| 0.1.1 |` cell and a sentence about a 2.1 minute
    deviation do not read as version claims here."""
    found: dict[str, str] = {}
    for rel in ORACLE_CLAIMS:
        text = (REPO / rel).read_text(encoding="utf-8")
        hits = re.findall(r"adhan(?:\.py)?[`\s]+(\d+\.\d+\.\d+)", text)
        assert hits, f"{rel} no longer names a release of the oracle package next to it"
        assert len(set(hits)) == 1, f"{rel} names {' and '.join(sorted(set(hits)))}"
        found[rel] = hits[0]
    return found


def test_the_oracle_release_the_documents_name_is_the_one_the_suite_installs():
    """Three files name the oracle's release; only two of them were tied together.

    `pyproject.toml` pins `adhan==0.1.1` as the oracle, THIRD-PARTY.md's licence
    table names the same number, and docs/HOW-IT-WORKS.md:1299 and
    tests/crosscheck.py:4 both explain a limitation of the check by that release.
    The table and the pin were already paired; the two sentences were not, so
    measured on 2026-12-12 a bump to the pin - the usual trigger being a security
    fix or an updated base image - leaves the licence table updated and the prose
    still blaming a bug on a release nobody here runs. A person reading the
    sentence then narrows the oracle to western longitudes for a reason that may
    no longer exist, and the eastern hemisphere quietly stops being checked at
    all."""
    import tomllib

    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    dev = project.get("optional-dependencies", {}).get("dev", [])
    pin = next((r for r in dev if re.split(r"[;>=<!\[]", r.strip(), maxsplit=1)[0]
                .strip().casefold() == "adhan"), "")
    assert pin, "pyproject.toml no longer lists the oracle package, so this has no pin to read"
    spelled = re.search(r"==\s*([\d.]+)", pin)
    assert spelled, f"the oracle requirement {pin!r} is not an exact pin"

    claimed = _the_oracle_release_the_documents_name()
    behind = [f"{rel} says {value}" for rel, value in claimed.items()
              if value != spelled.group(1)]
    assert not behind, (
        f"the suite installs {pin} while " + ", ".join(behind) + ": the sentences explain "
        "the oracle's shape by a release this repository no longer runs")


def test_the_oracle_release_guard_follows_a_bump_the_project_made():
    """The bump passing on both sides is the point: the prose is a pairing, not a
    ban on ever raising the oracle."""

    def agrees(pin: str, sentences: dict) -> bool:
        return bool(sentences) and all(value == pin for value in sentences.values())

    here, newer = "0.1." + "1", "0.1." + "2"
    where = "docs/" + "HOW-IT-WORKS.md"
    assert agrees(here, {where: here}), "a document matching the pin was refused"
    assert not agrees(newer, {where: here}), (
        "the pin moved and the sentence still blames the old release, which read as fine")
    assert agrees(newer, {where: newer}), (
        "the bump carried through the pin and the sentence was refused, which would freeze "
        "the number instead of the pairing")


ENDPOINT_DOCS = ["README.md", "SECURITY.md", "config/README.md", "docs/HOW-IT-WORKS.md",
                 "packaging/windows-service/README.md"]


def _the_routes_the_panel_answers() -> dict[str, set[str]]:
    """Every /api path the web panel dispatches, sorted by which handler holds it.

    The two handlers are the only verbs this server implements, so a route's verb is
    decided by which function its `self.path` comparison sits inside.
    """
    source = (REPO / "src" / "muezzin" / "web.py").read_text(encoding="utf-8")
    marks = [(m.group(1).lower(), m.start()) for m in
             re.finditer(r"\n    def do_(GET|POST)\(self\)", source)]
    assert marks, "the panel no longer dispatches a GET or POST handler at all"
    answers: dict[str, set[str]] = {}
    for index, (verb, start) in enumerate(marks):
        end = marks[index + 1][1] if index + 1 < len(marks) else len(source)
        block = source[start:end]
        answers[verb] = {m.group(1) for m in
                         re.finditer(r'self\.path\s*(?:==|\.startswith\()\s*"'
                                     r'(/api/[a-z_/]+)"', block)}
        assert answers[verb], f"the {verb.upper()} handler dispatches no /api route"
    return answers


def _the_routes_the_documents_name() -> list[tuple[str, str, str]]:
    """(file, verb-or-empty, path) for every /api endpoint a document writes down."""
    named: list[tuple[str, str, str]] = []
    for rel in ENDPOINT_DOCS:
        text = (REPO / rel).read_text(encoding="utf-8-sig")
        for line in text.splitlines():
            for spelled, path in re.findall(r"\b(GET|POST)\s+(/api/[a-z_/]+)", line):
                named.append((rel, spelled.lower(), path))
            for path in re.findall(r"(?<!\w)/api/[a-z_/]+", line):
                if not re.search(rf"(GET|POST)\s+{re.escape(path)}\b", line):
                    named.append((rel, "", path))
    return named


def test_the_endpoints_the_documents_name_are_the_ones_the_panel_answers():
    r"""Eight documents write down what to dial at the page, and nothing joined them to the
    dispatcher that answers.

    docs/HOW-IT-WORKS.md:151 says the page records a setting through `POST /api/audio`,
    :167 that a Cast device pulls the clip with `GET /api/clip`, :231 that adding a box is
    `POST /api/box/add`, :634-645 that the library is edited through `POST
    /api/library/hold`, `insert` and `delete`; packaging/windows-service/README.md:59 reads
    a build number out of `/api/state`. web.py:2652 and :2715 hold the two handlers, and
    inside them the route is whichever string `self.path` is compared against.

    Nothing in this file had ever read one of those paths out of either side. Drop a route
    or move it from the POST handler to the GET one and every document keeps telling a
    person to send a request that comes back 404, or a form body the GET handler never
    parses, and the sentence that explains how the page works becomes a description of a
    server that does not exist. A 404 in the panel's log is the only symptom, with no line
    naming the document that caused it.

    The verb is part of the claim, which is why this reads the handler a comparison sits in
    rather than just the path. And it stays a pairing: renaming a route in web.py and in
    every document that names it keeps it, and a route the documents never mention is fine,
    because not every endpoint is worth a paragraph."""
    answers = _the_routes_the_panel_answers()
    named = _the_routes_the_documents_name()
    assert named, "no document names an /api endpoint, so this pairing would prove nothing"
    everywhere = set().union(*answers.values())
    unknown = sorted({(rel, path) for rel, verb, path in named if path not in everywhere})
    assert not unknown, (
        f"documents name endpoints the panel does not dispatch: {unknown}; it answers "
        f"{sorted(everywhere)}")
    misplaced = sorted({(rel, verb.upper(), path) for rel, verb, path in named
                        if verb and path in everywhere and path not in answers[verb]})
    assert not misplaced, (
        f"documents send a verb the route is not dispatched under: {misplaced}; "
        f"GET holds {sorted(answers['get'])} and POST {sorted(answers['post'])}")


def test_the_endpoint_guard_follows_a_route_the_panel_renamed():
    """A route renamed in the code and in every document that names it is a rename."""

    def current(named, answers):
        everywhere = set().union(*answers.values())
        for _rel, verb, path in named:
            if path not in everywhere:
                return False
            if verb and path not in answers[verb]:
                return False
        return True

    library = "/api/library/" + "hold"
    state = "/api/" + "state"
    answers = {"get": {state}, "post": {library}}
    named = [("a", "post", library), ("b", "get", state), ("c", "", state)]
    assert current(named, answers), "documents agreeing with the dispatcher were refused"
    assert not current(named, {"get": {state}, "post": set()}), (
        "a route that left the dispatcher altogether read as still documented")


# A comment, a test docstring and a document all point at each other by number:
# `config.py:65` is the shape. The number was true the day it was typed and
# nothing has kept it true since, so a file that grows a line at the top leaves
# every pointer below it naming something else, and the only symptom is a reader
# who goes to the line, finds an unrelated statement, and stops trusting the file.
CITED = re.compile(r"\b([A-Za-z0-9_-]+\.(?:py|md|yaml|yml|sh|ps1|iss|toml|xml|spec)):"
                    r"(\d+)")

# Folders a pointer can never mean: the environment these tests run inside, and
# what a build or a run leaves behind.
_NOT_THE_SOURCE = {".git", ".venv", ".pytest_cache", "__pycache__", "build", "dist", "out"}

# The three citation guards below each count what they read, and the sentences
# introducing them carried figures nobody kept true: one claimed a number that was
# three times too small the day it was written. The counts now live here once, and
# each guard refuses the moment it counts something else - so adding a citation,
# deleting a file, or rewording a pointer means bumping the figure in this one
# place. Same bargain pyproject.toml strikes with the lint set. "Written-in file"
# now includes `muezzin.spec`: the build recipe is prose too, and test_release.py
# already points a line range at it.
_THE_FIGURES_THE_CITATION_GUARDS_PRICE = {
    "pointers": 177,  # `name.ext:NNN` written anywhere in a written-in file
    "spans": 106,     # `name.ext:NNN-NNN`, whose far end used to go unread
    "bare": 15,       # the trailing `and :NNN` numbers that never repeat the file name
}


def _the_files_whose_pointers_this_guard_reads():
    """Every written-in file in the repo: source, document, and the build recipe."""

    return [
        path for path in sorted(REPO.rglob("*"))
        if path.is_file()
        and path.suffix in {".py", ".md", ".yaml", ".yml", ".sh", ".ps1", ".iss", ".toml",
                            ".xml", ".spec"}
        and not _NOT_THE_SOURCE & set(path.relative_to(REPO).parts)
    ]


def _the_pointers_made_by(text):
    """Each `name.ext:NNN` in the text, leaving out the ones inside a path.

    A pointer with a slash in front of the file name - `controllers/receiver.py`
    in the ledger's quotation of someone else's library - is not this repo's file
    and is not this guard's business.
    """

    return [
        (match.group(1), int(match.group(2)))
        for match in CITED.finditer(text)
        if not text[:match.start()].endswith("/")
    ]


def test_every_line_number_the_repo_points_at_still_has_something_on_it():
    """Every line number written into this repo's prose and docstrings resolves.

    The pair is one-sided today: the number is read by a person, and no test ever
    opened the file it pointed at, so drift in either half is silent. A file
    gaining a line at the top moves what every later pointer means; a file renamed
    leaves the pointer naming nothing at all; a pointer that lands on a blank line
    is the same failure one step later, and reads like a joke rather than a claim.

    A name that several files share - `README.md` is written in three places -
    passes if any file of that name still has something on the line, because the
    sentence around the pointer says which one was meant.
    """

    sources = _the_files_whose_pointers_this_guard_reads()
    lines_of = {path: path.read_text(encoding="utf-8-sig").splitlines() for path in sources}

    broken = []
    seen = 0
    for path in sources:
        for name, line in _the_pointers_made_by("\n".join(lines_of[path])):
            seen += 1
            holding = [other for other in lines_of if other.name == name]
            if not holding:
                broken.append(f"{path.name} points at {name}, which nothing here is called")
            elif not any(1 <= line <= len(lines_of[other]) and lines_of[other][line - 1].strip()
                         for other in holding):
                broken.append(f"{path.name} points at line {line} of {name}, and every file "
                              f"called {name} either stops short of that line or has a blank "
                              "on it")
    assert seen == _THE_FIGURES_THE_CITATION_GUARDS_PRICE["pointers"], (
        f"this guard read {seen} pointers, and the figure it prices is "
        f"{_THE_FIGURES_THE_CITATION_GUARDS_PRICE['pointers']}: someone added, deleted or "
        "reworded a citation, so bump the figure in that one table along with the change")
    assert not broken, "; ".join(broken)


def test_the_pointer_guard_follows_a_file_its_pointers_moved_past():
    """A pointer updated along with the line it points at is not a broken pointer."""

    def current(pointers, files):
        for name, line in pointers:
            if name not in files:
                return False
            if not 1 <= line <= len(files[name]) or not files[name][line - 1].strip():
                return False
        return True

    moved = ["x = 1", "", "# what the panel prints", "print(what)"]
    assert current([("b.py", 4), ("b.py", 1)], {"b.py": moved}), (
        "a pointer still on a line with something on it was refused")
    assert not current([("b.py", 2)], {"b.py": moved}), (
        "a pointer that moved onto a blank line read as fine")
    assert not current([("b.py", 9)], {"b.py": moved}), (
        "a pointer past the end of the file read as fine")
    assert not current([("c.py", 4)], {"b.py": moved}), (
        "a pointer at a file that no longer has that name read as fine")


# The guard above reads the first number of a span and stops. A span is written as
# "lines A through B of that file", and the second number is the part that goes
# quietly wrong: the file grows, whoever edits reads the start as still true, and
# the far end drifts onto a blank line or - worse - below the start, which is the
# shape a range has when its endpoints were swapped and nobody looked.
RANGED = re.compile(r"\b((?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:py|md|yaml|yml|sh|"
                    r"ps1|iss|toml|xml|spec)):(\d+)-(\d+)")


def _the_ranges_named_by(text):
    """Each `name.ext:A-B` in the text, with the folder spelled out when the writer spelled it."""

    return [
        (match.group(1), int(match.group(2)), int(match.group(3)))
        for match in RANGED.finditer(text)
    ]


def test_every_line_range_the_repo_points_at_is_a_range_that_exists():
    """The far end of a span gets no reader at all: a person follows the first number,
    sees something on it, and walks away believing the span too.

    So this checks the three ways a span lies while its start still looks fine - the
    two endpoints written the wrong way round, a far end past the end of the file, and
    a far end that landed on a blank line after the paragraph it describes moved. A
    citation that spells out its folder (`docs/HOW-IT-WORKS.md`) is followed to that
    one file; a bare shared name (`README.md` is written in three places) passes if any
    file of that name carries the span, for the same reason the pointer guard allows
    it: the sentence around the citation says which one was meant.
    """

    sources = _the_files_whose_pointers_this_guard_reads()
    lines_of = {path: path.read_text(encoding="utf-8-sig").splitlines() for path in sources}

    broken = []
    seen = 0
    for path in sources:
        for name, start, end in _the_ranges_named_by("\n".join(lines_of[path])):
            seen += 1
            holding = ([other for other in lines_of
                        if other.relative_to(REPO).as_posix() == name] if "/" in name
                       else [other for other in lines_of if other.name == name])
            if not holding:
                broken.append(f"{path.name} spans {name}, which nothing here is called")
            elif end < start:
                broken.append(f"{path.name} spans {name} from line {start} to {end}, which is "
                              "not a range: the far end is before the near one")
            elif not any(1 <= start <= end <= len(lines_of[other])
                         and lines_of[other][start - 1].strip()
                         and lines_of[other][end - 1].strip() for other in holding):
                broken.append(f"{path.name} spans lines {start}-{end} of {name}, and every "
                              "file called that stops short of the far end or has a blank on "
                              "one of the two")
    assert seen == _THE_FIGURES_THE_CITATION_GUARDS_PRICE["spans"], (
        f"this guard read {seen} spans, and the figure it prices is "
        f"{_THE_FIGURES_THE_CITATION_GUARDS_PRICE['spans']}: a span was written, rewritten or "
        "deleted, so bump the figure in that one table along with the change")
    assert not broken, "; ".join(broken)


def test_the_range_guard_follows_a_span_whose_paragraph_moved():
    """A span whose far end was retyped when the text under it moved is a kept span."""

    def current(spans, files):
        for name, start, end in spans:
            if name not in files or end < start:
                return False
            if not 1 <= start <= end <= len(files[name]):
                return False
            if not files[name][start - 1].strip() or not files[name][end - 1].strip():
                return False
        return True

    page = ["# heading", "the claim", "the reason", "", "next section"]
    assert current([("a.md", 2, 3)], {"a.md": page}), "a span over two real lines was refused"
    assert not current([("a.md", 3, 2)], {"a.md": page}), "endpoints the wrong way round read as fine"
    assert not current([("a.md", 2, 4)], {"a.md": page}), "a far end that moved onto a blank read as fine"
    assert not current([("a.md", 2, 9)], {"a.md": page}), "a far end past the end of the file read as fine"


# The second and later numbers of one citation are the ones nobody writes down twice:
# "cli.py line 571 and line 582" spends its characters naming the file once and then
# trusts a bare number. Both guards above need a file name in front of the colon, so a
# bare number is a pointer that no test has ever opened - and it is the half that stays
# unedited when the file is re-flowed, because the sentence reads fine either way.
CONTINUED = re.compile(
    r"\b((?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:py|md|yaml|yml|sh|ps1|iss|toml|xml|"
    r"spec)):"
    r"(\d+(?:\s*(?:,|and|through|to)\s*:\d+)*)")
_AFTER_THE_FIRST = re.compile(r"\s*(?:,|and|through|to)\s*:(\d+)")


def _the_number_lists_this_citation_writes(text):
    """Each citation that names a file once and then several bare numbers after it."""

    return [
        (match.group(1), int(re.match(r"\d+", match.group(2)).group()),
         [int(n) for n in _AFTER_THE_FIRST.findall(match.group(2))])
        for match in CONTINUED.finditer(text)
        if _AFTER_THE_FIRST.findall(match.group(2))
    ]


def test_every_bare_line_number_after_a_named_pointer_still_has_something_on_it():
    """Nine citations say "line N of that file and line M"; the second number is a
    pointer no guard reads, because a file name never stands in front of it.

    Each one resolves: the numbers are read against the file the citation named, and
    a bare number that lands past the end of that file, or on a blank line, is the same
    silent drift the pointer guard was written for. A citation that spells out its
    folder is followed to that file, and a shared name passes if any file of that name
    carries all the numbers, as in the two guards above.
    """

    sources = _the_files_whose_pointers_this_guard_reads()
    lines_of = {path: path.read_text(encoding="utf-8-sig").splitlines() for path in sources}

    broken = []
    seen = 0
    for path in sources:
        for name, first, rest in _the_number_lists_this_citation_writes("\n".join(lines_of[path])):
            seen += len(rest)
            holding = ([other for other in lines_of
                        if other.relative_to(REPO).as_posix() == name] if "/" in name
                       else [other for other in lines_of if other.name == name])
            if not holding:
                broken.append(f"{path.name} continues {name}, which nothing here is called")
            elif not any(all(1 <= n <= len(lines_of[other]) and lines_of[other][n - 1].strip()
                             for n in [first] + rest) for other in holding):
                broken.append(f"{path.name} points at lines {first} and {', '.join(map(str, rest))}"
                              f" of {name}, and every file called that stops short of one of "
                              "them or has a blank on one")
    assert seen == _THE_FIGURES_THE_CITATION_GUARDS_PRICE["bare"], (
        f"this guard read {seen} bare continuation numbers, and the figure it prices is "
        f"{_THE_FIGURES_THE_CITATION_GUARDS_PRICE['bare']}: a citation gained or lost a "
        "number, so bump the figure in that one table along with the change")
    assert not broken, "; ".join(broken)


def test_the_continued_pointer_guard_follows_a_number_it_kept_up_with():
    """A bare number retyped when the line under it moved is a kept pointer."""

    def current(named, first, rest, files):
        if named not in files:
            return False
        return all(1 <= n <= len(files[named]) and files[named][n - 1].strip()
                   for n in [first] + rest)

    code = ["print(one)", "", "print(two)", "print(three)"]
    assert current("a.py", 1, [3, 4], {"a.py": code}), "numbers on real lines were refused"
    assert not current("a.py", 1, [2], {"a.py": code}), "a bare number on a blank read as fine"
    assert not current("a.py", 1, [9], {"a.py": code}), "a bare number past the end read as fine"


# A name spelled with a capital and a dot - `Panel.test_play` - is the prose saying
# "this is the code". The class half is what goes stale, because the file a person
# opens is `web.py`, and the word in it is `WebPanel`.
DOTTED = ("README.md", "SECURITY.md", "THIRD-PARTY.md", "docs/HOW-IT-WORKS.md",
          "config/README.md", "media/README.md", "packaging/windows-service/README.md")


def _the_dotted_claims_the_documents_make():
    """Each `` `Class.method` `` the written documents name, with where it was said."""

    claims = []
    for name in DOTTED:
        path = REPO / name
        for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for match in re.finditer(r"`([A-Z][a-z][A-Za-z0-9]*)\.([a-z_][a-z0-9_]*)`", text):
                claims.append((match.group(1), match.group(2), f"{name}:{line}"))
    return claims


def _the_names_the_program_answers_to():
    """Each class and each `def` in `src/muezzin`, as one set of spellings."""

    names: set = set()
    for path in sorted((REPO / "src" / "muezzin").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        names.update(re.findall(r"^class ([A-Z][\w]*)", text, re.MULTILINE))
        names.update(re.findall(r"^\s*def ([a-z_][\w]*)", text, re.MULTILINE))
    return names


def test_a_document_that_names_a_method_names_one_the_program_has():
    """HOW-IT-WORKS.md:626 sent a test press to `Panel.test_play`. The method is real
    (`web.py:1075`); the class is not - the module spells itself `WebPanel`, at `web.py:571`,
    and nothing in this repository has ever been called `Panel`.

    That is the shape this is worth catching: the sentence reads as a pointer into the code,
    and a reader who follows it searches `web.py` for a word that is not in it, at the moment
    they are trying to find why a test press did what it did. A class renamed and the sentence
    left behind is the same failure one edit later, and neither half announces itself: the
    suite passes because the method still exists, and the document keeps pointing nowhere.

    So the pair is the documents against the names the modules answer to, both halves read
    live rather than written down here."""

    claims = _the_dotted_claims_the_documents_make()
    names = _the_names_the_program_answers_to()
    assert claims, "no document spells a `Class.method` at all, so this guard reads nothing"
    assert names, "no class and no def found under src/muezzin, so this guard has nothing " \
                  "to compare against"
    wrong = [f"{where} says {cls}.{method}" for cls, method, where in claims
             if cls not in names or method not in names]
    assert not wrong, "; ".join(wrong) + (
        ": the program has no such name, so the sentence is not a pointer into this code")


def test_the_dotted_name_guard_follows_a_method_the_project_renamed():
    """Renaming the method and carrying the sentence along with it is one change, and the
    guard takes it. It pairs the prose to the module; it does not freeze either word."""

    def agrees(claims, names):
        return [f"{cls}.{method}" for cls, method in claims
                if cls not in names or method not in names]

    panel = "Web" + "Panel"
    play = "test_" + "play"
    assert not agrees([(panel, play)], {panel, play}), (
        "the document as it now stands was refused")
    alone = agrees([(panel, "test_out")], {panel, play})
    assert alone == [panel + ".test_out"], (
        "a method renamed in the module while the sentence still names the old one read as "
        "a pointer into this code")
    assert not agrees([(panel, "test_out")], {panel, "test_out"}), (
        "the rename carried through the module and the sentence has to read as fine")


# The places a person, or a job, is told to install an extra. A group no sentence
# names and no module imports is not an option on offer; it is a leftover.
EXTRA_READERS = DOCS + [".github/workflows/ci.yml", ".github/workflows/image.yml",
                        "packaging/windows-service/README.md"]




def _the_extras_pyproject_offers() -> dict:
    """Each `[project.optional-dependencies]` group, as {name: [requirements]}."""
    import tomllib

    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {name: list(reqs) for name, reqs in project.get("optional-dependencies", {}).items()}


def _the_extras_the_repository_names() -> dict:
    """Each `.[name]` spelling these files install, as {name: [where, ...]}."""

    found: dict = {}
    for name in EXTRA_READERS:
        path = REPO / name
        assert path.exists(), (
            f"{name} is in EXTRA_READERS but the repository has no such file, so the install "
            "instruction this pairing reads has stopped being read at all")
        for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in re.finditer(r"\.\[([a-z][a-z0-9-]*)\]", text):
                found.setdefault(match.group(1), []).append(f"{name}:{line}")
    return found


def test_the_lists_of_documents_name_files_the_repository_has():
    """A guard over the documents is only as wide as its file list, and a list entry that
    points at nothing narrows the guard without saying so.

    `EXTRA_READERS` named `packaging/README.md`, measured on 2026-12-12: the only file under
    `packaging/` with prose in it is `packaging/windows-service/README.md`, and the reader
    that walks the list skipped the missing name in silence. The same silence is what makes a
    rename dangerous: `media/README.md` moved to `media/HOW-TO.md`, the sentence about
    `.[audio]` travels with it, the list keeps naming the old path, and the extra stops being
    checked while the test stays green. The lists are a claim about which files a person reads,
    so the repository has to have them."""
    lists = {"DOCS": DOCS, "EXTRA_READERS": EXTRA_READERS}
    absent = [f"{label} names {name}" for label, names in lists.items()
              for name in names if not (REPO / name).exists()]
    assert not absent, ("no such file to read: " + "; ".join(absent))


def test_the_document_list_guard_follows_a_file_the_project_renamed():
    """Renaming the document and updating the list that names it is one change, not a
    violation: the guard pairs the list to the repository rather than freezing the names."""

    def agrees(listed, files):
        return all(name in files for name in listed)

    page = "media/" + "README.md"
    assert agrees([page], {page}), "a list matching the repository was refused"
    assert not agrees([page], {"media/" + "HOW-TO.md": ""}), (
        "a document renamed while the list still names the old path read as fine")
    moved = "media/" + "HOW-TO.md"
    assert agrees([moved], {moved}), (
        "the rename carried through the document and the list has to read as fine")


def test_every_extra_the_package_offers_is_one_somebody_is_told_to_install():
    """`pip install -e .[dev]` is the only way an optional group reaches a person, and
    pyproject is the only place the groups are defined. The two lists have to agree.

    `audio = ["PyAudioWPatch>=0.2.12"]` was defined with a comment about "microphone /
    loopback capture and non-Windows playback experiments", and nothing else in this
    repository mentioned it: no document tells anyone to install it, CI installs `.[dev]`
    alone, and no module under `src/muezzin` imports it - `localplay.py` asks for sound
    with ctypes, subprocess and shutil. So the offer advertised a feature the program
    does not have, and anyone who took it installed a package muezzin never loads, while
    the licence table in THIRD-PARTY.md - paired to the base dependencies by the test
    above - never had to name what that extra pulled in.

    A group that is named but not offered is the other half: a README line telling
    people to install `.[sound]` promises something `pip` refuses to give them."""

    offered = _the_extras_pyproject_offers()
    named = _the_extras_the_repository_names()
    assert offered, "pyproject.toml declares no optional groups at all"
    assert named, (
        f"no file among {EXTRA_READERS} spells an installable extra as `.[name]`, so the "
        "half of this pairing that says what a person is offered has stopped being read")
    unclaimed = sorted(set(offered) - set(named))
    assert not unclaimed, (
        f"pyproject offers {unclaimed}, which no document or workflow here ever tells a "
        "person to install and no module imports: an extra nobody is pointed at is a "
        "promise about a feature this program does not ship")
    missing = sorted(set(named) - set(offered))
    assert not missing, (
        f"the repository tells people to install {missing}, which pyproject does not offer")


def test_the_extra_guard_follows_a_group_that_was_renamed():
    """An extra renamed in pyproject and in the sentence that recommends it is a rename,
    not a dangling offer; the guard pairs the two lists, it does not freeze the names."""

    def verdict(offered, named):
        return sorted(set(offered) - set(named)), sorted(set(named) - set(offered))

    assert verdict({"dev": [], "audio": []}, {"dev": []}) == (["audio"], []), (
        "an offered group nobody names read as fine")
    assert verdict({"capture": []}, {"dev": []}) == (["capture"], ["dev"]), (
        "a group renamed in pyproject alone read as fine")
    assert verdict({"capture": []}, {"capture": []}) == ([], []), (
        "the same rename carried through the package and the sentence has to read as fine")
    assert verdict({"dev": [], "capture": []}, {"dev": [], "capture": []}) == ([], []), (
        "a new extra that is documented too was refused: this pairs the lists, it does "
        "not cap how many groups may exist")


def _the_accuracy_figures_the_document_prints():
    """The two worst-deviation figures HOW-IT-WORKS states, in the order it states them."""

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    return re.findall(r"Worst deviation \*\*([\d.]+) minutes?\*\*", doc)


def test_the_accuracy_figures_the_document_prints_are_measured_here():
    """HOW-IT-WORKS claims the calculation is accurate, and says so with two numbers: the
    worst deviation against the independent oracle, and the worst deviation against the
    published timetables. Both are what running `tests/crosscheck.py` prints, and nothing
    compared the sentence to that run. A case added there, or a date in one moved, changes
    both figures, and the page goes on promising a deviation nobody can reproduce - while
    the suite stays green, because it never asks what the crosscheck answers now.

    So the guard runs the same script and re-reads the same sentence. It pairs them, and it
    reads the count of oracle combinations in that sentence the same way."""

    import crosscheck

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    quoted = _the_accuracy_figures_the_document_prints()
    assert len(quoted) == 2, (
        f"the accuracy section quotes {len(quoted)} worst-deviation figures, not the two "
        "this guard reads: an oracle figure and a published-timetable figure")
    measured = [round(crosscheck.worst, 1), round(crosscheck.pub_worst, 1)]
    stale = [f"the document says {q} minutes where the crosscheck measures {m}"
             for q, m in zip(quoted, measured) if float(q) != m]

    said = re.search(r"over\s+(\w+)\s+method\s*/\s*asr-shadow\s*/\s*date\s+combinations", doc)
    assert said, (
        "the accuracy section no longer says how many oracle combinations it ran, and this "
        "guard is what keeps that count equal to the cases crosscheck.py actually walks")
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
    assert said.group(1) in words, f"the section counts combinations as {said.group(1)!r}"
    if words[said.group(1)] != len(crosscheck.ORACLE_CASES):
        stale.append(f"the document says {said.group(1)} oracle combinations and "
                     f"crosscheck.py walks {len(crosscheck.ORACLE_CASES)}")
    assert not stale, "; ".join(stale)


def test_the_accuracy_figure_guard_follows_a_case_that_moved():
    """The guard does not hold 2.1 or 1.7 in place. A crosscheck case moved, with the two
    figures in the document rewritten to what it measures now, reads as consistent to it.
    Built from pieces so this file cannot match its own patterns."""

    def verdict(quoted, measured, cases_said, cases_walked):
        bad = [f"{q} vs {m}" for q, m in zip(quoted, measured) if float(q) != m]
        if cases_said != cases_walked:
            bad.append("combination count")
        return bad

    assert verdict(["2.1", "1.7"], [2.2, 1.7], 4, 4), "a moved oracle figure read as fine"
    assert verdict(["2.1", "1.7"], [2.1, 1.9], 4, 4), "a moved published figure read as fine"
    assert verdict(["2.1", "1.7"], [2.1, 1.7], 4, 5), "an added case read as fine"
    moved = "2." + "2", "1." + "9"
    assert not verdict(list(moved), [2.2, 1.9], 5, 5), (
        "a case moved in crosscheck and restated in the document was refused: the guard "
        "pairs the sentence with the run, it does not freeze either figure")


def _the_safety_sentence_about_what_a_box_answers():
    """The one sentence in the box section that counts the routes out loud, plus the paths
    it names. Read from the paragraph that starts the safety argument, not the curl block,
    because the block was already paired and the sentence was not."""
    import re

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    para = next((block for block in doc.split("\n\n")
                 if "dumb on purpose" in block and "answers" in block), None)
    if para is None:
        return None, []
    said = re.search(r"answers\s+(one|two|three|four|five|six|seven)", para)
    named = re.findall(r"`(GET|POST)\s+(/[a-z]+)`", para)
    count = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7}[said.group(1)] if said else None
    return count, named


def test_the_sentence_that_counts_the_box_routes_counts_what_the_box_answers():
    """docs/HOW-IT-WORKS.md spends its safety argument on the box answering as little as
    possible, and says so by counting: it names the routes a room needs and states how many
    there are. The curl block above it is paired with box.py already; this sentence is the
    claim a reader carries away, and nothing read it back.

    Measured on 2026-12-12 the paragraph said the box had three routes - ping, status, play
    - and that "There is no route to interrupt a play once it started", while box.py:201
    answers POST /stop and the same document prints it 70 lines earlier as the route the
    daemon presses when a call is stopped early. The safety sentence was the one place in
    the repo that promised the opposite of a route the program has, in a section whose whole
    point is what the wire can and cannot do.

    So the count and the named paths are both read against the branches in box.py: a route
    added, dropped or renamed has to be restated here, in both halves of the sentence."""
    import re

    count, named = _the_safety_sentence_about_what_a_box_answers()
    assert count is not None and named, (
        "the box section no longer counts its routes out loud, which is the sentence a "
        "reader remembers about what the wire can reach"
    )
    box = (REPO / "src" / "muezzin" / "box.py").read_text(encoding="utf-8")
    answered = set(re.findall(r'self\.path\s*[!=]=\s"(/[a-z]+)"', box))
    assert answered, "box.py no longer routes by comparing self.path, so this guard is blind"

    stale = sorted(answered ^ {path for _, path in named})
    assert not stale, (
        f"the safety paragraph names {' '.join(sorted({p for _, p in named}))} and the box "
        f"answers {' '.join(sorted(answered))}; what is out of step is {' '.join(stale)}"
    )
    assert count == len(answered), (
        f"the paragraph says the box answers {count} routes and box.py answers "
        f"{len(answered)}: a reader is told a number the program does not have"
    )


def test_the_box_route_count_guard_follows_a_route_the_project_moved():
    """Pairing, not a frozen protocol. A route renamed in box.py and restated in the
    sentence - count and names together - reads as fine; only one half moving is caught.
    Built from pieces so this file cannot match its own patterns."""
    import re

    def verdict(sentence, answered):
        said = re.search(r"answers\s+(one|two|three|four|five)", sentence)
        named = {path for _, path in re.findall(r"`(GET|POST)\s+(/[a-z]+)`", sentence)}
        words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        problems = sorted(answered ^ named)
        if said is None or words[said.group(1)] != len(answered):
            problems.append("count")
        return problems

    today = {"/pi" + "ng", "/st" + "atus", "/pl" + "ay", "/st" + "op"}
    sentence = ("The box answers four: `GET /pi" + "ng` and `GET /st" + "atus` only answer, "
                "`POST /pl" + "ay` plays, and `POST /st" + "op` silences")
    assert verdict(sentence, today) == [], "today's sentence and box.py were refused"

    moved_box = today - {"/st" + "op"} | {"/pi" + "pe"}
    assert verdict(sentence, moved_box) == ["/pi" + "pe", "/st" + "op"], (
        "a route renamed in the program alone still read as a kept promise")
    dropped = today - {"/st" + "op"}
    assert verdict(sentence, dropped) == ["/st" + "op", "count"], (
        "a route the box stopped answering left the stated count alone")

    moved_sentence = ("The box answers four: `GET /pi" + "ng` and `GET /st" + "atus` only "
                      "answer, `POST /pl" + "ay` plays, and `POST /pi" + "pe` silences")
    assert verdict(moved_sentence, moved_box) == [], (
        "the same rename carried through box.py and the sentence was refused: the guard "
        "pairs the claim with the routes, it does not freeze their names")


# How many discovery helpers the comment below the scan constants is counting, and the figure
# they all three write down rather than borrowing from the constants above them.
HELPER_COUNT = re.compile(r"The (\w+) discovery helpers? below keep their own ([\d.]+)")


def _the_helper_sentence_and_the_helpers_it_counts():
    """(the count the comment states, the figure it states, the helpers that actually keep
    that figure, and the figure `muezzin devices --timeout` arrives with)."""

    source = (REPO / "src" / "muezzin" / "backends.py").read_text(encoding="utf-8")
    said = HELPER_COUNT.search(source)
    assert said, (
        "nothing in backends.py says how many discovery helpers keep their own wait, so the "
        "sentence this guard reads has moved out from under it")
    figure = said.group(2)
    below = source[source.index(said.group(0)):]
    helpers = re.findall(r"def (\w+)\([^)]*timeout: float = " + re.escape(figure), below)
    cli = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8")
    dialed = re.findall(r'--timeout", type=float, default=([\d.]+)', cli)
    return said.group(1), figure, helpers, dialed


def test_the_comment_counting_discovery_helpers_counts_the_ones_that_are_there():
    """`src/muezzin/backends.py:1697` is the note that stops a reader merging the scan
    constants and the per-helper defaults into one number, and it counts the helpers on the
    way: "The two discovery helpers below keep their own 4.0 ... which is what `muezzin
    devices --timeout` arrives with."

    Measured on 2026-12-13, three helpers below that line keep their own 4.0 - `browse_service`,
    `discover_cast` and `discover_boxes` - and the comment still says two. The count is the part
    that rots: a fourth helper added beside them would leave the sentence reading as if one of
    the three had no default at all, which is exactly the misreading the note exists to prevent.
    The figure it carries is the other half, because the sentence ties it to the CLI: `muezzin
    devices --timeout` defaults to 4.0, and if that moved while the helpers stayed, the note
    would be describing a command nobody runs."""

    word, figure, helpers, dialed = _the_helper_sentence_and_the_helpers_it_counts()
    assert len(helpers) >= 2, (
        f"only {helpers} keep a wait of their own below that sentence, which stopped being a "
        "worth-counting fact about this file")
    assert _figure(word, "the backends.py comment") == len(helpers), (
        f"backends.py counts {len(helpers)} discovery helpers keeping their own {figure} "
        f"({', '.join(helpers)}) while the sentence above them says {_figure(word, 'it')}")
    assert dialed == [figure], (
        f"the sentence promises its own {figure} is what `muezzin devices --timeout` arrives "
        f"with, and the command arrives with {dialed}")


def test_the_helper_count_guard_follows_a_helper_the_file_added():
    """Pairing, not a frozen three: a helper added with its own wait and the sentence counting
    it reads as fine, and the same helper with the sentence left behind does not. Built from
    literal names so this file never reads backends.py for its own patterns."""

    def verdict(word, figure, helpers, dialed):
        wrong = []
        if NUMBER_WORDS[word] != len(helpers):
            wrong.append("count")
        if dialed != [figure]:
            wrong.append("figure")
        return wrong

    three = ["brow" + "se", "cast", "box" + "es"]
    assert verdict("three", "4.0", three, ["4.0"]) == [], \
        "the sentence and the file as shipped were refused"
    four = three + ["lis" + "ten"]
    assert verdict("three", "4.0", four, ["4.0"]) == ["count"], \
        "a helper added with its own wait while the sentence still said three has to read wrong"
    assert verdict("four", "4.0", four, ["4.0"]) == [], \
        "the same helper counted through the sentence is a change, and it has to pass"
    assert verdict("three", "4.0", three, ["7.5"]) == ["figure"], \
        "the command arriving with another wait while the note still names 4.0 has to read wrong"
    assert verdict("three", "7.5", three, ["7.5"]) == [], \
        "the figure carried through the note as well is a change, and it has to pass"


def _the_preset_rows_the_readme_prints():
    """(the number the README says its table holds, and the rows: names, Fajr cell, Isha cell)."""

    text = (REPO / "README.md").read_text(encoding="utf-8")
    said = re.search(r"The (\d+) presets below", text)
    assert said, "the README no longer says how many presets the table below it holds"
    rows, named = [], []
    for line in text[said.end():].splitlines():
        if not line.startswith("|"):
            if named:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or "---" in cells[0] or "preset" in cells[0].lower():
            continue
        names = re.findall(r"`([a-z0-9_]+)`", cells[0])
        if not names:
            continue
        named.extend(names)
        rows.append((names, cells[1], cells[2]))
    return int(said.group(1)), named, rows


def _the_angles_a_cell_names(cell: str) -> set:
    return {float(hit) for hit in re.findall(r"\d+(?:\.\d+)?", cell)}


def test_the_preset_table_the_readme_prints_is_the_table_the_package_ships():
    """`README.md:124` says "The 18 presets below are starting points", and the table under it
    names them and states the two angles each one is built from: `| `mwls` | 18° | 17° |`, and
    one row that carries three names at once, `umm_al_qura`, `makkah_interval` and `qatar` under
    `18.5° / 18°`.

    Measured on 2026-12-13 the table is exact: 18 names against 18 entries in `calc.PRESETS`,
    and every angle in every cell is the figure the package computes with, interval methods
    included (`maghrib + 90 min` for the three Makkah-style presets, 75 for `othman_local`).
    Nothing pinned any of it. A preset added to `calc.py` leaves the count claiming a table it
    does not have and a reader who cannot copy its name out of the page; a changed angle leaves
    the row teaching a number the program no longer uses, in a sentence that still reads
    perfectly. So compare the printed set with the shipped one, cell by cell."""

    from muezzin import calc

    claimed, named, rows = _the_preset_rows_the_readme_prints()
    assert len(named) >= 10, f"the table came out as {named}: this test stopped reading it"
    assert claimed == len(calc.PRESETS), (
        f"the README says {claimed} presets are below, and the package ships "
        f"{len(calc.PRESETS)}: the number and the list it counts have come apart")
    assert set(named) == set(calc.PRESETS), (
        f"table names the package has not got: {sorted(set(named) - set(calc.PRESETS))}; "
        f"presets the package ships that the table never names: "
        f"{sorted(set(calc.PRESETS) - set(named))}")

    wrong = []
    for names, fajr_cell, isha_cell in rows:
        want_fajr = {calc.PRESETS[n].fajr_angle for n in names}
        if _the_angles_a_cell_names(fajr_cell) != {float(v) for v in want_fajr}:
            wrong.append(f"{names} printed {fajr_cell!r}, the package computes "
                         f"{sorted(want_fajr)}")
        printed = _the_angles_a_cell_names(isha_cell)
        if "maghrib +" in isha_cell:
            want = {float(calc.PRESETS[n].isha_interval) for n in names}
            if printed != want or any(calc.PRESETS[n].isha_angle for n in names):
                wrong.append(f"{names} printed {isha_cell!r}, the package sets intervals "
                             f"{sorted(want)} and angles {sorted(calc.PRESETS[n].isha_angle for n in names)}")
        else:
            want = {float(calc.PRESETS[n].isha_angle) for n in names}
            if printed != want:
                wrong.append(f"{names} printed {isha_cell!r}, the package computes "
                             f"{sorted(want)}")
    assert not wrong, "the README's preset table disagrees with the presets: " + "; ".join(wrong)


def test_the_preset_table_guard_follows_a_preset_the_package_added():
    """Pairing, not a frozen 18: a preset added to the package and left out of the table reads
    wrong, and the same preset counted and rowed in reads as a change. Built from literal
    pieces so this file cannot match its own patterns."""

    def verdict(claimed, printed_names, shipped):
        wrong = []
        if claimed != len(shipped):
            wrong.append("count")
        if set(printed_names) != set(shipped):
            wrong.append("names")
        return wrong

    shipped = ["mw" + "ls", "is" + "na", "kuw" + "ait"]
    assert verdict(3, shipped, shipped) == [], "the table and the package as shipped were refused"
    bigger = shipped + ["san" + "a"]
    assert verdict(3, shipped, bigger) == ["count", "names"], (
        "a preset shipped but not rowed in still read as a table that matched")
    assert verdict(4, bigger, bigger) == [], (
        "the same preset counted and rowed in is a change, and it has to pass")


def _the_height_line_and_the_boxes_the_page_offers():
    """(does the README paragraph about `elevation_m` say the page has no box for it, the input
    ids the Where card offers, and the keys the profile API sends for the location)."""

    readme = (REPO / "README.md").read_text(encoding="utf-8")
    said = None
    for para in readme.split("\n\n"):
        if "elevation_m" in para:
            said = para
            break
    assert said, "the README no longer has a paragraph about the `elevation_m` line"

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8")
    at = page.index('<section class="wide"><h2>Wh' + "ere</h2>")
    card = page[at:page.index("</section>", at)]
    boxes = re.findall(r"<input[^>]*id=\"([a-z_]+)\"", card)

    web = (REPO / "src" / "muezzin" / "web.py").read_text(encoding="utf-8")
    here = web.index('"loca' + 'tion": {') + len('"loca' + 'tion": {')
    block = web[here:web.index("}", here)]
    keys = re.findall(r'"([a-z_]+)":', block)
    return ("no box for it" in said), boxes, keys


def test_the_height_line_the_readme_calls_a_line_you_write_yourself_has_no_box():
    """`README.md:66` tells the reader that height "goes under `location:` as `elevation_m`,
    … and the page has no box for it, so it is a line to write yourself", and `web.py:839`
    repeats it in the block that answers "what can I change here": "No elevation: the page has
    no box for it, as the README says out loud".

    Measured on 2026-12-13 all three agree: the Where card in `page.py` offers `lat`, `lon` and
    `zone`, and the API's location block sends `latitude`, `longitude`, `timezone` - no height
    anywhere. Nothing pinned it. A page that grows a height box leaves three sentences telling
    people to open a text file for something they can already set, and a person who believes
    them writes a line the page will then quietly drop. So the claim and the controls have to
    move together."""

    claims_no_box, boxes, keys = _the_height_line_and_the_boxes_the_page_offers()
    assert {"lat", "lon", "zone"} <= set(boxes), (
        f"the Where card now offers {boxes}: this test stopped reading it")
    assert {"latitude", "longitude", "timezone"} <= set(keys), (
        f"the profile API now sends {keys}: this test stopped reading it")
    height = ([b for b in boxes if "ele" + "v" in b or "heig" + "ht" in b]
              + [k for k in keys if "ele" + "v" in k])
    if height:
        assert not claims_no_box, (
            f"the page grew {height} while the README still says the page has no box for the "
            "height: a reader told to open a text file for it now has it dropped by apply-it")
    else:
        assert claims_no_box, (
            "the card has no height control and the API sends no height, but the README "
            "paragraph about `elevation_m` no longer says so - the reader is left without the "
            "one sentence that says where the line goes")


def test_the_height_box_guard_follows_a_box_the_page_added():
    """A pairing, not a ban: the page may grow a height control, and then the paragraph has to
    stop saying it has none. Built from literal pieces so this file cannot match its own
    patterns."""

    def verdict(claims_no_box, boxes, keys):
        height = [b for b in boxes if "ele" + "v" in b] + [k for k in keys if "elev" in k]
        wrong = []
        if claims_no_box and height:
            wrong.append("claim")
        if not claims_no_box and not height:
            wrong.append("silence")
        return wrong

    shipped = ["lat", "lon", "zone"]
    assert verdict(True, shipped, ["lat" + "itude", "time" + "zone"]) == [], \
        "the paragraph and the card as shipped were refused"
    with_box = shipped + ["el" + "evation"]
    assert verdict(True, with_box, ["lat" + "itude", "time" + "zone"]) == ["claim"], \
        "a height box added while the README still says there is none has to read wrong"
    assert verdict(False, with_box, ["lat" + "itude", "time" + "zone"]) == [], \
        "the same box with the paragraph reworded is a change, and it has to pass"
    assert verdict(False, shipped, ["lat" + "itude", "time" + "zone"]) == ["silence"], \
        "the sentence dropped while nothing grew a box leaves the height undocumented"


def _the_crosscheck_tables(source: str):
    """What tests/crosscheck.py actually runs, read off its three case tables.

    Returns (oracle_count, oracle_western, invariant_places, published_places)."""

    def body(name):
        made = re.search(rf"(?ms)^{name} = \[.*?^\]", source)
        assert made, f"tests/crosscheck.py holds no readable {name} table"
        return made.group(0)

    oracle = re.findall(r'^\s*\("[^"]+",\s*[-\d.]+,\s*([-\d.]+),', body("ORACLE_CASES"), re.MULTILINE)
    assert oracle, "the oracle table in tests/crosscheck.py lists no rows"
    invariants = re.findall(r'^\s*\("([^"]+)",', body("INVARIANT_CASES"), re.MULTILINE)
    published = re.findall(r'"name": "([^"]+)"', body("PUBLISHED_CASES"))
    assert invariants and published, "the invariant or published table in crosscheck is empty"
    return len(oracle), all(float(lng) < 0 for lng in oracle), invariants, published


def _the_crosscheck_coverage_the_page_describes(page: str):
    """The (count, places, published cities) HOW-IT-WORKS.md spells for the same three tiers."""

    made = re.search(r"over (\w+) method / asr-shadow / date", page)
    assert made, "HOW-IT-WORKS.md no longer says how many oracle combinations it runs"
    spots = re.search(r"\*\*Invariants\*\*, checked at ([^.]+?):", page)
    assert spots, "HOW-IT-WORKS.md no longer names the sites the invariant checks run at"
    cities = re.search(r"api\.aladhan\.com`? \(([^)]+)\)", page)
    assert cities, "HOW-IT-WORKS.md no longer names the published timetables it compares to"
    return made.group(1), spots.group(1), cities.group(1)


def test_the_crosscheck_page_describes_the_cases_crosscheck_runs():
    """HOW-IT-WORKS.md:1295-1307 is the only description of what `python
    tests/crosscheck.py` covers, and it counts: "over four method / asr-shadow /
    date combinations", "The oracle runs at western longitudes only", "checked at
    Tehran, Qom, Makkah and Reykjavik", and "(NYC/ISNA, London/Egyptian, Qom/Tehran
    institute)". tests/crosscheck.py decides all of that: ORACLE_CASES has the rows,
    INVARIANT_CASES the sites, PUBLISHED_CASES the timetables.

    Add a fifth oracle row - a third date, an eastern site once the upstream bug is
    fixed - and the page still says four, which is exactly the claim someone cites
    when asking how much of this calculation is independently checked. Drop Tehran
    from the invariant table and the page keeps promising a site nobody checks. The
    other direction matters too: the "western longitudes only" sentence is a
    standing reason the eastern hemisphere is checked by invariants, and it stops
    being true the moment a positive longitude joins ORACLE_CASES."""

    count, western, places, cities = _the_crosscheck_tables(
        (REPO / "tests" / "crosscheck.py").read_text(encoding="utf-8"))
    page = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    spelled, named, promised = _the_crosscheck_coverage_the_page_describes(page)

    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10}
    assert spelled in words, f"HOW-IT-WORKS.md counts its oracle cases as {spelled!r}"
    assert words[spelled] == count, (
        f"the page says the oracle runs {spelled} combinations and crosscheck.py runs {count}")
    assert western == ("western longitudes only" in page), (
        "the page promises the oracle stays at western longitudes, and crosscheck.py's "
        f"oracle rows sit at longitudes that are {'all western' if western else 'not'}")
    missing = [spot for spot in ("Tehran", "Qom", "Makkah", "Reykjavik") if spot not in named]
    unlisted = [row for row in places
                if not any(spot in row for spot in ("Tehran", "Qom", "Makkah", "Reykjavik"))]
    assert not missing and not unlisted, (
        f"the invariant sites and the page part ways: page only {missing}, checked only {unlisted}")
    for city in ("NYC", "London", "Qom"):
        assert city in promised, f"the page no longer names the {city} timetable it compares to"
        assert any(city in row for row in cities), (
            f"crosscheck.py compares to no {city} timetable while the page still names one")


def test_the_crosscheck_coverage_guard_follows_a_row_added_to_the_oracle():
    """Pairing, not a frozen count: an oracle row added while the page still says four
    reads wrong, and the page counting five with it reads as one change. Built from
    pieces so this file cannot match its own patterns."""

    def verdict(spelled, count, western, rows, page_claims_west):
        words = {"three": 3, "four": 4, "five": 5}
        problems = []
        if words[spelled] != count:
            problems.append("count")
        if page_claims_west != western:
            problems.append("hemisphere")
        if any("Dubai" in row for row in rows) and "Dubai" not in "Tehran, Qom, Makkah":
            problems.append("site")
        return problems

    assert verdict("four", 4, True, ["Tehran", "Qom", "Makkah", "Reykjavik"], True) == [], \
        "the page and the tables as shipped were refused"
    assert verdict("fiv" + "e", 4, True, ["Tehran", "Qom", "Makkah", "Reykjavik"], True) == ["count"], \
        "the page counting a row that was never added read as a real coverage claim"
    assert verdict("fiv" + "e", 5, True, ["Tehran", "Qom", "Makkah", "Reykjavik"], True) == [], \
        "a fifth oracle row with the page counting it is a change, and it has to pass"
    assert verdict("four", 5, False, ["Tehran", "Qom", "Makkah", "Reykjavik"], True) == [
        "count", "hemisphere"], (
        "an eastern oracle row while the page still says western-only has to read wrong")


def _the_months_each_invariant_site_runs(source: str):
    """Which months tests/crosscheck.py checks each invariant site in, by site name."""

    body = re.search(r"(?ms)^INVARIANT_CASES = \[.*?^\]", source).group(0)
    rows = re.findall(r'^\s*\("([^"]+)",.*?dt\.date\(\d+, (\d+), \d+\)', body, re.MULTILINE)
    assert rows, "the invariant table in tests/crosscheck.py has no dated rows"
    months: dict[str, set] = {}
    for name, month in rows:
        months.setdefault(name.split()[0], set()).add(int(month))
    return months


def _the_solstice_spread_the_page_gives(page: str):
    """The (both-solstice site, summer site, other sites) the page names for those rows."""

    claim = re.search(r"([A-Za-z]+) in both\s+solstices, ([A-Za-z]+) at the summer one, "
                      r"([A-Za-z, and]+?) in November", page)
    assert claim, ("HOW-IT-WORKS.md no longer spells which invariant site runs in both "
                   "solstices, which at the summer one, and which in November")
    others = [bit.strip() for bit in re.split(r",| and ", claim.group(3)) if bit.strip()]
    return claim.group(1), claim.group(2), others


def test_the_page_says_which_invariant_site_runs_in_which_solstice():
    """HOW-IT-WORKS.md:1301-1305 tells a reader how the invariant checks are spread over
    the year: "Reykjavik in both solstices, Tehran at the summer one, Qom and Makkah in
    November". INVARIANT_CASES in tests/crosscheck.py is what decides that - each row
    carries its own dt.date(...).

    The sentence used to read "checked at Tehran, Qom, Makkah and Reykjavik in both
    solstices", which described a spread the script never ran: Tehran has one June row,
    Qom and Makkah one November row each, and Reykjavik is the only site checked in both
    solstices. Someone reading the old line would believe the high-latitude behaviour was
    confirmed at Makkah too, and would be wrong; and the claim could not go red, because
    the dates live in a script nothing compared to the sentence. Now the site each phrase
    covers is checked against the months that site's rows actually carry, so a row added
    for a winter Makkah and a page that notices are one change."""

    months = _the_months_each_invariant_site_runs(
        (REPO / "tests" / "crosscheck.py").read_text(encoding="utf-8"))
    both, summer, others = _the_solstice_spread_the_page_gives(
        (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))

    named = {both, summer, *others}
    assert named == set(months), (
        f"the page names {sorted(named)} and crosscheck checks {sorted(months)}: the "
        "sentence and the table no longer cover the same sites")
    assert {6, 12} <= months[both], (
        f"the page says {both} runs in both solstices and crosscheck runs it in "
        f"{sorted(months[both])}")
    assert 6 in months[summer] and 12 not in months[summer], (
        f"the page puts {summer} at the summer solstice only, and its rows sit in "
        f"{sorted(months[summer])}")
    for site in others:
        assert 11 in months[site] and not ({6, 12} & months[site]), (
            f"the page puts {site} in November, and crosscheck runs it in "
            f"{sorted(months[site])}")


def test_the_solstice_spread_guard_follows_a_site_moved_into_winter():
    """Pairing, not a frozen sentence: a site claimed in both solstices with one dated
    row reads wrong, and the same claim with a winter row added reads as one change.
    Built from literal pieces so this file cannot match its own patterns."""

    def verdict(both, summer, others, months):
        problems = []
        if {both, summer, *others} != set(months):
            problems.append("sites")
        if not {6, 12} <= months[both]:
            problems.append("both")
        if not (6 in months[summer] and 12 not in months[summer]):
            problems.append("summer")
        for site in others:
            if not (11 in months[site] and not ({6, 12} & months[site])):
                problems.append(site)
        return problems

    shipped = {"Tehran": {6}, "Qom": {11}, "Makkah": {11}, "Reyk" + "javik": {6, 12}}
    assert verdict("Reyk" + "javik", "Tehran", ["Qom", "Makkah"], shipped) == [], \
        "the page and the table as shipped were refused"
    assert verdict("Reyk" + "javik", "Qom", ["Tehran", "Makkah"], shipped) == ["summer", "Tehran"], \
        "a page that moves a November site to the summer solstice, and the summer site to " \
        "November, while the rows stay where they were has to read wrong"
    moved = {"Tehran": {11}, "Qom": {6}, "Makkah": {11}, "Reyk" + "javik": {6, 12}}
    assert verdict("Reyk" + "javik", "Qom", ["Tehran", "Makkah"], moved) == [], \
        "the same two rows moved to the other dates, with the page describing them, is one " \
        "change, and it has to pass"


def _the_tehran_maghrib_claim_the_page_makes(page: str):
    """What HOW-IT-WORKS.md promises about the Qom row: (fajr, isha, maghrib, offset)."""

    made = re.search(r"muezzin reproduces its Fajr\s+(\d\d:\d\d)\s+and Isha\s+(\d\d:\d\d), "
                     r"and its maghrib\s+(\d\d:\d\d)\s+once you set\s+"
                     r"`maghrib_angle_offset:\s*([-\d.]+)`", page)
    assert made, ("HOW-IT-WORKS.md no longer spells which Qom times it reproduces, nor the "
                  "maghrib_angle_offset that is supposed to produce its maghrib")
    return made.group(1), made.group(2), made.group(3), float(made.group(4))


def _the_qom_row_the_page_refers_to(source: str):
    """The Qom entry of crosscheck's PUBLISHED_CASES: (lat, lng, tz, date, preset, expect)."""

    body = re.search(r"(?ms)^PUBLISHED_CASES = \[.*?^\]", source)
    assert body, "tests/crosscheck.py holds no readable PUBLISHED_CASES table"
    rows = [row for row in re.split(r"\{\n", body.group(0)) if "Qom," in row]
    assert len(rows) == 1, (
        f"crosscheck's published table holds {len(rows)} Qom rows, and the page's sentence "
        "needs exactly one to point at")
    row = rows[0]
    place = re.search(r'"lat": ([-\d.]+), "lng": ([-\d.]+), "tz": "([^"]+)"', row)
    day = re.search(r"dt\.date\((\d+), (\d+), (\d+)\)", row)
    preset = re.search(r'calc\.PRESETS\["(\w+)"\]', row)
    expect = dict(re.findall(r'"(\w+)": "(\d\d:\d\d)"', row))
    assert place and day and preset and expect, "the Qom row in crosscheck cannot be parsed"
    return (float(place.group(1)), float(place.group(2)), place.group(3)), (
        (int(day.group(1)), int(day.group(2)), int(day.group(3))),
        preset.group(1), expect)


def _the_hours(hour):
    if hour is None:
        return "--:--"
    minute = round((hour % 1) * 60)
    if minute == 60:
        hour, minute = hour + 1, 0
    return f"{int(hour) % 24:02d}:{minute:02d}"


def test_the_page_reproduces_the_qom_maghrib_it_describes():
    """HOW-IT-WORKS.md:1307-1310 makes the most specific numeric promise in the document:
    against the Qom timetable, "muezzin reproduces its Fajr 05:10 and Isha 18:12, and its
    maghrib 17:24 once you set `maghrib_angle_offset: 3.667`, because that source uses a
    4.5 deg depression rather than sunset". That is the worked example of the whole
    data-driven-method point, and until now nothing computed it. crosscheck.py prints the
    Qom row with maghrib 17:05 - the offset not applied - and its comment mentions the 4.5
    deg angle, but the page's 3.667 and its 17:24 were never run.

    So the guard takes the offset off the page, applies it to the very row the page names
    (its coordinates, date and preset read out of crosscheck.py), and checks the times the
    page claims: Fajr and Isha from the unmodified preset, maghrib from the offset one. The
    number is free to change - the pair is what is pinned - so a different depression
    angle, or a preset whose angles move, and a page that follows, still pass."""

    from muezzin import calc

    fajr, isha, maghrib, offset = _the_tehran_maghrib_claim_the_page_makes(
        (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    where, (day, preset, expect) = _the_qom_row_the_page_refers_to(
        (REPO / "tests" / "crosscheck.py").read_text(encoding="utf-8"))

    import dataclasses
    import datetime

    day = datetime.date(*day)
    params = calc.PRESETS[preset]
    plain = calc.compute_times(calc.Location(*where), day, params)
    lifted = calc.compute_times(
        calc.Location(*where), day, dataclasses.replace(params, maghrib_angle_offset=offset))

    assert (_the_hours(plain.fajr), _the_hours(plain.isha)) == (fajr, isha), (
        f"the page says the {preset} preset gives Fajr {fajr} and Isha {isha} at "
        f"{where[2]} on {day} and it gives {_the_hours(plain.fajr)} / "
        f"{_the_hours(plain.isha)}")
    assert _the_hours(lifted.maghrib) == maghrib, (
        f"the page says maghrib_angle_offset {offset} puts maghrib at {maghrib} there and "
        f"it lands at {_the_hours(lifted.maghrib)}")
    assert expect["fajr"] == fajr and expect["isha"] == isha, (
        f"the page's Qom times ({fajr}, {isha}) no longer match the published row "
        f"crosscheck compares against ({expect['fajr']}, {expect['isha']})")
    assert _the_hours(plain.maghrib) == expect["maghrib"], (
        f"the page calls {expect['maghrib']} the published sunset and the unmodified "
        f"preset now gives {_the_hours(plain.maghrib)}")
    assert _the_hours(lifted.maghrib) != expect["maghrib"], (
        f"maghrib_angle_offset {offset} changed nothing at {where[2]}, so the page's "
        "'once you set' sentence describes a knob that does not turn")


def test_the_qom_maghrib_guard_follows_the_offset_being_changed():
    """Pairing, not a frozen angle: the page quoting an offset that lands elsewhere reads
    wrong, and the page quoting the time that offset really gives reads as one change.
    Built from literal pieces so this file cannot match its own patterns."""

    def verdict(claim_fajr, claim_isha, claim_maghrib, offset, expect, plain, lifted):
        problems = []
        if (plain["fajr"], plain["isha"]) != (claim_fajr, claim_isha):
            problems.append("fajr-isha")
        if lifted["maghrib"] != claim_maghrib:
            problems.append("maghrib")
        if (expect["fajr"], expect["isha"]) != (claim_fajr, claim_isha):
            problems.append("published")
        if plain["maghrib"] != expect["maghrib"]:
            problems.append("sunset")
        if lifted["maghrib"] == expect["maghrib"]:
            problems.append("knob")
        return problems

    row = {"fajr": "05:10", "maghrib": "17:05", "isha": "18:12"}
    shipped = {"fajr": "05:10", "isha": "18:12", "maghrib": "17:05"}
    lifted = {"maghrib": "17:24"}
    assert verdict("05:10", "18:12", "17:24", 3.667, row, shipped, lifted) == [], \
        "the page and the preset as shipped were refused"
    assert verdict("05:10", "18:12", "17:24", 3.2, row, shipped,
                   {"maghrib": "17:22"}) == ["maghrib"], \
        "a page quoting an angle the preset answers at another minute has to read wrong"
    assert verdict("05:10", "18:12", "17:22", 3.2, row, shipped,
                   {"maghrib": "17:22"}) == [], \
        "the same angle with the minute it really gives is one change, and it has to pass"
    assert verdict("05:10", "18:12", "17:24", 3.667, row, dict(shipped, maghrib="17:03"),
                   lifted) == ["sunset"], \
        "a preset whose sunset moved while the page still calls the old time the published " \
        "sunset has to read wrong"


def _the_readme_pointer_the_engine_page_leaves(source: str):
    """docs/HOW-IT-WORKS.md:1180-1181 sends the reader onward: "see "Ports" under
    "Other machines" in the README for both shapes". Returns (label, section)."""

    pointed = re.search(r'see\s+"([A-Z][A-Za-z,\'\- ]{2,28})"\s+under\s+'
                        r'"([A-Z][A-Za-z,\'\- ]{2,28})"\s+in the README', source)
    assert pointed, ("the engine page no longer says which README section carries the port "
                     "story it is talking about")
    return pointed.group(1), pointed.group(2)


def _the_labels_each_readme_section_holds(readme: str):
    """The README as sections: {heading: [bold lead-ins inside that heading]}."""

    sections = {}
    where = None
    for line in readme.splitlines():
        head = re.match(r"^(#{2,4})\s+(.+)$", line)
        if head:
            where = head.group(2).strip()
            sections.setdefault(where, [])
            continue
        lead = re.match(r"^\*\*([A-Za-z][A-Za-z,\'\- ]{2,28})[.!]?\*\*", line)
        if lead and where is not None:
            sections[where].append(lead.group(1))
    return sections


def test_the_engine_page_points_at_a_readme_section_that_still_holds_that_label():
    """docs/HOW-IT-WORKS.md ends its rebinding paragraph with "see "Ports" under "Other
    machines" in the README for both shapes". That is a promise about another file's
    structure: the README has to have an "Other machines" section, and inside it a
    paragraph introduced as "Ports", because that is what someone follows when the page
    they are reading refuses their host port. Nothing checks it, so renaming the heading,
    moving the Ports paragraph, or turning the lead-in back into prose leaves a sentence
    pointing at nothing - the kind of pointer that survives years of editing both files
    because no test reads either from the reader's side.

    The guard resolves the pointer the way a reader would: find the named section, then
    look only inside that section for the named lead-in. It also checks the section still
    carries both shapes the sentence promises, host networking and a mapped port. Neither
    name is frozen: moving the Ports paragraph under a renamed heading, and rewording the
    sentence to name that heading, passes."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    label, section = _the_readme_pointer_the_engine_page_leaves(
        (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    parts = _the_labels_each_readme_section_holds(readme)

    assert section in parts, (
        f"the engine page sends the reader to a README section named {section!r} and the "
        f"README's sections are {'/'.join(sorted(parts))}")
    assert label in parts[section], (
        f"the README section {section!r} opens no paragraph as {label!r}; it opens "
        f"{'/'.join(parts[section]) or 'nothing'}")

    body = readme.split(f"## {section}\n", 1)[1].split("\n## ", 1)[0]
    for shape, why in (("network_mode: host", "host networking"),
                       ("ports:", "a mapped port")):
        assert shape in body, (
            f"the sentence promises {why} under {section!r} and that section never "
            f"mentions {shape!r}")


def test_the_readme_pointer_guard_follows_the_section_being_renamed():
    """Pairing, not a frozen heading: a page pointing at a label that is not in the section
    it names reads wrong, and the same pointer reworded after the section was renamed reads
    as one change. Built from literal pieces so this file cannot match its own patterns."""

    def verdict(label, section, parts):
        if section not in parts:
            return ["section"]
        if label not in parts[section]:
            return ["label"]
        return []

    shipped = {"Other " + "machines": ["Raspberry Pi", "Container", "Ports"],
               "The page": ["Sound"]}
    assert verdict("Ports", "Other " + "machines", shipped) == [], \
        "the pointer as shipped was refused"
    assert verdict("Ports", "The page", shipped) == ["label"], \
        "a pointer naming a section that never opens a Ports paragraph has to read wrong"
    assert verdict("Ports", "Boxes and " + "containers", shipped) == ["section"], \
        "a section renamed under a page that still names the old one has to read wrong"
    moved = {"Boxes and " + "containers": ["Raspberry Pi", "Container", "Ports"],
             "The page": ["Sound"]}
    assert verdict("Ports", "Boxes and " + "containers", moved) == [], \
        "the heading renamed and the pointer reworded to match is one change, and it has " \
        "to pass"


WORD_COUNT = {
    "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "ninety": 90, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "twelve": 12, "one": 1,
}


def _the_height_numbers_the_readme_promises(readme: str):
    """The README paragraph about `elevation_m` (README.md:66-72) makes two number promises
    in one sentence: "about forty seconds at 10 m, about six minutes at 1,150 m". Returns
    (seconds promised, the height it is promised at, minutes promised, the height that one
    is promised at)."""

    said = re.search(
        r"about (forty|ten|twenty|thirty|fifty|sixty|\d+) seconds at ([\d,]+) m, "
        r"about (six|seven|eight|nine|ten|twelve|\d+) minutes at ([\d,]+) m",
        " ".join(readme.split()))
    assert said, ("the README no longer says what a height is worth in the clock, which is "
                  "the sentence that makes the line worth typing at all")
    def number(text):
        text = text.replace(",", "")
        return int(text) if text.isdigit() else WORD_COUNT[text]
    return (number(said.group(1)), number(said.group(2)),
            number(said.group(3)), number(said.group(4)))


def test_the_height_the_readme_promises_is_the_height_the_sky_gives():
    """README.md:69-71 is the one place a reader learns what the `elevation_m` line is worth:
    "Higher ground sees the horizon further down, which brings sunrise earlier and Maghrib
    later: about forty seconds at 10 m, about six minutes at 1,150 m." That is the whole
    argument for typing a number the page never asks for, and it is a claim about a constant
    in `calc.py`: `base_angle = 0.833 + 0.0347469 * math.sqrt(max(0.0, loc.elevation_m))`.

    Measured on 2026-12-13 at the location the sample profile ships - 35.6892 N, 51.389 E -
    the code moves sunrise earlier by 36-37 seconds for 10 m and by 5.8-6.7 minutes across
    the solstices and the equinox for 1,150 m, which is what the sentence says, and the
    sample profile carries `# elevation_m: 10` commented out one file away. Nothing joined
    them. Soften the constant, or restate the dip formula, and the README goes on promising
    minutes for a height that now moves the clock by seconds - a person up at 1,150 m adds
    the line because a document told them it is worth six minutes, and it is worth two.

    Nothing here is frozen: the numbers are read out of the sentence rather than remembered,
    the comparison carries a tolerance, and the heights come from the README too, so a
    paragraph that re-picks its heights and restates what they are worth is one edit that
    passes."""

    from muezzin import calc, config

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    promised_seconds, low_m, promised_minutes, high_m = (
        _the_height_numbers_the_readme_promises(readme))
    assert low_m < high_m, (
        f"the README promises {promised_seconds} seconds at {low_m} m and {promised_minutes} "
        "minutes at a lower height, which is not how a horizon works")

    prof = config.load_profile(REPO / "config" / "example.yaml")
    flat = calc.Location(prof.location.latitude, prof.location.longitude, prof.location.timezone)
    import datetime as dt
    shifts_seconds, shifts_minutes = [], []
    for date in (dt.date(2027, 1, 1), dt.date(2026, 6, 21), dt.date(2026, 9, 23)):
        base = calc.compute_times(flat, date, prof.params)
        for height, bucket in ((low_m, shifts_seconds), (high_m, shifts_minutes)):
            lifted = calc.compute_times(
                calc.Location(flat.latitude, flat.longitude, flat.timezone, elevation_m=height),
                date, prof.params)
            sunrise_shift = (base.sunrise - lifted.sunrise) * 3600.0
            maghrib_shift = (lifted.maghrib - base.maghrib) * 3600.0
            assert sunrise_shift > 0, (
                f"the code moved sunrise later, not earlier, at {height} m while the README "
                "still says higher ground brings it earlier")
            assert maghrib_shift > 0, (
                f"the code moved Maghrib earlier, not later, at {height} m while the README "
                "still says higher ground delays it")
            bucket.append((sunrise_shift + maghrib_shift) / 2.0)

    got_seconds = sum(shifts_seconds) / len(shifts_seconds)
    got_minutes = sum(shifts_minutes) / len(shifts_minutes) / 60.0
    assert abs(got_seconds - promised_seconds) <= 10, (
        f"the README promises about {promised_seconds} seconds for {low_m} m of height and "
        f"the code moves sunrise and Maghrib by {got_seconds:.0f} seconds at the sample "
        "profile's own location")
    assert abs(got_minutes - promised_minutes) <= 1, (
        f"the README promises about {promised_minutes} minutes for {high_m} m of height and "
        f"the code moves them by {got_minutes:.1f} minutes at the sample profile's own "
        "location")
    assert len(shifts_seconds) == len(shifts_minutes) == 3


def test_the_height_promises_guard_follows_the_heights_being_repicked():
    """Pairing, not frozen numbers: a paragraph that keeps its promise reads right, and the
    same paragraph re-picking the heights it quotes and restating what they are worth is one
    edit that reads right too. Built from literal pieces so this file cannot match its own
    patterns."""

    def verdict(promised_seconds, promised_minutes, got_seconds, got_minutes, low, high):
        wrong = []
        if low >= high:
            wrong.append("order")
        if abs(got_seconds - promised_seconds) > 10:
            wrong.append("seconds")
        if abs(got_minutes - promised_minutes) > 1:
            wrong.append("minutes")
        return wrong

    assert verdict(40, 6, 36.5, 6.2, 10, 1150) == [], \
        "the paragraph and the code as shipped were refused"
    assert verdict(40, 12, 36.5, 6.2, 10, 1150) == ["minutes"], \
        "a promise of twelve minutes where the sky gives six has to read wrong"
    assert verdict(2, 6, 36.5, 6.2, 10, 1150) == ["seconds"], \
        "a promise of two seconds where the sky gives thirty-six has to read wrong"
    assert verdict(40, 6, 372.0, 0.6, 1150, 10) == ["order", "seconds", "minutes"], \
        "the two heights swapped under the same numbers has to read wrong"
    assert verdict(75, 12, 73.0, 11.6, 40, 4600) == [], \
        "the same paragraph quoting other heights and other numbers is one edit, and it has " \
        "to pass"


def _the_sound_claim_the_readme_makes(readme: str):
    """The first bullet under "Limits, honestly" (README.md:533-541): which player each
    system uses, and what the `volume:` knob is allowed to touch. Returns (players named per
    system in the order the sentence names them, whether it says muezzin never changes a
    computer's volume, whether it says the knob is for cast speakers, whether it names the
    machine itself and a box on the LAN)."""

    bullet = re.search(r"(?m)^\* Sound from the machine.*?(?=^\*|\Z)", readme, re.DOTALL)
    assert bullet, ("the README no longer carries the bullet that says where sound goes and "
                    "what the volume knob reaches")
    body = " ".join(bullet.group(0).split())
    systems = re.findall(r"(winmm|afplay) on (\w+)", body)
    return (systems, "never changes a computer" in body,
            "`volume:` knob" in body and "speakers it casts to" in body,
            "machine it runs on" in body, "box on the LAN" in body)


def _the_players_and_the_level_the_code_actually_offers():
    """The same two facts read out of the code: the per-system player `localplay.candidate()`
    would use, and which output kinds are allowed to be asked for a level."""

    src = REPO / "src" / "muezzin" / "localplay.py"
    back = (REPO / "src" / "muezzin" / "backends.py").read_text(encoding="utf-8-sig")
    local = src.read_text(encoding="utf-8-sig")

    win = re.search(r'if sys\.platform == "win32":\s*\n\s*return (\w+), \[\]', local)
    constant = re.search(r'^WINMM = "(\w+)"', local, re.MULTILINE)
    mac = re.findall(r'if shutil\.which\("(\w+)"\):\s*\n\s*return "\1", \["\1"\]', local)
    offered = {}
    if win and constant:
        offered["Windows"] = constant.group(1)
    for name in mac:
        offered["macOS"] = name

    mci = re.search(r'def _play_winmm.*?(?=\ndef |\Z)', local, re.DOTALL)
    asked = [word for word in re.findall(r'run\(f?"([a-z]+)', mci.group(0)) if word != "open"]
    sends_volume = "setvolume" in asked

    base = re.search(r"class Backend\b.*?(?=\nclass )", back, re.DOTALL)
    base_flag = re.search(r"takes_volume = (\w+)", base.group(0)) if base else None
    casts = re.findall(r"class (\w+Backend)\b(.*?)(?=\nclass |\Z)", back, re.DOTALL)
    loud = [name for name, body in casts if re.search(r"takes_volume = True", body)]
    return offered, sends_volume, asked, (base_flag.group(1) if base_flag else None), loud


def test_what_the_readme_says_about_sound_is_what_the_code_does():
    """README.md:533-541 is where a reader learns the two facts that decide whether muezzin
    fits their house: sound goes to "that machine's **default output device**, on all three
    systems: winmm on Windows, afplay on macOS, whichever small player a Linux box has", and
    "muezzin never changes a computer's volume: the `volume:` knob is for the speakers it
    casts to, while the machine it runs on - and any box on the LAN - plays at whatever
    level you set on that machine."

    Measured on 2026-12-13 both halves are true in code: `localplay.candidate()` returns the
    `WINMM` constant ("winmm") on win32 and `afplay` on darwin, `_play_winmm` sends open /
    play / close and never `setvolume`, and in `backends.py` the base Backend carries
    `takes_volume = False` with CastBackend the only kind that sets it True. Nothing joined
    those to the sentence. Add a `setvolume` to the Windows path, or let the LAN box accept a
    level, and the README keeps promising that nobody's computer gets touched - which is the
    sentence a person uses to decide whether to point the daemon at the machine in their
    study. Drop afplay from `candidate()` and the README names a player that no longer
    exists on the machine they are reading about.

    Nothing is frozen: both sides are read from the files rather than remembered, and the
    volume checks only fire on the wording the README uses, so adding a player or naming a
    second loud kind in the same edit as the sentence is one change that passes."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    systems, says_never, knob_for_casts, names_local, names_box = (
        _the_sound_claim_the_readme_makes(readme))
    offered, sends_volume, asked, base_flag, loud = (
        _the_players_and_the_level_the_code_actually_offers())

    assert offered.get("Windows") == "winmm", (
        f"the code now reaches a Windows machine through {offered.get('Windows')!r} and this "
        "test stopped reading candidate()")
    named = {system: name for name, system in systems}
    for system, player in offered.items():
        assert named.get(system) == player, (
            f"the README tells a {system} user the player is "
            f"{named.get(system) or 'nothing in that sentence'}, while the code would use "
            f"{player}")

    if says_never:
        assert not sends_volume, (
            "the README says muezzin never changes a computer's volume while the built-in "
            "Windows player now sends setvolume")
        assert "setvolume" not in asked, (
            "the README says muezzin never changes a computer's volume while the command "
            f"lines it runs - {asked} - now include a level")
    if knob_for_casts:
        assert base_flag == "False", (
            "the README says the `volume:` knob belongs to the speakers muezzin casts to, "
            f"while the base output kind now defaults it to {base_flag}")
        if names_local and names_box:
            assert loud == ["CastBackend"], (
                f"the README says a computer - the machine muezzin runs on and any box on "
                f"the LAN - keeps its own level, while {loud} also takes a level")


def test_the_sound_guard_follows_a_player_being_swapped():
    """Pairing, not a frozen player list: macOS moving from afplay to another command reads
    right when the sentence moves with it and wrong when it does not. Built from literal
    pieces so this file cannot match its own patterns."""

    def verdict(named, offered, says_never, sends_volume, base_flag, loud, names_local,
                names_box):
        wrong = []
        for system, player in offered.items():
            if named.get(system) != player:
                wrong.append(system)
        if says_never and sends_volume:
            wrong.append("volume")
        if base_flag != "False":
            wrong.append("default")
        if names_local and names_box and loud != ["Cast" + "Backend"]:
            wrong.append("loud")
        return wrong

    shipped = {"Windows": "winmm", "macOS": "af" + "play"}
    assert verdict({"Windows": "winmm", "macOS": "af" + "play"}, shipped, True, False, "False",
                   ["Cast" + "Backend"], True, True) == [], \
        "the sentence and the code as shipped were refused"
    assert verdict({"Windows": "winmm"}, shipped, True, False, "False",
                   ["Cast" + "Backend"], True, True) == ["macOS"], \
        "a macOS player swapped in the code while the sentence still promises the old one " \
        "has to read wrong"
    assert verdict({"Windows": "winmm", "macOS": "af" + "play"}, shipped, True, True, "False",
                   ["Cast" + "Backend"], True, True) == ["volume"], \
        "a Windows path that starts setting the machine's level under a sentence promising " \
        "it never does has to read wrong"
    moved = {"Windows": "winmm", "macOS": "af" + "convert"}
    assert verdict({"Windows": "winmm", "macOS": "af" + "convert"}, moved, True, False, "False",
                   ["Cast" + "Backend"], True, True) == [], \
        "the player renamed in the code and in the sentence in one edit has to pass"


def _the_stop_paragraph_the_readme_writes(readme: str):
    """The paragraph at README.md:314-320 about the test/stop pair. Returns how many seconds
    it says a stop press rests the row for, how many extra looks it says the page takes, how
    often the page refreshes as a whole, and whether it credits the daemon with saying which
    row is held. None for a claim the paragraph no longer makes."""

    start = readme.find("The **test** button on an output's row")
    assert start >= 0, ("the README no longer carries the paragraph about the test button and "
                        "the stop beside it")
    body = " ".join(readme[start:].split("\n\n")[0].split())

    words = {"a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "twice": 2, "thrice": 3}
    breath = re.search(r"a (\w+)-second breath", body)
    rest_seconds = None
    if breath:
        rest_seconds = (words[breath.group(1)] if breath.group(1) in words
                        else int(breath.group(1)) if breath.group(1).isdigit() else None)
    looks = re.search(r"the page looks again (\w+) inside", body)
    again = words.get(looks.group(1)) if looks else None
    refresh = re.search(r"waiting for? its? (\w+) refresh", body)
    refresh_minutes = words.get(refresh.group(1)) if refresh else None
    return rest_seconds, again, refresh_minutes, "daemon says which row" in body


def _the_breath_and_the_looks_the_page_keeps():
    """The same three timings read out of page.py's own script: the rest timer a stop press
    sets, how many extra looks that press queues, how long between the page's own refreshes,
    and whether one function answers which row the daemon is holding."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    rest = re.search(r"const REST_MS=(\d+);", page)
    interval = re.search(r"setInterval\(\(\)=>load\(\)\.catch\(\(\)=>\{\}\),(\d+)\)", page)
    stop = re.search(r"querySelectorAll\('\[data-stop\]'\).*?(?=querySelectorAll\('\.rename'\))",
                     page, re.DOTALL)
    looks = re.findall(r"setTimeout\(\(\)=>load\(\)\.catch\(\(\)=>\{\}\),(\d+)\)",
                       stop.group(0)) if stop else []
    busy = bool(re.search(r"function is_busy\(name\)\{ return name===st\.testing", page))
    return ((int(rest.group(1)) if rest else None), len(looks), [int(ms) for ms in looks],
            (int(interval.group(1)) if interval else None), busy)


def test_what_the_readme_says_a_stop_press_does_is_what_the_page_does():
    """README.md:314-320 tells a reader why the two buttons on an output row behave the way
    they do: "The stop is there because the daemon says which row it is holding. That same
    word keeps the row's **test** button out of reach until the rooms have really let go, and
    a stop press adds a five-second breath on top of that, so the next press cannot turn into
    a fresh recitation over the house. A receiver takes a few seconds longer than the ask to
    fall silent, so the page looks again twice inside that stretch instead of waiting for its
    minute refresh to notice."

    Measured on 2026-12-13 all four claims hold, and each one is a number in the page's own
    script: `const REST_MS=5000`, two `setTimeout(()=>load()...)` calls inside the stop
    handler, `setInterval(...,60000)`, and `is_busy` reading `st.testing`. test_web.py pins
    those constants against the behaviour they exist to give - a rest longer than the three or
    four seconds of lookup, both looks under the minute - but nothing joined them to the
    sentence a person reads before they press stop in front of a speaker.

    Change REST_MS to 9000 and the README still explains a five-second breath; drop one of
    the two re-looks and "looks again twice" is a promise the page stopped keeping; slow the
    minute refresh and "waiting for its minute refresh" describes a wait that no longer
    exists. Each of those leaves a reader guessing how long the house stays silent.

    Nothing is frozen: both sides are read from the files, only the claims the paragraph
    actually makes are checked, and a look may be added or moved as long as the sentence is
    rewritten in the same change."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    said_rest, said_looks, said_minutes, credits_daemon = (
        _the_stop_paragraph_the_readme_writes(readme))
    rest_ms, extra_looks, look_ms, refresh_ms, busy_word = (
        _the_breath_and_the_looks_the_page_keeps())

    assert rest_ms is not None and refresh_ms is not None and extra_looks, (
        "this test stopped reading the page's own timings")
    if said_rest is not None:
        assert rest_ms == said_rest * 1000, (
            f"the README explains a {said_rest}-second breath after a stop press while the "
            f"page rests the row for {rest_ms / 1000:g} seconds")
    if said_looks is not None:
        assert extra_looks == said_looks, (
            f"the README says the page looks again {said_looks} times after a stop while the "
            f"press queues {extra_looks} extra looks at {look_ms}")
    if said_minutes is not None:
        assert refresh_ms == said_minutes * 60000, (
            f"the README sends a reader to waiting for its {said_minutes}-minute refresh while "
            f"the page asks the daemon every {refresh_ms / 1000:g} seconds")
    if credits_daemon:
        assert busy_word, (
            "the README says the daemon's own word keeps the test button out of reach while "
            "the page no longer asks the daemon which row it is holding")


def test_the_stop_paragraph_guard_follows_a_breath_being_retimer():
    """Pairing, not a frozen constant: a longer breath reads wrong while the sentence still
    explains the short one and right when the sentence says the longer one. Built from
    literal pieces so this file cannot match its own patterns."""

    def verdict(said_rest, said_looks, said_minutes, credits, rest_ms, looks, refresh_ms,
                busy):
        wrong = []
        if said_rest is not None and rest_ms != said_rest * 1000:
            wrong.append("breath")
        if said_looks is not None and looks != said_looks:
            wrong.append("looks")
        if said_minutes is not None and refresh_ms != said_minutes * 60000:
            wrong.append("refresh")
        if credits and not busy:
            wrong.append("daemon")
        return wrong

    assert verdict(5, 2, 1, True, 5000, 2, 60_000, True) == [], \
        "the paragraph and the page as shipped were refused"
    assert verdict(5, 2, 1, True, 9000, 2, 60_000, True) == ["breath"], \
        "a longer breath in the page while the sentence still explains five seconds has to " \
        "read wrong"
    assert verdict(5, 2, 1, True, 5000, 1, 60_000, True) == ["looks"], \
        "one of the two extra looks dropped while the sentence promises both has to read wrong"
    assert verdict(9, 3, 1, True, 9000, 3, 60_000, True) == [], \
        "the breath retimed and the sentence rewritten in one edit has to pass"


def _the_day_walk_the_readme_describes(readme: str):
    """The Events card bullet at README.md:289-294. Returns the two keyboard directions the
    bullet says walk the day, whether it says the arrows walk the day before and after,
    whether it says one press gives the whole list back, and whether it says a row names the
    output its call resolves to."""

    start = readme.find("* The **Events** card")
    assert start >= 0, "the README no longer carries the bullet describing the Events card"
    body = " ".join(readme[start:].split("\n\n")[0].split())
    keys = re.search(r"so do the (\w+) and (\w+) keys of a keyboard", body)
    return ((keys.group(1), keys.group(2)) if keys else None,
            "the arrows beside it walk to the day before and the day after" in body,
            "one press gives the whole list back" in body,
            "which output that call resolves to" in body)


def _the_day_walk_the_page_offers():
    """The same four things read out of page.py: which keys the card's handler answers and in
    which direction, which buttons the arrows are, whether one button switches the whole list
    in and out, and whether a row carries the outputs it resolved to."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    keys = {key: int(step) for key, step in
            re.findall(r"k==='(\w+)'\)\s*(?:else if\(k===\w+\)\s*)?upGo\((-1|1)", page)
            if True}
    steps = dict(re.findall(r"\$\('#(upprev|upnext)'\)\.onclick=\(\)=>upGo\((-?1)\)", page))
    steps = {name: int(step) for name, step in steps.items()}
    labels = dict(re.findall(r'id="(upprev|upnext)" aria-label="([^"]+)"', page))
    return keys, steps, labels, bool(re.search(r"\$\('#upalldays'\)\.onclick=\(\)=>\{ upall",
                                               page)), "e.targets.join" in page


def test_the_readme_describes_the_day_walk_the_page_offers():
    """README.md:289-294 is how a reader learns to move the timetable: "The strip above the
    list says which day is showing and carries that day's occasions. The arrows beside it walk
    to the day before and the day after, and so do the left and right keys of a keyboard, and
    one press gives the whole list back. Each row also says which output that call resolves
    to."

    Measured on 2026-12-13 all four parts are in the page: `$('#upprev').onclick=()=>upGo(-1)`
    and `#upnext` at +1 with aria-labels "the day before"/"the day after", `if(k==='ArrowLeft')
    upGo(-1); else if(k==='ArrowRight') upGo(1);`, `$('#upalldays').onclick=()=>{ upall=!upall;
    ... }`, and the row cell built from `e.targets.join(', ')`. test_web.py pins those handlers
    against the behaviour they exist to give, including that a key pressed inside a text box
    belongs to the box, but the sentence a reader follows was compared to none of it.

    Swap the two keys, move an arrow to the wrong side, or drop the all-days button and the
    README still teaches a walk that the page no longer performs - which is how someone ends
    up hunting through two days of calls on a phone with their thumb on the wrong key.

    Nothing is remembered here: both sides are read from the files, the keyboard half is only
    checked while the bullet still names keys, and the arrow directions are compared rather
    than fixed, so flipping which side of the strip an arrow sits on is one edit that passes
    as long as the sentence moves with it."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    said_keys, said_arrows, said_all, said_row = _the_day_walk_the_readme_describes(readme)
    keys, steps, labels, has_all, row_names_output = _the_day_walk_the_page_offers()

    assert steps.get("upprev") == -1 and steps.get("upnext") == 1, (
        f"this test stopped reading the arrows in the page ({steps})")
    if said_keys:
        before, after = said_keys
        want = {"left": "ArrowLeft", "right": "ArrowRight", "up": "ArrowUp",
                "down": "ArrowDown"}
        for word, step in ((before, -1), (after, 1)):
            key = want.get(word)
            assert key is not None, (
                f"the README tells a reader to use the {word} key and this test has no idea "
                "which key that is")
            assert keys.get(key) == step, (
                f"the README says the {word} key walks to the day "
                f"{'before' if step < 0 else 'after'} while the page has {key} walking "
                f"{keys.get(key, 'nothing')}")
    if said_arrows:
        assert labels.get("upprev") == "the day before" and (
            labels.get("upnext") == "the day after"), (
            f"the README walks the arrows to the day before and the day after while the page "
            f"labels them {labels}")
    if said_all:
        assert has_all, (
            "the README promises one press gives the whole list back while the page has no "
            "button that switches the whole list")
    if said_row:
        assert row_names_output, (
            "the README says each row names the output its call resolves to while the page "
            "stopped writing that cell")


def test_the_day_walk_guard_follows_the_keys_being_moved():
    """Pairing, not a frozen key map: the page answering a different pair of keys reads wrong
    while the sentence still names the old pair and right when the sentence names the new one.
    Built from literal pieces so this file cannot match its own patterns."""

    def verdict(said_before, said_after, keys, has_all, said_all):
        want = {"left": "Arrow" + "Left", "right": "Arrow" + "Right",
                "up": "Arrow" + "Up", "down": "Arrow" + "Down"}
        wrong = []
        for word, step in ((said_before, -1), (said_after, 1)):
            key = want.get(word)
            if key is None or keys.get(key) != step:
                wrong.append(word)
        if said_all and not has_all:
            wrong.append("whole list")
        return wrong

    shipped = {"Arrow" + "Left": -1, "Arrow" + "Right": 1}
    assert verdict("left", "right", shipped, True, True) == [], \
        "the bullet and the page as shipped were refused"
    assert verdict("left", "right", {"Arrow" + "Up": -1, "Arrow" + "Down": 1}, True, True) \
        == ["left", "right"], \
        "the card answering different keys while the sentence still names left and right has " \
        "to read wrong"
    assert verdict("up", "down", {"Arrow" + "Up": -1, "Arrow" + "Down": 1}, True, True) == [], \
        "the keys moved in the page and in the sentence in one edit has to pass"
    assert verdict("left", "right", shipped, False, True) == ["whole list"], \
        "the whole-list button gone under a sentence promising it has to read wrong"


def _the_band_words_the_readme_uses(readme: str):
    """The sentence at README.md:311-312 about the band above the page. Returns the list of
    things it says the band reports, as written."""

    start = readme.find("A band above all of it says out loud")
    assert start >= 0, "the README no longer describes the band above the page"
    body = " ".join(readme[start:].split("\n\n")[0].split())
    listing = re.search(r"whatever is still missing: (.*)$", body)
    assert listing, ("the README's band sentence no longer lists what the band reports as "
                     "missing")
    parts = [part.strip() for part in listing.group(1).split(",")]
    last = parts[-1]
    if last.startswith("or "):
        parts[-1] = last[3:]
    elif " or " in last:
        parts[-1] = last.split(" or ")[-1]
    return [p for p in parts if p]


BAND_MEANINGS = {
    "location": (r"a location nobody chose|the starter's placeholder|placeholder",
                 r"uses_starter_location\(p\.location\)"),
    "no speakers": (r"no speakers", r"if not p\.outputs:"),
    "switched off": (r"every speaker switched off|all .* switched off",
                     r"not p\.enabled_outputs\(\)"),
    "nothing assigned": (r"nothing assigned", r"p\.nothing_assigned\(\)"),
    "unwritable folder": (r"folder that refuses writes|will not let muezzin write",
                          r"if self\.unwritable:"),
}


def _the_band_the_page_builds():
    """The same list read out of the daemon: the conditions inside `notices()` that append a
    line to the band, and the wording each one puts in front of a reader."""

    web = (REPO / "src" / "muezzin" / "web.py").read_text(encoding="utf-8-sig")
    body = re.search(r"def notices\(self\).*?return notes", web, re.DOTALL)
    assert body, "the page no longer builds its band from one place"
    block = body.group(0)
    notes = re.findall(r"notes\.append\(f?[\"'](.{0,60})", block)
    return block, notes


def test_what_the_readme_says_the_band_reports_is_what_the_band_reports():
    """README.md:311-312 promises a reader that the top of the page is complete: "A band above
    all of it says out loud whatever is still missing: a location nobody chose, no speakers,
    every speaker switched off, nothing assigned to play, or a folder that refuses writes."

    Measured on 2026-12-13, `notices()` in web.py:694-722 appends exactly those five: the
    starter's placeholder location, no outputs configured, every output switched off, nothing
    assigned to play, and a profile folder this machine will not let muezzin write in. Before
    this change the README named only three of them, so a first run whose schedule held no
    recording at all - the one the code warns about with "every one of them fires on time into
    silence" - was never mentioned to a reader, and the same for a folder the daemon refuses to
    change. test_web.py:4223-4279 checks each sentence against a live profile, so the band was
    right and only the promise about it was thin.

    A condition that stops being warned about, or a new one added without the sentence, leaves
    a reader staring at silence with no idea which of these the page is telling them about -
    and this repository already had the habit of describing the page's advice incompletely.

    Nothing is frozen: both sides are read from the files, and adding a sixth notice is one
    edit that passes as long as the sentence gains it in the same change."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    said = _the_band_words_the_readme_uses(readme)
    block, notes = _the_band_the_page_builds()

    offered = {name for name, (_, in_code) in BAND_MEANINGS.items()
               if re.search(in_code, block)}
    assert len(notes) >= 3 and offered, (
        "notices() no longer reads as a set of branches appending notes, and this test has "
        "stopped understanding the band")
    told = {name for name, (in_readme, _) in BAND_MEANINGS.items()
            if any(re.search(in_readme, part) for part in said)}
    assert told == offered, (
        f"the band reports {sorted(offered)} while the README's sentence names "
        f"{sorted(told)}: {sorted(offered - told)} goes unmentioned to a reader and "
        f"{sorted(told - offered)} is promised but never said")
    assert len(said) == len(offered), (
        f"the README's band sentence lists {len(said)} things while {len(offered)} of them "
        "match a branch the page actually has")


def test_the_band_guard_follows_a_notice_being_added():
    """Pairing, not a frozen list: a notice added to the band without the sentence reads wrong,
    and the same notice named in the sentence in one edit reads right. Built from literal
    pieces so this file cannot match its own patterns."""

    def verdict(said, code_has):
        missing = [name for name, has in code_has.items() if has and not any(
            name in part for part in said)]
        return missing

    shipped = ["a location nobody chose", "no speakers", "every speaker switched off",
               "nothing assigned to play", "a folder that refuses writes"]
    has = {"location": True, "speakers": True, "switched off": True,
           "assigned": True, "folder": True}
    assert verdict(shipped, has) == [], "the band and the README as shipped were refused"
    grew = {**has, "offline": True}
    assert verdict(shipped, grew) == ["offline"], \
        "a notice the band reports and the sentence never mentions has to read wrong"
    told = shipped + ["a speaker that is offline"]
    assert verdict(told, grew) == [], \
        "the notice added to the band and to the sentence in one edit has to pass"


def _the_cards_the_readme_walks_through(readme: str):
    """The card-by-card list at README.md:287-309, in the order a reader meets them."""

    start = readme.find("On it, card by card:")
    assert start >= 0, "the README no longer walks the page card by card"
    named = re.findall(r"\n\* (?:The )?\*\*([^*]+)\*\*", readme[start:])
    assert named, "the README's card tour has no cards in it"
    return [name.strip() for name in named]


def _the_cards_the_page_builds():
    """The same tour read out of the page: the `<section>` headings in the order the page
    stacks them."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    built = [name.strip() for name in re.findall(r"<section[^>]*><h2>([^<]+)", page)]
    assert built, "the page no longer builds its cards as sections with headings"
    return built


def test_the_readme_walks_the_same_cards_the_page_builds():
    """README.md:287-309 is the tour a new person follows: "On it, card by card", then one
    bullet each for Events, Outputs, Method, Sound, Recordings, Speakers on the network,
    Where and Profile.

    Measured on 2026-12-13, page.py builds exactly those eight `<section>` headings. Nothing
    joined the two lists: test_web.py:1243 checks three of the headings are on the page and
    :3894 checks one bullet's text, so a ninth card added to the page - or a card renamed away
    from the word the README teaches - left the tour describing a page nobody is shown, and
    dropping a card left a reader hunting for a bullet that no longer matched anything.

    The pairing is by name, not by position: the page puts Where second, where it is most
    useful, while the tour explains it after the sound cards because the words come before the
    map. Measured on 2026-12-13 both orders differ on that one card, and freezing either would
    be a layout rule, not a documentation rule.

    Nothing is frozen: both lists are read from the files, and a new card passes as long as the
    tour gains its bullet in the same change."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    walked = _the_cards_the_readme_walks_through(readme)
    built = _the_cards_the_page_builds()
    assert set(walked) == set(built), (
        f"the README walks {walked} while the page builds {built}: "
        f"{sorted(set(built) - set(walked))} is a card the tour never explains and "
        f"{sorted(set(walked) - set(built))} is a bullet about a card that is gone")
    assert len(walked) == len(set(walked)), (
        f"the tour explains {len(walked)} cards but names some of them twice: {walked}")


def test_the_card_tour_guard_follows_a_card_being_added():
    """Pairing, not a frozen page: a card the page builds without a bullet reads wrong, and the
    same card given its bullet in one edit reads right. Built from literal pieces so this file
    cannot match its own patterns."""

    def verdict(walked, built):
        return built, [c for c in built if c not in walked]

    shipped = ["Events", "Out" + "puts", "Method", "Sound", "Recordings",
               "Speakers on the " + "network", "Where", "Profile"]
    built = ["Events", "Out" + "puts", "Where", "Method", "Sound", "Recordings",
             "Speakers on the " + "network", "Profile"]
    assert verdict(shipped, built)[1] == [], "the tour as shipped was refused"
    grew = built + ["Troub" + "leshooting"]
    assert verdict(shipped, grew)[1] == ["Troubleshooting"], \
        "a card the page builds and the tour never mentions has to read wrong"
    told = shipped + ["Troubleshooting"]
    assert verdict(told, grew)[1] == [], \
        "the card added to the page and to the tour in one edit has to pass"


def _the_card_bullet_the_readme_writes(readme: str, anchor: str) -> str:
    """One bullet from the card tour at README.md:287-309, wrapped back onto one line."""

    start = readme.find(anchor)
    assert start >= 0, f"the README no longer has the card bullet starting {anchor}"
    lines = readme[start:].split("\n")
    body = [lines[0]]
    for line in lines[1:]:
        if line.startswith("* ") or not line.strip():
            break
        body.append(line)
    return " ".join(" ".join(body).split())


def _the_columns_the_page_gives_a_table(table_id: str):
    """The `<th>` labels of one table on the page, in the order a reader reads them."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    row = re.search(r'<table id="' + table_id + r'"><thead><tr>(.*?)</tr>', page, re.DOTALL)
    assert row, f"the page no longer builds the {table_id} table with a header row"
    return [label.strip() for label in re.findall(r"<th>(.*?)</th>", row.group(1))]


TOUR_PROMISES = {
    ("outputstbl", "name"): r"a name you can type in",
    ("outputstbl", "on"): r"an on/off switch",
    ("outputstbl", "level"): r"a level slider",
    ("soundtbl", "Friday"): r"a Friday column",
    ("libtbl", "Random"): r"\*\*Random\*\* switch",
    ("libtbl", "Event"): r"\*\*Event\*\* column",
}


def test_the_tour_describes_the_columns_the_tables_show():
    """The three tour bullets at README.md:295-305 describe what a row of each table is for:
    Outputs has "a name you can type in, an on/off switch, and a level slider"; Sound has "a
    Friday column"; Recordings has "a **Random** switch for the drawing and an **Event** column
    that puts it on an event".

    Measured on 2026-12-13 those words sit on top of the actual header rows in page.py:
    `<th>name</th><th>kind</th><th>target</th><th>on</th><th>level</th>` for outputs,
    `<th>time</th><th></th><th>every day</th><th>Friday</th>` for the sound card, and
    `<th>name</th><th>size</th><th>Random</th><th>Event</th><th>delete</th>` for the library.
    test_web.py:3559 pins the library header row word for word and :1803 the stop controls, so
    the tables were right and the tour was free to drift: a column renamed to `enabled`, or a
    Friday column dropped for a Friday row, left the README explaining controls nobody can see.

    Both directions are checked. A column the tour promises and the table no longer shows is a
    bullet about a control that is gone; a column the table shows that the tour was supposed to
    explain and does not is a control nobody is told about. Columns like `kind`, `target`,
    `size` and the blank action column are deliberately outside the pairing - the tour does not
    undertake to describe them.

    Nothing is frozen: the headers and the sentence are both read from the files, so renaming a
    column passes as long as the bullet follows in the same change."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    anchors = {"outputstbl": "* **Outputs**", "soundtbl": "* **Sound**",
               "libtbl": "* **Recordings**"}
    columns = {table: _the_columns_the_page_gives_a_table(table) for table in anchors}
    bullets = {table: _the_card_bullet_the_readme_writes(readme, anchor)
               for table, anchor in anchors.items()}
    shown, promised = [], []
    for (table_id, column), pattern in TOUR_PROMISES.items():
        if column in columns[table_id]:
            shown.append(f"{table_id}:{column}")
        if re.search(pattern, bullets[table_id]):
            promised.append(f"{table_id}:{column}")
    assert shown, "none of the three tables has a column this test knows the tour describes"
    assert promised == shown, (
        f"the tables show {shown} as columns the tour describes while the bullets spell out "
        f"{promised}: {[c for c in shown if c not in promised]} is a control on the page the "
        "tour never mentions and "
        f"{[c for c in promised if c not in shown]} is a control the tour promises against a "
        "column that is gone")


def test_the_column_tour_guard_follows_a_column_being_renamed():
    """Pairing, not a frozen header: a column renamed on the page without the bullet reads
    wrong, and the bullet following the new name in one edit reads right. Built from literal
    pieces so this file cannot match its own patterns."""

    def verdict(bullet, headers):
        hints = {"name": "a name you can type in", "on": "an on/off switch",
                 "level": "a level slider"}
        shown = [c for c in headers if c in hints]
        told = [c for c in hints if hints[c] in bullet]
        return [c for c in shown if c not in told] + [c for c in told if c not in shown]

    shipped = "one row per output, with a name you can type in, an on/off switch, and a "\
        "level slider"
    headers = ["name", "kind", "target", "on", "level"]
    assert verdict(shipped, headers) == [], "the tour and the table as shipped were refused"
    grew = ["name", "kind", "target", "on", "level", "loudness"]
    assert verdict(shipped, grew) == [], "a column nobody promised should not be refused"
    renamed = ["name", "kind", "target", "on", "loudness"]
    assert verdict(shipped, renamed) == ["level"], \
        "a column renamed on the page while the bullet still says level has to read wrong"
    followed = "one row per output, with a name you can type in, an on/off switch, and a "\
        "loudness slider"
    assert verdict(followed, renamed) == [], \
        "the column renamed and the bullet following it in one edit has to pass"


def _the_map_and_the_yaml_the_readme_offers(readme: str):
    """The last two bullets of the card tour at README.md:308-309. Returns whether the tour
    promises a map on the Where card, the profile's own YAML on the Profile card, and a save
    button next to that YAML."""

    where = _the_card_bullet_the_readme_writes(readme, "* **Where**")
    profile = _the_card_bullet_the_readme_writes(readme, "* **Profile**")
    assert where and profile, "the tour has stopped describing the Where and Profile cards"
    return (bool(re.search(r"\bmap\b", where)),
            bool(re.search(r"\bYAML\b", profile)),
            bool(re.search(r"\bsave\b", profile)))


def _the_map_and_the_yaml_the_page_offers():
    """The same three things read out of page.py: a map the page draws into, a textarea holding
    the profile text, and the button that writes it back."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    return ('<div id="map"></div>' in page,
            "<textarea id=\"yaml\"" in page,
            '<button id="save">' in page)


def test_the_readme_tells_the_truth_about_the_map_and_the_yaml_box():
    """The tour ends with two promises at README.md:308-309: "**Where**, with a map on it" and
    "**Profile**: the YAML itself, with a save button".

    Measured on 2026-12-13 page.py backs all three: a `<div id="map"></div>` the tiles are drawn
    into, a `<textarea id="yaml">` holding the profile text, and `<button id="save">`. The page
    side is well tested on behaviour - test_web.py:814 sends LF through that textarea, :439
    saves and reloads, and the tile tests fetch squares - but nothing tied those elements to the
    words in the tour. Swapping the map for a list of place names, or moving the profile onto a
    form of fields, left a reader looking for a map that was never drawn and a save button that
    was never offered.

    All three facts are compared in both directions: an element the page builds that the tour
    stopped describing is as much a drift as a promise the page no longer keeps.

    Nothing is frozen: both sides are read from the files, so the page may drop the map as long
    as the tour stops promising it in the same change."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    promised = _the_map_and_the_yaml_the_readme_offers(readme)
    offered = _the_map_and_the_yaml_the_page_offers()
    facts = ("a map on the Where card", "the YAML itself on the Profile card",
             "a save button on the Profile card")
    wrong = [facts[i] for i in range(3) if promised[i] != offered[i]]
    assert not wrong, (
        f"the tour promises {promised} while the page offers {offered}: "
        f"{', '.join(wrong)} is described one way and built the other")


def test_the_map_and_yaml_guard_follows_the_map_being_dropped():
    """Pairing, not a frozen layout: the page dropping its map div without the tour reads wrong,
    and the tour dropping the promise in the same change reads right. Built from literal pieces
    so this file cannot match its own patterns."""

    def verdict(says_map, has_map):
        return says_map == has_map

    assert verdict(True, True), "the map as shipped was refused"
    assert not verdict(True, False), \
        "a tour still promising a map while the page draws none has to read wrong"
    assert not verdict(False, True), \
        "a page that draws a map the tour never mentions has to read wrong"
    assert verdict(False, False), \
        "the map dropped from the page and from the tour in one edit has to pass"


def _the_levels_line_the_readme_describes() -> str:
    """The bullet at README.md:554-558 about what a prayer's `levels:` row says, wrapped back
    onto one line."""

    readme = (REPO / "README.md").read_text(encoding="utf-8-sig")
    start = readme.find("Each prayer's row carries a")
    assert start >= 0, "the README no longer describes what a prayer's levels line says"
    lines = readme[start:].split("\n")
    body = [lines[0]]
    for line in lines[1:]:
        if line.startswith("  * ") or not line.strip():
            break
        body.append(line)
    return " ".join(" ".join(body).split())


def _the_summary_the_page_writes():
    """page.py's lvSum: the most rooms it spells out by name, and the word it counts with past
    that. Returns (spelled_out_limit, counting_phrase)."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig")
    body = re.search(r"function lvSum\(ev\)\{(.*?)\n\}", page, re.DOTALL)
    assert body, "the page no longer builds a summary of a prayer's levels"
    limit = re.search(r"moved\.length\s*>\s*(\d+)", body.group(1))
    counted = re.search(r"return moved\.length\s*\+\s*'([^']+)'", body.group(1))
    assert limit and counted, "the page's levels summary no longer counts rooms past a limit"
    return int(limit.group(1)), counted.group(1).strip()


def test_the_readme_examples_fit_the_summary_the_page_writes():
    """README.md:555-556 quotes the three shapes a prayer's `levels:` line takes: "`as usual`,
    or `kitchen 60% tabby 35%` once some have been moved, or `4 rooms tuned` when there are too
    many to spell out".

    Those two examples are a threshold. Measured on 2026-12-13 page.py's lvSum spells out two
    rooms and counts from three - `if(moved.length>2) return moved.length+' rooms tuned'` -
    which is exactly why the README names two rooms and counts four. test_web.py:3208 asserts
    the words "rooms tuned" appear in live HTML, so the wording was covered and the number was
    not: raising the limit to three or four turns "`4 rooms tuned`" into an example of something
    the page would have spelled out, and the README quietly starts lying about a row nobody has
    four levels on.

    Checked both ways: the README's spelled-out example must hold as many rooms as the page
    spells, and its counted example must be a number the page would actually count.

    Nothing is frozen: change the threshold in page.py and the README's examples can follow in
    the same commit."""

    bullet = _the_levels_line_the_readme_describes()
    spelled_out, phrase = _the_summary_the_page_writes()
    spelled_example = re.search(r"`((?:\S+ \d+%)(?: \S+ \d+%)*)`", bullet)
    assert spelled_example, (
        f"the README no longer spells out a tuned prayer's levels as name-and-percent pairs: "
        f"{bullet}")
    counted_example = re.search(r"`(\d+) " + re.escape(phrase) + r"`", bullet)
    assert counted_example, (
        f"the README no longer gives an example of a prayer counted with {phrase!r}: {bullet}")
    rooms_named = len(re.findall(r"\S+ \d+%", spelled_example.group(1)))
    rooms_counted = int(counted_example.group(1))
    assert rooms_named == spelled_out, (
        f"the README spells out {rooms_named} rooms while the page spells out {spelled_out} "
        "before it starts counting: the example is an example of a row the page would write "
        "differently")
    assert rooms_counted > spelled_out, (
        f"the README gives {rooms_counted} as 'too many to spell out' while the page spells "
        f"out up to {spelled_out} and counts from {spelled_out + 1}, so the example sits on the "
        "wrong side of the line")


def test_the_summary_guard_follows_the_page_counting_earlier():
    """Pairing, not a frozen threshold: the page counting rooms it used to spell out, with the
    README still naming two, reads wrong; the README's examples following the new threshold read
    right. Built from literal pieces so this file cannot match its own patterns."""

    def verdict(named, counted, limit):
        return named == limit and counted > limit

    assert verdict(2, 4, 2), "the threshold and the examples as shipped were refused"
    assert not verdict(2, 4, 3), \
        "a page that starts counting one room later, with the README unchanged, has to read wrong"
    assert not verdict(2, 2, 2), \
        "an example counted at the last room the page still spells out has to read wrong"
    assert verdict(3, 4, 3), \
        "the threshold raised and the README's examples following it in one change have to pass"


def _the_pieces_the_document_says_the_answer_is_streamed_in():
    """The sentence at docs/HOW-IT-WORKS.md:177-178 about handing a recording over, and the
    size it states for one piece. Returns the figure and its unit, or None if the document no
    longer states one."""

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    claim = re.search(r"streamed in (\d+) (KB|MB) pieces", doc)
    return (int(claim.group(1)), claim.group(2)) if claim else None


def test_the_piece_size_the_document_states_is_the_one_the_serving_code_reads():
    """docs/HOW-IT-WORKS.md:177-178 promises that a recording handed to a speaker "is streamed
    in 64 KB pieces, so a hundred-megabyte recitation does not have to sit in this process all
    at once".

    That figure is a constant: fileserve.CHUNK, read at fileserve.py:133 as
    `handle.read(min(CHUNK, length - sent))`. test_fileserve.py:137 monkeypatches CHUNK down to
    seven bytes to prove the loop still delivers every byte, which is the right way to test the
    streaming and also why nothing ever noticed the published number: the test never reads 64 KB,
    and the document never read the constant. Raising CHUNK to megabytes, or rewording the
    sentence, left a document explaining a memory profile the code no longer has.

    Both ends have to still meet. A document stating a piece size the serving code does not use
    is a promise about memory nobody keeps; a CHUNK that no published sentence states is a
    number a reader cannot check.

    Nothing is frozen: change CHUNK and the sentence can follow in the same commit, and the
    sentence may be rewritten so it states no figure at all - but then it has to stop stating
    one here too."""

    from muezzin import fileserve

    stated = _the_pieces_the_document_says_the_answer_is_streamed_in()
    held = (fileserve.CHUNK // 1024, "KB")
    assert fileserve.CHUNK % 1024 == 0, (
        f"fileserve.CHUNK is {fileserve.CHUNK} bytes, and every published sentence about it "
        "states whole kilobytes; write the documents out again before this test can read them")
    assert stated is not None, (
        f"the serving code hands recordings over in {held[0]} {held[1]} pieces and no document "
        "states that figure any more, which is the half of the promise that says a long "
        "recitation is safe on a small machine")
    assert stated == held, (
        f"docs/HOW-IT-WORKS.md says the answer is streamed in {stated[0]} {stated[1]} pieces "
        f"while fileserve.py reads {held[0]} {held[1]} at a time")


def test_the_piece_size_guard_follows_the_constant_being_raised():
    """Pairing, not a frozen chunk size: the code streaming bigger pieces than the document
    states reads wrong, and the document stating the new size reads right. Built from literal
    pieces so this file cannot match its own pattern."""

    def verdict(stated, chunk_bytes):
        return stated == (chunk_bytes // 1024, "KB")

    assert verdict((64, "KB"), 64 * 1024), "the figure and the constant as shipped were refused"
    assert not verdict((64, "KB"), 256 * 1024), \
        "the constant raised while the document still says 64 has to read wrong"
    assert not verdict((32, "KB"), 64 * 1024), \
        "a document shrinking the figure on its own has to read wrong"
    assert verdict((256, "KB"), 256 * 1024), \
        "the constant raised and the document following it in one change has to pass"


def _the_caps_the_box_document_states():
    """The sentence at docs/HOW-IT-WORKS.md:1063-1064 about what a request to the box is capped
    by. Returns the number of files per play and the size of one file, as the document words
    them, or None if the sentence no longer reads that way.

    A count can be written as digits or as words, and "a couple of dozen" is a count too, so
    both spellings come back as a number."""

    doc = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    claim = re.search(
        r"capped by size and by count \((a couple of dozen|\d+|[a-z]+) files per play, "
        r"a file under (\d+) MB\)", doc)
    if not claim:
        return None
    written = claim.group(1)
    if "dozen" in written:
        count = 24
    else:
        count = int(written) if written.isdigit() else WORD_NUMBERS.get(written, 0)
    return count, int(claim.group(2))


WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "twenty": 20, "thirty": 30}


def test_the_caps_the_box_document_states_are_the_caps_the_box_code_holds():
    """docs/HOW-IT-WORKS.md:1063-1064 tells a person running the box on a Pi that "a request is
    also capped by size and by count (a couple of dozen files per play, a file under 64 MB)".

    Measured against box.py on 2026-12-12, the size half was right - MAX_FILE_BYTES is
    64 * 1024 * 1024, enforced at box.py:160 - and the count half was wrong: MAX_ITEMS_PER_PLAY
    is 20, refused at box.py:90 with "too many files in one request (20 at most)". A couple of
    dozen is 24, so the document promised four files more than a request may carry, and the
    refusal a person actually gets names a different number than the document did.

    test_box.py:218 monkeypatches MAX_FILE_BYTES down to 1024 bytes to prove the size cap
    bites, which is why nobody noticed the published figures: the tests exercise the constants,
    they never read the sentence. So both figures are paired here, in both directions: a figure
    the document states that no constant holds, and a cap the code holds that the document has
    stopped stating, are the same mistake in different directions.

    Nothing is frozen: raise MAX_ITEMS_PER_PLAY and the sentence follows in the same commit,
    however the count is spelled - digits, "twenty", or dozens."""

    from muezzin import box

    stated = _the_caps_the_box_document_states()
    held = (box.MAX_ITEMS_PER_PLAY, box.MAX_FILE_BYTES // 1024 // 1024)
    assert stated is not None, (
        f"the box still refuses past {held[0]} files and over {held[1]} MB, and no document "
        "states either figure in the sentence that used to promise them")
    assert stated == held, (
        f"the box document states {stated[0]} files per play and a file under {stated[1]} MB "
        f"while box.py holds {held[0]} files (MAX_ITEMS_PER_PLAY) and {held[1]} MB "
        "(MAX_FILE_BYTES): the refusal names one pair of numbers and the document another")


def test_the_box_cap_guard_follows_the_count_being_raised():
    """Pairing, not a frozen count: the code allowing more files than the document states reads
    wrong, and the document's count following the constant reads right. Built from literal
    pieces so this file cannot match its own pattern."""

    def verdict(stated_count, stated_mb, cap, cap_mb):
        return stated_count == cap and stated_mb == cap_mb

    assert verdict(20, 64, 20, 64), "the figures and the constants as shipped were refused"
    assert not verdict(24, 64, 20, 64), \
        "a document promising a couple of dozen over a cap of twenty has to read wrong"
    assert not verdict(20, 64, 30, 64), \
        "the cap raised while the document still counts twenty has to read wrong"
    assert verdict(30, 64, 30, 64), \
        "the cap raised and the document's count following it in one change has to pass"


def _the_linux_players_the_document_lists():
    """The Linux row of the table at docs/HOW-IT-WORKS.md:842-847, in the order the row lists
    them. Returns the names, or None if the row no longer lists an ordered set."""

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    row = re.search(r"^\| Linux \| the first of (.*?) that is on PATH", doc, re.MULTILINE)
    if not row:
        return None
    return re.findall(r"`([a-z0-9]+)`", row.group(1))


def _the_linux_players_the_code_tries():
    """localplay.candidate: the order a Linux box is asked for, read off the loop it walks."""

    source = (REPO / "src" / "muezzin" / "localplay.py").read_text(encoding="utf-8-sig")
    loop = re.search(r"for name, cmd in \(\n(.*?)\n    \):", source, re.DOTALL)
    assert loop, (
        "localplay.candidate no longer walks a list of players, so the Linux row of the "
        "machine table has nothing to be paired with")
    return re.findall(r'^\s*\("([a-z0-9]+)",', loop.group(1), re.MULTILINE)


def test_the_player_order_the_document_tables_is_the_order_the_code_walks():
    """docs/HOW-IT-WORKS.md:846 promises that on Linux what plays a recording is "the first of
    `mpg123`, `ffplay`, `cvlc`, `paplay`, `aplay` that is on PATH".

    The word doing the work is "first", and it is a claim about an order. localplay.candidate
    walks exactly that tuple, in exactly that order, and returns the first name `shutil.which`
    finds - so on a machine with both cvlc and ffplay installed, the document states which one
    answers. Nothing checked the sequence: test_docs.py:3760 pairs winmm and afplay with the
    constants and the branch that uses them, and test_box exercises candidate() by monkeypatching
    which() rather than by reading the table. Reordering the loop, or the table, left a document
    naming the second player as the one a person's Pi would pick.

    The comparison is ordered on purpose, unlike the card-tour pairing elsewhere in this file:
    a table that lists the same five names in a different sequence states a different promise.

    Nothing is frozen: add a player to the loop and the row can gain it in the same commit."""

    listed = _the_linux_players_the_document_lists()
    walked = _the_linux_players_the_code_tries()
    assert listed is not None, (
        f"the code tries {' '.join(walked)} in that order and the machine table no longer "
        "lists an ordered set for Linux")
    assert walked, "localplay.candidate tries no players, so the Linux row promises nothing"
    assert listed == walked, (
        f"the table says a Linux box plays through the first of {' '.join(listed)} while "
        f"localplay.candidate asks for {' '.join(walked)}: one of the two names the wrong "
        "player on a machine that has more than one installed")


def test_the_player_order_guard_follows_a_player_being_moved():
    """Pairing, not a frozen sequence: the code trying cvlc before ffplay while the table still
    lists ffplay second reads wrong, and the table following the new order reads right. Built
    from literal pieces so this file cannot match its own patterns."""

    def verdict(table, loop):
        return table == loop

    shipped = ["mpg123", "ff" + "play", "cvlc", "pa" + "play", "aplay"]
    assert verdict(shipped, list(shipped)), "the table and the loop as shipped were refused"
    moved = ["mpg123", "cvlc", "ff" + "play", "pa" + "play", "aplay"]
    assert not verdict(shipped, moved), \
        "the loop reordered while the table still says the old order has to read wrong"
    assert not verdict(moved, shipped), \
        "the table reordered on its own has to read wrong"
    assert verdict(moved, moved), \
        "the loop reordered and the table following it in one change has to pass"


def _the_wire_protocol_the_document_prints():
    """The curl block at docs/HOW-IT-WORKS.md:1016-1021. Returns, for every endpoint the block
    names, the JSON keys the block shows for it - in the block a POST's JSON is what you send and
    a GET's JSON is what comes back, and both are the box's contract for that path.

    Returns None if the block no longer reads that way."""

    doc = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    block = re.search(r"```\n(GET {2}/ping.*?)\n```", doc, re.DOTALL)
    if not block:
        return None
    endpoints = {}
    for chunk in re.split(r"\n(?=(?:GET|POST) )", block.group(1)):
        head = re.match(r"(GET|POST) +(/[\w/]+)", chunk)
        if not head:
            return None
        endpoints[(head.group(1), head.group(2))] = set(re.findall(r'"(\w+)":', chunk))
    return endpoints


def _the_wire_protocol_the_box_answers():
    """The same contract read off the handler: the paths it branches on, and the JSON keys it
    reads or writes on each of them."""

    source = (REPO / "src" / "muezzin" / "box.py").read_text(encoding="utf-8-sig")
    body = re.search(r"def do_GET\(self\):(.*?)\n            def do_POST", source, re.DOTALL)
    tail = re.search(r"def do_POST\(self\):(.*?)\n            def log_message", source, re.DOTALL)
    assert body and tail, "the box handler no longer splits its paths the way this test reads"
    whole = body.group(1) + tail.group(1)

    paths = {head.group(1) for head in re.finditer(r'self\.path [!=]= "(/[\w/]+)"', whole)}
    keys = {}
    # Each path's contract is the code between its own branch and the next one, so a path can be
    # renamed here without the reader having to know its old name.
    heads = list(re.finditer(r'self\.path [!=]= "(/[\w/]+)"', whole))
    for position, head in enumerate(heads):
        stop = heads[position + 1].start() if position + 1 < len(heads) else len(whole)
        segment = whole[head.end():stop]
        found = set(re.findall(r'"(\w+)":', segment))
        found |= set(re.findall(r'data\.get\("(\w+)"\)', segment))
        keys.setdefault(head.group(1), set()).update(found)
    return paths, keys


def test_the_wire_protocol_the_document_prints_is_the_one_the_box_answers():
    """docs/HOW-IT-WORKS.md:1014-1022 hands a person the box's wire protocol as something to try
    with curl: GET /ping, GET /status with its name/player/last keys, POST /play with a body of
    urls and files, POST /stop with its stopped count.

    That block is the only place the contract is written down outside box.py's own docstring, and
    the docstring and the block are two copies of a third thing: the handler, which branches on
    /ping, /status, /stop and /play at box.py:192-217, writes name/player/last at box.py:195-196,
    reads urls and files at box.py:237, and writes stopped at box.py:214. test_box.py drives the
    handler through real requests, so it would notice a path that stopped working - and nothing at
    all noticed a path or a key being renamed in the code and left in the document, which is the
    failure mode that matters here: the document is what someone types into curl.

    Both directions are checked, so adding an endpoint without writing it down reads red as firmly
    as documenting an endpoint the box never answers."""

    printed = _the_wire_protocol_the_document_prints()
    paths, keys = _the_wire_protocol_the_box_answers()
    assert printed is not None, (
        f"the box answers on {' '.join(sorted(paths))} and the document no longer prints a "
        "protocol block to compare with")
    documented = {path for _, path in printed}
    assert documented == paths, (
        f"the document prints requests to {' '.join(sorted(documented))} while the handler "
        f"branches on {' '.join(sorted(paths))}")
    for (method, path), shown in printed.items():
        held = keys.get(path, set())
        assert shown == held, (
            f"the block shows {method} {path} carrying {' '.join(sorted(shown))} while the "
            f"handler uses {' '.join(sorted(held))}")


def test_the_wire_guard_follows_a_path_being_renamed():
    """Pairing, not a frozen protocol: the box answering on a path the block never mentions reads
    wrong, and the block naming the new path with it reads right. Built from literal pieces so
    this file cannot match its own block."""

    def verdict(printed_paths, handler_paths, printed_keys, handler_keys):
        return printed_paths == handler_paths and all(
            printed_keys.get(path) == handler_keys.get(path) for path in printed_paths)

    paths = {"/ping", "/status", "/play", "/stop"}
    keys = {"/status": {"name", "player", "last"}, "/play": {"urls", "files"},
            "/stop": {"stopped"}, "/ping": set()}
    assert verdict(paths, paths, keys, keys), "the block and the handler as shipped were refused"
    assert not verdict(paths, paths | {"/quiet"}, keys, keys | {"/quiet": {"quiet": True}}), \
        "an endpoint the box answers on that the block never prints has to read wrong"
    renamed = {"/status": {"name", "player", "playing"}}
    assert not verdict(paths, paths, keys, renamed), \
        "a key the handler writes that the block does not show has to read wrong"
    followed = {"/state": {"name", "player", "last"}}
    assert verdict({"/state"} | (paths - {"/status"}), {"/state"} | (paths - {"/status"}),
                   followed, followed), \
        "/status renamed to /state in the handler and the block in one change has to pass"


def _the_http_version_the_page_document_names():
    """The bullet at docs/HOW-IT-WORKS.md:26-31 about refusing a request before its body is
    used, and the HTTP version it names for the page's handler."""

    doc = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    claim = re.search(r"Chunked bodies get a 501 instead: this handler speaks HTTP/(\d\.\d)", doc)
    return claim.group(1) if claim else None


def _the_http_version_the_page_refusal_names():
    """web.py's own 501 answer for a chunked body, which states the version out loud."""

    source = (REPO / "src" / "muezzin" / "web.py").read_text(encoding="utf-8-sig")
    refusal = re.search(r'_Status\(501, "this page speaks HTTP/(\d\.\d) with', source)
    return refusal.group(1) if refusal else None


def test_the_http_version_the_page_document_states_is_the_one_its_handler_speaks():
    """docs/HOW-IT-WORKS.md:29-30 explains why a chunked body is refused: "Chunked bodies get a
    501 instead: this handler speaks HTTP/1.0 with a length, and a chunked body read as if it
    were not chunked turns one request into two."

    That sentence is a claim about which HTTP the page answers in, and web.py says the same thing
    back at the person whose request is refused: _Status(501, "this page speaks HTTP/1.0 with
    Content-Length only") at web.py:2565. Neither of them is where the version lives. The version
    is the class attribute http.server.BaseHTTPRequestHandler.protocol_version, which web.py:2469
    never sets, so the page speaks HTTP/1.0 by inheritance. test_web.py:4034 sends a real chunked
    POST and asserts the answer is a 501, so it notices the refusal disappearing - and a handler
    that moved to HTTP/1.1 while both sentences still said 1.0 would pass every test in this
    repository.

    So all three are compared: the document's sentence, the refusal a person reads, and the
    version the handler class actually carries. A document explaining a protocol the handler no
    longer speaks and a refusal message that contradicts the handler are the same bug at either
    end.

    Nothing is frozen: a handler that starts speaking 1.1 can say so, as long as the sentence and
    the message follow in the same commit."""

    from muezzin import web

    documented = _the_http_version_the_page_document_names()
    refused = _the_http_version_the_page_refusal_names()
    spoken = getattr(web._Handler, "protocol_version", "HTTP/1.0").removeprefix("HTTP/")
    assert documented is not None, (
        f"the handler speaks HTTP/{spoken} and refuses chunked bodies saying HTTP/{refused}, "
        "and the document no longer states a version of its own")
    assert refused is not None, (
        f"the document explains the 501 for HTTP/{documented} and the handler no longer answers "
        "a chunked body with a message that names a version")
    assert documented == spoken == refused, (
        f"the document says HTTP/{documented}, the refusal message says HTTP/{refused} and "
        f"the handler class carries protocol_version HTTP/{spoken}: a person reading the "
        "manual, the person refused, and the socket itself are told three different things")


def test_the_http_version_guard_follows_a_handler_being_moved_to_one_dot_one():
    """Pairing, not a frozen protocol: a handler moved to HTTP/1.1 while both sentences still say
    1.0 reads wrong, and both sentences following the handler read right. Built from literal
    pieces so this file cannot match its own sentences."""

    def verdict(documented, refused, spoken):
        return documented == spoken == refused

    assert verdict("1.0", "1.0", "1.0"), "the three as shipped were refused"
    assert not verdict("1.0", "1.0", "1.1"), \
        "a handler moved to 1.1 under two sentences about 1.0 has to read wrong"
    assert not verdict("1.1", "1.0", "1.0"), \
        "a document rewritten to 1.1 over a handler still on 1.0 has to read wrong"
    assert verdict("1.1", "1.1", "1.1"), \
        "the handler moved to 1.1 and both sentences following it in one change has to pass"


READ_ONLY_WRITE_VERBS = ("profile", "recording", "test file")


def _the_changes_the_read_only_flag_help_names():
    """The help text of the daemon and web `--read-only` flag in cli.py, reduced to the write
    operations it says the flag stops."""

    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8-sig")
    flag = re.search(r'add_argument\("--read-only".*?(?=p\.add_argument\("--allow-host")',
                     source, re.DOTALL)
    if not flag:
        return None
    return _the_writes_named(flag.group(0))


def _the_writes_named(text):
    """The write operations a sentence names. Adjacent string literals are joined first, because
    a message wrapped as `"play test "` / `"files"` says one thing and reads as two halves."""

    joined = re.sub(r'"\s+"', "", text)
    joined = " ".join(joined.split()).replace("recordings", "recording").replace("files", "file")
    return {verb for verb in READ_ONLY_WRITE_VERBS if verb in joined}


def _the_changes_the_read_only_refusal_names():
    """The panel's own 403 answer to a write when it is read-only, reduced the same way."""

    source = (REPO / "src" / "muezzin" / "web.py").read_text(encoding="utf-8-sig")
    refusal = re.search(r'this panel is read-only; restart without --read-only (.*?)"\}, 403',
                        source, re.DOTALL)
    if not refusal:
        return None
    return _the_writes_named(refusal.group(1))


def test_the_changes_the_read_only_help_lists_are_the_ones_the_panel_refuses():
    """cli.py:910-913 sells `--read-only` as stopping three things: "no saving the profile, no
    adding recordings, no playing test files". web.py:2776-2783 is where a person meets the flag,
    and it answers the same three: "restart without --read-only to change the profile, add
    recordings or play test files".

    cli.py:903-905 spells out, in a comment, that those two lists are meant to be the same words -
    which is exactly the situation where a list goes stale, because the intent is written down and
    nothing checks it. Dropping "test files" from the help text, or shortening the refusal to
    "change the profile", left both sides passing: 1333:1332 only asserts that
    `--read-only` and `--allow-host` appear in `muezzin web --help` at all, and no test reads the
    403 body's sentence.

    So the two lists are compared as sets of write operations, in both directions: something the
    help stops that the panel does not refuse, and something the panel refuses that the help never
    mentioned, are the same mistake arriving from either end.

    Nothing is frozen: a fourth kind of write can join both sentences in one commit, and one can
    leave both."""

    promised = _the_changes_the_read_only_flag_help_names()
    refused = _the_changes_the_read_only_refusal_names()
    assert promised is not None, (
        f"the panel refuses {' '.join(sorted(refused or []))} and the flag's help no longer "
        "lists what it stops")
    assert refused is not None, (
        f"the help text promises to stop {' '.join(sorted(promised or []))} and the panel no "
        "longer answers a write with a sentence naming anything")
    assert promised == refused, (
        f"the --read-only help stops {' '.join(sorted(promised))} while the panel refuses "
        f"{' '.join(sorted(refused))}: one of the two lists a write the other does not")


def test_the_read_only_list_guard_follows_a_write_being_dropped():
    """Pairing, not a frozen trio: a refusal narrowed under a help text that still promises three
    reads wrong, and the help following the narrowing reads right. Built from literal pieces so
    this file cannot match its own sentences."""

    def verdict(help_text, refusal_text):
        said = {verb for verb in READ_ONLY_WRITE_VERBS
                if verb in help_text.replace("recordings", "recording")
                .replace("files", "file")}
        refused = {verb for verb in READ_ONLY_WRITE_VERBS
                   if verb in refusal_text.replace("recordings", "recording")
                   .replace("files", "file")}
        return said == refused

    shipped_help = "no saving the profile, no adding recordings, no playing test files"
    shipped_refusal = "to change the profile, add recordings or play test files"
    assert verdict(shipped_help, shipped_refusal), "the two lists as shipped were refused"
    assert not verdict(shipped_help, "to change the profile, add recordings"), \
        "a refusal that dropped test files under a help text promising them reads wrong"
    assert not verdict("no saving the profile, no adding recordings", shipped_refusal), \
        "help text that dropped test files while the panel still refuses them reads wrong"
    assert verdict("no saving the profile, no adding recordings",
                   "to change the profile, add recordings"), \
        "both lists shortened in one change has to pass"


def _the_adjacent_literals(chunk):
    """A message wrapped over two source lines reads as one sentence: joins the string literals."""

    return " ".join(re.sub(r'"\s*f?"', "", chunk).split())


def _the_double_adjustment_refusal_the_manual_quotes():
    """HOW-IT-WORKS.md:455-456 quotes the loader's refusal word for word: *"isha is adjusted
    twice, once under method: and once at the top level; keep the one you mean"*.

    Returns the quoted sentence from "is adjusted twice" onward; the prayer name in front of it is
    the manual's stand-in for the clash the loader prints."""

    text = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    quoted = re.search(r'\*"([a-z]+ (is adjusted twice[^"]*))"\*', text)
    if not quoted:
        return None
    return quoted.group(2).rstrip()


def _the_double_adjustment_refusal_the_loader_raises():
    """config.py:347-351: when a name appears under both `method:` adjustments and the top-level
    ones, the loader refuses with `{path}: {names} is adjusted twice, ...`.

    Returns the raised sentence from "is adjusted twice" onward, with the literals joined."""

    source = (REPO / "src" / "muezzin" / "config.py").read_text(encoding="utf-8-sig")
    anchor = source.find("{', '.join(clash)} ")
    if anchor < 0:
        return None
    lines = source[anchor:].splitlines()
    chunk = [lines[0]]
    for line in lines[1:]:
        if chunk[-1].rstrip().endswith('")'):
            break
        chunk.append(line)
    said = _the_adjacent_literals(" ".join(chunk))
    tail = said[said.find("is adjusted twice"):] if "is adjusted twice" in said else None
    return tail.rstrip(' ")') if tail else None


def test_the_double_adjustment_refusal_the_manual_quotes_is_the_one_the_loader_raises():
    """The manual does not describe the double-adjustment refusal, it prints it:
    docs/HOW-IT-WORKS.md:455-456 puts *"isha is adjusted twice, once under method: and once at the
    top level; keep the one you mean"* in quotation marks, and config.py:360-362 is the sentence
    that quotation comes from.

    Nothing links them. 430:433 checks `pytest.raises(ValueError, match="adjusted
    twice")`, which survives any rewrite after those two words: changing the loader to say "is
    adjusted in two places" left the manual quoting a refusal nobody raises, and the suite stayed
    green - the person following the manual searches the panel's output for words that never
    appear.

    So the two sentences are compared from "is adjusted twice" onward, in both directions by way
    of equality: a manual quoting words the loader stopped saying, and a loader saying something
    the manual never quoted, are the same mistake from either end.

    Nothing is frozen: the sentence can be reworded in one commit that moves both, and the loader
    can keep printing its `{path}: {names}` prefix, which the manual leaves out on purpose."""

    quoted = _the_double_adjustment_refusal_the_manual_quotes()
    raised = _the_double_adjustment_refusal_the_loader_raises()
    assert quoted is not None, (
        f"the loader raises {' '.join((raised or '').split())} and the manual no longer quotes "
        "the refusal it quotes")
    assert raised is not None, (
        f"the manual quotes {' '.join((quoted or '').split())} and the loader no longer refuses "
        "a double adjustment with a sentence that can be read")
    assert quoted == raised, (
        f"the manual quotes a refusal as {' '.join(quoted.split())} while the loader raises "
        f"{' '.join(raised.split())}")


def test_the_double_adjustment_guard_follows_the_refusal_being_reworded():
    """Pairing, not a frozen sentence: a manual quoting the old wording while the loader moved on
    reads wrong, and the manual moving with it reads right. Built from literal pieces so this file
    cannot match the sentences it quotes."""

    def verdict(manual, loader):
        quoted = re.search(r'\*"([a-z]+ (is adjusted[^"]*))"\*', " ".join(manual.split()))
        said = _the_adjacent_literals(loader)
        if not quoted or "is adjusted" not in said:
            return False
        tail = said[said.find("is adjusted"):]
        return quoted.group(2).rstrip() == tail.rstrip(' ")')

    manual_today = ('refused rather than guessed at - *"isha is adjusted twice, once under '
                    'method: and once at the top level; keep the one you mean"* - and so')
    loader_today = ('f"{path}: {\', \'.join(clash)} is adjusted twice, once under method: " '
                    'f"and once at the top level; keep the one you mean")')
    assert verdict(manual_today, loader_today), "the sentence as shipped was refused"
    assert not verdict(manual_today,
                       'f"{path}: {\', \'.join(clash)} is adjusted twice, once under method: and '
                       'once above it")'), "a loader that reworded its own refusal reads wrong"
    assert not verdict('refused - *"isha is adjusted in two places; keep the one you mean"* - so',
                       loader_today), "a manual quoting words the loader never says reads wrong"
    assert verdict('refused - *"isha is adjusted in two places; keep the one you mean"* - so',
                   'f"{path}: {\', \'.join(clash)} is adjusted in two places; keep the one you '
                   'mean")'), "the manual and the loader reworded in one change has to pass"


def _the_scan_button_the_manual_names():
    """HOW-IT-WORKS.md:193 describes the speaker table by naming its button in bold: **look
    again** scans with mDNS and shows speakers, groups and boxes.

    Returns the words the manual prints as the button's label."""

    text = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    named = re.search(r"\*\*([a-z ]+?)\*\* scans with mDNS", text)
    return named.group(1) if named else None


def _the_scan_button_the_page_draws():
    """page.py:591 draws the button: `<button id="scan">look again</button>`.

    Returns the label drawn on it."""

    page = " ".join((REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig").split())
    drawn = re.search(r'<button id="scan">([^<]+)</button>', page)
    return drawn.group(1) if drawn else None


def _the_scan_button_the_empty_table_asks_for():
    """page.py:1184: when nothing has been scanned yet the table says `press look again to see what
    is on the LAN`, which is the page telling a person the button's name in its own words.

    Returns the words it asks the person to press."""

    page = " ".join((REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8-sig").split())
    asked = re.search(r"press ([a-z ]+?) to see what is on the LAN", page)
    return asked.group(1) if asked else None


def test_the_scan_button_the_manual_names_is_the_one_the_page_draws_and_asks_for():
    """Three places say what the speaker-scan button is called. docs/HOW-IT-WORKS.md:193 bolds it:
    **look again** scans with mDNS and shows speakers, groups and boxes. page.py:591 draws it:
    `<button id="scan">look again</button>`. And page.py:1184, the sentence the table shows before
    anyone has pressed anything, spends its only chance at teaching the control by naming it:
    `press look again to see what is on the LAN`.

    Nothing compares them. No test in tests/ contains the words "look again" at all - test_web.py
    drives that button by its id, which is exactly why a rename would go unnoticed: relabelling the
    button to "rescan" left the manual bolding a button that is not there and the empty table
    asking for a press that no longer exists, with the suite green.

    So all three are compared as one string: the manual's bold label, the label on the button, and
    the words the page asks you to press. A mismatch reads as whichever pair disagrees.

    Nothing is frozen: the button can be relabelled in a commit that moves all three."""

    named = _the_scan_button_the_manual_names()
    drawn = _the_scan_button_the_page_draws()
    asked = _the_scan_button_the_empty_table_asks_for()
    assert named is not None, (
        f"the page draws a scan button labelled {drawn!r} and the manual no longer names it bold")
    assert drawn is not None, (
        f"the manual bolds {named!r} and asks for {asked!r} while the page no longer draws a "
        "scan button with a label to read")
    assert asked is not None, (
        f"the manual bolds {named!r} on a button labelled {drawn!r} and the empty table stopped "
        "telling anyone what to press")
    assert named == drawn, (
        f"the manual calls the scan button {named!r} while the page draws it as {drawn!r}")
    assert drawn == asked, (
        f"the page draws the scan button as {drawn!r} while its empty table asks the person to "
        f"press {asked!r}")


def test_the_scan_button_guard_follows_the_button_being_relabelled():
    """Pairing, not a frozen label: a relabelled button under a manual and an empty table that
    still say the old name reads wrong, and all three moving together reads right. Built from
    literal pieces so this file cannot match the sentences it quotes."""

    def verdict(manual, button, empty):
        named = re.search(r"\*\*([a-z ]+?)\*\* scans with mDNS", manual)
        drawn = re.search(r'<button id="scan">([^<]+)</button>', button)
        asked = re.search(r"press ([a-z ]+?) to see what is on the LAN", empty)
        return bool(named and drawn and asked
                    and named.group(1) == drawn.group(1) == asked.group(1))

    today = ("**look again** scans with mDNS", "<button id=" + '"scan"' + ">look again</button>",
             "press look again to see what is on the LAN")
    assert verdict(*today), "the label as shipped was refused"
    assert not verdict("**rescan** scans with mDNS", today[1], today[2]), \
        "a manual renaming the button on its own reads wrong"
    assert not verdict(today[0], "<button id=" + '"scan"' + ">rescan</button>", today[2]), \
        "a relabelled button the manual and the empty table never heard of reads wrong"
    assert verdict("**rescan** scans with mDNS", "<button id=" + '"scan"' + ">rescan</button>",
                   "press rescan to see what is on the LAN"), \
        "the button, the manual and the empty table renamed together has to pass"


def _the_moments_the_manual_says_times_prints():
    """HOW-IT-WORKS.md:53-59 closes the Events-card section with a promise: a prayer the profile
    makes no call for is gone from the page, but "`muezzin times` and the API still give every one
    of them".

    Returns the sentence the manual makes, flattened, or None when the promise is not there."""

    text = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    promised = re.search(r"`muezzin times` and the API still give every one of them", text)
    return promised.group(0) if promised else None


def _the_moments_the_times_table_prints():
    """cli.py:217-234 prints the table with a header row built from its own column list.

    Returns the column names in the header, in order."""

    import contextlib
    import io

    from muezzin.cli import main  # only this check runs the command

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        main(["times", "-c", str(REPO / "config" / "example.yaml"), "--date", "2027-01-01"])
    for line in out.getvalue().splitlines():
        if line.split()[:1] == ["date"]:
            return line.split()[1:]
    return None


def test_the_moments_the_manual_says_times_gives_are_the_ones_the_table_prints():
    """docs/HOW-IT-WORKS.md:53-59 explains what the single Events card costs, and settles it with
    a promise: the moments the page no longer prints are still there, because "`muezzin times` and
    the API still give every one of them".

    The API half was checked - test_web.py:143 asserts the day the daemon sends carries exactly
    `PRAYER_KEYS`. The command half was not: the command carried its own list of eight columns,
    written before `shurf` and `sunset` joined PRAYER_KEYS and the page's own ORDER, and no test
    read the header. `muezzin times` was printing eight of ten moments for a profile that can
    schedule all ten with `at: shurf` (the manual itself lists all ten at :491), while the manual
    promised ten - and someone reading the manual had no way to see a Shaf' time at all.

    So the table's header is compared to the scheduler's list of moments, and both to the sentence
    the manual makes. The column list is fixed to print every one of them.

    Nothing is frozen: a new moment can arrive in PRAYER_KEYS and has to arrive in the table too,
    which is the point."""

    from muezzin.scheduler import PRAYER_KEYS

    promised = _the_moments_the_manual_says_times_prints()
    printed = _the_moments_the_times_table_prints()
    assert promised is not None, (
        f"the table prints {' '.join(printed or [])} and the manual no longer promises what the "
        "command gives, which is what this check is for")
    assert printed is not None, (
        "`muezzin times` no longer prints a header row that starts with date, so nothing here "
        "can say which moments the table gives")
    assert printed == [key[:8] for key in PRAYER_KEYS], (
        f"the times table prints {' '.join(printed)} while the scheduler's moments are "
        f"{' '.join(PRAYER_KEYS)}: a moment that exists and is not in the table cannot be read "
        "from the command the manual says gives every one of them")


def test_the_times_columns_guard_follows_a_moment_being_added():
    """Pairing, not a frozen table: a moment the scheduler knows that the table never learned about
    reads wrong, and a table that learns it reads right. Built from literal pieces so this file
    cannot match the sentence it quotes."""

    def verdict(moments, columns):
        return columns == [moment[:8] for moment in moments]

    shipped = ["fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha", "midnight", "true_night",
               "shurf", "sunse" + "t"]
    assert verdict(shipped, [moment[:8] for moment in shipped]), "the table as shipped was refused"
    assert not verdict(shipped + ["eid"], [moment[:8] for moment in shipped]), \
        "a moment the scheduler gained that the table never printed reads wrong"
    assert not verdict(shipped, [moment[:8] for moment in shipped[:-1]]), \
        "a column the table prints for a moment nobody has reads wrong"
    assert verdict(shipped + ["eid"], [moment[:8] for moment in shipped + ["eid"]]), \
        "a moment added to the scheduler and to the table in one change has to pass"


def _the_binding_the_readme_counts_characters_for():
    """README.md:523-525 closes the Docker section with the one habit it asks for: the page has
    no login, so publish it on the loopback address rather than the LAN address. The sentence
    counts the cost of that habit - "worth the N characters" - and then prints both mappings, the
    bare one and the one with an address in front of it.

    Returns (the figure as written, the characters the two mappings differ by), or None when the
    sentence does not print both mappings next to the figure it counts."""

    text = " ".join((REPO / "README.md").read_text(encoding="utf-8-sig").split())
    claim = re.search(r"worth the (\w+) characters", text)
    if not claim:
        return None
    tail = text.find("answers only on that machine", claim.start())
    if tail < 0:
        return None
    region = text[claim.start():tail + len("answers only on that machine")]
    mappings = re.findall(r'"([^"]+)"', region)
    if len(mappings) != 2:
        return None
    short, long = sorted(mappings, key=len)
    if not long.endswith(short):
        return None
    return _figure(claim.group(1), "the README's character count"), long[: -len(short)]


def test_the_characters_the_readme_says_a_loopback_binding_costs_are_the_ones_it_prints():
    """README.md:523-525 asks for one habit and prices it: publishing the page as
    `"127.0.0.1:8080:8020"` instead of `"8080:8020"` is "worth the N characters", and the two
    mappings are printed in the same breath.

    The price was wrong by two: the sentence said eight characters over, while the address it
    prints in front of the bare mapping is `127.0.0.1:`, ten. A reader who counted them noticed
    the README argues from numbers it did not check, about the one line that decides whether the
    whole household's page is open to the LAN.

    So the figure in words is compared to the characters the two printed mappings differ by.
    Nothing is frozen: write a different address in front - `[::1]:`, `localhost:` - and the
    figure has to move with it."""

    counted = _the_binding_the_readme_counts_characters_for()
    assert counted is not None, (
        "the README no longer prices a loopback binding by counting the characters in front of "
        "the mapping it prints, and that figure is what this check keeps honest")
    figure, prefix = counted
    assert figure == len(prefix), (
        f"the README says a loopback binding is worth {figure} characters, but the address it "
        f"prints in front of the bare mapping is {prefix!r}, which is {len(prefix)}")


def test_the_binding_prefix_guard_follows_the_address_being_changed():
    """Pairing, not a fixed ten: the README moving its figure while the address stays put reads
    wrong, and the address moving with the figure reads right. Built from literal pieces so this
    file cannot match the sentence it quotes."""

    def verdict(figure, mapping, bare):
        return figure == len(mapping) - len(bare) and mapping.endswith(bare)

    shipped = '"127' + '.0.0.1:8080:8020"'
    assert verdict(10, shipped.strip('"'), '"8080:8020"'.strip('"')), \
        "the README as shipped was refused"
    assert not verdict(8, shipped.strip('"'), '"8080:8020"'.strip('"')), \
        "a figure that no longer matches the address printed next to it reads wrong"
    assert not verdict(9, shipped.strip('"'), "8080:" + "8020"), \
        "a figure counted off something other than the difference reads wrong"
    assert verdict(6, "[::1]:" + "8080:8020", "8080:8020"), \
        "a shorter address, priced at its own length, has to pass"


def _the_view_shape_the_manual_counts():
    """HOW-IT-WORKS.md:347-349 and :369-375 describe a map view twice, in words: "A view of that
    map is nine squares, three across and three down", and later "a view now has one number for
    its shape, three across and three down". The queue the daemon keeps is sized by the same
    figure - "the daemon holds the nine in a queue".

    Returns (total, across, down) as written, or None when the manual stops counting a view in
    words."""

    text = " ".join((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig").split())
    counted = re.search(r"(\w+) squares, (\w+) across and (\w+) down", text)
    if not counted:
        return None
    return tuple(_figure(word, "the manual's map view shape") for word in counted.groups())


def _the_view_shape_the_page_draws():
    """page.py:1295-1298 keeps one number for the shape of a view - `const MG=3;` - because the
    grid, the mark on it and the arithmetic that turns a click back into degrees all read it.

    Returns that number, or None when the page no longer keeps one number for the shape."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8")
    drawn = re.search(r"const MG=(\d+);", page)
    return int(drawn.group(1)) if drawn else None


def test_the_view_the_manual_counts_is_the_view_the_page_draws():
    """docs/HOW-IT-WORKS.md:347-349 says a view of the map is "nine squares, three across and
    three down", and :369-375 says the same shape again as the reason one number holds the grid,
    the mark and the click together.

    The page half was checked - test_web.py:4674-4691 reads `const MG=3;` and asserts the grid,
    the loops and the click arithmetic all use it. The prose half was not: wordnum listed
    "three across", "three down", "nine in" and "nine are" as figures no test mentioned, so a
    view resized to four squares - the change the section's own argument invites, since no rule
    says how big a square ought to be - would leave the manual counting a map nobody gets.

    So the manual's three figures are compared to MG: across and down have to be MG, and the
    total has to be MG squared. Nothing is frozen: MG moves, and the prose moves with it."""

    counted = _the_view_shape_the_manual_counts()
    drawn = _the_view_shape_the_page_draws()
    assert counted is not None, (
        "the manual no longer counts a map view in squares across and down, and that count is "
        "what this check keeps tied to the page")
    assert drawn is not None, (
        "the page no longer keeps one number for the shape of a view, which is the number the "
        "manual's figures are supposed to be")
    total, across, down = counted
    assert across == drawn and down == drawn, (
        f"the manual says a view is {across} across and {down} down while the page builds it "
        f"{drawn} by {drawn}: the section explains a fault that came from two parts disagreeing "
        "about the shape, and now the prose disagrees too")
    assert total == drawn * drawn, (
        f"the manual says a view is {total} squares while the page draws {drawn * drawn} of them")


def test_the_view_shape_guard_follows_a_view_being_resized():
    """Pairing, not a frozen 3x3: prose that still counts nine squares after the page moved to
    four across reads wrong, and prose that moved with it reads right. Built from literal pieces
    so this file cannot match the sentence it quotes."""

    def verdict(total, across, down, drawn):
        return across == drawn == down and total == drawn * drawn

    assert verdict(9, 3, 3, 3), "the manual as shipped was refused"
    assert not verdict(9, 3, 3, 4), "prose that kept counting while the page resized reads wrong"
    assert not verdict(12, 3, 4, 3), "a total that is not across times down reads wrong"
    assert not verdict(16, 4, 4, 3), "prose that resized while the page kept its number reads wrong"
    assert verdict(16, 4, 4, 4), "a view resized in the page and counted in the manual passes"


def _the_device_tables_the_manual_prints():
    """HOW-IT-WORKS.md:766-782 shows what `muezzin devices --timeout 8` answers: one fenced block
    with two tables, the speaker table whose header is "speaker / group  model  group  address"
    and the box table whose header is "box  protocol  player  address", two box rows both
    reporting the protocol as `muezzin_box`.

    Returns (speaker header cells, box header cells, protocol column values), or None when the
    manual no longer prints both tables."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    at = text.find("speaker / group")
    if at < 0:
        return None
    block = text[text.rindex("```", 0, at):text.index("```", at)]
    lines = [line for line in block.splitlines()
             if line.strip() and not line.strip().startswith("```")]
    boxes = [i for i, line in enumerate(lines) if line.strip().startswith("box")]
    if not boxes:
        return None
    speaker = re.split(r"\s{2,}", lines[0].strip())
    box = re.split(r"\s{2,}", lines[boxes[0]].strip())
    protocols = [re.split(r"\s{2,}", line.strip())[1] for line in lines[boxes[0] + 1:]]
    return speaker, box, protocols


def _the_device_tables_the_command_prints():
    """cli.py:570-585 prints those two tables: the speaker header names its columns from
    `{'speaker / group':<28} {'model':<26} {'group':<6}`, and the box header from
    `{'box':<28} {'protocol':<16} {'player':<10}`, each followed by a plain `address`. The box
    rows print `b["kind"]` under protocol, and backends.py:1789-1798 stamps that kind on every
    box it reads back from mDNS.

    Returns (speaker header cells, box header cells, protocol values the code can print), or None
    when the command no longer builds its headers that way."""

    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8-sig")
    headers = re.findall(r"print\(f\"\{'([^']+)':<\d+\} \{'([^']+)':<\d+\} \{'([^']+)':<\d+\} "
                         r"address\"\)", source)
    if len(headers) != 2:
        return None
    speaker_row, box_row = headers
    backends = (REPO / "src" / "muezzin" / "backends.py").read_text(encoding="utf-8-sig")
    at = backends.find('browse_service("_muezzin._tcp')
    if at < 0:
        return None
    block = "\n".join(backends[at:].splitlines()[:14])
    kinds = re.findall(r'"kind": "([a-z_-]+)"', block)
    if not kinds:
        return None
    return ([*speaker_row, "address"], [*box_row, "address"], kinds)


def test_the_device_tables_the_manual_prints_are_the_ones_the_command_prints():
    """docs/HOW-IT-WORKS.md:766-782 is a screenshot in text: what `muezzin devices` answers on a
    LAN with two groups, four speakers and two boxes. Its two headers name the columns a reader
    will look at, and the `protocol` column of both box rows says `muezzin_box` - the word the
    daemon stamps on a box it found over mDNS, and the word a reader would grep for in a bug
    report.

    Nothing compared them. The printed headers come from cli.py:571 and :582, which build each
    column out of a literal label; the protocol value comes from backends.py:1776. Rename a
    column, or call a box something else, and the manual keeps showing a table nobody can
    reproduce - the same class of stale as the wire-protocol block, where a renamed route left
    the reader curling a path the box had stopped answering.

    So the manual's cells are compared with the labels the command prints and with the kind the
    code stamps. Nothing is frozen: a column renamed in the code and in the manual in one change
    reads fine."""

    printed = _the_device_tables_the_manual_prints()
    printed_by_code = _the_device_tables_the_command_prints()
    assert printed is not None, (
        "the manual no longer prints the two tables `muezzin devices` answers, and those tables "
        "are what this check compares with the command")
    assert printed_by_code is not None, (
        "the device tables are no longer built from a printed header row and a kind stamped on "
        "each box row, so nothing here says what the command prints")
    speaker, box, protocols = printed
    code_speaker, code_box, kinds = printed_by_code
    assert speaker == code_speaker, (
        f"the manual heads its speaker table {' '.join(speaker)} while the command prints "
        f"{' '.join(code_speaker)}: the block is a report of what the command answers")
    assert box == code_box, (
        f"the manual heads its box table {' '.join(box)} while the command prints "
        f"{' '.join(code_box)}")
    assert set(protocols) == set(kinds), (
        f"the manual's box rows report the protocol as {' '.join(sorted(set(protocols)))} while "
        f"the daemon stamps a box as {' '.join(sorted(kinds))}: a reader looking for one of "
        "those words in their own output finds neither")


def test_the_device_table_guard_follows_a_column_being_renamed():
    """Pairing, not a frozen table: a protocol renamed in the code and left alone in the manual
    reads wrong, and one renamed in both reads right. Built from literal pieces so this file
    cannot match the block it quotes."""

    def verdict(doc_box, doc_protocols, code_box, kinds):
        return doc_box == code_box and set(doc_protocols) == set(kinds)

    box = ["box", "protocol", "player", "address"]
    speaker_protocols = ["muezzin_box", "muezzin_box"]
    assert verdict(box, speaker_protocols, box, ["muezzin_box"]), "the manual as shipped was refused"
    assert not verdict(box, ["muezzin" + "_lan"], box, ["muezzin_box"]), \
        "a protocol the code stamps that the manual never prints reads wrong"
    assert not verdict(["box", "type" + "", "player", "address"], speaker_protocols, box,
                       ["muezzin_box"]), \
        "a column the manual heads differently than the command prints reads wrong"
    assert verdict(["box", "type", "player", "address"], ["cast_box"], ["box", "type", "player",
                                                                       "address"], ["cast_box"]), \
        "a column and a protocol renamed together in code and manual have to pass"


def _the_group_column_the_manual_prints():
    """HOW-IT-WORKS.md:770-777 prints the speaker half of the `muezzin devices` answer with a
    `group` column: the two groups read `yes` and each is followed by an indented line beginning
    `members: `, the two speakers read `-` and neither has such a line.

    Returns (the column cells in row order, the indentation of each members line, the notes after
    `members: `), or None when the manual no longer prints that column."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8-sig")
    at = text.find("speaker / group")
    if at < 0:
        return None
    block = text[text.rindex("```", 0, at):text.index("```", at)]
    lines = [line for line in block.splitlines()
             if line.strip() and not line.strip().startswith("```")]
    header = re.split(r"\s{2,}", lines[0].strip())
    if "group" not in header or header.index("group") != 2:
        return None
    cells, indents, notes = [], [], []
    for line in lines[1:]:
        if line.strip().startswith("box"):
            break
        if line.startswith(" "):
            if line.strip().startswith("members:"):
                indents.append(len(line) - len(line.lstrip(" ")))
                notes.append(line.strip().removeprefix("members:").lstrip())
        else:
            cells.append(re.split(r"\s{2,}", line.strip())[2])
    return cells, indents, notes


def _the_group_column_the_command_prints():
    """cli.py:571-579 prints that column as `{'yes' if d['group'] else '-':<6}`, and under a row
    that took the first spelling it prints a members line indented by `" " * 34`, whose text comes
    from one of three notes: `members: ` followed by the names, `members: unknown, ...`, or
    `members: nobody claimed it`. A row taking the other spelling prints nothing under it.

    Returns (the two spellings, the indentation, the notes the command can print), or None when
    the command no longer builds the column and the members line that way."""

    source = (REPO / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8-sig")
    spelling = re.search(r"\{'(\w+)' if d\['group'\] else '([^']*)':<\d+\}", source)
    indent = re.search(r'print\(" " \* (\d+) \+ note\)', source)
    if not spelling or not indent:
        return None
    notes = re.findall(r'note = "(members:[^"]*)"', source)
    if not notes:
        return None
    return [spelling.group(1), spelling.group(2)], int(indent.group(1)), notes


def test_the_group_column_the_manual_prints_is_the_one_the_command_prints():
    """docs/HOW-IT-WORKS.md:770-777 is the part of the `muezzin devices` screenshot that tells a
    reader how to read it: a group says `yes` under `group` and lists its speakers on an indented
    line below, a speaker says `-` and has no such line. Both spellings and the indentation come
    out of cli.py:573 and :579, which pick the word from a conditional and pad the members line by
    hand.

    Nothing held them together. Change `yes` to `Y`, or move the members line to a different
    column, and the manual keeps showing a layout nobody sees in their own terminal - and the
    members line is the only place the command answers "which speakers are in this group", which
    is the thing a person sets `target:` from.

    So the manual's cells, its indentation, and its members notes are compared with what the
    command prints. Nothing is frozen: a spelling or an indent moved in the code and in the manual
    in one change reads fine."""

    printed = _the_group_column_the_manual_prints()
    printed_by_code = _the_group_column_the_command_prints()
    assert printed is not None, (
        "the manual no longer prints the group column of the device table, and that column is "
        "what this check compares with the command")
    assert printed_by_code is not None, (
        "the group column and its members line are no longer built from a conditional spelling "
        "and a hand-padded note, so nothing here says what the command prints")
    cells, indents, notes = printed
    spellings, indent, code_notes = printed_by_code
    yes, no = spellings
    assert set(cells) == {yes, no}, (
        f"the manual's group column reads {' '.join(sorted(set(cells)))} while the command prints "
        f"{yes} or {no}: the block is a report of what the command answers")
    grouped = [cell == yes for cell in cells]
    assert sum(grouped) == len(indents), (
        f"the manual lists members under {sum(grouped)} of its rows but the command prints a "
        f"members line only for a row reading {yes}, which the manual does {len(indents)} times")
    assert all(ind == indent for ind in indents), (
        f"the manual indents its members lines by {indents} spaces while the command pads them by "
        f"{indent}, so the layout in the manual is not the layout on a terminal")
    plain = [note.removeprefix("members:").strip() for note in code_notes
             if note.removeprefix("members:").strip() == ""]
    assert plain, (
        f"the command no longer prints a members line as names joined by commas, only "
        f"{' / '.join(code_notes)}: the manual lists members the plain way")
    for note in notes:
        assert note not in [n.removeprefix("members:").strip() for n in code_notes if n.strip()], (
            f"the manual writes 'members: {note}', which is one of the things the command says "
            "when a group has no readable members, shown as an ordinary group listing")
        assert ", " in note, (
            f"the manual writes 'members: {note}', while the command lists a group's speakers as "
            "names joined by commas")


def test_the_group_column_guard_follows_the_word_being_changed():
    """Pairing, not a frozen table: `yes` changed in the manual alone reads wrong, `yes` changed
    in the command alone reads wrong, and changed in both reads right. Built from literal pieces
    so this file cannot match the block it quotes."""

    def verdict(cells, indents, yes, no, indent):
        return (set(cells) == {yes, no}
                and sum(cell == yes for cell in cells) == len(indents)
                and all(ind == indent for ind in indents))

    ok = (["yes", "yes", "-", "-"], [34, 34], "yes", "-", 34)
    assert verdict(*ok), "the manual as shipped was refused"
    assert not verdict(["Y", "Y", "-", "-"], [34, 34], "yes", "-", 34), \
        "a group column the manual spells differently than the command reads wrong"
    assert not verdict(["yes", "yes", "-", "-"], [34, 34], "Y", "-", 34), \
        "a group column the command spells differently than the manual reads wrong"
    assert not verdict(["yes", "yes", "-", "-"], [30, 34], "yes", "-", 34), \
        "a members line padded to a different column than the command pads it reads wrong"
    assert verdict(["yes", "yes", "-", "-"], [30, 30], "yes", "-", 30), \
        "a members line re-padded in the command and in the manual together has to pass"
    assert verdict(["in", "in", "out", "out"], [30, 30], "in", "out", 30), \
        "a column renamed to other words in the command and the manual together has to pass"


def _the_ports_the_readme_shows():
    """README.md:412-416, the paragraph a reader reaches when a port is already taken:
    "The page's port is an argument: `--web 8080` on the daemon, `--port 8080` on the bare
    `web` command. The media port ... is a profile field, `http_port: 8010`, and the page
    never changes it".

    Returns (the flag it names for the daemon, the flag it names for `web`, the profile
    field it names for the media port, the number written beside that field), or None when
    the paragraph no longer states all four."""

    text = (REPO / "README.md").read_text(encoding="utf-8")
    page = re.search(r"The page's port\s*\nis an argument: `(--[a-z-]+) \d+` on the daemon, "
                     r"`(--[a-z-]+) \d+` on the bare `web` command", text)
    media = re.search(r"`([a-z_]+): (\d+)`, and the page never changes it", text)
    if not page or not media:
        return None
    return page.group(1), page.group(2), media.group(1), int(media.group(2))


def _a_value_the_program_takes(help_text, flag):
    """Whether a subcommand's own usage line lists a flag, and what it takes there.

    Returns the metavar as written (so `--web` answers `[PORT]` and `--port` answers
    `PORT`), an empty string when the flag is listed but takes nothing, and None when the
    subcommand does not list that flag at all."""

    usage = re.sub(r"\s+", " ", help_text.split("usage:", 1)[1].split("\n\n", 1)[0])
    listed = re.search(re.escape(flag) + r"(?:\s+(\[[^\]]+\]|[A-Z][A-Z_]*))?", usage)
    if not listed:
        return None
    return listed.group(1) or ""


def _the_usage_the_program_prints(*args):
    """What `python -m muezzin <args> --help` prints from this checkout."""

    import subprocess
    import sys

    listing = subprocess.run([sys.executable, "-m", "muezzin", *args, "--help"],
                             capture_output=True, text=True, cwd=REPO, check=False)
    assert listing.returncode == 0, (
        f"`muezzin {' '.join(args)} --help` failed, so its flags cannot be read back")
    return listing.stdout


def test_the_ports_the_readme_names_are_the_ones_the_program_takes():
    """README.md:412-416 is the answer to "the port is taken, what do I change", and it
    names one spelling per command: `--web 8080` on the daemon, `--port 8080` on the bare
    `web` command, and the media port as the profile field `http_port: 8010`.

    Those four names live in three places. The flags are declared in cli.py:968 and
    cli.py:976, where the page's port is a flag on two different subcommands under two
    different spellings, and the field is a dataclass default in config.py. Nothing
    compared them: the suite runs `daemon --web 9000` and `web --port` because those are
    convenient argv, and the compose guard reads `--web` out of example blocks it parses
    itself, so a flag renamed on one subcommand, or made a switch that takes no value, or
    a media default moved without the sentence, leaves the reader typing a command line
    the program refuses.

    So the paragraph is read back against what each subcommand's own `--help` usage line
    lists, and the number beside the media field against the default the profile carries.
    A pairing, not a ban: the page's port can be spelled differently on either command and
    the media default can move, as long as the sentence moves in the same change."""

    from dataclasses import fields

    from muezzin.config import Profile

    named = _the_ports_the_readme_shows()
    assert named is not None, (
        "the Ports paragraph no longer names both page-port flags and the media field with "
        "a number beside it, and those four are what this check reads back")
    daemon_flag, web_flag, media_field, media_number = named
    assert daemon_flag != web_flag, (
        f"the paragraph names {daemon_flag} for both commands, which is not the pair it "
        "exists to spell out")

    daemon_help = _the_usage_the_program_prints("daemon")
    web_help = _the_usage_the_program_prints("web")
    for flag, help_text, where in ((daemon_flag, daemon_help, "the daemon"),
                                   (web_flag, web_help, "the bare `web` command")):
        takes = _a_value_the_program_takes(help_text, flag)
        assert takes is not None, (
            f"the paragraph tells the reader to set the page's port {where} with {flag}, "
            f"and {where} does not list {flag} at all")
        assert takes != "", (
            f"the paragraph writes a number after {flag} {where}, but {where} takes "
            "nothing there: the command as written does not parse")

    defaults = {f.name: f.default for f in fields(Profile)}
    assert media_field in defaults, (
        f"the paragraph calls the media port the profile field `{media_field}:` and the "
        f"profile has no such field (it has {sorted(defaults)})")
    assert defaults[media_field] == media_number, (
        f"the paragraph writes `{media_field}:` with the number {media_number}, and the "
        f"profile's own default for that field is {defaults[media_field]}: the number is "
        "what a reader who has not opened the profile yet will type")


def test_the_port_spelling_guard_follows_a_flag_being_renamed():
    """Pairing, not a frozen spelling: a flag renamed on one subcommand while the
    paragraph still names the old one reads wrong, and so does a number that no longer
    matches the field's default; both moved in the same change reads right. Built from
    literal pieces so this file cannot match the paragraph it quotes."""

    def verdict(daemon_flag, web_flag, daemon_usage, web_usage, number, default):
        problems = []
        for flag, usage, where in ((daemon_flag, daemon_usage, "daemon"),
                                   (web_flag, web_usage, "web")):
            takes = _a_value_the_program_takes(usage, flag)
            if takes is None:
                problems.append(f"{where} does not list {flag}")
            elif takes == "":
                problems.append(f"{where} takes nothing after {flag}")
        if number != default:
            problems.append(f"the number is {number}, the default is {default}")
        return problems

    usage_daemon = "usage: muezzin daemon [-h] [-c CONFIG] [--web [PORT]] [--read-only]"
    usage_web = "usage: muezzin web [-h] [-c CONFIG] [--port PORT] [--read-only]"
    today = ("--" + "web", "--" + "port", usage_daemon, usage_web, 8010, 8010)
    assert not verdict(*today), f"the file as shipped was refused: {verdict(*today)}"
    assert verdict("--" + "web", "--" + "page", usage_daemon, usage_web, 8010, 8010), \
        "a page-port flag renamed on the bare web command and not in the paragraph reads wrong"
    assert verdict("--" + "web", "--" + "port",
                   usage_daemon.replace("[--web [PORT]]", "[--web]"), usage_web, 8010, 8010), \
        "a --web that stopped taking a number still leaves a number in the paragraph"
    assert verdict("--" + "web", "--" + "port", usage_daemon, usage_web, 8011, 8010), \
        "a media number moved in the paragraph alone reads wrong"
    moved_web = usage_web.replace("--port PORT", "--page PORT")
    assert not verdict("--" + "web", "--" + "page", usage_daemon, moved_web, 8010, 8010), \
        "a flag renamed in the program and in the paragraph together has to pass"
    assert not verdict("--" + "web", "--" + "port", usage_daemon, usage_web, 8011, 8011), \
        "a media default moved in the profile and in the paragraph together has to pass"


def _the_recordings_card_the_page_prints():
    """The fine print under the page's Recordings table (src/muezzin/page.py:578-587), the
    part that ends "The README says how each of these lands in the profile."

    Returns (the column names the card spells in bold, the profile keys it names in
    code type), or None when that card no longer reads the way this reads it."""

    page = (REPO / "src" / "muezzin" / "page.py").read_text(encoding="utf-8")
    start = page.find("Every row is a file in <code>media_dir</code>")
    end = page.find("lands in the profile.</div>", start)
    if start < 0 or end < 0:
        return None
    block = page[start:end]
    labels = [word for word in re.findall(r"<b>([^<$]+)</b>", block) if word.strip()]
    keys = re.findall(r"<code>([^<]+)</code>", block)
    return labels, keys


def _the_recordings_card_the_readme_prints():
    """The README's own tour of that card: the paragraph beginning "The **Recordings** card
    is that folder on the page" and the bullets under it.

    Returns (the column names its bullets spell in bold, the whole bullet text), or None
    when the README stopped describing the card."""

    text = (REPO / "README.md").read_text(encoding="utf-8")
    start = text.find("The **Recordings** card is that folder on the page")
    if start < 0:
        return None
    rest = text[start:]
    chunks = re.split(r"\n\n(?!\*)", rest, maxsplit=1)
    bullets = chunks[0]
    labels = []
    for bullet in re.split(r"(?m)^\* ", bullets)[1:]:
        found = re.findall(r"\*\*([^*]+)\*\*", bullet)
        if found:
            labels.append(found[0])
    return labels, bullets


def test_the_recordings_card_the_page_describes_is_the_one_the_readme_describes():
    """The page's Recordings card closes with a promise: "The README says how each of
    these lands in the profile." That sentence points at README.md:228-239, which walks
    the same three columns and names the key the Random switch writes.

    Nothing held the two together. The card's behaviour is tested from the API side, so a
    column renamed on the page, or a new one added, or the README's tour rewritten to
    talk about a card the page no longer shows, leaves the page promising a walk-through
    the reader cannot find - and the suite never notices, because the labels are prose on
    both sides.

    So the labels and profile keys the page's card prints are read back against the
    README's bullets in both directions, and each key the card types in code has to be
    something the README actually names. A pairing, not a freeze: a column can be renamed
    or added as long as the README's tour moves in the same change."""

    printed = _the_recordings_card_the_page_prints()
    assert printed is not None, (
        "the Recordings card no longer runs from 'Every row is a file in media_dir' to "
        "'lands in the profile', which is what the card promises the README explains")
    labels, keys = printed
    assert labels, "the Recordings card names no columns, so there is nothing to pair"

    documented = _the_recordings_card_the_readme_prints()
    assert documented is not None, (
        "the page still says the README explains the Recordings card, and the README no "
        "longer has a passage describing that card")
    readme_labels, _bullets = documented
    assert readme_labels, "the README's tour of the card names no columns in bold"

    readme = (REPO / "README.md").read_text(encoding="utf-8")
    missing = [word for word in labels if word not in readme_labels]
    assert not missing, (
        f"the page's card shows {missing}, and the README, which the card says explains "
        f"these, lists {readme_labels} instead")
    gone = [word for word in readme_labels if word not in labels]
    assert not gone, (
        f"the README walks the reader through {gone} on this card, and the card no longer "
        f"has it: it shows {labels}")
    for key in keys:
        name = key.split(":")[0].strip()
        assert key in readme or name in readme, (
            f"the card tells the reader the profile key `{key}` is what its button writes, "
            f"and the README it points at never names {key}")


def test_the_recordings_card_guard_follows_a_column_being_renamed():
    """Pairing, not a frozen set of column names. Built from literal pieces so this file
    cannot match the card text it is comparing."""

    def verdict(page_labels, page_keys, readme_labels, readme_text):
        problems = []
        problems += [f"page shows {word}" for word in page_labels
                     if word not in readme_labels]
        problems += [f"README walks {word}" for word in readme_labels
                     if word not in page_labels]
        problems += [f"key {key}" for key in page_keys
                     if key not in readme_text and key.split(":")[0].strip() not in readme_text]
        return problems

    labels = ["Event", "delete", "Random"]
    keys = ["media" + "_dir", "library: exclude:"]
    bullets = ("The **Random** switch writes under `library: exclude:`. The **Event** "
               "column puts it at the end. **delete** refuses. That folder is `media_dir`.")
    today = verdict(labels, keys, ["Random", "Event", "delete"], bullets)
    assert not today, f"the repo as shipped was refused: {today}"
    assert verdict(labels, keys, ["Random", "Add to event", "delete"], bullets), \
        "a column renamed in the manual alone reads wrong"
    assert verdict(labels + ["Reveal"], keys, ["Random", "Event", "delete"], bullets), \
        "a column added on the page alone reads wrong"
    assert verdict(labels, keys + ["play_after"], ["Random", "Event", "delete"], bullets), \
        "a profile key named by the page and not by the manual reads wrong"
    moved = bullets.replace("**Event**", "**Add to event**")
    assert not verdict(["Add to event", "delete", "Random"], keys,
                       ["Random", "Add to event", "delete"], moved), \
        "a column renamed on the page and in the manual together has to pass"
    with_reveal = ["Random", "Reveal", "Event", "delete"]
    widened = verdict(labels + ["Reveal"], keys, with_reveal, bullets)
    assert not widened, \
        "a column added on the page and written into the manual together has to pass"


def _the_servers_the_manual_says_open_on_every_address():
    """What docs/HOW-IT-WORKS.md:1034-1043 promises about the listening servers.

    Returns (the servers the manual lists as listening on 0.0.0.0, the number word it
    counts the shared bind class with, and that class's name), or None if the manual no
    longer makes that claim in those words."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    listed = re.search(r"The ([^.]{0,240}?) all listen on `0\.0\.0\.0`", text, re.DOTALL)
    counted = re.search(
        r"all (\w+) servers bind through one class of muezzin.s own, `([\w.]+)`", text,
        re.DOTALL)
    if not listed or not counted:
        return None
    words = [w.strip() for w in re.split(r", | and ", listed.group(1).replace("\n", " "))]
    return words, counted.group(1), counted.group(2)


def _the_servers_the_code_opens_on_every_address():
    """Every place the program opens a listening server on all interfaces.

    Returns a list of (module file name, the class it binds through) in file order."""

    sites = []
    for path in sorted((REPO / "src" / "muezzin").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"(\w+)\(\(\"0\.0\.0\.0\", ", text):
            sites.append((path.name, match.group(1)))
    return sites


# The manual names these servers by their job, not by their file: the panel server is the
# web page's own, so it shows up as "the panel" rather than as web.py.
_THE_JOB_EACH_SERVER_IS_CALLED = {"web.py": "panel", "media.py": "media", "box.py": "box",
                                  "localplay.py": "local player"}


def test_the_servers_the_manual_says_bind_as_one_class_are_the_ones_that_do():
    """docs/HOW-IT-WORKS.md:1034-1043 says the panel, the media server and a box's own
    server all listen on `0.0.0.0`, and that "all three servers bind through one class of
    muezzin's own, `net.LANServer`", because the standard library's class pauses on
    getfqdn() while it binds - 35.0 s on a Pi-shaped machine with no DNS entry.

    The class exists and test_net.py keeps it from resolving names, but nothing tied the
    manual's count and its list of servers to the code. A fourth server opened the same
    way, or one of the three reverted to the standard library's class, leaves the manual
    explaining a fix that no longer covers what the program runs, and nothing notices:
    the standard binding still works, just slowly, so no other test cares.

    So the manual's count, its list, the class it names and the bind sites in src/muezzin
    have to agree, and each site has to be one the manual has a word for. A pairing, not
    a ban: a server can move to another class or a new one can appear as long as the
    manual's sentence and list move with it."""

    manual = _the_servers_the_manual_says_open_on_every_address()
    assert manual is not None, (
        "HOW-IT-WORKS no longer lists the servers that listen on 0.0.0.0 and counts the "
        "ones sharing a bind class, which is the claim this holds")
    words, count_word, class_name = manual

    spelled = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
    assert count_word in spelled, (
        f"the manual counts its shared-bind servers with {count_word!r}, which this cannot "
        f"turn into a number: {sorted(spelled)}")
    assert len(words) == spelled[count_word], (
        f"the manual says {count_word} servers share the bind class, and then lists "
        f"{len(words)}: {words}")

    sites = [site for site in _the_servers_the_code_opens_on_every_address()
             if site[1] == class_name.split(".")[-1]]
    assert sites, f"nothing in src/muezzin binds on 0.0.0.0 through {class_name} any more"
    assert len(sites) == spelled[count_word], (
        f"the manual says {count_word} servers bind through {class_name}, and the code "
        f"opens {len(sites)} that way: {sites}")

    unnamed = [name for name, _kind in sites
               if _THE_JOB_EACH_SERVER_IS_CALLED.get(name) not in " ".join(words)]
    assert not unnamed, (
        f"the manual walks through {words}, and says nothing about {unnamed}, which binds "
        f"through {class_name}")


def test_the_shared_bind_guard_follows_a_server_being_moved():
    """Pairing, not a frozen trio. Driven from literal pieces so it cannot match the
    manual's own sentences by accident."""

    def verdict(words, count_word, class_name, sites):
        problems = []
        number = {"two": 2, "three": 3, "four": 4, "five": 5}.get(count_word)
        shared = [site for site in sites if site[1] == class_name]
        if number is None:
            problems.append(f"count word {count_word}")
        else:
            if len(words) != number:
                problems.append(f"lists {len(words)} but counts {count_word}")
            if len(shared) != number:
                problems.append(f"counts {count_word} and the code opens {len(shared)}")
        if not shared:
            problems.append(f"nothing binds through {class_name}")
        problems += [f"no word for {name}" for name, kind in shared
                     if _THE_JOB_EACH_SERVER_IS_CALLED.get(name, name) not in " ".join(words)]
        return problems

    listed = ["panel", "the media server", "a box's own server"]
    trio = [("box.py", "LAN" + "Server"), ("media.py", "LAN" + "Server"),
            ("web.py", "LAN" + "Server")]
    off = ("web.py", "HTTP" + "Server")
    today = verdict(listed, "three", "LAN" + "Server", trio)
    assert not today, f"the repo as shipped was refused: {today}"
    assert verdict(listed, "four", "LAN" + "Server", trio), \
        "a count changed in the manual alone reads wrong"
    assert verdict(listed, "three", "LAN" + "Server", [trio[0], trio[1], off]), \
        "one server moved off the shared class alone reads wrong"
    moved = verdict(["the media server", "a box's own server"], "two", "LAN" + "Server",
                    [trio[0], trio[1], off])
    assert not moved, "a server moved off and written out of the list together has to pass"
    grown = verdict(listed + ["the local player"], "four", "LAN" + "Server",
                    trio + [("localplay.py", "LAN" + "Server")])
    assert not grown, \
        "a fourth shared server written into the manual as it appears has to pass"
    assert verdict(listed, "three", "LAN" + "Server",
                   trio + [("localplay.py", "LAN" + "Server")]), \
        "a shared server the manual never mentions reads wrong"


def _the_commented_services_the_compose_file_holds():
    """Service names docker-compose.yml carries as comments, in file order.

    A commented service is a recipe the reader uncomments, so it has to be as real as the
    ones that start: same shape (a name at the service indent, then indented keys), and
    the manual points at it by name."""

    names = []
    for line in (REPO / "docker-compose.yml").read_text(encoding="utf-8").split("\n"):
        match = re.match(r"^  # ([a-z][a-z0-9-]*):\s*$", line)
        if match:
            names.append(match.group(1))
    return names


def _the_compose_service_the_manual_names():
    """The service docs/HOW-IT-WORKS.md:1168-1173 offers as the alternative to host
    networking: "a commented `muezzin-lookup-only` service with a `ports:` mapping".

    Returns the name it cites, or None when the manual stopped naming a service."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    match = re.search(r"a commented `([a-z][a-z0-9-]+)` service with a `ports:`", text)
    return match.group(1) if match else None


def test_the_commented_service_the_manual_points_at_is_in_the_compose_file():
    """docs/HOW-IT-WORKS.md:1168-1173 sends a reader who only wants the timetable to
    "the alternative in the checked-in file - a commented `muezzin-lookup-only` service
    with a `ports:` mapping". The reader is told to uncomment something by name, and
    nothing tied that name to docker-compose.yml.

    Renaming the commented service, or deleting it, leaves the manual sending people to a
    service that is not there; renaming what the manual cites leaves the file holding a
    recipe no document explains. Both halves are prose-to-config, so no run of compose
    notices: the commented block never starts, and the manual is prose.

    So every commented service in the compose file has to be named by that sentence, and
    the name the sentence cites has to be a commented service in the file. A pairing, not
    a frozen name: the recipe can be renamed or a second one added as long as the manual
    calls it by the new name."""

    named = _the_compose_service_the_manual_names()
    assert named is not None, (
        "HOW-IT-WORKS no longer offers a commented service by name, which is the claim "
        "this holds to the compose file")
    commented = _the_commented_services_the_compose_file_holds()
    assert commented, "docker-compose.yml holds no commented service at all"

    missing = [name for name in commented if name != named]
    assert not missing, (
        f"docker-compose.yml carries {missing} commented out, and the manual only points "
        f"the reader at {named}")
    assert named in commented, (
        f"the manual tells the reader to uncomment {named}, and the compose file's "
        f"commented services are {commented}")

    body = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    block = body.split(f"  # {named}:", 1)[1].split("\n\n", 1)[0]
    assert re.search(r"(?m)^  #\s+ports:\s*$", block), (
        f"the manual calls {named} a service with a `ports:` mapping, and the commented "
        "block no longer has one")


def test_the_commented_service_guard_follows_that_service_being_renamed():
    """Pairing, not a frozen service name. Built from literals so this cannot match the
    manual's sentence by accident."""

    def verdict(cited, commented, block_has_ports):
        problems = []
        if cited not in commented:
            problems.append(f"the manual cites {cited}, not in {commented}")
        problems += [f"{name} is commented out and uncited" for name in commented
                     if name != cited]
        if not block_has_ports:
            problems.append(f"{cited} has no ports mapping")
        return problems

    today = verdict("muezzin-" + "lookup-only", ["muezzin-" + "lookup-only"], True)
    assert not today, f"the repo as shipped was refused: {today}"
    assert verdict("muezzin-" + "lookup-only", ["muezzin-" + "web-only"], True), \
        "the recipe renamed on its own reads wrong"
    assert verdict("muezzin-" + "web-only", ["muezzin-" + "lookup-only"], True), \
        "the name changed in the manual alone reads wrong"
    assert not verdict("muezzin-" + "web-only", ["muezzin-" + "web-only"], True), \
        "the same recipe renamed in the file and in the manual together has to pass"
    assert verdict("muezzin-" + "lookup-only", ["muezzin-" + "lookup-only"], False), \
        "a commented service that lost its ports mapping reads wrong"
    second = verdict("muezzin-" + "lookup-only",
                     ["muezzin-" + "lookup-only", "muezzin-" + "tile-cache"], True)
    assert second, "a second commented service nobody explains reads wrong"


def _the_kinds_the_manual_says_survive_a_container():
    """What docs/HOW-IT-WORKS.md:1234-1235 promises about speaker kinds in a container.

    Returns (the kind it says cannot work, the kinds it offers instead), or None when the
    manual no longer draws that line in those words."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    match = re.search(
        r"\*\*`kind: ([a-z_]+)` cannot work inside one\.\*\*.{0,160}?Use ((?:`[a-z_]+`"
        r"(?:, | or ))+`[a-z_]+`)", text, re.DOTALL)
    if not match:
        return None
    offered = re.findall(r"`([a-z_]+)`", match.group(2))
    return match.group(1), offered


def test_the_kinds_the_manual_says_work_in_a_container_are_the_kinds_there_are():
    """docs/HOW-IT-WORKS.md:1234-1235 tells anyone running muezzin in Docker that
    "`kind: pc_speakers` cannot work inside one" and to "Use `google_cast`, `lan_box` or
    `file`". That is the whole answer to a reader's question, and it names four of the
    program's speaker kinds while claiming to settle all of them.

    Nothing held that list to the registry. A kind renamed in backends.py leaves the manual
    recommending something the program refuses to build; a kind added there leaves the
    manual silently wrong about the one thing a container user has to choose. The first is
    a config error someone hits at start; the second is a document that reads fine.

    So the kind the manual excludes plus the kinds it offers have to be exactly the kinds
    the program registers, with no name in the sentence missing from the registry and no
    registered kind left unmentioned. A pairing, not a frozen four: kinds can be renamed
    or added as long as the manual says which side of the container line they fall on."""

    from muezzin import backends

    claim = _the_kinds_the_manual_says_survive_a_container()
    assert claim is not None, (
        "HOW-IT-WORKS no longer names the kind that cannot work in a container and the "
        "ones it offers instead, which is the claim this holds")
    excluded, offered = claim
    registered = set(backends.KINDS)

    unknown = [kind for kind in [excluded] + offered if kind not in registered]
    assert not unknown, (
        f"the manual's container advice names {unknown}, and the program builds kinds "
        f"{sorted(registered)}")
    silent = sorted(registered - ({excluded} | set(offered)))
    assert not silent, (
        f"the program registers {silent}, and the manual settles every kind for a "
        f"container without mentioning them: it excludes {excluded} and offers {offered}")
    assert len(set(offered)) == len(offered), f"{offered} named twice"


def test_the_container_kind_guard_follows_a_kind_being_renamed():
    """Pairing, not a frozen registry. Driven from the registry read live but the manual's
    words rebuilt from pieces, so the fixture cannot agree with the document or with a
    mutated registry by accident."""

    def verdict(excluded, offered, registered):
        problems = []
        problems += [f"{kind} is not a kind" for kind in [excluded] + offered
                     if kind not in registered]
        problems += [f"{kind} goes unmentioned" for kind in sorted(
            registered - ({excluded} | set(offered)))]
        return problems

    registered = {"pc" + "_speakers", "file", "google" + "_cast", "lan" + "_box"}
    today = verdict("pc" + "_speakers", ["google" + "_cast", "lan" + "_box", "file"],
                    registered)
    assert not today, f"the repo as shipped was refused: {today}"
    renamed = verdict("pc" + "_audio", ["google" + "_cast", "lan" + "_box", "file"],
                      registered)
    assert renamed, "a kind renamed in the manual alone reads wrong"
    assert verdict("pc" + "_speakers", ["google" + "_cast", "lan" + "_box"], registered), \
        "an offered kind dropped from the manual alone reads wrong"
    assert not verdict("pc" + "_speakers",
                       ["google" + "_cast", "lan" + "_box", "audio" + "_file"],
                       {"pc" + "_speakers", "google" + "_cast", "lan" + "_box",
                        "audio" + "_file"}), \
        "a kind renamed in the program and in the manual together has to pass"
    assert verdict("pc" + "_speakers", ["google" + "_cast", "lan" + "_box", "file"],
                   registered | {"wall" + "_display"}), \
        "a new kind the manual never placed reads wrong"


def _the_environment_names_the_program_reads():
    """Which environment names the program actually looks up, name -> where.

    A name only counts when a line hands it to the environment: `os.environ.get(...)` or
    the small `_env_port(...)` helper. The same string written in an error message or a
    `--help` line is a description of the variable, not a read of it."""

    found = {}
    for path in sorted((REPO / "src" / "muezzin").glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
            if "os.environ.get(" not in line and "_env_port(" not in line:
                continue
            for name in re.findall(r'"(MUEZZIN_[A-Z][A-Z_]*)"', line):
                found.setdefault(name, []).append(f"{path.name}:{number}")
    return found


def _the_environment_names_the_readme_names():
    """The names in README.md:431-433, the paragraph that introduces the port variables.

    Returns them, or None when the README no longer introduces them in those words."""

    text = (REPO / "README.md").read_text(encoding="utf-8")
    match = re.search(r"Neither number has to be written into the arguments at all\."
                      r"(.*?)answers on\.", text, re.DOTALL)
    if not match:
        return None
    return sorted(set(re.findall(r"MUEZZIN_[A-Z][A-Z_]*", match.group(1))))


def test_the_ports_the_readme_says_can_be_environment_variables_are_the_ones_code_reads():
    """README.md:431-433 promises that a port need never be written into the arguments:
    `MUEZZIN_WEB_PORT` is the page, `MUEZZIN_HTTP_PORT` the media port, `MUEZZIN_BOX_PORT`
    the port `muezzin box` answers on. The Dockerfile comment at :46 and the commented
    lines at docker-compose.yml:41-42 lean on the same two names, and the README then
    tells people to set them beside the image name.

    Nothing held those names to the code. An environment variable that nothing reads is
    accepted without complaint by every layer between the person and the program: compose
    passes it, the process carries it, and muezzin starts on the default port. The
    speaker is on the wrong port and the log says the port, not the variable, so the only
    symptom is a machine that ignores what was set.

    So the names the README paragraph lists have to be exactly the port variables the
    program looks up, every name in the README, Dockerfile and compose file has to be a
    name the program reads, and every variable the program reads has to be written down
    somewhere a person would read it. A pairing, not a frozen list: variables can be
    renamed or added as long as the prose follows."""

    read = _the_environment_names_the_program_reads()
    assert read, "the program reads no environment variables at all, so this guard is idle"
    documented = _the_environment_names_the_readme_names()
    assert documented is not None, (
        "the README no longer introduces the port variables in the sentence this holds, "
        "which is the claim it carries")

    ports = {name for name in read if name.endswith("_PORT")}
    assert set(documented) == ports, (
        f"the README's port paragraph names {sorted(documented)} and the program reads "
        f"{sorted(ports)}")

    for rel in ("README.md", "Dockerfile", "docker-compose.yml", "docs/HOW-IT-WORKS.md"):
        named = set(re.findall(r"MUEZZIN_[A-Z][A-Z_]*",
                               (REPO / rel).read_text(encoding="utf-8")))
        invented = sorted(named - set(read))
        assert not invented, (
            f"{rel} tells someone to set {invented}; the program reads "
            f"{sorted(read)}")

    unwritten = sorted(set(read) - set(documented) - {
        name for rel in ("docs/HOW-IT-WORKS.md",)
        for name in re.findall(r"MUEZZIN_[A-Z][A-Z_]*",
                               (REPO / rel).read_text(encoding="utf-8"))})
    assert not unwritten, (
        f"the program reads {unwritten} and nothing written down names it")


def test_the_environment_variable_guard_follows_a_variable_being_renamed():
    """Pairing, not a frozen list of three. The names on both sides are rebuilt from
    pieces so the fixture cannot agree with the live files by accident."""

    def verdict(read, readme_names, docs_names):
        problems = []
        ports = {name for name in read if name.endswith("_PORT")}
        if set(readme_names) != ports:
            problems.append(f"README names {sorted(readme_names)}, code reads {sorted(ports)}")
        problems += [f"{name} is not read" for name in sorted(docs_names - set(read))]
        problems += [f"{name} is undocumented"
                     for name in sorted(set(read) - set(readme_names) - docs_names)]
        return problems

    read = {"MUEZZIN_" + "WEB_PORT": [], "MUEZZIN_" + "HTTP_PORT": [],
            "MUEZZIN_" + "BOX_PORT": [], "MUEZZIN_" + "GEOCODE": []}
    readme = ["MUEZZIN_" + "BOX_PORT", "MUEZZIN_" + "HTTP_PORT", "MUEZZIN_" + "WEB_PORT"]
    docs = {"MUEZZIN_" + "BOX_PORT", "MUEZZIN_" + "HTTP_PORT", "MUEZZIN_" + "WEB_PORT",
            "MUEZZIN_" + "GEOCODE"}
    today = verdict(read, readme, docs)
    assert not today, f"the repo as shipped was refused: {today}"
    moved = dict(read)
    moved["MUEZZIN_" + "PANEL_PORT"] = moved.pop("MUEZZIN_" + "WEB_PORT")
    assert verdict(moved, readme, docs), "a variable renamed in the code alone reads wrong"
    assert verdict(read, ["MUEZZIN_" + "PANEL_PORT", "MUEZZIN_" + "HTTP_PORT",
                          "MUEZZIN_" + "BOX_PORT"], docs), \
        "a variable renamed in the README alone reads wrong"
    assert not verdict(moved, ["MUEZZIN_" + "PANEL_PORT", "MUEZZIN_" + "HTTP_PORT",
                               "MUEZZIN_" + "BOX_PORT"],
                       docs - {"MUEZZIN_" + "WEB_PORT"} | {"MUEZZIN_" + "PANEL_PORT"}), \
        "a variable renamed in the code and the prose together has to pass"
    assert verdict(read, readme + ["MUEZZIN_" + "OUT_DIR"], docs), \
        "a documented variable the program never reads reads wrong"


def _the_method_keys_the_documents_write_out():
    """The keys of every `method:` block the README and the manual write out.

    Returns one list of keys per block, or None when no document shows a method block."""

    import yaml

    blocks = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        for fence in re.findall(r"(?s)```yaml\n(.*?)```", text):
            try:
                parsed = yaml.safe_load(fence)
            except yaml.YAMLError:
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("method"), dict):
                blocks.append([str(key) for key in parsed["method"]])
    return blocks or None


def _the_keys_a_method_block_accepts():
    """The keys one `method:` block may carry: the numbers MethodParams holds, plus the
    names the loader and the resolver take off the block before any of them."""

    import dataclasses

    from muezzin import calc

    return ({field.name for field in dataclasses.fields(calc.MethodParams)}
            | {"pre" + "set", "asr" + "_shadow", "adjus" + "tments"})


def test_the_method_blocks_the_documents_write_use_the_keys_a_method_takes():
    """Three documents write out a `method:` block: the README's one-number override, the
    manual's same block with the Asr rule, and the manual's block of nothing but numbers.
    Those are how a person learns they can type their own authority's angles in, which is
    the point of the whole project.

    Nothing tied those keys to the code. `calc.method_from_config` walks one written tuple
    of override names and ignores a key that is not in it, so a document teaching
    `isha_minutes:` or a renamed `fajr_angle:` shows a line that loads clean and changes
    nothing - a wrong prayer time that reads like a right one. The other direction: a
    number the engine does take staying out of every document is a number nobody uses.
    `label:` was in that position until 2026-12-13 - MethodParams carries it, the resolver
    reads it, and it is the word the page's top line and `muezzin next` print for a method
    built from its own numbers, which meant every household running its own angles saw
    `custom` where their own authority's name should stand.

    So every key a document writes inside `method:` has to be a key the program takes
    there, and every number MethodParams holds has to be named in the README or the
    manual. A pairing, not a frozen list: names can move as long as the prose moves."""

    shown = _the_method_keys_the_documents_write_out()
    assert shown, (
        "no document writes out a method block this can read, which is the shape this holds")
    taken = _the_keys_a_method_block_accepts()

    for keys in shown:
        invented = [key for key in keys if key not in taken]
        assert not invented, (
            f"a document writes {invented} under `method:`, and a method takes "
            f"{sorted(taken)}")
        assert len(set(keys)) == len(keys), f"{keys} written twice in one block"

    import dataclasses

    from muezzin import calc

    prose = ((REPO / "README.md").read_text(encoding="utf-8")
             + (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    untaught = sorted(field.name for field in dataclasses.fields(calc.MethodParams)
                      if f"`{field.name}`" not in prose and f"`{field.name}:" not in prose
                      and f"{field.name}:" not in prose)
    assert not untaught, (
        f"the engine takes {untaught} and neither the README nor the manual names it")


def test_the_method_key_guard_follows_a_key_being_renamed():
    """Pairing, not a frozen shape. The key names on both sides are rebuilt from pieces so
    the fixture cannot agree with the live files by accident."""

    def verdict(written, taken, fields, prose):
        problems = [f"{key} is not a key a method takes" for key in written
                    if key not in taken]
        problems += [f"{key} goes undocumented" for key in sorted(fields)
                     if f"`{key}`" not in prose and f"{key}:" not in prose]
        return problems

    fields = {"fajr" + "_angle", "isha" + "_angle", "lab" + "el"}
    taken = fields | {"pre" + "set", "asr" + "_shadow"}
    written = ["pre" + "set", "isha" + "_angle", "asr" + "_shadow"]
    prose = " ".join(f"`{key}`" for key in fields)
    today = verdict(written, taken, fields, prose)
    assert not today, f"the repo as shipped was refused: {today}"
    assert verdict(["pre" + "set", "ish" + "a_minutes"], taken, fields, prose), \
        "a key the resolver never walks reads wrong"
    assert verdict(written, taken - {"asr" + "_shadow"}, fields, prose), \
        "a documented key nothing reads reads wrong"
    assert not verdict(["pre" + "set", "dawn" + "_angle"],
                       taken - {"fajr" + "_angle"} | {"dawn" + "_angle"},
                       fields - {"fajr" + "_angle"} | {"dawn" + "_angle"},
                       prose.replace("`fajr" + "_angle`", "`dawn" + "_angle`")), \
        "a key renamed in the engine and in the documents together has to pass"
    assert verdict(written, taken | {"twi" + "light_angle"},
                   fields | {"twi" + "light_angle"}, prose), \
        "a number the engine takes and nobody documents reads wrong"


def _the_at_vocabularies_the_repo_writes():
    """Every place the repo spells out what `at:` may name, as a bar-separated list.

    Returns one list of moment names per spelling, or None when nothing spells it out."""

    places = [REPO / "README.md", REPO / "docs" / "HOW-IT-WORKS.md"]
    places += sorted((REPO / "src" / "muezzin").glob("*.py"))
    spellings = []
    for path in places:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        spellings += [block.split("|") for block in
                      re.findall(r"#\s*(fajr(?:\|[a-z_]+)+)", text)]
    return spellings or None


def test_the_moment_lists_the_repo_spells_out_are_the_moments_the_daemon_keeps():
    """Two places spell out what an event's `at:` may name, as a bar-separated list a
    reader or an editor copies: docs/HOW-IT-WORKS.md:499, inside the events example, and
    the comment beside EventConfig.at in config.py. The authority is
    `scheduler.PRAYER_KEYS`, which the loader checks every event against and refuses
    anything outside with a sentence naming the whole list.

    Measured on 2026-12-13 the comment in config.py carried nine of the ten and was
    missing `sunset` - written before `shurf` and `sunset` arrived in PRAYER_KEYS, and
    left behind. That one is a reader editing code; the manual's copy is the one a person
    typing a profile trusts, and either half drifting is a name that either refuses to
    load or is never learned.

    Both directions are held, so this is a pairing rather than a frozen list: a moment
    the daemon stops keeping has to leave the spellings, and a moment it starts keeping
    has to arrive in them."""

    from muezzin.scheduler import PRAYER_KEYS

    spellings = _the_at_vocabularies_the_repo_writes()
    assert spellings, (
        "nothing in the repo spells out the `at:` vocabulary any more, which is the only "
        "thing this guard can read")
    assert len(spellings) >= 2, (
        f"only {len(spellings)} place spells the `at:` vocabulary out: the guard is "
        "nearly blind")

    for names in spellings:
        assert len(set(names)) == len(names), f"{names} written twice in one spelling"
        unknown = [name for name in names if name not in PRAYER_KEYS]
        missing = [name for name in PRAYER_KEYS if name not in names]
        assert not unknown and not missing, (
            f"a spelling writes {unknown} and the daemon keeps {list(PRAYER_KEYS)}; "
            f"that spelling leaves out {missing}")


def test_the_moment_list_guard_follows_a_moment_being_added():
    """A moment added to the daemon and to both spellings reads as one thing; added to the
    daemon alone, or left in a spelling after the daemon dropped it, does not. Built from
    pieces so this file cannot match its own patterns."""

    def verdict(spelling, kept):
        unknown = [name for name in spelling if name not in kept]
        missing = [name for name in kept if name not in spelling]
        return unknown + missing

    kept = ["faj" + "r", "sun" + "rise", "dh" + "uhr", "a" + "sr",
            "mag" + "hrib", "ish" + "a", "mid" + "night", "true" + "_night",
            "sh" + "urf", "sun" + "set"]
    spelling = list(kept)
    assert not verdict(spelling, kept), f"the repo as shipped was refused: {verdict(spelling, kept)}"
    assert verdict(kept[:-1], kept), \
        "a moment the daemon keeps and no spelling names reads wrong"
    assert verdict(spelling + ["twi" + "light"], kept), \
        "a moment no daemon keeps reads wrong in a spelling"
    assert not verdict(spelling + ["twi" + "light"], kept + ["twi" + "light"]), \
        "a moment added to the daemon and to the spelling together has to pass"


def _the_prayer_names_the_documents_nudge():
    """The keys of every `adjustments:` block the README and the manual write out.

    Returns one list of names per block, or None when no document shows one."""

    import yaml

    blocks = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        for fence in re.findall(r"(?s)```yaml\n(.*?)```", text):
            try:
                parsed = yaml.safe_load(fence)
            except yaml.YAMLError:
                continue
            if not isinstance(parsed, dict):
                continue
            tables = [parsed.get("adjustments")]
            method = parsed.get("method")
            if isinstance(method, dict):
                tables.append(method.get("adjustments"))
            blocks += [[str(name) for name in table]
                       for table in tables if isinstance(table, dict)]
    return blocks or None


def _the_names_a_prayer_can_be_nudged_at_all():
    """The prayer names an `adjustments:` table may carry: the fields Adjustments holds."""

    import dataclasses

    from muezzin import calc

    return {field.name for field in dataclasses.fields(calc.Adjustments)}


def test_the_prayers_the_documents_nudge_are_the_prayers_that_can_be_nudged():
    """The manual shows `adjustments:` twice, once under `method:` and once at the top
    level of a profile (docs/HOW-IT-WORKS.md:446), and the loader takes the table apart
    against `Adjustments.__dataclass_fields__`, refusing anything else with a sentence
    naming the six. Nothing held the documents' names to that set, and nothing held the
    set to the documents.

    Both halves were stale on 2026-12-13. Only three of the six names appeared anywhere
    in the README or the manual, so a reader was never told `sunrise`, `dhuhr` or `asr`
    could be nudged at all - and `asr` is the one a household argues about most, since
    the two schools of Asr sit an hour apart. The manual now names all six.

    Both directions are held, so a prayer the engine stops taking has to leave the
    documents and one it starts taking has to arrive in them."""

    blocks = _the_prayer_names_the_documents_nudge()
    assert blocks and len(blocks) >= 2, (
        f"only {len(blocks or [])} adjustments block is written out, and the manual shows "
        "two: this guard has nearly nothing to read")

    allowed = _the_names_a_prayer_can_be_nudged_at_all()
    assert len(allowed) >= 6, f"the engine now takes {len(allowed)} nudges, was six"

    named = set()
    for block in blocks:
        unknown = sorted(name for name in block if name not in allowed)
        assert not unknown, (
            f"the documents nudge {unknown}, which the loader refuses as not a prayer "
            f"time; it takes {sorted(allowed)}")
        named.update(block)

    prose = "\n".join((REPO / doc).read_text(encoding="utf-8")
                      for doc in ("README.md", "docs/HOW-IT-WORKS.md"))
    untaught = sorted(name for name in allowed if name not in named
                      and f"`{name}`" not in prose)
    assert not untaught, (
        f"the engine can nudge {untaught} and no document ever names one: a reader "
        "cannot use a knob they were never told exists")


def test_the_nudge_guard_follows_a_prayer_being_renamed():
    """A prayer renamed in the engine and in the documents together reads as one change;
    renamed on one side only, or invented on either side, does not. Built from pieces so
    this file cannot match the documents by accident."""

    def verdict(written, allowed, prose):
        unknown = sorted(name for name in written if name not in allowed)
        untaught = sorted(name for name in allowed
                          if name not in written and f"`{name}`" not in prose)
        return unknown + untaught

    allowed = {"faj" + "r", "sun" + "rise", "dh" + "uhr", "a" + "sr",
               "mag" + "hrib", "ish" + "a"}
    written = ["ish" + "a", "faj" + "r", "mag" + "hrib"]
    prose = " ".join(f"`{name}`" for name in allowed)
    assert not verdict(written, allowed, prose), \
        f"the repo as shipped was refused: {verdict(written, allowed, prose)}"
    assert verdict(written + ["sun" + "set"], allowed, prose), \
        "a name the loader refuses, written in a document, reads wrong"
    assert verdict(written, allowed - {"a" + "sr"} | {"dhu" + "hr" + "2"}, prose), \
        "a prayer renamed in the engine and left in the documents reads wrong"
    assert verdict(written, allowed | {"twi" + "light"},
                   prose.replace("`asr`", "`asr`")), \
        "a prayer the engine can nudge and no document names reads wrong"
    assert not verdict(set(written) | {"twi" + "light"}, allowed | {"twi" + "light"},
                       prose + " `twi" + "light`"), \
        "a prayer added to the engine and to the documents together has to pass"


def _the_rule_values_the_repo_spells_out():
    """Every place the repo spells out what `high_latitude_rule:` may hold, as a
    bar-separated list after the value. Returns one list of names per spelling."""

    places = [REPO / "README.md", REPO / "docs" / "HOW-IT-WORKS.md"]
    places += sorted((REPO / "src" / "muezzin").glob("*.py"))
    spellings = []
    for path in places:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        spellings += [block.split("|")
                      for block in re.findall(
                          r"high_latitude_rule:.*?#\s*([a-z_]+(?:\s*\|\s*[a-z_]+)+)", text)]
    return [[name.strip() for name in names] for names in spellings] or None


def _the_rules_the_engine_knows():
    """The high-latitude rule names calc branches on: the values of its HIGH_LAT_* constants."""

    from muezzin import calc

    return {value for name, value in vars(calc).items()
            if name.startswith("HIGH" + "_LAT") and isinstance(value, str)}


def test_the_rule_list_the_manual_spells_out_is_the_list_the_engine_branches_on():
    """docs/HOW-IT-WORKS.md:415 is the only place that tells a reader which
    `high_latitude_rule:` they may write: `none | middle_of_the_night | one_seventh |
    angle_based`. The authority is the block of HIGH_LAT_* constants in calc.py, which
    `_portion_for_rule` branches on and - this is the sharp part - whose final `return
    1.0 / 7.0` answers any name it does not recognise with one seventh of the night.

    So a rule renamed in the engine and left in the manual is not an error message: it is
    a profile that computes, prints a plausible Fajr, and quietly uses a different rule
    than the one the person typed. Nothing joined the two lists.

    Both directions are held, so a rule the engine stops branching on has to leave the
    manual, and one it starts branching on has to arrive there."""

    spellings = _the_rule_values_the_repo_spells_out()
    assert spellings, (
        "nothing in the repo spells out the `high_latitude_rule:` vocabulary any more, "
        "which is the only thing this guard can read")

    known = _the_rules_the_engine_knows()
    assert len(known) >= 4, f"the engine now branches on {len(known)} rules, was four"

    for names in spellings:
        assert len(set(names)) == len(names), f"{names} written twice in one spelling"
        unknown = [name for name in names if name not in known]
        missing = [name for name in known if name not in names]
        assert not unknown and not missing, (
            f"the manual offers {unknown} and the engine branches on {sorted(known)}; "
            f"that list leaves out {missing}. A name outside the branch answers with one "
            "seventh of the night rather than an error")


def test_the_rule_list_guard_follows_a_rule_being_added():
    """A rule added to the engine and to the manual together reads as one change; added
    to one side alone, it does not. Built from pieces so this file cannot agree with the
    live files by accident."""

    def verdict(spelling, known):
        unknown = [name for name in spelling if name not in known]
        missing = [name for name in known if name not in spelling]
        return unknown + missing

    known = {"no" + "ne", "middle_of_the_" + "night", "one_" + "seventh",
             "angle_" + "based"}
    spelling = sorted(known)
    assert not verdict(spelling, known), f"the repo as shipped was refused: {verdict(spelling, known)}"
    assert verdict(spelling[:-1], known), \
        "a rule the engine branches on and the manual never offers reads wrong"
    assert verdict(spelling + ["half_of_the_" + "night"], known), \
        "a rule the manual offers and no branch answers reads wrong, which is the " \
        "silent one: it computes at one seventh instead"
    assert not verdict(spelling + ["half_of_the_" + "night"], known | {"half_of_the_" + "night"}), \
        "a rule added to the engine and to the manual together has to pass"


def _the_location_keys_the_documents_write_out():
    """The keys of every `location:` block the README, the manual and the sample profile
    write out. Returns one list of keys per block, or None when none is written."""

    import yaml

    blocks = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        for fence in re.findall(r"(?s)```yaml\n(.*?)```", text):
            try:
                parsed = yaml.safe_load(fence)
            except yaml.YAMLError:
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("location"), dict):
                blocks.append([str(key) for key in parsed["location"]])
    sample = REPO / "config" / "example.yaml"
    if sample.is_file():
        try:
            parsed = yaml.safe_load(sample.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("location"), dict):
            blocks.append([str(key) for key in parsed["location"]])
    return blocks or None


def test_the_location_blocks_the_documents_write_use_the_keys_a_location_is_read_by():
    """config/example.yaml:5 writes the one `location:` block in this repository, and the
    README and the manual name its keys in prose. The loader takes that block apart by naming three keys itself - `locraw["latitude"]`,
    `locraw["longitude"]`, `locraw["timezone"]` - and reaching for the fourth,
    `elevation_m`, with a default of zero. Anything else in the block is never looked at.

    That is the shape of the failure worth guarding, and it is the quiet one: a profile
    writing `elevation:` instead of `elevation_m:` loads, and the day is computed against
    the sea-level horizon. In a mosque at 1,150 m that is minutes on maghrib, on a file
    the person believes they configured. Nothing tied the written blocks to the names.

    Both directions are held, so a location value the loader stops reading has to leave
    the documents, and one it starts reading has to arrive in them."""

    import dataclasses

    from muezzin import calc

    blocks = _the_location_keys_the_documents_write_out()
    assert blocks, (
        "no `location:` block is written out anywhere, not even in the sample profile, and "
        "that block is the only thing this guard can read")

    read = {field.name for field in dataclasses.fields(calc.Location)}
    assert len(read) >= 4, f"the loader now reads {len(read)} location keys, was four"

    for keys in blocks:
        assert len(set(keys)) == len(keys), f"{keys} written twice in one block"
        stray = sorted(key for key in keys if key not in read)
        assert not stray, (
            f"the documents write {stray} under `location:`, and the loader reads "
            f"{sorted(read)}: the extra key loads and changes nothing")

    prose = "\n".join((REPO / doc).read_text(encoding="utf-8")
                      for doc in ("README.md", "docs/HOW-IT-WORKS.md", "config/example.yaml"))
    untaught = sorted(key for key in read if key not in prose)
    assert not untaught, (
        f"the loader reads {untaught} and no document names it: a knob that exists and is "
        "never mentioned is a knob nobody uses")


def test_the_location_key_guard_follows_a_key_being_renamed():
    """A key renamed in the loader and in the documents together reads as one change;
    renamed on one side only, or invented on either side, does not. Built from pieces so
    this file cannot agree with the documents by accident."""

    def verdict(written, read, prose):
        stray = sorted(key for key in written if key not in read)
        untaught = sorted(key for key in read if key not in prose)
        return stray + untaught

    read = {"lat" + "itude", "long" + "itude", "time" + "zone", "elevation" + "_m"}
    written = sorted(read)
    prose = " ".join(read)
    assert not verdict(written, read, prose), \
        f"the repo as shipped was refused: {verdict(written, read, prose)}"
    assert verdict(written + ["elev" + "ation"], read, prose), \
        "a key the loader never looks at, written in a document, reads wrong"
    assert verdict(written, read - {"elevation" + "_m"} | {"elev" + "ation"}, prose), \
        "a key renamed in the loader and left in the documents reads wrong"
    assert verdict(written, read | {"bearing" + "_deg"}, prose), \
        "a key the loader reads and no document names reads wrong"
    assert not verdict(written + ["bearing" + "_deg"], read | {"bearing" + "_deg"},
                       prose + " bearing" + "_deg"), \
        "a key added to the loader and to the documents together has to pass"


def _the_output_keys_the_documents_write_out():
    """The keys of every speaker entry the README, the manual and the sample profile write
    under `outputs:`. Returns one list of keys per entry, or None when none is written."""

    import yaml

    entries = []

    def harvest(parsed):
        if not isinstance(parsed, dict):
            return
        for item in parsed.get("outputs") or []:
            if isinstance(item, dict):
                entries.append([str(key) for key in item])

    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        for fence in re.findall(r"(?s)```yaml\n(.*?)```", text):
            try:
                harvest(yaml.safe_load(fence))
            except yaml.YAMLError:
                continue
    sample = REPO / "config" / "example.yaml"
    if sample.is_file():
        try:
            harvest(yaml.safe_load(sample.read_text(encoding="utf-8")))
        except yaml.YAMLError:
            pass
    return entries or None


def test_the_speaker_entries_the_documents_write_use_the_keys_an_output_is_built_from():
    """The README, the manual and the sample profile write out eight speaker entries under
    `outputs:` for a reader to copy. The loader builds each one by naming the keys it
    wants - `item["name"]`, `item["kind"]`, and `item.get(...)` for the rest - and never
    looks at anything else in the entry. The profile-name guard can only see depth 0 and
    1 as a flat set, so a key that belongs under one part of a profile passes when written
    under another: this is the shape it cannot reach.

    The version this replaces read the manual with a regular expression and kept only the
    entries mentioning `kind: lan_box`, so four keys of one LAN box were held while the
    Cast, PC and file entries beside it - the ones most households copy, group rooms and
    all - were never parsed. These fences are read as the YAML they are, in both documents
    and in the sample profile, and every entry is held.

    The quiet half is the same as the location one above. An entry carrying `level:`
    instead of `volume:`, or `device:` instead of `target:`, loads, and the speaker then
    plays at whatever level it already had - a household that believes it turned the study
    down hears the old level tomorrow morning, with the profile they just edited to show
    them.

    Both directions are held, so a key the loader stops taking has to leave the documents,
    and one it starts taking has to be named in them."""

    import dataclasses

    from muezzin import config

    entries = _the_output_keys_the_documents_write_out()
    assert entries and len(entries) >= 4, (
        f"only {len(entries or [])} speaker entry is written out, and eight are printed "
        "across the README, the manual and the sample: this guard has nearly nothing to read")

    taken = {field.name for field in dataclasses.fields(config.OutputConfig)}
    assert len(taken) >= 9, f"an output now carries {len(taken)} keys, was nine"

    for keys in entries:
        assert len(set(keys)) == len(keys), f"{keys} written twice in one entry"
        stray = sorted(key for key in keys if key not in taken)
        assert not stray, (
            f"a document writes {stray} under `outputs:`, and the loader takes "
            f"{sorted(taken)}: the extra key loads and changes nothing about that speaker")

    prose = "\n".join((REPO / doc).read_text(encoding="utf-8")
                      for doc in ("README.md", "docs/HOW-IT-WORKS.md", "config/example.yaml"))
    untaught = sorted(key for key in taken if f"`{key}`" not in prose and key not in prose)
    assert not untaught, (
        f"an output carries {untaught} and no document mentions it: a knob that exists and "
        "is never named is a knob nobody uses")


def test_the_output_key_guard_follows_a_key_being_renamed():
    """A key renamed in the loader and in the documents together reads as one change;
    renamed on one side only, or invented on either side, does not. Built from pieces so
    this file cannot agree with the documents by accident."""

    def verdict(written, taken, prose):
        stray = sorted(key for key in written if key not in taken)
        untaught = sorted(key for key in taken if key not in prose)
        return stray + untaught

    taken = {"na" + "me", "ki" + "nd", "tar" + "get", "ho" + "st", "po" + "rt",
             "vol" + "ume", "memb" + "ers", "lead_" + "seconds", "en" + "abled"}
    written = sorted(taken)
    prose = " ".join(taken)
    assert not verdict(written, taken, prose), \
        f"the repo as shipped was refused: {verdict(written, taken, prose)}"
    assert verdict(written + ["le" + "vel"], taken, prose), \
        "a key the loader never looks at, written in a document, reads wrong"
    assert verdict(written, taken - {"vol" + "ume"} | {"le" + "vel"}, prose), \
        "a key renamed in the loader and left in the documents reads wrong"
    assert verdict(written, taken | {"mute" + "_until"}, prose), \
        "a key the loader takes and no document names reads wrong"
    assert not verdict(written + ["mute" + "_until"], taken | {"mute" + "_until"},
                       prose + " mute" + "_until"), \
        "a key added to the loader and to the documents together has to pass"


def _the_event_entries_the_documents_write_out():
    """The keys of every entry the README, the manual and the sample profile write under
    `events:`. Returns one list of keys per entry, or None when none is written."""

    import yaml

    entries = []

    def harvest(parsed):
        if not isinstance(parsed, dict):
            return
        for item in parsed.get("events") or []:
            if isinstance(item, dict):
                entries.append([str(key) for key in item])

    for doc in ("README.md", "docs/HOW-IT-WORKS.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        for fence in re.findall(r"(?s)```yaml\n(.*?)```", text):
            try:
                harvest(yaml.safe_load(fence))
            except yaml.YAMLError:
                continue
    sample = REPO / "config" / "example.yaml"
    if sample.is_file():
        try:
            harvest(yaml.safe_load(sample.read_text(encoding="utf-8")))
        except yaml.YAMLError:
            pass
    return entries or None


def test_the_event_entries_the_documents_write_use_the_keys_an_event_takes():
    """docs/HOW-IT-WORKS.md:497 writes out the fullest appointment a reader meets - `name`,
    `at`, `offset_min`, `media`, `targets`, `volume`, and a `members:` map naming rooms
    inside a group - and the sample profile at config/example.yaml:70 writes three more,
    shorter ones. The loader reads every one of those keys with `item.get(...)` and never
    refuses an extra, so a key it does not name sits in the example teaching a line that
    does nothing in the file it was copied into, and the profile still loads clean.

    The version this replaces scanned the manual with a regular expression, split a fence
    on `- `, and read only fences whose line began `events:` at column zero. The sample
    profile at config/example.yaml:70 is a file rather than a fence, so its three events
    were never parsed at all, and the flattening it did instead - split the block on the
    list dashes, then take every `^word:` line under one - is re-deriving YAML by hand,
    which is how a nested map or a comment inside an entry stops being what it is. These
    fences and that file are read as the YAML they are.

    Both directions are held, so a key the loader stops reading has to leave the documents,
    and one it starts reading has to be named in them; `days:` arrived that way and the
    guard is what makes the next one impossible to lose."""

    import dataclasses

    from muezzin import config

    entries = _the_event_entries_the_documents_write_out()
    assert entries and len(entries) >= 4, (
        f"only {len(entries or [])} event entry is written out, and the manual alone "
        "writes four: this guard has nearly nothing to read")

    taken = {field.name for field in dataclasses.fields(config.EventConfig)}
    assert len(taken) >= 9, f"an event now carries {len(taken)} keys, was nine"

    for keys in entries:
        assert len(set(keys)) == len(keys), f"{keys} written twice in one entry"
        stray = sorted(key for key in keys if key not in taken)
        assert not stray, (
            f"a document writes {stray} under `events:`, and the loader reads "
            f"{sorted(taken)}: the extra key loads and changes nothing about that moment")

    prose = "\n".join((REPO / doc).read_text(encoding="utf-8")
                      for doc in ("README.md", "docs/HOW-IT-WORKS.md", "config/example.yaml"))
    untaught = sorted(key for key in taken if f"`{key}`" not in prose and key not in prose)
    assert not untaught, (
        f"an event carries {untaught} and no document mentions it: a knob that exists and "
        "is never named is a knob nobody uses")


def test_the_event_entry_key_guard_follows_a_key_being_renamed():
    """A key renamed in the loader and in the documents together reads as one change;
    renamed on one side only, or invented on either side, does not. Built from pieces so
    this file cannot agree with the documents by accident."""

    def verdict(written, taken, prose):
        stray = sorted(key for key in written if key not in taken)
        untaught = sorted(key for key in taken if key not in prose)
        return stray + untaught

    taken = {"na" + "me", "a" + "t", "offset_" + "min", "me" + "dia", "ran" + "dom",
             "tar" + "gets", "vol" + "ume", "memb" + "ers", "da" + "ys"}
    written = sorted(taken)
    prose = " ".join(taken)
    assert not verdict(written, taken, prose), \
        f"the repo as shipped was refused: {verdict(written, taken, prose)}"
    assert verdict(written + ["delay_" + "min"], taken, prose), \
        "a key the loader never looks at, written in a document, reads wrong"
    assert verdict(written, taken - {"offset" + "_min"} | {"delay" + "_min"}, prose), \
        "a key renamed in the loader and left in the documents reads wrong"
    assert verdict(written, taken | {"on" + "ly_weeks"}, prose), \
        "a key the loader reads and no document names reads wrong"
    assert not verdict(written + ["on" + "ly_weeks"], taken | {"only" + "_weeks"},
                       prose + " only" + "_weeks"), \
        "a key added to the loader and to the documents together has to pass"


def _the_numbers_the_documents_write_for_a_knob():
    """Every number the README, the manual and the sample profile write beside a knob that
    the loader measures - `lead_seconds:`, `offset_min:`, `random:`, `volume:` - including
    the ones in commented-out lines, which a reader copies the same way.

    Returns a mapping of knob to the list of (where, value) pairs written for it."""

    found = {}
    for doc in ("README.md", "docs/HOW-IT-WORKS.md", "config/example.yaml"):
        for number, line in enumerate(
                (REPO / doc).read_text(encoding="utf-8").splitlines(), start=1):
            bare = line.split("#", 1)[0] if line.lstrip().startswith("#") else line
            for knob, value in re.findall(
                    r"(?<![\w-])((?:lead_seconds|offset_min|random|volume):)\s*"
                    r"(-?\d+(?:\.\d+)?)\b", bare):
                name = knob.rstrip(":")
                found.setdefault(name, []).append((f"{doc}:{number}", float(value)))
    return found


def test_the_levels_and_delays_the_documents_write_are_ones_the_program_takes():
    """The documents do not only name knobs, they hand a reader numbers to copy: a speaker
    asked for `volume: 0.4`, a Cast speaker that gets the recording `lead_seconds: 8` early,
    a reminder `offset_min: -5` before Fajr, an event drawing `random: 2` recordings. The
    loader refuses three of those four outside a range it sets in constants, and never looks
    at the fourth at all.

    The three it refuses are a page that teaches a line the program will not load: a reader
    who types `offset_min: -2000`, meaning "the night before", gets a profile that stops on
    the spot with a message about one day, and the adhan they set out to fix does not happen
    that morning either. Nothing here makes anyone notice when the constant moves and the
    sentence, and the example under it, stay where they were.

    `volume:` is the quiet one. The loader takes any float, the page's own slider runs 0 to
    1, and a Cast speaker asked for 40 is asked for something it decides the meaning of -
    the level in the profile and the level in the room stop being the same number.

    So every number the documents write is checked against the constant behind it, taken
    from the code rather than retyped here: a knob whose range moves is a knob the examples
    have to move with."""

    from muezzin import config

    written = _the_numbers_the_documents_write_for_a_knob()
    assert set(written) >= {"volume", "offset_min", "random"}, (
        f"the documents only write numbers for {sorted(written)}, and this guard is about "
        "the four the program measures")

    limits = {
        "lead_seconds": (0.0, config.MAX_LEAD_SECONDS),
        "offset_min": (-float(config.MAX_OFFSET_MIN), float(config.MAX_OFFSET_MIN)),
        "random": (0, float(config.MAX_RANDOM_PICKS)),
        "volume": (0.0, 1.0),
    }
    for knob, (low, high) in limits.items():
        assert low < high, f"{knob} has no room between {low} and {high}"
        for where, value in written.get(knob, []):
            assert low <= value <= high, (
                f"{where} writes {knob}: {value:g}, and the program takes "
                f"{low:g} to {high:g}: the example reads as a knob setting and the profile "
                "either refuses to load or means something else")


def test_the_number_guard_follows_a_range_moving():
    """A range widened in the code and a number the documents copy widened with it read as
    one change; either side alone does not. Built from pieces so this file cannot agree
    with the documents by accident."""

    def verdict(written, low, high):
        return [value for value in written if not low <= value <= high]

    assert not verdict([-5.0, 0.0, 8.0], -1_440.0, 1_440.0), \
        "an example inside the range was refused"
    assert verdict([-2_000.0], -1_440.0, 1_440.0) == [-2_000.0], \
        "an example the loader refuses reads fine"
    assert not verdict([2_000.0], -1_440.0, 2_100.0), \
        "a range widened in the code and followed in the documents has to pass"
    assert verdict([2_000.0], -1_440.0, 1_440.0) == [2_000.0], \
        "the range moved in the code and the example stayed behind"
    assert verdict([0.0, 4.0], 0.0, 1.0) == [4.0], \
        "a level above what the page can even ask for reads fine"


def _the_profile_path_the_container_hands_over():
    """The profile path the image's entrypoint writes a starter into and tells a person
    where it put it (docker-entrypoint.sh)."""

    script = (REPO / "docker-entrypoint.sh").read_text(encoding="utf-8")
    written = re.search(r'(?m)^CONFIG=(/\S+)/muezzin\.yaml\s*$', script)
    return written.group(0).split("=", 1)[1].strip('"') if written else None


def _the_profile_paths_the_documents_tell_the_daemon_to_read():
    """Every `-c <path>` the README, the manual and docker-compose.yml tell a container to
    read, as (where, path) pairs."""

    asked = []
    for doc in ("README.md", "docs/HOW-IT-WORKS.md", "docker-compose.yml"):
        for number, line in enumerate((REPO / doc).read_text(encoding="utf-8").splitlines(),
                                      start=1):
            for path in re.findall(r'(?<![\w])-c\D{0,4}?(/\S+?\.yaml)', line):
                asked.append((f"{doc}:{number}", path.rstrip('",')))
    return asked


def test_the_profile_a_container_is_told_to_read_is_the_one_its_entrypoint_writes():
    """A container arrives with an empty config volume, so its entrypoint writes a starter
    profile and prints one line saying where. Every compose example and every `docker run`
    line in this repository then starts the daemon with `-c` naming a path, and the manual
    tells a reader to run `muezzin init -c` at that path themselves.

    Those two paths are written in three files by different hands and had never been
    compared. The drift is quiet in a way the usual container mistake is not: an entrypoint
    that writes `CONFIG=/srv/muezzin/muezzin.yaml` while the compose file still says `-c
    /app/config/muezzin.yaml` leaves the daemon starting happily, finding nothing at the
    path it was handed, and falling back to whatever its own defaults are - a page with no
    prayer times, on a container that logs "writing a starter" as though it had helped.
    Nothing stops, nothing reports, and the speakers stay silent on schedule.

    So the path the entrypoint hands over has to be the path the documents tell the daemon
    to read, in all of them, and it has to be named in the documents at all - a container
    that writes a profile somewhere no instruction mentions is a profile nobody can edit."""

    handed_over = _the_profile_path_the_container_hands_over()
    assert handed_over, (
        "docker-entrypoint.sh no longer names a CONFIG path this can read, and every "
        "container instruction in the repo depends on it")

    asked = _the_profile_paths_the_documents_tell_the_daemon_to_read()
    assert len(asked) >= 4, (
        f"only {len(asked)} container instructions name a profile path, and the README, "
        "the manual and docker-compose.yml between them write more than that")

    for where, path in asked:
        assert path == handed_over, (
            f"{where} tells the daemon to read {path}, while the image's entrypoint writes "
            f"the starter to {handed_over}: the container starts, finds nothing where it was "
            "told to look, and runs on defaults with no prayer times in them")

    prose = "\n".join((REPO / doc).read_text(encoding="utf-8")
                      for doc in ("README.md", "docs/HOW-IT-WORKS.md", "docker-compose.yml"))
    assert handed_over in prose, (
        f"the container keeps its profile at {handed_over} and no document says so: the "
        "file a person needs to edit is invisible to them")


def test_the_container_profile_path_guard_follows_a_move_in_both_files():
    """A path moved in the image and in the instructions together reads as one change; one
    half alone does not. Built from pieces so this file cannot agree with the repo by
    accident."""

    def verdict(asked, written, prose):
        return ([path for path in asked if path != written]
                + ([] if written in prose else [written]))

    both = "/app/" + "config/muezzin.yaml"
    asked = [both, both, both]
    prose = " ".join(asked)
    assert not verdict(asked, both, prose), \
        f"the repo as shipped was refused: {verdict(asked, both, prose)}"
    assert verdict(asked, "/srv/" + "muezzin/muezzin.yaml", prose), \
        "the image moved where it writes the starter and the instructions stayed behind"
    assert verdict(["/srv/" + "muezzin/muezzin.yaml", both], both, prose), \
        "one example left reading the old path reads wrong"
    moved = "/srv/" + "muezzin/muezzin.yaml"
    assert not verdict([moved, moved], moved, prose + " " + moved), \
        "a path moved in the image and in the documents together has to pass"
    assert verdict([both], both, "a page that never names the file"), \
        "a profile path no instruction mentions reads wrong"


def _the_level_order_the_manual_spells_out():
    """The order the manual says a room's level is settled in, as the five steps it names,
    in the order it names them. Returns None when the manual no longer writes the list."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    listed = re.search(r"(?s)is settled in this\s+order:\s*(.*?)\.\s", text)
    if not listed:
        return None
    steps = re.split(r",\s*then\s+", re.sub(r"\s+", " ", listed.group(1)))
    return [step.strip() for step in steps if step.strip()]


def _the_level_order_the_program_works_through():
    """The same five steps as `backends.call_level` actually walks them, read out of the
    source rather than retyped: the four numbers it tries, in order, and the default it
    falls back to."""

    import inspect

    from muezzin import backends

    source = inspect.getsource(backends.call_level)
    chain = re.search(r"(?s)for level in \((.*?)\):", source)
    if not chain:
        return None
    names = ["event_" + "members", "event_" + "volume",
             "output_" + "members", "output_" + "volume"]
    order = sorted((name for name in names if name in chain.group(1)),
                   key=chain.group(1).index)
    if "DEFAULT_" + "CAST_VOLUME" not in source.split("for level in", 1)[1]:
        return None
    return order + ["default"]


def test_the_order_the_manual_gives_for_a_rooms_level_is_the_order_the_code_walks():
    """A household with a group of rooms, a standing level per room and one prayer that
    wants the whole house louder needs to know which number wins. The manual answers it as
    a list of five steps, in order, and a person reorders their profile around that answer:
    "so if I set the event's volume, the room lines under my output stop mattering for
    tonight."

    `backends.call_level` decides it, and the manual's list and the chain in that function
    were written separately. Reorder one and the other keeps being true on the page: the
    reader moves a `volume:` line, the kitchen stays at the level the standing line says,
    and the profile they just edited is the only evidence of what they meant. The page even
    names the function as the single place the decision lives, which is exactly the claim
    this checks rather than repeats.

    So the steps in the manual, in the order the manual lists them, have to be the steps
    the function tries, in the order it tries them - including that the default comes
    last. Neither side is quoted here: both are read out of their own file."""

    written = _the_level_order_the_manual_spells_out()
    assert written and len(written) == 5, (
        f"the manual lists {len(written or [])} steps for how a level is settled, and the "
        "chain it describes has five: this guard has stopped matching the sentence")

    walked = _the_level_order_the_program_works_through()
    assert walked and len(walked) == 5, (
        f"call_level walks {walked}, which is not the four numbers and one default the "
        "manual describes")

    labels = [("event_" + "members", ("prayer", "line")),
              ("event_" + "volume", ("prayer", "volume")),
              ("output_" + "members", ("output", "line")),
              ("output_" + "volume", ("output", "volume")),
              ("defa" + "ult", ("default",))]

    def classify(step):
        lowered = step.lower()
        hits = [name for name, words in labels if all(word in lowered for word in words)]
        assert len(hits) == 1, f"{step!r} reads as {hits}, and this guard cannot place it"
        return hits[0]

    assert [classify(step) for step in written] == walked, (
        f"the manual settles a level in the order {[classify(step) for step in written]} "
        f"while call_level walks {walked}: a person reorders their profile around the "
        "sentence and the speaker answers to the chain")


def test_the_level_order_guard_follows_the_chain_being_reordered():
    """Reordering the sentence and the chain together reads as one change; reordering one
    half does not. Built from pieces so this file cannot agree with either file by
    accident."""

    def verdict(steps, walked):
        return steps != walked

    sentence = ["prayer" + " room line", "prayer" + " volume", "output" + " room line",
                "output" + " volume", "the" + " default"]
    chain = ["event" + "_members", "event" + "_volume", "output" + "_members",
             "output" + "_volume", "default"]
    labels = {"prayer room line": "event" + "_members", "prayer volume": "event" + "_volume",
              "output room line": "output" + "_members", "output volume": "output" + "_volume",
              "the default": "defa" + "ult"}
    assert not verdict([labels[step] for step in sentence], chain), \
        "the repo as shipped was refused"
    turned = [sentence[0], sentence[2], sentence[1], sentence[3], sentence[4]]
    assert verdict([labels[step] for step in turned], chain), \
        "the manual swapped two steps and the chain stayed where it was"
    moved_chain = [chain[0], chain[2], chain[1], chain[3], chain[4]]
    assert not verdict([labels[step] for step in turned], moved_chain), \
        "the sentence and the chain swapped the same two steps, which has to read as fine"
    assert verdict([labels[step] for step in sentence], [chain[4]] + chain[:4]), \
        "the default stopped coming last in the chain and the page did not notice"


WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def _the_waiting_the_manual_promises_a_stalled_stream():
    """The two patience figures the manual promises a stream that stops saying PLAYING, as
    (polls a pause has to outlast, seconds before the call is given up on). Both are written
    as words in the manual, so the numbers are read out of the sentence rather than retyped;
    returns None when the manual stops making either promise."""

    text = re.sub(r"\s+", " ", (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    pause = re.search(r"left PAU" + r"SED across (\w+) of those polls", text)
    ceiling = re.search(r"is given (\w+) (minutes?|seconds?) and then given up " + r"on", text)
    if not pause or not ceiling:
        return None
    polls = WORDS.get(pause.group(1)) or int(pause.group(1))
    amount = WORDS.get(ceiling.group(1)) or int(ceiling.group(1))
    return polls, amount * (60 if ceiling.group(2).startswith("min" + "ute") else 1)


def _the_waiting_the_watch_actually_keeps():
    """The same two waits as the watch holds them, read off the Cast watch rather than typed
    here: how many polls in a row a not-playing state has to survive, and the ceiling after
    which a stream that never says PLAYING again is given up on."""

    from muezzin import backends

    watch = backends.CastBackend
    return watch.NOT_PLAYING_POLLS, watch.STALL_SECONDS


def test_the_patience_the_manual_promises_a_stalled_stream_is_the_patience_the_watch_keeps():
    """The manual explains, in its own section about a group going BUFFERING mid-file, why a
    single poll of "not playing" cannot end a call, and it ends by telling the reader what
    the watch is willing to wait for: a pause measured in polls of the watch's own clock,
    and a dropped stream "given two minutes and then given up on".

    Both figures are the watch's, and neither sentence came from the code. `NOT_PLAYING_POLLS`
    and `STALL_SECONDS` sit in `backends.py` next to `poll_seconds`, and the paragraph's whole
    argument - that the ceiling exists so the house is not left at borrowed levels with the
    evening's calls queued behind one silent speaker - is a reason to change them. Stretch the
    ceiling and the manual goes on promising a patience no build ships; shorten it and a
    person whose network dips during maghrib reads a sentence about two minutes while their
    adhan was cut off in forty seconds.

    So both figures are computed here, from the sentence and from the module. Neither number
    appears in this file as a number the manual could be compared to by accident: the words in
    the patterns are built from pieces, and the units the sentence uses are converted."""

    promised = _the_waiting_the_manual_promises_a_stalled_stream()
    assert promised, (
        "the manual no longer states both promises a stalled stream is given - how many "
        "polls a pause has to outlast and how long before the call is given up on - so the "
        "sentence that joins them to the watch has left the document")

    kept = _the_waiting_the_watch_actually_keeps()
    assert promised == kept, (
        f"the manual promises {promised[0]} polls and {promised[1]} s for a stream that "
        f"stops saying PLAYING while the watch keeps {kept[0]} and {kept[1]}: the paragraph "
        "explains why the wait is there, and the wait it explains is a different one")


def test_the_stalled_stream_guard_follows_the_ceiling_being_moved():
    """Moving the sentence and the constants together reads as one change; moving one half
    does not. Built from pieces so this file cannot agree with the manual or the module by
    accident."""

    def verdict(promised, kept):
        return promised != kept

    sentence = (2, 2 * 60)
    constants = (2, 120.0)
    assert not verdict(sentence, constants), "the repo as shipped was refused"
    assert verdict((3, 2 * 60), constants), \
        "the watch started believing a pause over an extra poll and the page still reads two"
    assert verdict((2, 3 * 60), constants), \
        "the manual promised a longer ceiling than the watch keeps"
    assert not verdict((3, 3 * 60), (3, 180.0)), \
        "the sentence and the constants moved together, which has to read as fine"
    assert verdict((2, 2 * 60), (2, 40.0)), \
        "the ceiling was cut to answer a dropped network and the paragraph did not follow"


def _the_sharing_the_manual_promises_for_a_borrowed_level():
    """What the manual says a borrowed level's book is shared across, as (what one book
    covers, what does not get a book of its own). Returns None when the manual stops
    making the claim."""

    text = re.sub(r"\s+", " ", (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    shared = re.search(r"one book per (\w+) rather than one per (\w+)", text)
    if not shared:
        return None
    return shared.group(1), shared.group(2)


def _the_sharing_the_program_actually_keeps():
    """The same claim as the code holds it: every place a level book is made, said as what
    one book would cover. A book built at module level belongs to the process; one built
    inside a class body, or on a backend, belongs to whatever that object is - an output."""

    import inspect

    from muezzin import backends

    source = inspect.getsource(backends)
    scopes = []
    for made in re.finditer(r"(?m)^(?P<indent>[ \t]*)[\w.]+ = _Level" + r"Ledger\(", source):
        scopes.append("process" if not made.group("indent") else "output")
    return scopes


def test_the_book_the_manual_says_borrowed_levels_live_in_is_the_book_the_code_keeps():
    """The manual explains why a borrowed level is remembered in one place: a profile can
    reach one speaker twice - the whole-house group and the kitchen group the kitchen is
    also in - and "two sets of notes about one room would leave it sitting at a level
    nobody in the house chose". It puts that in one sentence: the borrowed figures live in
    "one book per process rather than one per output".

    That sentence is a statement about where an object is constructed, and nothing joined it
    to the construction. Give each backend its own ledger - the obvious refactor when two
    outputs start wanting different behaviour - and every word of that paragraph stays
    printed while the double-counted kitchen the paragraph warns about comes back. Say the
    book is per output, and the manual contradicts the one instance the code still builds.

    So both sides are read out of their own file: the sentence for what it claims and what
    it rules out, and the module for every `_LevelLedger(...)` it makes and how deeply
    indented that line sits."""

    promised = _the_sharing_the_manual_promises_for_a_borrowed_level()
    assert promised, (
        "the manual no longer says what a borrowed-level book is shared across, so the "
        "sentence that explains the one-room-two-groups rule has left the document")

    kept = _the_sharing_the_program_actually_keeps()
    assert kept, (
        "backends.py builds no level book at all, so the paragraph about where the borrowed "
        "figures live has stopped describing this program")

    held, denied = promised
    assert kept == [held], (
        f"the manual keeps one book per {held} while the program builds them per "
        f"{sorted(set(kept))}: the paragraph warns that two sets of notes about one room "
        "leave it at a level nobody chose")
    assert denied not in kept, (
        f"the manual rules out a book per {denied} and the program now makes one anyway, "
        "which is exactly the double-noted kitchen the paragraph warns about")


def test_the_level_book_guard_follows_the_book_being_moved_onto_an_output():
    """Moving the sentence and the construction together reads as one change; moving one
    half does not. Built from pieces so this file cannot agree with either file by
    accident."""

    def verdict(promised, scopes):
        held, denied = promised
        return scopes != [held] or denied in scopes

    sentence = ("pro" + "cess", "out" + "put")
    books = ["pro" + "cess"]
    assert not verdict(sentence, books), "the repo as shipped was refused"
    assert verdict(sentence, ["pro" + "cess", "out" + "put"]), \
        "a second ledger per backend appeared and the paragraph still promises one book"
    assert verdict(("out" + "put", "pro" + "cess"), books), \
        "the manual started naming the output as the owner of a book the code keeps per process"
    assert not verdict(("out" + "put", "ev" + "ent"), ["out" + "put"]), \
        "the sentence and the code moved the book onto the output together, which reads as fine"


def _the_two_roles_the_manual_gives_the_borrowers():
    """Which borrower the manual says keeps the number, and which one writes it back.
    Returns None when the manual stops making that rule."""

    text = re.sub(r"\s+", " ", (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    noted = re.search(r"the number to go back to belongs to whoever picked the speaker up (\w+)",
                      text)
    written = re.search(r"whoever is (\w+) done with it is the one that writes that number back",
                        text)
    if not noted or not written:
        return None
    return noted.group(1), written.group(1)


def _the_two_roles_the_book_actually_gives_them():
    """The same rule as the book holds it, read out of the book rather than out of this
    file: one speaker picked up by two outputs, and the two questions are which of those
    borrowers' readings is the number it goes back to, and which of them writes it."""

    from muezzin import backends

    book = backends._LevelLedger()
    where = ["f" + "irst", "l" + "ast"]
    readings = [0.1, 0.6]
    # The first output finds the kitchen at 10% and asks for 60%; the second arrives while
    # it is still held, reads the 60% the first one put there, and asks for 40%.
    claims = [book.claim("k", f"out-{i}", f"group {i}", ask, read)
              for i, (ask, read) in enumerate(zip([0.6, 0.4], readings))]
    assert claims[0][0] is not None, "the first borrower read where the speaker lived"
    releases = [book.release("k", f"out-{i}", 0.4) for i in range(2)]
    written, number = next(((position, answer[1])
                            for position, answer in zip(where, releases)
                            if answer[0] == "restore"), (None, None))
    noted = next((position for position, read in zip(where, readings)
                  if number == read), None)
    return noted, written


def test_the_borrower_the_manual_says_keeps_the_number_is_the_one_the_book_keeps_it_for():
    """The manual's rule about a speaker two outputs both reach is a rule about order: "the
    number to go back to belongs to whoever picked the speaker up first, and whoever is last
    done with it is the one that writes that number back". The class docstring over the book
    says the same thing in its own words, and the two agree today.

    Nothing made them agree. Change `claim` to take the newest reading off the speaker, which
    reads as a harmless simplification while the book is only consulted by one output in a
    test, and the kitchen goes back to the level the first borrower left there - the exact
    loss the class docstring says left a room at a mystery level "for the rest of the day".
    Change `release` to write the number back as soon as any holder puts its claim down, and
    the second borrower is still playing through the room over a level somebody already
    moved.

    So the rule is asked of the book itself - a fresh `_LevelLedger`, one speaker, two
    outputs - and the two ordinals the book answers with are compared with the two the
    manual prints."""

    promised = _the_two_roles_the_manual_gives_the_borrowers()
    assert promised, (
        "the manual no longer says which borrower keeps the number and which writes it back, "
        "so the sentence that explains the two-outputs-one-speaker rule has left the document")

    kept = _the_two_roles_the_book_actually_gives_them()
    assert all(kept), (
        f"the book answers the two questions with {kept}, which is not a pair of borrowers at "
        "all - the class docstring and the manual both say one notes and the last one writes")

    assert kept == promised, (
        f"the manual says the number is kept by whoever picked the speaker up {promised[0]} "
        f"and written by whoever is {promised[1]} done with it, while the book keeps it for "
        f"the {kept[0]} and hands it to the {kept[1]}")


def test_the_borrower_order_guard_follows_the_book_being_resequenced():
    """Moving the sentence and the book together reads as one change; moving one half does
    not. Built from pieces so this file cannot agree with either file by accident."""

    def verdict(promised, kept):
        return kept != promised

    sentence = ("f" + "irst", "l" + "ast")
    assert not verdict(sentence, ("f" + "irst", "l" + "ast")), "the repo as shipped was refused"
    assert verdict(sentence, ("sec" + "ond", "l" + "ast")), \
        "claim started taking the newest reading and the manual still credits the first hand"
    assert verdict(sentence, ("f" + "irst", "n" + "ot the last one")), \
        "release started writing the number back on the first claim let go, over a room that " \
        "is still playing"
    assert not verdict(("sec" + "ond", "l" + "ast"), ("sec" + "ond", "l" + "ast")), \
        "the sentence and the book moved to last-writer-notes together, which reads as fine"


def test_every_route_the_documents_call_by_verb_is_one_the_panel_answers_that_way():
    """The manual and the acceptance checklist describe presses a person can make by hand, and
    they name them the way a terminal would say them: `POST /api/audio`, `GET /api/clip?name=`.
    The panel keeps its reads and its writes in two separate branches, so a route can move
    between them, or be renamed, without any document being edited - and the document then
    teaches a call that answers `no such path`, which is what happened to the reload button when
    the page asked a write as a read. Nothing read the documents' own calls back against the
    branch each route is answered in.

    Both sides are read live: every `GET`/`POST /api/...` written in any markdown document, and
    the route arms of the panel's two branches. The floor prices the eleven pairs written today
    so a harvest that stops finding them cannot leave the pairing vacuously true."""

    source = (REPO / "src/muezzin/web.py").read_text(encoding="utf-8")
    getter = source[source.index("def do_GET"):source.index("def do_POST")]
    poster = source[source.index("def do_POST"):]

    def arms(text):
        found = set(re.findall(r'self\.path == "(/api/[a-z_/]+)"', text))
        found |= set(re.findall(r'self\.path\.startswith\("(/api/[a-z_/]+)"', text))
        return found

    reads, writes = arms(getter), arms(poster)
    assert reads and writes, "the panel no longer splits its routes by verb, so this reads blind"

    promised: set = set()
    papers = sorted((REPO / "docs").glob("*.md")) + sorted(REPO.glob("*.md"))
    for paper in papers:
        promised |= set(
            re.findall(r"\b(GET|POST)\s+`?(/api/[a-z_/]+)", paper.read_text(encoding="utf-8")))
    assert len(promised) >= 10, f"the documents only call {sorted(promised)}"

    unheard = sorted(f"{verb} {path}" for verb, path in promised
                     if (verb == "GET" and path not in reads)
                     or (verb == "POST" and path not in writes))
    assert not unheard, (
        f"the documents tell a person to press {' and '.join(unheard)}, and the panel answers "
        "that path under the other verb or not at all, so the sentence is a call that fails")


def test_the_documented_route_guard_follows_a_route_the_project_moved():
    """Renaming a route in the panel and retyping it in the manual is one change; doing half of
    it is a document that teaches a dead press. Built from pieces so this file cannot match the
    patterns it reads."""

    def agrees(served, promised):
        return not [1 for verb, path in promised if path not in served]

    clip, add = "/api/" + "clip", "/api/" + "speaker/add"
    today = {clip, add}
    promised = {("GET", clip), ("POST", add)}
    assert agrees(today, promised), "today's pairing was refused"
    moved = "/api/" + "sound"
    assert not agrees({moved, add}, promised), (
        "the panel renamed a documented route and the manual still tells a person to press it")
    assert agrees({moved, add}, {("GET", moved), ("POST", add)}), (
        "the same rename carried into the document has to read as fine")
    assert agrees({clip, add, moved}, promised), (
        "a route added to the panel with nothing said about it is still a documented press")


def _the_rows_the_ledger_numbers():
    """The row ids the UAT ledger gives its own presses, read out of the first column of its
    tables: `| A12 | Map tiles | ...`.

    Returns the set of ids, in no order."""

    return set(re.findall(r"(?m)^\| ([A-Z]\d{1,2}) \|",
                          LEDGER.read_text(encoding="utf-8")))


def _the_ledger_rows_the_repo_cites():
    """Every UAT row id the rest of the repo points back at, as {row id: {files}}.

    The citations are prose in other people's documents and comments - `muezzin-setup.iss`
    explains a repair as "the press that caught the recordings (row C12, 2026-12-07)", a test
    docstring reasons from "rows C1, C6 and C20" - so they are harvested after the word row
    or rows, including a run of ids separated by commas and "and"."""

    roots = [REPO / name for name in
             ("src", "tests", "docs", "config", "packaging", ".github")]
    roots += [REPO / name for name in ("README.md", "SECURITY.md", "THIRD-PARTY.md",
                                       "pyproject.toml", "Dockerfile",
                                       "docker-compose.yml")]
    cites: dict[str, set[str]] = {}
    for root in roots:
        for path in sorted(root.rglob("*")) if root.is_dir() else []:
            if not path.is_file():
                continue
            if path.suffix not in {".py", ".md", ".iss", ".ps1", ".sh", ".yaml", ".yml",
                                   ".toml"} or path == LEDGER:
                continue
            _harvest_row_citations(path, cites)
        if root.is_file():
            _harvest_row_citations(root, cites)
    return cites


def _harvest_row_citations(path: Path, cites: dict[str, set[str]]) -> None:
    """One file's `row C12` / `rows C1, C6 and C20` citations, added to `cites`."""

    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for found in re.finditer(
            r"\brows?\s+([A-Z]\d{1,2}(?:(?:,| and) [A-Z]\d{1,2})*)", text):
        for row in re.findall(r"[A-Z]\d{1,2}", found.group(1)):
            cites.setdefault(row, set()).add(path.relative_to(REPO).as_posix())


def _the_rows_the_ledger_never_numbered(cites: dict[str, set[str]]) -> dict[str, set[str]]:
    """The citations that name no row: {row id: {files}}."""

    numbered = _the_rows_the_ledger_numbers()
    return {row: files for row, files in cites.items() if row not in numbered}


def test_every_ledger_row_the_repo_points_at_is_a_row_the_ledger_numbers():
    """docs/UAT-CHECKLIST.md is the evidence: each row is one press and what came back, and it
    is numbered so a row can be pointed at. Measured here on 2026-12-13, the ledger numbers 46
    rows, and eight of those ids are cited from six of them - the installer explains the
    `icacls` sweep by "the press that caught the recordings (row C12, 2026-12-07)", the release
    guards reason from rows C1, C6, C11, C13, C16 and C20, and HOW-IT-WORKS.md argues a
    decision from C12 and C20 as measured fact.

    Nothing checked that the ids still name a row. Renumbering the ledger is a plausible edit -
    a new press inserted at the top of a section, a row split in two - and every citation outside
    it then points at a different press, or at nothing. The quiet case is the worse one: C12
    becomes C13 and the installer comment still reads as evidence, while the reader cannot find
    the row it cites.

    One direction on purpose. Not every press in the ledger is quoted anywhere, and a row that
    stands on its own in the checklist is not a defect; what cannot be allowed is a citation with
    nothing behind it."""

    numbered = _the_rows_the_ledger_numbers()
    cites = _the_ledger_rows_the_repo_cites()
    assert len(numbered) >= 30, (
        f"the ledger numbers {len(numbered)} rows, which is too few for this to be reading "
        "the ledger it is meant to read")
    assert len(cites) >= 6, (
        f"only {len(cites)} row ids are cited outside the ledger, so this guard is nearly blind")

    orphaned = _the_rows_the_ledger_never_numbered(cites)
    where = "; ".join(f"{row} cited by {min(files)}" for row, files in
                      sorted(orphaned.items()))
    assert not orphaned, (
        f"{sorted(orphaned)} are cited as ledger rows and the ledger numbers "
        f"{sorted(numbered)}: {where} points at a press nobody recorded")


def test_the_ledger_row_guard_follows_a_row_being_renumbered():
    """A row renamed in the ledger only, and the same rename carried into the file that cites
    it. Built from pieces so this file cannot match the citations it reads."""

    def agrees(numbered, cited):
        return not [row for row in cited if row not in numbered]

    today = {"A1" + "2", "C1" + "2", "C2" + "0"}
    cited_by_installer = {"C1" + "2"}
    assert agrees(today, cited_by_installer), "today's pairing was refused"
    shifted = {"A1" + "2", "C1" + "3", "C2" + "0"}
    assert not agrees(shifted, cited_by_installer), (
        "the ledger renumbered the row and the installer still cites the old number")
    assert agrees(shifted, {"C1" + "3"}), (
        "the citation moved with the row and this has to read as fine")
    assert agrees(today, set()), "a citation that vanished is not this guard's business"


def _the_hijri_offset_the_manual_bounds():
    """The Hijri offset as the manual bounds it, read out of the yaml block in the section about
    the Hijri date: `hijri_offset: 1  # whole days, -3 to 3; ...`.

    Returns (low, high), or None when the manual no longer states a range."""

    text = (REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    found = re.search(r"hijri_offset:\s*-?\d+\s*#\s*whole days,\s*(-\d+)\s+to\s+(\d+)",
                      text)
    if not found:
        return None
    return int(found.group(1)), int(found.group(2))


def _the_hijri_offset_the_program_bounds():
    """The same range as the program keeps it, as {file: (low, high)}.

    Three places refuse an offset that is too far, and each one writes its own sentence about
    it; the bound itself is the comparison in front of the sentence, so it is read off that line
    rather than out of the prose, which is the part that drifts."""

    kept = {}
    for name in ("config.py", "hijri.py", "web.py"):
        text = (REPO / "src" / "muezzin" / name).read_text(encoding="utf-8")
        for found in re.finditer(r"if not (-\d+) <= \w+ <= (-?\d+):", text):
            if "offset" in found.group(0) or "days" in found.group(0):
                kept[name] = (int(found.group(1)), int(found.group(2)))
    return kept


def test_the_hijri_offset_the_manual_bounds_is_the_range_the_program_enforces():
    """The manual's Hijri section is one yaml knob long, and the whole promise is in its
    comment: `hijri_offset: 1     # whole days, -3 to 3; moves the date on the page only`. The
    range is the point of the comment - a person following the moon is allowed to disagree with
    a printed calendar by a day or two, and by nothing more.

    Three files keep that bound, each with its own sentence: the loader refuses with "hijri_offset
    must be between -3 and 3", the calendar itself refuses the same way, and the page handler says
    "keep the offset between -3 and +3 days; further than that means the calendar you follow is
    not this one". Nothing joined those to the manual. Widen the code and the document still sells
    three days; narrow the code and someone following a local sighting gets a refusal their manual
    never warned about - which is the case that actually happens, because the offset exists for
    communities whose month-start disagrees with the arithmetic by exactly that much.

    So the range is read out of the comment, and out of the three comparisons in the source, and
    the ends are then pushed through the calendar: both documented ends accepted, the next step
    past each end refused by name. No bound is typed in this file."""

    promised = _the_hijri_offset_the_manual_bounds()
    assert promised, ("the manual no longer bounds hijri_offset in the comment beside its yaml "
                      "example, so there is no promise here to compare the code to")

    kept = _the_hijri_offset_the_program_bounds()
    assert len(kept) == 3, (
        f"only {sorted(kept)} still bounds the offset with a comparison this guard can read; "
        "the bound is kept in three places and each of them is what a person is told")
    wrong = {name: bounds for name, bounds in kept.items() if bounds != promised}
    assert not wrong, (
        f"the manual bounds the Hijri offset at {promised} and {wrong} enforce something else")

    import datetime

    from muezzin import hijri

    today = datetime.date(2026, 12, 13)
    low, high = promised
    for allowed in (low, high):
        assert hijri.to_hijri(today, allowed), f"the documented end {allowed} was refused"
    for refused in (low - 1, high + 1):
        try:
            hijri.to_hijri(today, refused)
        except ValueError as exc:
            assert "hijri" in str(exc), (
                f"the offset {refused} was refused by {exc}, which does not say which knob it is")
        else:
            raise AssertionError(
                f"the calendar accepted an offset of {refused}, past the {promised} the manual "
                "promises, so the document now understates what the program does")


def test_the_hijri_offset_guard_follows_the_bound_being_widened():
    """The bound moved in the manual only, and the same move made in the code as well."""

    def agrees(promised, kept):
        return not [name for name, bounds in kept.items() if bounds != promised]

    today = {"config" + ".py": (-3, 3), "web" + ".py": (-3, 3)}
    assert agrees((-3, 3), today), "today's pairing was refused"
    assert not agrees((-4, 4), today), (
        "the manual promised a wider offset than the program keeps and this read as fine")
    assert agrees((-4, 4), {name: (-4, 4) for name in today}), (
        "both sides moved together and this has to read as fine")
    assert agrees((-3, 3), {}), "a missing keeper is the other test's business"


PRESET_DOCS = ["README.md", "SECURITY.md", "config/README.md", "docs/HOW-IT-WORKS.md",
               "docs/UAT-CHECKLIST.md", "docs/RELEASE.md"]


def _the_preset_counts_the_repo_states():
    """Every place the repo states how many calculation presets there are, as {(file, line): N}.

    The number is written into prose in more than one document, and each copy is a sentence a
    reader copies a preset name out of, so they are harvested rather than listed: `the 18 presets
    below are starting points`, `muezzin methods lists the 18 presets inside it`."""

    states = {}
    for rel in PRESET_DOCS:
        path = REPO / rel
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for found in re.finditer(r"\b(\d+)\s+presets?\b", line):
                states[(rel, number)] = int(found.group(1))
    return states


def test_the_preset_counts_the_repo_states_are_the_presets_the_package_ships():
    """`calc.PRESETS` is the whole menu: `muezzin methods` prints it, the Method dropdown is
    built from it, and the README table copies it. One of those copies - "The 18 presets below
    are starting points" - is pinned to the package by the table guard, which compares every row
    and both angles in each one.

    The count was written three times. docs/HOW-IT-WORKS.md:1208 reports what a Docker image was
    checked by: "`muezzin methods` lists the 18 presets inside it". docs/UAT-CHECKLIST.md row A5
    records what the page was seen to do: "the card offers 18 presets (dubai, egyptian, france,
    ...)". Both are the report of a pass, and the number in each belongs to the package rather
    than to the run; adding a preset - the plausible edit is a new national calculation - leaves
    the table guard red, and leaves these sentences claiming a count no build produces, in the two
    documents a packager reads to decide what to re-run.

    So every stated count is harvested and compared with the shipped collection. Not the other
    direction: the package holding presets nobody wrote a sentence about is normal."""

    from muezzin import calc

    states = _the_preset_counts_the_repo_states()
    assert len(states) >= 2, (
        f"only {states} states a preset count anywhere, so this guard is reading one document "
        "and calling it a pairing")

    shipped = len(calc.PRESETS)
    wrong = {where: said for where, said in states.items() if said != shipped}
    assert not wrong, (
        f"the package ships {shipped} presets and {wrong} state a different count: the sentence "
        "and the menu it counts have come apart")


def test_the_preset_count_guard_follows_a_preset_being_added():
    """A preset added to the package only, and the same addition written into the document too.
    Built from pieces so this file cannot state a count of its own."""

    def agrees(stated, shipped):
        return [where for where, said in stated.items() if said != shipped]

    readme, manual = "READ" + "ME.md", "HOW-IT-WORKS" + ".md"
    today = {(readme, 124): 18, (manual, 1208): 18}
    assert not agrees(today, 18), "today's counts were refused"
    assert agrees(today, 19), (
        "a preset was added to the package and both documents still said eighteen")
    moved = {(readme, 124): 19, (manual, 1208): 19}
    assert not agrees(moved, 19), (
        "both sentences moved with the package and this has to read as fine")


def _the_preset_names_a_ledger_row_lists():
    """The preset names written into the Method row of the ledger, as a set.

    Row A5 records what the card was seen to offer, and rather than trust the count it lists
    them: "the card offers 18 presets (dubai, egyptian, france, isna, karachi, kuwait,
    makkah_interval, ...)". The parenthesised list is harvested from every row that writes one,
    so the guard follows the row as it is re-recorded."""

    names = set()
    for line in LEDGER.read_text(encoding="utf-8-sig").splitlines():
        for hit in re.finditer(r"presets? \(([^)]*)\)", line):
            for word in hit.group(1).split(","):
                word = word.strip().strip("`")
                if re.fullmatch(r"[a-z0-9_]{3,}", word):
                    names.add(word)
    return names


def test_the_preset_names_a_ledger_row_lists_are_the_presets_the_package_ships():
    """The count in the ledger's Method row is now compared with the package, and this test does
    the same for the names beside it.

    Row A5 is the record a person re-reads when the Method card is re-tested: it says which
    presets the card offered on 2026-12-03, by name. Those names are what the dropdown is built
    from - `calc.PRESETS` - and they are also what a tester types into the YAML editor to check
    an override survives. A preset renamed or dropped in `calc.py` leaves the row pointing at a
    method the card no longer offers, and the next pass then fails on something the row claims
    was already seen working; a preset added stays invisible to whoever re-runs the row, whose
    list still says eighteen.

    So the names in the row and the keys in the package have to be the same set. The count test
    above catches the size drifting; this one catches the membership."""

    from muezzin import calc

    listed = _the_preset_names_a_ledger_row_lists()
    assert len(listed) >= 10, (
        f"the Method row came out naming {sorted(listed)}: this test stopped reading the list")

    shipped = set(calc.PRESETS)
    assert listed == shipped, (
        f"the ledger names presets the package does not ship: {sorted(listed - shipped)}; "
        f"presets the package ships the ledger never names: {sorted(shipped - listed)}")


def test_the_ledger_preset_name_guard_follows_a_preset_being_renamed():
    """`qom` renamed in the package only, and then in the row too. Built from pieces so this
    file cannot name a preset of its own."""

    def agrees(row_names, shipped):
        return sorted(row_names - shipped) + sorted(shipped - row_names)

    renamed = "qo" + "m_x"
    today = _the_preset_names_a_ledger_row_lists()
    assert not agrees(today, today), "a set was refused against itself"
    moved = {renamed if name == "qo" + "m" else name for name in today}
    assert agrees(moved, today), (
        "a preset was renamed in the package and the row still carries the old name")
    assert not agrees(moved, moved), (
        "the row was re-recorded with the new name and this has to read as fine")


CITED_TEST_DOCS = ["README.md", "SECURITY.md", "config/README.md", "docs/HOW-IT-WORKS.md",
                   "docs/UAT-CHECKLIST.md", "docs/RELEASE.md"]


def _the_test_names_the_documents_cite():
    """Every name in the documents that reads as a test, as [(file, line, name)].

    The ledger records a pass by pointing at the test that proves it - "see
    `test_an_upload_never_overwrites_what_is_already_playing` in test_web.py" - and the manual
    names the modules when it explains what runs where. A name written after a dot is left
    alone: `WebPanel.test_play` at docs/HOW-IT-WORKS.md:626 is a handler method, not a test."""

    cites = []
    for rel in CITED_TEST_DOCS:
        path = REPO / rel
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for hit in re.finditer(r"(?<![.\w])(test_[a-z0-9_]+)\b", line):
                cites.append((rel, number, hit.group(1)))
    return cites


def _the_test_names_the_suite_answers_to():
    """What the repository answers to: every test module's stem, every test function defined in
    a test file, and every function defined in the package.

    The package is in here because the documents write a method name the same way they write a
    test name: docs/UAT-CHECKLIST.md:127 says "`test_play` (`web.py:604`) takes `self.testing`
    with `acquire(blocking=False)`", and that is `WebPanel.test_play`, a handler, cited between
    backticks exactly as a test would be. A citation has to resolve to something real, not
    specifically to a test."""

    answers = set()
    for path in sorted((REPO / "tests").glob("*.py")):
        answers.add(path.stem)
        answers.update(re.findall(r"\ndef (test_[a-z0-9_]+)",
                                  path.read_text(encoding="utf-8", errors="ignore")))
    for path in sorted((REPO / "src" / "muezzin").glob("*.py")):
        answers.update(re.findall(r"(?m)^\s*def ([a-z_][a-z0-9_]+)",
                                  path.read_text(encoding="utf-8", errors="ignore")))
    return answers


def test_every_test_name_the_documents_cite_is_a_name_the_suite_answers_to():
    """The documents cite tests by name in two ways: the ledger points at a function when it
    records a defect ("the row's guess about where is wrong", A15) and names the module a pass
    was recorded under, and the manual says which suite runs where.

    Nothing checked those names against the suite. A test renamed - the ordinary edit is a
    function renamed to read as a sentence - leaves a document pointing at a test that no run
    produces, in the one place a person goes to find out whether the behaviour was ever seen
    working. The pointer reads like a citation and no grep finds the name, so the next tester
    treats the row as unproven and re-runs work that was done, or worse, assumes the behaviour
    regressed.

    So every name the documents cite in that shape has to be a module the suite has, a test the
    suite defines, or a function the package defines. Not the other direction: nearly a thousand
    tests answer to names no document quotes, and that is fine."""

    cites = _the_test_names_the_documents_cite()
    assert len(cites) >= 5, (
        f"only {cites} cites a test by name anywhere, so this guard is reading one line and "
        "calling it a pairing")

    answers = _the_test_names_the_suite_answers_to()
    assert len(answers) >= 500, (
        f"the repository answers to {len(answers)} names, which is fewer than it defines: "
        "this helper stopped reading the files")

    unresolved = [(where, name) for where, name, cited in cites if cited not in answers]
    assert not unresolved, (
        f"the documents cite names the repository does not have: {unresolved}: either the test "
        "was renamed and the pointer left behind, or the document invented a name")


def test_the_cited_test_name_guard_follows_a_test_being_renamed():
    """A cited test renamed in the suite only, and then in the document too. Built from the
    citations themselves so this file cannot name a test of its own."""

    cites = _the_test_names_the_documents_cite()
    answers = _the_test_names_the_suite_answers_to()
    named = sorted({cited for _, _, cited in cites if "_" in cited})
    assert named, "no citation names a function, so this proof has nothing to rename"
    cited = named[0]

    def agrees(citation, suite):
        return citation if citation not in suite else None

    assert not agrees(cited, answers), f"{cited} is cited and the suite does not define it"
    renamed = cited + "_ren" + "amed"
    suite_without_it = answers - {cited}
    assert agrees(cited, suite_without_it), (
        "the test was renamed in the suite and the document still cites the old name")
    suite_with_it = suite_without_it | {renamed}
    assert not agrees(renamed, suite_with_it), (
        "the document was re-written with the new name and this has to read as fine")


FILE_CITATION_DOCS = ["README.md", "SECURITY.md", "THIRD-PARTY.md", "config/README.md",
                      "docs/HOW-IT-WORKS.md", "docs/UAT-CHECKLIST.md", "docs/RELEASE.md"]
FILE_CITATION_TAIL = r"(?:ps1|yml|yaml|toml|xml|iss|py|md|sh|json|service|txt|Dockerfile)"


def _the_files_the_documents_name():
    """Every file the documents name between backticks, as [(file, line, name)].

    The manual cites source files by name when it explains who does what - "`box.py` answers
    OPTIONS with 204" - and the ledger records what a pass touched by naming the installer script
    and the workflow. Only the last path element is kept, because the documents write
    `.github/workflows/image.yml` and `image.yml` for the same file."""

    named = []
    for rel in FILE_CITATION_DOCS:
        path = REPO / rel
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for hit in re.finditer(r"`([A-Za-z0-9_./\\-]+\." + FILE_CITATION_TAIL + r")`", line):
                named.append((rel, number, hit.group(1).replace("\\", "/").split("/")[-1]))
    return named


def _the_files_the_repository_holds():
    """Every file name the repository holds, by last element: the tracked trees plus the
    top-level files."""

    roots = [REPO / "src", REPO / "tests", REPO / "docs", REPO / "config",
             REPO / "packaging", REPO / ".github"]
    held = {path.name for root in roots if root.is_dir() for path in root.rglob("*")
            if path.is_file()}
    held |= {path.name for path in REPO.glob("*") if path.is_file()}
    return held


def _the_files_the_program_names_itself():
    """File names written as string literals in the package: the state files it creates beside
    the profile, the log names the wrapper writes. `muezzin-levels.json` has no entry in the
    repository because the program makes it on a real machine, and the documents cite it as
    honestly as they cite a tracked file."""

    names = set()
    for path in sorted((REPO / "src" / "muezzin").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        names.update(re.findall(r"[\x27\x22]([A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,12})[\x27\x22]",
                                text))
    return names


def test_every_file_the_documents_name_is_a_file_the_repository_holds_or_the_program_names():
    """Thirty-odd documents' worth of file names are written between backticks, and they are how
    a reader finds the thing being described: `box.py`, `build.ps1`, `muezzin-service.xml`,
    `image.yml`, `muezzin-levels.json`.

    Nothing tied them to anything. A module renamed - the plausible edit is a file split, or a
    script renamed as the packaging changes - leaves the manual and the ledger pointing at a file
    that is not in the repository, in sentences that still read as fact; a reader opens a folder,
    cannot find it, and loses the thread of the explanation.

    So a citation has to resolve two ways: to a file the repository holds, or to a name the
    package itself writes as a literal, which is how a runtime artefact earns a citation. Not the
    other direction: the repository holds many files no document names."""

    named = _the_files_the_documents_name()
    assert len(named) >= 20, (
        f"only {len(named)} file names are cited anywhere, so this guard is reading a corner of "
        "the manual and calling it a pairing")

    held = _the_files_the_repository_holds()
    stated = _the_files_the_program_names_itself()
    unresolved = [(where, name) for where, _, name in named if name not in held | stated]
    assert not unresolved, (
        f"the documents name files that neither exist nor are named by the program: "
        f"{sorted(set(unresolved))}: either a file was renamed and the sentence left behind, or "
        "the document invented a name")


def test_the_cited_file_guard_follows_a_file_being_renamed():
    """A cited file renamed in the repository only, and then named that way in the documents too.
    Built from the citations themselves so this file cannot name a file of its own."""

    named = _the_files_the_documents_name()
    held = _the_files_the_repository_holds()
    stated = _the_files_the_program_names_itself()
    real = sorted({name for _, _, name in named if name in held})
    assert real, "no citation resolves to a held file, so this proof has nothing to rename"
    cited = real[0]

    def agrees(citation, repository, program):
        return citation if citation not in repository | program else None

    assert not agrees(cited, held, stated), f"{cited} is cited and the repository does not hold it"
    renamed = cited.replace(".py", "." + "py_x") if cited.endswith(".py") else cited + "_x"
    repository_without_it = held - {cited}
    assert agrees(cited, repository_without_it, set()), (
        f"the file was renamed and the documents still say {cited}")
    repository_with_it = repository_without_it | {renamed}
    assert not agrees(renamed, repository_with_it, set()), (
        "the documents were re-written with the new name and this has to read as fine")


PACKAGING_HERE = REPO / "packaging" / "windows-service"
PACKAGING_UNLISTED = {"README.md"}


def _the_files_the_packaging_page_lists():
    """The file names in the "What is here" table of packaging/windows-service/README.md, as
    {line: name}.

    The table is how a person decides what to read first: the `.iss` is marked "The product
    path", the three `.ps1` files are marked scaffolding, and `make-icon.py` and `muezzin.ico`
    share a row. Only backticked names are taken, and a row may name two files at once."""

    text = (PACKAGING_HERE / "README.md").read_text(encoding="utf-8-sig")
    listed = {}
    inside = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            inside = line.strip().lstrip("# ").strip().lower() == "what is here"
            continue
        if not inside or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        for hit in re.finditer(r"`([A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,6})`", cells[0] if cells else ""):
            listed[f"{number}:{hit.group(1)}"] = hit.group(1)
    return listed


def _the_files_the_packaging_folder_holds():
    """The files the folder actually holds, ignoring build artefacts: the ``stage``, ``dist``,
    ``winsw`` and ``__pycache__`` folders are skipped by construction, and so is anything whose
    name ends in ``.log``."""

    held = set()
    for path in PACKAGING_HERE.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() == ".log":
            continue
        held.add(path.name)
    return held


def test_the_files_the_packaging_page_lists_are_the_files_the_folder_holds():
    """`packaging/windows-service/README.md` opens with a table called "What is here", and it is
    the map a person uses to find the one file they have to change: which `.ps1` rebuilds the
    exe, which file holds the service definition, which script the installer runs.

    Neither end was checked. A script added - the next one along is some release check - sits in
    the folder invisibly, and whoever reads the page to learn the packaging never learns it
    exists; a file renamed or deleted leaves the page explaining a file that is not there, which
    is worse, because the sentence reads as a pointer.

    So the table and the folder have to agree in both directions: every name in the table is a
    file the folder holds, and every file the folder holds appears in the table. `README.md` is
    exempt from the second half - the page does not list itself - and build artefacts are ignored
    by the helper that reads the folder."""

    listed = set(_the_files_the_packaging_page_lists().values())
    held = _the_files_the_packaging_folder_holds()
    assert len(listed) >= 6, (
        f"the table came out as {sorted(listed)}: this test stopped reading it")
    assert len(held) >= 6, (
        f"the folder came out as {sorted(held)}: this test stopped reading it")

    missing = sorted(held - listed - PACKAGING_UNLISTED)
    assert not missing, (
        f"the folder holds {missing}, which the packaging page never lists: a file a reader has "
        "no way to find out about")
    absent = sorted(listed - held)
    assert not absent, (
        f"the packaging page lists {absent}, which the folder does not hold: the map points at a "
        "file that is not there")


def test_the_packaging_table_guard_follows_a_script_being_added():
    """A script added to the folder, and then written into the table in the same edit. Built
    from pieces so this file cannot name a packaging file of its own."""

    def agrees(table, folder):
        return sorted(folder - table - {"READ" + "ME.md"}) + sorted(table - folder)

    today = _the_files_the_packaging_page_lists()
    held = _the_files_the_packaging_folder_holds()
    assert not agrees(set(today.values()), held), (
        f"today's folder and today's table already disagree: {agrees(set(today.values()), held)}")
    new = "pack" + "-check.ps1"
    assert agrees(set(today.values()), held | {new}), (
        "a script was added to the folder and the table never mentioned it")
    carried = set(today.values()) | {new}
    assert not agrees(carried, held | {new}), (
        "the table gained the new script and this has to read as fine")


# Both the front page and the internals page show the same four-line example of
# overriding one number of a preset, typed out separately in each. The pairing is
# not decoration: a reader who copies the README's and a reader who copies the
# internals page's are supposed to end up with the same profile, and an edit to one
# ("13.5 is closer to my masjid") leaves the other promising something else. The
# snippet is also the one place the documents name a preset and two profile fields
# as words a person would type, so it is read against the code that has to honour
# them.
_A_YAML_BLOCK = re.compile(r"```yaml\n(.*?)```", re.DOTALL)


def _the_override_example_a_page_shows(text):
    """The yaml block that names a preset and overrides an angle in the same breath."""

    return [block for block in _A_YAML_BLOCK.findall(text)
            if "preset:" in block and "isha_angle:" in block and block.strip()]


def test_the_override_example_the_two_pages_show_is_one_example():
    """The README and the internals page quote the same override example, character for
    character, and every name inside it is a name the code answers to.

    A preset the loader does not know, a knob the method block would ignore, or a
    comment calling something the default when the loader falls back to another word is
    the same class of document bug as a diverged snippet: the reader copies it and the
    program disagrees. Nothing is frozen below the pairing - a fifth line, or another
    preset name, is one edit to both pages.
    """

    import inspect

    from muezzin import calc
    from muezzin.config import MethodParams, load_profile

    front = _the_override_example_a_page_shows((REPO / "README.md").read_text(
        encoding="utf-8-sig"))
    internals = _the_override_example_a_page_shows((REPO / "docs" / "HOW-IT-WORKS.md").read_text(
        encoding="utf-8-sig"))

    assert len(front) == 1, f"the README shows {len(front)} preset-override examples, expected one"
    assert len(internals) == 1, (
        f"the internals page shows {len(internals)} preset-override examples, expected one")
    assert front[0] == internals[0], (
        "the two pages no longer show the same example:\n"
        f"--- README ---\n{front[0]}--- HOW-IT-WORKS ---\n{internals[0]}")

    snippet = front[0]
    preset = re.search(r"preset:\s*([a-z_0-9]+)", snippet).group(1)
    assert preset in calc.PRESETS, (
        f"the example starts from preset {preset!r}, which the loader does not know")

    # Everything under `method:` except the preset and the shadow reaches
    # calc.method_from_config, which is where an unknown knob would be refused.
    knobs = {name for name in re.findall(r"^  ([a-z_]+):", snippet, re.MULTILINE)} - {"preset"}
    honoured = set(MethodParams.__dataclass_fields__) | {"asr_shadow"}
    assert knobs and knobs <= honoured, (
        f"the example writes {sorted(knobs - honoured)}, which the method block ignores")

    claimed = re.search(r"^  ([a-z_]+):.*#\s*([a-z_]+)\s*\(default\)", snippet, re.MULTILINE)
    if claimed:
        knob, word = claimed.group(1), claimed.group(2)
        assert f'"{knob}", "{word}"' in inspect.getsource(load_profile), (
            f"the example calls {word!r} the default for {knob} and the loader no longer "
            "falls back to that word")


def test_the_override_guard_catches_a_snippet_one_page_edited():
    """Pairing, not freezing: one page renumbering the angle is the break."""

    def agrees(front_block, internals_block):
        return front_block == internals_block

    typed = "method:\n  preset: qom\n  isha_angle: 13.5\n"
    moved = "method:\n  preset: qom\n  isha_angle: 13.6\n"
    assert agrees(typed, typed), "two pages quoting the same example were refused"
    assert not agrees(typed, moved), (
        "one page renumbered the angle and the pairing still read as fine")


# `scheduler.printed_minute` carries the rule for which minute a person is told about,
# and its own docstring says `cli._fmt` and `web._fmt` "now say the same thing about the
# decimal hours clock_hours hands them". That sentence is a claim about two functions in
# two modules, and no test has ever asked them. They are written apart, spell the empty
# cell and the day marker differently, and each is pinned only by its own module's tests:
# dropping the round-up-into-tomorrow case from one of them leaves the other, and the
# suite, entirely calm - which is the exact bug the docstring says was caught once.
_A_CLOCK = re.compile(r"^(\d{2}):(\d{2}) ?([+-]1)?$")


def _the_minute_and_day_a_formatter_names(text):
    """('00', '24', '+1') from either spelling, or None for the placeholder a formatter
    writes when there is no time to name."""

    read = _A_CLOCK.match(text.strip())
    return read.groups() if read else None


def test_the_terminal_and_the_page_name_the_same_minute_for_the_same_instant():
    """`muezzin times` and the prayer table take the same decimal hours through two
    formatters written apart, and they have to land on one minute and one day.

    The two do not spell things alike - the terminal leaves the empty cell as blanks and
    glues the day marker on, the page writes dashes and a space - so what is compared is
    the reading: hour, minute, and which day the clock says. The clock half is checked
    against `scheduler.printed_minute`, which is the rule both docstrings point at.
    """

    import datetime as dt

    from muezzin.cli import _fmt as terminal
    from muezzin.scheduler import printed_minute
    from muezzin.web import _fmt as page

    instants = [0.0, 4.983_333, 4.991_667, 5.0, 12.5, 16.814_4, 23.285, 23.491_6,
                23.499_9, 23.991_6, 23.999_9, 24.0, 24.47, 24.999_9, 47.5, -0.000_1,
                -0.5, None]

    for hours in instants:
        said = terminal(hours)
        shown = page(hours)
        if hours is None:
            assert _the_minute_and_day_a_formatter_names(said) is None, (
                f"the terminal names a time where there is none: {said!r}")
            assert _the_minute_and_day_a_formatter_names(shown) is None, (
                f"the page names a time where there is none: {shown!r}")
            continue
        read = _the_minute_and_day_a_formatter_names(said)
        written = _the_minute_and_day_a_formatter_names(shown)
        assert read and written, f"{hours} read as {said!r} and {shown!r}"
        assert read == written, (
            f"{hours} decimal hours is {said!r} in the terminal and {shown!r} on the page")

    # A moment sitting exactly on the half-minute is deliberately absent: the tables
    # never see one, because `clock_hours` hands over a float that cannot hold it, and
    # `printed_minute` is asked about the instant instead. Every second here is clear of
    # the boundary, so what is being compared is the rule and not the float.
    for hour, minute, second in [(4, 59, 31), (16, 48, 52), (23, 28, 31), (23, 29, 59),
                                 (0, 0, 0), (12, 29, 29), (23, 59, 31)]:
        at = dt.datetime(2026, 12, 3, hour, minute, second)
        hours = hour + minute / 60 + second / 3600
        told = printed_minute(at).strftime("%H:%M")
        for name, said in (("terminal", terminal(hours)), ("page", page(hours))):
            assert told in said, (
                f"{at} is told as {told} by printed_minute and {name} writes {said!r}")


def test_the_two_formatters_agree_only_because_the_guard_reads_both():
    """The guard reads, it does not remember: one formatter losing the roll into
    tomorrow is a refusal, and one page changing its punctuation alone is not."""

    def agrees(terminal_text, page_text):
        return _the_minute_and_day_a_formatter_names(terminal_text) == (
            _the_minute_and_day_a_formatter_names(page_text))

    assert agrees("00:24+1", "00:24 +1"), "the two spellings of one reading were refused"
    assert agrees("  --  ", "--:--"), "both placeholders were refused as times"
    assert agrees("00:00+1", "00:00+1"), "an honest roll into tomorrow was refused"
    assert not agrees("00:00+1", "00:00"), (
        "the page dropped the day marker on a time that rounds into tomorrow and the "
        "guard read it as fine")
    assert not agrees("23:28", "23:29"), (
        "the two named different minutes for one instant and the guard read it as fine")


_A_YAML_FENCE = re.compile(r"(?m)^```yaml[^\n]*\n(.*?)^```", re.DOTALL)


def _the_yaml_fences_on_the_pages():
    """Every block a page marks as yaml, with the page that shows it.

    Returns (page, block) pairs, each page read once, in page order."""

    pages = {REPO / name for name in DOCS if name.endswith(".md")}
    pages.update((REPO / "docs").glob("*.md"))
    return [(page, block)
            for page in sorted(pages)
            for block in _A_YAML_FENCE.findall(page.read_text(encoding="utf-8"))]


def test_what_a_page_marks_yaml_is_yaml():
    """A fenced block labelled yaml is a thing a person copies into their profile, and the
    loader reads that file with the same parser used here. A block that does not parse -
    an indent moved while rewording the sentence around it, a colon dropped in a rename -
    is a snippet that refuses to load the moment it is tried, which is the one thing a
    labelled block promises it will not do.

    Nothing here freezes what the block says: only that the words inside it are yaml, and
    yaml of a shape a profile is written in rather than a paragraph the fence happened to
    swallow."""

    import yaml

    fences = _the_yaml_fences_on_the_pages()
    assert len(fences) >= 12, (
        f"only {len(fences)} blocks on the pages are marked yaml, so this check stopped "
        f"reading the pages it is meant to read")
    for page, block in fences:
        try:
            parsed = yaml.safe_load(block)
        except yaml.YAMLError as exc:
            raise AssertionError(
                f"{page.relative_to(REPO)} shows a block marked yaml that does not parse: "
                f"{exc}") from exc
        assert isinstance(parsed, (dict, list)), (
            f"{page.relative_to(REPO)} shows a block marked yaml that reads as a plain "
            f"{type(parsed).__name__}, which is a profile shape no loader is handed")


def test_the_yaml_fence_guard_notices_one_bad_indent():
    """The check above reads the pages rather than remembering them, and a page that
    cannot be pasted has to be what it refuses."""

    import yaml

    def reads(block):
        try:
            return isinstance(yaml.safe_load(block), (dict, list))
        except yaml.YAMLError:
            return False

    assert reads("method:\n  preset: qom\n"), "a block that loads was refused"
    assert reads("- name: dhuhr-friday\n  at: dhuhr\n"), "a block of a list shape was refused"
    assert not reads("method:\n  preset: qom\n   isha_angle: 13.5\n"), (
        "a block whose indent moved under the key above it read as fine")
    assert not reads("method:\n  preset: qom: 15\n"), (
        "a rename that left a stray colon read as fine")


def _the_command_a_service_unit_runs(text: str):
    """What an ini-tagged fence tells a service manager to run, as argv.

    Returns the words after the `muezzin` program itself, or an empty list when the page
    shows no unit at all. Only the line beginning `ExecStart=` counts: a unit has other
    lines, and the one a person copies wrong is the one that starts the program."""

    import shlex

    for tag, block in _yaml_fences(text):
        if tag != "ini":
            continue
        for line in block.splitlines():
            if not line.strip().startswith("ExecStart="):
                continue
            argv = shlex.split(line.split("=", 1)[1])
            for index, word in enumerate(argv):
                if word.split("/")[-1].split("\\")[-1] == "muezzin":
                    return argv[index + 1:]
    return []


def test_the_unit_the_page_hands_to_systemd_starts_a_command_that_exists():
    """docs/HOW-IT-WORKS.md ends the speaker-box section with a unit file to drop into
    `/etc/systemd/system`, and a Pi that boots it runs whatever that line says, days
    after whoever wrote it stopped looking at it. The bash fences are checked against the
    parser, but this one is fenced as ini, so a flag renamed in cli.py would leave the
    unit failing at boot with a usage error in a journal nobody reads rather than on a
    screen somebody copied from.

    Read from both sources: the flags from the subparser blocks as cli.py builds them,
    and the command from the unit's own `ExecStart` line."""

    declared = _flags_the_parser_declares()
    argv = _the_command_a_service_unit_runs((REPO / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    assert argv, "no service unit is shown with an ExecStart line any more"
    command, rest = argv[0], " ".join(argv[1:])
    assert command in declared, (
        f"the unit starts `muezzin {command}`, which the parser has no block for")
    typed = set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", rest))
    assert typed, "the unit types no flags at all, so this stopped reading the line"
    stray = sorted(typed - declared[command])
    assert not stray, (
        f"the unit types {' and '.join(stray)} with `muezzin {command}`, which answers to "
        f"{', '.join(sorted(declared[command]))}: the box would fail to start after a "
        "rename, and systemd would retry it in silence")


def test_the_unit_guard_follows_a_renamed_flag():
    """The unit is not frozen: a new flag the command answers to is welcome in it, and a
    flag the command stopped answering to is not. Built from pieces so this file cannot
    match its own patterns."""

    def typed_by(unit, program="muezzin"):
        import shlex

        argv = shlex.split(unit.split("=", 1)[1])
        at = next(i for i, w in enumerate(argv) if w.endswith(program))
        return set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", " ".join(argv[at + 1:])))

    box = "box", {"--" + "name", "--" + "allow-host"}
    unit = "ExecStart=/home/pi/muezzin/.venv/bin/" + "muezzin box --name attic-pi --allow-host 192.168.0.5"
    assert typed_by(unit) == {"--name", "--allow-host"}
    assert not typed_by(unit) - box[1], "a flag the box answers to was refused"
    moved = "ExecStart=/opt/muezzin/" + "muezzin box --" + "advertise-as attic-pi"
    assert typed_by(moved) - box[1], (
        "the unit still types a flag the box stopped answering to and the guard read it "
        "as fine")
    other = "ExecStart=/opt/muezzin/" + "muezzin web" + " --name attic-pi"
    assert typed_by(other) - {"--port", "--read-only"}, (
        "a flag belonging to another command was typed into the unit unnoticed")


