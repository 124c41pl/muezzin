"""Which build this actually is.

The version number says which release. It cannot say which *try* at that release a
machine is running, and for a Windows install - set up once, on a machine nobody can walk
over to with a laptop and ask - that is the first question a bug report has to answer. So
a candidate build carries its number inside the exe and reads it back out again onto the
page's bottom line and into its own log.

The same reasoning covers the other thing a build puts on itself - the mark it wears. An
icon is a binary nobody looks at while building, and a broken one does not fail a build: it
arrives as a blank tile on somebody's Start Menu, on a machine they are not standing next
to. So the file is parsed here, and the places that ask for it are checked against it."""
from __future__ import annotations

import ast
import base64
import dataclasses
import importlib.util
import inspect
import json
import pathlib
import re
import struct
import wave
import xml.etree.ElementTree as ET

import yaml

import muezzin
from muezzin import RELEASE_FILE, favicon, hijri, media, release_version, web
from muezzin.config import AUDIO_SUFFIXES, Profile
from muezzin.page import PAGE

HERE = pathlib.Path(__file__).resolve().parents[1]
PACKAGING = HERE / "packaging" / "windows-service"
MEDIA_README = HERE / "media" / "README.md"


def _bundle(tmp_path, contents: str) -> str:
    """A unpacked-one-file-exe folder holding a stamp that says `contents`."""
    bundle = tmp_path / "unpacked"
    bundle.mkdir()
    (bundle / RELEASE_FILE).write_text(contents, encoding="utf-8")
    return str(bundle)


def test_a_build_anybody_makes_themself_says_its_plain_version(monkeypatch):
    """No stamp: a checkout, a `pip install`, the container image.

    Only the Windows build script writes one, so everywhere else the answer is the version
    number the package carries. A suffix invented out of nothing would be a worse kind of
    wrong than a number that simply leaves the try unstated."""
    monkeypatch.delattr("sys._MEIPASS", raising=False)
    assert release_version() == muezzin.__version__


def test_a_candidate_build_says_which_candidate_it_is(monkeypatch, tmp_path):
    """`0.1.6-r7` rather than `0.1.6`: the whole point of the exercise.

    Written here with a byte-order mark and a newline, because the thing that writes the
    real one is a PowerShell script and a page reading an invisible character in front of
    its version number is the kind of bug nobody notices until they are reading a log."""
    monkeypatch.setattr("sys._MEIPASS", _bundle(tmp_path, "\ufeff0.1.6-r7\n"), raising=False)
    assert release_version() == "0.1.6-r7"


def test_a_frozen_build_with_no_stamp_to_read_does_not_invent_one(monkeypatch, tmp_path):
    """The stamp lives inside the exe, so an exe whose stamp went missing on the way to a
    machine is a real possibility, and this is the answer it deserves: the version, and no
    number made up for it."""
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path / "nothing-unpacked-here"), raising=False)
    assert release_version() == muezzin.__version__


def test_an_empty_stamp_costs_the_suffix_and_nothing_else(monkeypatch, tmp_path):
    """A stamp file that a build script created and then wrote nothing into. The version
    stays; `muezzin ` on the bottom line is not an improvement on `muezzin 0.1.6`."""
    monkeypatch.setattr("sys._MEIPASS", _bundle(tmp_path, "   \n"), raising=False)
    assert release_version() == muezzin.__version__


def test_the_three_places_that_name_the_stamp_name_the_same_one():
    """A PowerShell script writes the stamp, a PyInstaller spec swallows it into the exe,
    and Python reads it back out under one filename - three places, no shared constant,
    and no build of this kind in the suite to catch it failing. So the one name is pinned
    here, along with the folder entry that keeps a candidate's number out of every build
    made after it: a committed stamp is a stamp inside everything."""
    spec = (PACKAGING / "muezzin.spec").read_text(encoding="utf-8")
    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    ignore = (HERE / ".gitignore").read_text(encoding="utf-8")
    assert RELEASE_FILE in spec, "the spec does not bundle the stamp the exe looks for"
    assert "os.path.exists(_stamp)" in spec, \
        "the spec bundles a stamp even for a build that was never given one"
    assert RELEASE_FILE in build, "build.ps1 does not write the stamp the spec looks for"
    assert f"packaging/windows-service/{RELEASE_FILE}" in ignore, \
        "a stamp left in a commit would sit inside every build made afterwards"


def test_the_setup_file_and_the_build_agree_on_which_try_they_are():
    """The name on disk, the version Programs and Features lists, and the number the page
    prints all come out of one string in the build script. They used to be written down by
    hand afterwards, which is how a machine ends up running a build whose own screen
    contradicts the file that installed it."""
    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    assert '$release = if ($RC) { "$version-r$RC" } else { $version }' in build, \
        "the candidate number is not derived from the version it belongs to"
    assert "/DVersion=$release" in build, \
        "the installer is told a different version than the build stamped itself with"
    assert "dist\\muezzin-$release-setup.exe" in build, \
        "the setup file build.ps1 points at is not the one it names the build by"


# What Windows asks for, at the sizes it asks for it: 16 in a list view, 32 in a taskbar,
# 48 on a desktop, 256 where a desktop gets scaled up. The drawing script calls this list
# SIZES; it is spelled out again here on purpose, the way the stamp's filename is, because
# a list quietly changed in one place is a build that stops answering a size it used to.
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def test_the_icon_file_is_an_icon_at_every_size_it_claims():
    """Parse the file the exe and the setup program take their picture from.

    Two mistakes happened while this was drawn, and neither one is visible in the file's
    own directory, which is what makes them worth pinning. An entry with no
    BITMAPINFOHEADER ahead of its pixels leaves the directory perfect - every offset
    tiles the file exactly, the count is right - and Windows still shows nothing, because
    it never finds a bitmap to read. And an entry that gives the height of the colour
    bitmap rather than the height of the bitmap *plus* its AND mask is a file that some
    readers accept and others refuse: System.Drawing throws on it, and the message it
    throws is "The operation completed successfully"."""
    raw = (PACKAGING / "muezzin.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", raw[:6])
    assert (reserved, kind) == (0, 1), "the file does not say it is an icon"
    assert count == len(ICO_SIZES), f"it carries {count} pictures, not the {len(ICO_SIZES)} we ask for"

    where = 6 + 16 * count
    for n in range(count):
        entry = raw[6 + 16 * n: 22 + 16 * n]
        width = entry[0] or 256          # a 256px entry writes its width as a zero byte
        assert (entry[1] or 256) == width, f"the {width}px picture is not square"
        entry_len, entry_at = struct.unpack("<II", entry[8:16])
        assert entry_at == where, f"the {width}px entry is not where the directory says it is"

        bitmap = raw[entry_at:entry_at + entry_len]
        header = struct.unpack("<IiiHHIIiiII", bitmap[:40])
        assert header[0] == 40, f"the {width}px entry has no BITMAPINFOHEADER in front of its pixels"
        assert (header[1], header[2]) == (width, width * 2), \
            f"the {width}px entry counts its height without the AND mask"
        assert (header[3], header[4], header[5]) == (1, 32, 0), \
            f"the {width}px entry is not uncompressed 32-bit colour, which is what every reader takes"
        # A 32-bit colour row is four bytes a pixel; the mask underneath it is one bit a
        # pixel, padded out to a whole number of dwords, which is the only reason the two
        # halves of one entry are not the same length.
        pixels = 4 * width * width
        stride = ((width + 31) // 32) * 4
        assert entry_len == 40 + pixels + stride * width, \
            f"the {width}px entry is {entry_len} bytes, which is not its size"
        assert bitmap[40 + pixels:] == b"\x00" * (stride * width), \
            f"the {width}px entry has an AND mask that is not empty: half the mark goes missing"
        where += entry_len

    assert where == len(raw), "bytes after the last picture: the file was written twice"


def test_the_mark_the_page_wears_is_the_mark_the_exe_wears():
    """Four surfaces show this program a person can see: the exe in a folder, the setup
    program beside it, the Start Menu entry, and the browser tab of the panel it runs.

    Three of those read the .ico out of the packaging folder. The fourth cannot - a page
    has to be handed its icon by the program that serves it - so the drawing script writes
    a second file for it, out of the same render, and this is the check that the handover
    happened: the page carries a data: URL, it decodes back to a PNG, and that PNG is the
    size the module says it is rather than a truncated paste of it."""
    found = re.search(
        r'<link rel="icon" type="image/png" href="data:image/png;base64,([^"]+)"', PAGE)
    assert found, "the page names no icon, so the tab wears whatever the browser draws"
    png = base64.b64decode(found.group(1))
    assert png == favicon.FAVICON_PNG, "the page's icon is not the bytes the module carries"
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "what the page carries is not a PNG"
    assert struct.unpack(">II", png[16:24]) == (favicon.FAVICON_SIZE,) * 2, \
        "the PNG in the page is not the square it claims to be"


def _the_drawing_script():
    """make-icon.py, loaded by path. Its name has a hyphen in it, which `import`
    cannot spell - and the hyphen is on purpose, because the hyphenated name is what
    keeps a script that draws build artifacts out of the package that ships."""
    spec = importlib.util.spec_from_file_location("make_icon", PACKAGING / "make-icon.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_pictures_are_the_ones_the_drawing_draws():
    """A file that opens by saying it is generated needs its generator re-run
    somewhere, or the sentence is a decoration.

    Both pictures this repo commits come out of packaging/windows-service/make-icon.py:
    the .ico the exe and the setup program take their mark from, and
    src/muezzin/favicon.py, which is the tab. Nothing re-runs that script - not the
    build script, not the installer, no test - so a coordinate changed in the drawing
    and committed leaves both artifacts wearing the old mark. Every check above this
    one stays green, because they look at the file's shape and at the handover from
    one file to another, and never at the pixels against the code that made them.

    Three sizes out of the seven, because 64, 128 and 256 pass through the same two
    branches of the drawing that 48 does and cost six seconds between them. The mark
    branches on detail at 48px and on the number of waves at 48 and at 24, so 16, 32
    and 48 cover every branch it has, and any coordinate moved at all shows up in at
    least one of them."""
    draw = _the_drawing_script()
    assert draw.SIZES == ICO_SIZES, "the drawing script and this file disagree about which sizes ship"

    written = (HERE / "src" / "muezzin" / "favicon.py").read_text(encoding="utf-8")
    assert written == draw.favicon_module("minaret"), \
        "the tab icon is not what the drawing renders: re-run make-icon.py --favicon"

    raw = (PACKAGING / "muezzin.ico").read_bytes()
    for n in range(struct.unpack("<HHH", raw[:6])[2]):
        entry = raw[6 + 16 * n: 22 + 16 * n]
        width = entry[0] or 256
        if width not in (16, 32, 48):
            continue
        _entry_len, entry_at = struct.unpack("<II", entry[8:16])
        block = raw[entry_at + 40: entry_at + 40 + 4 * width * width]
        assert len(block) == 4 * width * width, f"the {width}px entry is too short to hold its pixels"
        assert block == draw.render("minaret", width), \
            f"the {width}px picture in the .ico is not what the drawing renders today"


def test_the_four_places_that_want_a_picture_want_the_same_one():
    """The spec hands the .ico to PyInstaller, the setup script names it for Inno, the page
    carries it as bytes, and the Start Menu entry names the exe for its picture. Nothing in
    a build fails if one of them stops naming it: the exe comes out wearing Python's icon,
    the setup program wears Inno's default and the menu entry wears the browser's, which is
    exactly how this looked until somebody pointed at it."""
    spec = (PACKAGING / "muezzin.spec").read_text(encoding="utf-8")
    # Read as utf-8-sig so that a BOM, if some editor ever adds one, cannot become three
    # invisible characters glued onto the first directive. The committed script has no BOM
    # and Inno has not asked for one since 6.3, which is the release whose own IDE writes
    # scripts without it; the project measures against 6.7.3.
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    assert "muezzin.ico" in spec and "icon=_icon" in spec, \
        "the exe does not name the icon, so it wears the one PyInstaller drew"
    assert "os.path.dirname(os.path.abspath(SPEC))" in spec, \
        "the icon path is relative to wherever the build happened to be standing"
    assert "SetupIconFile=muezzin.ico" in setup, \
        "the setup program does not name the icon, so it wears Inno's default"
    assert setup.count(r'IconFilename: "{app}\muezzin.exe"') == 2, \
        "a Start Menu entry is not told which picture to wear, so it borrows one"


def test_the_installed_program_leaves_a_way_in_and_a_way_out():
    """An install whose only trace is a line in add or remove programs is hard to find
    again: the window the setup opens at the end closes, and the address is the only way
    back to the page. This shipped as an absence, which only showed up while looking for
    the icon on a Start Menu entry that was not there. So the entries are named here, and
    each of them names the exe for its picture - Inno turns an entry that points at an
    address into an Internet Shortcut file, which would otherwise wear the browser's."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    # Anchored to the start of the line: the word [Icons] also appears in the prose
    # above the section, where it describes what the section is for.
    found = re.search(r"(?m)^\[Icons\][ \t]*\r?\n(.*?)^\[Code\]", setup, re.DOTALL)
    assert found, "the installer makes no Start Menu entries at all"
    icons = found.group(1)

    assert r'Name: "{group}\muezzin page"' in icons, \
        "there is no entry that opens the page the installer just served"
    assert 'Filename: "http://127.0.0.1:8020/"' in icons, \
        "the entry does not name the port the page is actually served on"
    assert r'Filename: "{uninstallexe}"' in icons, \
        "nothing in the Start Menu takes the program off the machine"


def test_the_uninstaller_never_asks_the_wizard_a_question():
    """An uninstall has no wizard standing in front of it, and Inno does not treat asking as
    a harmless mistake: a call to a wizard-only function inside an uninstall callback ends
    the run where it stands. Measured on 2026-11-28 on the author's own machine, part way
    through an uninstall that had already unregistered the service, deleted the program
    folder and removed both firewall rules: `internal error: cannot call WizardSilent
    function during uninstall`, where the closing words the script had written for the
    person at the keyboard should have been. A run that had mostly succeeded was reported as
    one that had not, which is why the words that say what is left behind may only use
    vocabulary an uninstall is allowed to speak."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    # Comments carry the story of the mistake, so they are excluded: this is about calls.
    code = [line.strip() for line in setup.splitlines()
            if line.strip() and not line.strip().startswith(("//", ";"))]

    called = [line for line in code if "WizardSilent" in line]
    assert not called, f"an uninstall would die on this line: {called[0]}"
    assert any("UninstallSilent" in line for line in code), \
        "nothing asks whether the uninstall is running quietly, so it talks over a silent one"


def test_the_installer_does_not_take_the_household_back_when_it_leaves():
    """The split the whole installer rests on: the program folder is disposable, the
    household's folder is not. Inno has a rule that quietly undercuts that rule, because a
    folder named in [Dirs] comes back out of the machine at uninstall time if it happens to
    be empty then. Measured on 2026-11-28: an uninstall took a household's `out` folder with
    it while the folders that still held something survived - and whether a folder is empty
    today says nothing about whether it belongs to this program. The flag is the whole
    defence, and the section that decides what an uninstall deletes has to stay clear of the
    household by name."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    found = re.search(r"(?m)^\[Dirs\][ \t]*\r?\n(.*?)^\[Files\]", setup, re.DOTALL)
    assert found, "the installer creates no folders, so the service starts in System32"
    entries = [line.strip() for line in found.group(1).splitlines()
               if line.strip().startswith("Name:")]

    assert len(entries) == 4, \
        f"the household should get four folders that outlive the program, saw {len(entries)}"
    for entry in entries:
        assert r"{commonappdata}" in entry, \
            f"a folder inside the program folder is named where the household should be: {entry}"
        assert "uninsneveruninstall" in entry, \
            f"Inno may remove this folder the next time it is empty: {entry}"

    cut = re.search(r"(?m)^\[UninstallDelete\][ \t]*\r?\n(.*)", setup, re.DOTALL)
    assert cut, "the installer never says what an uninstall may delete"
    assert "commonappdata" not in cut.group(1), \
        "the uninstall is told to reach into the household, which is not its folder to empty"


def test_the_wrapper_logs_the_uninstaller_waits_for_follow_the_roll_policy():
    """ClearWrapperLogs waits for eighteen log names written out one per line, and it does
    that because [Code] cannot search a folder: Inno 6.7.3 has FindFirst, but none of the
    file-attribute constants its own documentation lists compile, measured here by building
    one file per name. A written-out list is a copy of a rule that lives somewhere else - the
    wrapper names its logs after its own installed file, and keeps as many rolled copies per
    stream as the service definition's roll policy says. Those two sides drift apart in
    silence: a rolled file the sweep does not wait for is left behind, the program folder
    survives the uninstall that was supposed to remove it, and the next install cannot copy
    over what the live process still had open. So the names are derived from both sides here
    and compared against the list itself."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")

    keep = re.search(r"<keepFiles>(\d+)</keepFiles>", xml)
    assert keep, "the service definition sets no roll policy, so nothing bounds the sweep"
    dest = re.search(r'DestName: "([^"]+)"', setup)
    assert dest, "the wrapper is not installed under a name of its own, so its logs have no prefix"
    stem = dest.group(1)[:-4] if dest.group(1).endswith(".exe") else dest.group(1)
    streams = ("wrapper", "out", "err")
    rolled = int(keep.group(1))
    expected = {f"{stem}.{s}.log" for s in streams}
    expected |= {f"{stem}.{s}.{n}.log" for s in streams for n in range(1, rolled + 1)}

    listed = set(re.findall(r"(?m)^\s*names\[\d+\] := '([^']+)';", setup))
    assert listed, "ClearWrapperLogs waits for no file at all, so it waits for nothing"
    assert listed == expected, (
        "the sweep and the roll policy disagree about what the wrapper leaves behind: named "
        f"only by the sweep {sorted(listed - expected)}, only by the policy "
        f"{sorted(expected - listed)}; the policy keeps {rolled} rolled copies of each stream")

    # The list is only half the promise: the sweep has to work in the program folder. The
    # same three streams now land in the household's logs folder, and a sweep that reached
    # for those would delete the daemon's own log to hand back an empty program folder.
    body = re.search(r"(?m)^function ClearWrapperLogs\(.*?^end;$", setup, re.DOTALL)
    assert body, "the sweep that empties the program folder is not in the installer"
    spoken = [line.strip() for line in body.group(0).splitlines()
              if line.strip() and not line.strip().startswith("//")]
    joined = " ".join(spoken)
    assert r"ExpandConstant('{app}')" in joined, "the sweep never says which folder it clears"
    assert "commonappdata" not in joined, \
        "the sweep reaches into the household's logs folder, which is not its folder to empty"

    # And the wildcard that stands under the list has to name the same wrapper, or it is a
    # net over some other file rather than the net under this one.
    net = re.search(r"(?m)^\[UninstallDelete\][ \t]*\r?\n(.*?)^\[Run\]", setup, re.DOTALL)
    assert net, "the installer never says what an uninstall may delete"
    wild = re.search(r'Name: "\{app\}\\([A-Za-z0-9._-]+)\*\.log\*"', net.group(1))
    assert wild, "no wildcard line stands under the list of names the sweep waits for"
    assert wild.group(1) == stem, \
        f"the net under the sweep names {wild.group(1)}*, while the wrapper's logs are {stem}.*"


WORD_NUMBERS = {"four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
                "fifteen": 15, "sixteen": 16, "eighteen": 18, "twenty": 20}


def _spelled(word: str, where: str) -> int:
    """A figure a comment or a document spells out in words, or writes as digits."""
    word = word.lower()
    if word.isdigit():
        return int(word)
    assert word in WORD_NUMBERS, (f"{where} says {word!r}, a number this test cannot read: "
                                  "count what the loop actually waits for and add the word "
                                  "here only if the loop agrees with it")
    return WORD_NUMBERS[word]


def _comments(block: str) -> str:
    """The // lines of an Inno [Code] function, joined into one run of prose."""
    return " ".join(line.split("//", 1)[1].strip() for line in block.splitlines()
                    if line.strip().startswith("//"))


def _patience_phrase(text: str, where: str):
    """`<count> tries, <gap> ms apart`, however the count happens to be written."""
    found = re.search(r"(?i)\b(\w+) tries,? (\d+) ms apart\b", text)
    assert found, (f"{where} no longer states how many tries the file sweep makes or how far "
                   "apart they are, so there is nothing left to compare against the loop")
    return _spelled(found.group(1), where), int(found.group(2))


def test_the_installer_waits_the_patience_its_own_prose_says_it_waits():
    """Uninstalling is the one operation a person watches. The installer's own comments and
    the packaging README both tell them how long the wait is, in figures, and the waiting
    lives in two loops that were written to match each other: the process sweep gives a
    well-behaved process twelve peeks 500 ms apart before it ends it, and the log sweep,
    which runs after that with only a handle in the way, sleeps 750 ms between nine tries.
    Measured from the code on 2026-12-11: twelve peeks of 500 ms is six seconds, and because
    the file sweep sleeps only while `attempt < tries`, nine tries is eight waits of 750 ms,
    which is the same six seconds - which is what the comment means by "about the same
    patience again on the files" (iss:316-319).

    Four places restate those two numbers and none of them is the loop: the comment inside
    SweepOwnProcesses (iss:221), the comment inside ClearWrapperLogs (iss:317-319), the
    sentence in the packaging README (README:216), and the line the sweep prints about
    itself ("needing N wait(s) of 750 ms", iss:397), which is what the UAT rows and the
    README's records quote. Move a loop bound and all four go on teaching a patience no
    build ships, and the person watching an uninstall screen is told nine tries while the
    installer waits four. So the budgets are computed from the loops here, the loops are
    required to still match each other, and every spoken figure has to agree with the loop
    it is speaking about."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    readme = (PACKAGING / "README.md").read_text(encoding="utf-8")

    sweep = re.search(r"(?m)^function SweepOwnProcesses\(.*?^end;$", setup, re.DOTALL)
    assert sweep, "the process sweep is not in the installer, so nothing waits for a process"
    peeked = re.search(r"for \(\$i = 0; \$i -lt (\d+); \$i\+\+\).{0,140}?Start-Sleep "
                       r"-Milliseconds (\d+)", sweep.group(0), re.DOTALL)
    assert peeked, ("the sweep's waiting is no longer a bounded set of peeks, so the patience "
                    "these documents state cannot be measured out of the code")
    peeks, step = int(peeked.group(1)), int(peeked.group(2))

    files = re.search(r"(?m)^function ClearWrapperLogs\(.*?^end;$", setup, re.DOTALL)
    assert files, "the log sweep is not in the installer"
    bounded = re.search(r"tries := (\d+);", files.group(0))
    assert bounded, "the log sweep has no try count to wait through"
    # The wait sits behind `if attempt < tries`, so the last try does not wait: the patience
    # is one shorter than the count, and a refactor that sleeps after every try changes the
    # budget while leaving the try count alone.
    slept = re.search(r"if attempt < tries then\s*\r?\n\s*Sleep\((\d+)\);", files.group(0))
    assert slept, ("the log sweep no longer waits between tries only, so its patience is not "
                   "one wait shorter than its try count and this test reads the wrong figure")
    tries, gap = int(bounded.group(1)), int(slept.group(1))

    assert peeks * step == (tries - 1) * gap, (
        f"the two sweeps no longer spend the same patience: a process gets {peeks} peeks "
        f"{step} ms apart and the files get {tries - 1} waits of {gap} ms, so the installer's "
        "own comment that one spends about the same patience as the other has come apart")

    peeks_said = re.search(r"(?i)\b(\w+) half-second peeks", _comments(sweep.group(0)))
    assert peeks_said, "the installer no longer says how many peeks a process is given"
    here = "the installer comment about the process sweep"
    assert _spelled(peeks_said.group(1), here) == peeks, (
        f"{here} calls them {peeks_said.group(1)} half-second peeks and the loop peeks "
        f"{peeks} times")
    assert step == 500, (f"the loop waits {step} ms between peeks while the comment in the "
                         "same file calls them half-second peeks")

    assert (peeks * step) % 1000 == 0, (f"the two sweeps wait {peeks * step} ms, which is not "
                                        "a whole number of seconds, and both comments state "
                                        "the wait in seconds")
    whole = peeks * step // 1000
    seconds_sites = ((_comments(sweep.group(0)), r"\b(\w+) seconds to leave on its own",
                      "the process sweep's own comment"),
                     (_comments(files.group(0)), r"about (\w+) seconds on the process",
                      "the log sweep's comment about what ran before it"))
    for text, pattern, where in seconds_sites:
        spoken = re.search(pattern, text)
        assert spoken, f"{where} no longer says how long the wait runs in seconds"
        number = _spelled(spoken.group(1), where)
        assert number == whole, (f"{where} says {spoken.group(1)} seconds while the process "
                                 f"sweep waits {peeks * step} ms")

    promised = _patience_phrase(_comments(files.group(0)),
                                "the installer comment about the log sweep")
    assert promised == (tries, gap), (
        f"the installer's comment promises {promised[0]} tries {promised[1]} ms apart and the "
        f"loop makes {tries} tries {gap} ms apart")
    told = re.findall(r"' wait\(s\) of (\d+) ms'", files.group(0))
    assert told == [str(gap)], (f"the sweep reports its waiting as {told} in the line it logs "
                                f"and waits {gap} ms; the README and the UAT rows quote that "
                                "sentence, so it has to be the number the loop uses")

    readme_count, readme_gap = _patience_phrase(readme, "the packaging README")
    assert (readme_count, readme_gap) == (tries, gap), (
        f"the packaging README tells a person watching an uninstall to expect {readme_count} "
        f"tries {readme_gap} ms apart and the installer makes {tries} tries {gap} ms apart")


def test_the_patience_guard_reads_a_figure_the_loop_does_not_wait():
    """The README's patience sentence rebuilt with a gap the loop does not use. It is built
    out of pieces because a matching sentence sitting in this file would become a fifth place
    restating the number, and the one thing this pairing has to keep is that the loops stay
    the only source of it. The try count still agrees with the loop, which is what makes the
    moved figure the part that trips."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    body = re.search(r"(?m)^function ClearWrapperLogs\(.*?^end;$", setup, re.DOTALL)
    assert body, "the log sweep is not in the installer"
    tried = re.search(r"tries := (\d+);", body.group(0))
    slept = re.search(r"if attempt < tries then\s*\r?\n\s*Sleep\((\d+)\);", body.group(0))
    assert tried and slept, "the log sweep's loop cannot be read"

    # The try count comes out of the loop itself, so this fixture never becomes a fifth
    # place restating it: only the moved figure is written by hand.
    loop_tries = int(tried.group(1))
    phrase = ("waits for the file rather than the process - " + str(loop_tries) + " tries, "
              + "400" + " ms apart")
    count, waited = _patience_phrase(phrase, "the rebuilt sentence")
    assert count == loop_tries, ("the sentence rebuilt from the loop's own try count no longer "
                                 "reads back as that count, so this fixture proves nothing")
    assert waited != int(slept.group(1)), ("the rebuilt figure now matches the loop's own "
                                           "wait, so the pairing has stopped noticing a moved "
                                           "number")


def test_the_service_definition_leaves_nothing_sitting_in_a_buffer():
    """WinSW writes the daemon's console output to log files of its own, and a forced kill is
    what stops the daemon, which is the worst combination for a buffer: CPython block-buffers
    stdout when it is pointed at a file rather than a terminal, and a killed process never
    flushes what it was holding. Measured on 2026-11-28, on a machine that had been running
    since the day before:
    `muezzin-service.out.log` held nought bytes, and everything the daemon had to say about
    itself was in the other file. So this line keeps stdout honest, and the daemon's opening
    line - the one a person is told to read, because it names which build the machine is
    running - is logged instead of printed, which is pinned where the logging lives."""
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    env = dict(re.findall(r'(?m)^\s*<env name="([A-Z_]+)" value="([^"]*)"', xml))

    assert env.get("PYTHONUNBUFFERED") == "1", \
        "a forced stop throws away whatever the daemon had not yet written out"


def test_the_installed_daemon_is_opened_at_the_ports_it_listens_on():
    """A Windows install both decides which two doors the daemon stands on and opens a
    shortcut to one of them, and until now nothing joined the two halves. The service
    definition names the ports to listen on; the code has its own idea what those ports are
    when nobody tells it; the Start Menu entry and the tick at the end of the wizard each
    dial an address written out in full. Change one number and the install stays quiet: the
    shortcut opens a door nothing is standing behind, or the daemon answers on a port the
    install stopped opening for it.

    The two firewall rules are the reason this test says what it says. The assert that used
    to sit in the buffering test claimed a mismatch there would show up "through the
    firewall", but the rules are scoped to the program - `program="{app}\\muezzin.exe"`,
    measured on the two `add rule` lines - and name no port at all, so a port moving could
    never have been caught that way. What they could pin is a port they do name someday, and
    that is what the last assert does."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    env = dict(re.findall(r'(?m)^\s*<env name="([A-Z_]+)" value="([^"]*)"', xml))
    panel, recording = env.get("MUEZZIN_WEB_PORT"), env.get("MUEZZIN_HTTP_PORT")
    assert panel and recording, "the definition stopped naming the ports to listen on"

    # What the program itself answers on when nothing tells it otherwise: the page and the
    # recordings, and the number the starter profile writes down for the recordings.
    answers = inspect.signature(web.WebPanel.__init__).parameters["port"].default
    serves = inspect.signature(media.MediaServer.__init__).parameters["port"].default
    starter = next(f.default for f in dataclasses.fields(Profile)
                   if f.name == "http_port")
    assert int(panel) == answers, (
        f"the install is told to answer on {panel}, but a daemon nobody tells "
        f"answers on {answers}")
    assert int(recording) == serves == starter, (
        f"the recordings sit on {recording} in the install, {serves} in the media server "
        f"and {starter} in the starter profile")

    dialled = {int(p) for p in re.findall(r"http://127\.0\.0\.1:(\d+)/", setup)}
    assert dialled, "the installer opens no local address for the page it just served"
    assert dialled == {int(panel)}, (
        f"the install opens {' and '.join(str(d) for d in sorted(dialled))}, while the "
        f"service it starts listens for the page on {panel}")

    rules = re.findall(r'(?m)^Filename: "netsh".*add rule.*$', setup)
    assert rules, "the installer opens nothing at all through the firewall"
    scoped = {int(p) for line in rules for p in re.findall(r"localport=(\d+)", line)}
    assert scoped <= {int(panel), int(recording)}, (
        f"a firewall rule opens {sorted(scoped - {int(panel), int(recording)})}, and the "
        f"daemon only ever stands on {panel} and {recording}")


def test_the_security_document_describes_the_rules_the_install_puts_up():
    """SECURITY.md is where a person finds out how far an install opened the house, and one
    sentence there makes three claims about machine state: that the installer puts two allow
    rules up, that the rules it names are the ones the installer created, and that each of
    them accepts the whole local subnet. Every one of those is a fact about lines in
    `muezzin-setup.iss`, and nothing had ever read the installer to check them.

    The wrong direction is the quiet one. Narrow a rule to one address, or add a third one
    for some new box, and the security document goes on explaining that the wide rules are
    the thing to change - advice about a machine that no longer exists, in the one document
    a careful reader consults before deciding they are exposed. Rename a rule and the
    document sends `netsh advfirewall firewall show rule name="muezzin panel"` at a name the
    firewall has never heard, which answers "No rules match" and tells the reader nothing."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    security = (HERE / "SECURITY.md").read_text(encoding="utf-8")

    lines = [ln for ln in setup.splitlines() if "firewall add rule" in ln]
    assert lines, "the installer no longer opens anything at all through the firewall"
    created = sorted(set(re.findall(r'add rule name=""([^"]+)""', "\n".join(lines))))
    assert created, "the installer's firewall lines no longer name the rules they create"

    promised = re.search(r"has already put (\w+) allow rules", security)
    assert promised, ("SECURITY.md no longer says how many allow rules the installer puts up, "
                      "and that sentence is how a reader knows what to go and narrow")
    counting = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
    assert promised.group(1) in counting, (
        f'SECURITY.md counts the rules as "{promised.group(1)}", which is not a number this '
        "guard can read; keep the count in a word this test can see")
    assert counting[promised.group(1)] == len(lines), (
        f"SECURITY.md tells a reader the install puts up {counting[promised.group(1)]} allow "
        f"rules, and the installer puts up {len(lines)}")

    bullet = re.search(r"(?m)^\* a firewall rule scoping.*?(?=^\*|\Z)", security, re.DOTALL)
    assert bullet, "SECURITY.md no longer carries the bullet that describes these rules"
    named = sorted(set(re.findall(r"`(muezzin [a-z]+)`", bullet.group(0))))
    assert named == created, (
        f"the security document sends a reader to {' and '.join(named)}, while the installer "
        f"creates {' and '.join(created)}")

    wide = [ln for ln in lines if "remoteip=localsubnet" in ln]
    assert len(wide) == len(lines), (
        f"the document says each of the install's {len(lines)} rules accepts the whole local "
        f"subnet and {len(lines) - len(wide)} of them no longer does, which is the sentence a "
        "reader uses to work out what is open and what to change")


def test_the_stop_helper_is_handed_only_its_own_arguments():
    """WinSW appends the `<arguments>` element to every process it launches, the stop helper
    included, and says so itself two sentences under that element: "When you use the
    `<stoparguments>`, you must use `<startarguments>` instead of `<arguments>`." Measured on
    2026-11-30 at 10:28:23 on the household machine, one plain `sc.exe stop muezzin`: the
    Application log carries the helper exactly as the wrapper built it, `taskkill.exe /IM
    muezzin.exe /T /F daemon -c <profile> --web`, `terminated with 1`, and that same line
    typed by hand answers `ERROR: Invalid argument/option - 'daemon'.` and exits 1 without
    ever looking for a process. Nothing was killed, so the wrapper waited on a daemon that
    never died: sixteen minutes on, the service still read StopPending with all three
    processes alive, the page answering HTTP 200 and the next prayer still armed. Both
    helpers this definition has ever carried, `{PID}` and `/IM`, were built that way. The
    spelling `startarguments` is not taken on the docs' word alone: the string is in the
    pinned wrapper exe, found once in UTF-16 at offset 10723074, between `stopexecutable`
    and `stoparguments`.

    Two ways this file fails quietly, both caught here. Only WinSW's XML parser ever reads
    it, and that parser says no more than "not well-formed (invalid token)" when a comment
    carries a double hyphen - which is exactly what writing down the helper's real command
    line does to it. And quoting WinSW's sentence about the elements puts both of their
    names in the prose, so an assertion about which element the daemon's command line lives
    in has to look at the elements and not the explanation."""
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")

    try:
        ET.fromstring(xml)
    except ET.ParseError as bad:
        raise AssertionError(f"WinSW could not read its own definition: {bad}") from None

    elements = re.sub(r"<!--.*?-->", "", xml, flags=re.DOTALL)

    assert re.search(r"(?m)^\s*<startarguments>\s*daemon\b", elements), \
        "the daemon's command line sits in <arguments>, which WinSW welds onto the stop helper too"
    assert not re.search(r"(?m)^\s*<arguments>", elements), \
        "an <arguments> element is a command line for every process the wrapper starts"

    stop = re.search(r"(?m)^\s*<stoparguments>([^<]*)</stoparguments>", elements)
    assert stop and "muezzin.exe" in stop.group(1), \
        "the stop helper has to name the program rather than an id: this exe is two processes"


def test_an_upgrade_writes_the_account_it_says_it_keeps():
    """WinSW 2.12 has no command that changes which account a service runs as: its own help
    lists install, uninstall, start, stop, stopwait, restart, restart!, status, test,
    testwait, version and help, and none of them is that. The config file is the only way in,
    so an upgrade that means to keep an account has to write the block it read from the
    previous install into the pristine definition it just copied over it. 0.1.6-r19 said the
    words and skipped the write. Measured on 2026-11-30, two installs ninety seconds apart:
    the first typed an account, wrote it, and the service came up as s_muezzin; the second
    left both fields empty, logged `the service in this folder runs as a named account;
    carrying it over` at 11:11:10 and `the service keeps the account the previous install
    chose` at 11:11:15, and never wrote anything. The definition on that machine afterwards
    was byte for byte the pristine one the setup ships, SHA256 D49A329E, with no
    <serviceaccount> element in it at all, and the service was back on LocalSystem. A
    sentence in the log is not a log-on account, so the block is pinned going through the
    same write the typed one goes through, and the sentence is pinned following the result of
    that write instead of running ahead of it."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    branch = re.search(r"else if CarriedAccount <> '' then\s*\r?\n\s*begin(?P<body>.*?)\r?\n\s*end",
                       setup, re.DOTALL)
    assert branch, "an upgrade no longer has a branch for the account it found on this machine"
    body = branch.group("body")

    assert "PutServiceAccount(CarriedAccount)" in body, \
        "the block read off the previous install is talked about and never written into the file"
    assert "the service keeps the account the previous install chose" in body, \
        "the sentence a tester is told to look for on this row has gone missing"
    assert "LocalSystem" in body, \
        "a carry-over that could not be written must say the service went back to the default"


def test_the_wrapper_can_write_its_own_log_files_under_any_account():
    r"""The wrapper gives the daemon two files and keeps one for itself, and where those land
    is not free of consequence. They used to sit beside the exe under Program Files, and on
    2026-11-30 a service registered as a named local account died there inside a second of
    starting, twice: `System.UnauthorizedAccessException: Access to the path
    'C:\Program Files\muezzin\muezzin-service.out.log' is denied` at 11:09:52 and the same
    for `muezzin-service.err.log` at 11:10:06, each thrown inside WinSW's
    SizeBasedRollingLogAppender, each taking the wrapper down and leaving the daemon running
    with nothing left that could stop it. The files were there from an earlier install that
    had run as LocalSystem, and `icacls` on them gives `BUILTIN\Users:(I)(RX)` - read and
    execute, no write. So the definition now points the logs at the household's own folder,
    and the installer creates that folder with write access for whoever the service turns out
    to run as, because the account that makes a folder is otherwise the only one that can
    write in it. Two things are taken from the pinned wrapper rather than from the docs: a
    logpath whose folder does not exist is created by WinSW itself, and the %VAR% spelling in
    it is expanded - both measured by running the pinned exe against a throwaway definition
    whose logpath named a folder under %TEMP% that had never existed. `<logname>` and
    `<logmode>` stay absent on purpose, because the defaults name the files after the exe and
    every UAT row cites those names by hand."""
    xml = re.sub(r"<!--.*?-->", "", (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8"),
                 flags=re.DOTALL)
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    assert re.findall(r"(?m)^\s*<logpath>([^<]*)</logpath>", xml) == [r"%ProgramData%\muezzin\logs"], \
        "the log folder is either absent, so it is the install folder again, or named twice"
    assert not re.search(r"(?m)^\s*<(logname|logmode)>", xml), \
        "the names every UAT row tells a person to open would change underneath them"

    dirs = re.search(r"(?m)^\[Dirs\][ \t]*\r?\n(.*?)^\[Files\]", setup, re.DOTALL)
    assert dirs, "the installer creates no folders at all"
    logs = [line for line in dirs.group(1).splitlines() if r"\logs" in line]
    assert len(logs) == 1, f"the log folder is named {len(logs)} times where it should be named once"
    assert "users-modify" in logs[0], \
        "the folder the service writes its logs into grants no account write access"
    assert "uninsneveruninstall" in logs[0], \
        "an uninstall would take the log history away with the program that wrote it"


def test_the_definition_still_holds_the_anchors_the_installer_splices_on():
    r"""PutServiceAccount and CarryAccountBlock get into the service definition with Pos and
    Copy, not with a parser: Pos('</service>') is where the account block is inserted, and
    Pos('<serviceaccount>') / Pos('</serviceaccount>') is the block an upgrade carries over
    from the install it is replacing. Neither call looks at whether what it found is markup
    or prose, so both are only safe while each string appears once in the file and outside
    every comment. That is not a hypothetical here: this definition spends a third of itself
    talking about elements by name inside `<!-- -->`, ten lines above the element it names,
    and it already carries `</stopexecutable>` and `<stoparguments>` in prose. A comment that
    happened to write </service> early would put the account block in the middle of a
    sentence, WinSW would register the service as LocalSystem without complaint, and the only
    thing anybody would notice is which speakers answered. The release tests read this file
    comment-first for exactly that reason, in the guard above; the installer does not."""
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    prose = re.sub(r"<!--.*?-->", "", xml, flags=re.DOTALL)

    for anchor in ("</service>", "<service>", "<serviceaccount>", "</serviceaccount>"):
        assert xml.count(anchor) == prose.count(anchor), \
            f"{anchor} is written in the definition's prose as well as its markup, and Pos "\
            f"reads prose the same way it reads markup"

    assert prose.count("</service>") == 1, \
        "the place the account block goes is not unique, so Pos may pick the wrong one"
    assert prose.count("<service>") == 1, \
        "the definition does not have exactly one service element to splice into"
    for anchor in ("<serviceaccount>", "</serviceaccount>"):
        assert prose.count(anchor) == 0, \
            f"the pristine definition already carries {anchor}, and an upgrade would then " \
            f"stack a second account block under the first"

    # The comments are the reason this is worth a test at all, so the test says so by
    # counting them: a definition with no prose would leave this whole check vacuous.
    assert xml.count("<!--") >= 5, \
        "the definition carries no prose, so nothing here is at risk and this check proves nothing"


def test_the_installer_lets_the_service_replace_its_own_profile():
    r"""An account that can write beside the profile still cannot save it, because a save moves
    a fresh copy **over** the old one and Windows asks for DELETE on the file being moved away.
    Measured on the household machine on 2026-12-01, one upgrade after row C12 typed an account
    and the next one carried it over: `PermissionError: [WinError 5] Access is denied` on
    `C:\ProgramData\muezzin\muezzin.yaml.<random>.webtmp` -> `muezzin.yaml`, seven times between
    **16:35:59** and **16:36:18** - four `POST /api/speaker/add`, three `POST /api/output/remove` -
    all raised in `save_config`. That profile had been laid down in 2026-11 by an install running
    as LocalSystem and grants everyone but its owner `BUILTIN\Users:(I)(RX)`, so on a machine
    whose service ran as `.\s_muezzin` nothing on the page could be saved: not a speaker, not a
    method, not the YAML editor, not the location's **write it**. The tester reported the buttons
    as doing nothing, which is what a refused save looks like when the only word about it is a
    sentence at the foot of a page four cards long. So the setup grants Modify on that one file
    to the Users group - as a SID, because `Users` is not called `Users` on every Windows, and
    icacls fails on a name it cannot resolve - before the account is written into the definition
    and the service is registered, and it grants without `/inheritance:r`, because the rights
    already on a household's profile are not this install's to throw away."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    grant = re.search(r"(?ms)procedure GrantProfileRights\(const profilePath: String\);.*?"
                      r"^procedure FindSources", setup)
    assert grant, "the installer no longer grants any rights on the profile"
    # Only the lines icacls and the wizard actually run: this file's prose explains
    # what a replace-away asks Windows for, and an assertion over the prose would
    # pass on a comment while the grant itself went missing.
    body = "\n".join(line for line in grant.group(0).splitlines()
                     if not line.strip().startswith("//"))
    assert "icacls" in body and '*S-1-5-32-545:M' in body, \
        "the grant is not the Users group as a SID, or is not Modify, which is what a " \
        "replace-away needs"
    assert "/inheritance" not in body, \
        "the grant would strip rights the household's file already carries"
    assert "FileExists(profilePath)" in body, \
        "a machine with no profile is icacls'd anyway, and the log says nothing useful"

    called = re.search(r"(?ms)GrantProfileRights\(profilePath\);.*?user := '';", setup)
    assert called, "no install step grants rights on the profile, so the grant never happens"
    assert "PutServiceAccount" not in called.group(0), \
        "the rights are handed out after the account is written, so the service starts " \
        "unable to save the file it was pointed at"


def test_the_installer_lets_the_service_delete_a_recording():
    r"""**Delete** beside a recording is a promise, and on the household machine it was one the
    service could not keep. Row C12's press, 16:27:09 on 2026-12-07, on a build carrying every
    other fix in this file: the button was pressed on `azan_shia_fajr.mp3`, one of the recordings
    the setup had migrated in, and `delete_recording` failed at `full.unlink()` over
    `PermissionError: [WinError 5] Access is denied`. The rights on the machine explained it end
    to end. That file - 4,782,751 B, mtime 2026-11-30 - grants everyone but its owner
    `BUILTIN\Users:(I)(RX)`, and the folder holding it grants `BUILTIN\Users` write-data,
    append-data, extended attributes and attributes, which is precisely what an upload needs and
    precisely not what a delete needs: Windows asks for DELETE on the file or FILE_DELETE_CHILD on
    the folder, and the account the service runs as held neither. The two recordings that machine
    had written itself carry `DESKTOP-AJCABAA\s_muezzin:(I)(F)` by CREATOR OWNER and deleted
    without a word, which is why this only ever bites the files an older install laid down. So the
    setup hands out `DE` - the right to take a file out, and nothing as wide as the profile's `M`,
    because a recording is never replaced through this button, only removed - as an object-and-
    container-inherited rule with `/T` so what is already in the folder gets it too, on the folder
    the **profile** says the recordings live in rather than on a folder this installer guessed at,
    added to whatever is already there and never with `/inheritance:r`."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    where = re.search(r"(?ms)^function MediaFolderOf\(const profilePath: String\): String;.*?"
                      r"^procedure GrantMediaRights", setup)
    assert where, "the installer no longer asks the profile where its recordings are"
    assert "MediaDirOf(profileStr, mediaLine)" in where.group(0), \
        "the rights are handed out on a folder this installer invented instead of the one " \
        "the household's own profile names"

    grant = re.search(r"(?ms)^procedure GrantMediaRights\(const mediaDir: String\);.*?"
                      r"^procedure GrantFolderRights", setup)
    assert grant, "the installer no longer grants any rights on the recordings"
    # Only the lines icacls and the wizard actually run: this file's prose explains
    # what a delete asks Windows for, and an assertion over the prose would pass on
    # a comment while the grant itself went missing.
    body = "\n".join(line for line in grant.group(0).splitlines()
                     if not line.strip().startswith("//"))
    assert "icacls" in body and '*S-1-5-32-545:(OI)(CI)DE' in body, \
        "the grant is not the Users group as a SID, or is not the right to remove a file " \
        "both in the folder and on the folder itself, which is all **Delete** asks for"
    assert ":M" not in body and "(F)" not in body, \
        "a delete needs the right to remove a recording, not the right to rewrite it"
    assert "/T" in body, \
        "the rule inherits onto recordings written later but never reaches the ones that " \
        "came in with the migration, which are the ones that are actually stuck"
    assert "/inheritance" not in body, \
        "the grant would strip rights the household's recordings already carry"
    assert "DirExists(mediaDir)" in body, \
        "a machine with no recordings folder is icacls'd anyway, and the log says nothing useful"

    called = re.search(r"(?ms)GrantMediaRights\(MediaFolderOf\(profilePath\)\);.*?user := '';",
                       setup)
    assert called, "no install step grants rights on the recordings, so the grant never happens"
    assert "PutServiceAccount" not in called.group(0), \
        "the rights are handed out after the account is written, so the service starts " \
        "unable to remove a recording it was pointed at"


def test_the_installer_lets_the_service_rewrite_the_rest_of_what_it_writes():
    r"""Row C12 was one button, and it was also the first time anybody had read the rights on
    every file in the household's folder instead of the one file a person was fighting with. Read
    that way, on the machine the service runs on, two more shapes came back with the recordings'
    answer, and neither of them has ever failed in front of a tester.

    `C:\ProgramData\muezzin\muezzin-tiles\12` was made on 2026-11-23 by an install whose service
    ran as LocalSystem, and `icacls` gives it and its squares `BUILTIN\Users:(I)(RX)` while the
    squares a later service wrote itself carry `s_muezzin:(I)(F)`. A square is kept by writing a
    second file and moving it over the square, and Windows asks for DELETE on the file or
    FILE_DELETE_CHILD on the folder to do that; the answer here is one line in the log, `the map
    square was not kept`, and the next look at the map reaches the internet for the same nine
    squares all over again. The page paints either way, which is the whole reason a cache that
    has stopped caching has no row in the ledger: there is nothing on the page to notice.

    `muezzin-state.json` and `muezzin-levels.json`, beside the profile, are the other shape:
    written **over themselves** rather than replaced, so the `DE` the recordings needed would not
    move a word and what is wanted is write access on the file itself. A refused write to either
    one warns and carries on - the ledger says in its own words that it goes on paying its
    promises out of memory and that only a restart would lose them - which is a fault that shows
    up a week late, at a restart, with nothing in the page to point back at.

    So the setup adds rules of the kind it already adds, folder by folder rather than as one
    sweep over the household's tree: `M` on the squares and on a file destination's outputs,
    because both get written again with new content, and `M` on each book when it is there.
    Folder by folder on purpose: the recordings next door were given `DE` and nothing wider, and
    `/T` over the whole household would hand anybody who can log in the right to rewrite them.
    The four names are read back out of the program rather than typed twice here, so a folder the
    daemon writes and a folder the installer forgot cannot drift apart unnoticed."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    scheduler = (HERE / "src" / "muezzin" / "scheduler.py").read_text(encoding="utf-8")
    web = (HERE / "src" / "muezzin" / "web.py").read_text(encoding="utf-8")
    config = (HERE / "src" / "muezzin" / "config.py").read_text(encoding="utf-8")

    def read_name(pattern: str, source: str, what: str) -> str:
        """One name, read out of the program that writes the file.

        The whole point of reading these out rather than typing them is that a rename on
        either side has to be noticed, and a `re.search` that no longer matches answers
        with None: the sentence below about a folder the installer forgot is exactly the
        wrong thing to say, and `None.group` is worse. So the read fails speaking."""
        found = re.search(pattern, source, re.DOTALL)
        assert found, \
            f"{what} is no longer named the way this test reads it, so the four names the "\
            "installer repairs are no longer checked against anything"
        return found.group(1)

    state = read_name(r'(?m)^STATE_NAME = "([^"]+)"', scheduler, "the state book")
    levels = read_name(r'(?m)^LEVELS_NAME = "([^"]+)"', scheduler, "the promise book")
    out = read_name(r'\.get\("out_dir", "([^"]+)"\)', config, "a file destination's root")

    squares = re.search(r'(?s)def _tile_dir\(self\).{0,600}?return base / "([^"]+)"', web)
    assert squares, \
        "the map squares are no longer kept in one folder named in _tile_dir, so the name "\
        "the installer repairs has to be found again there"
    tiles = squares.group(1)
    # The name is only half of it: the installer builds the path as the profile's own
    # folder plus this name, which is true because _tile_dir starts from the profile's
    # folder. A map cache that moved elsewhere would need a different path, not a
    # different right.
    assert "profile.path.parent" in squares.group(0), \
        "the squares no longer sit beside the profile, so the installer repairs a folder "\
        "the daemon stopped writing to"

    grant = re.search(r"(?ms)^procedure GrantFolderRights\(.*?^procedure TakeDownPreviousInstall",
                      setup)
    assert grant, "the installer grants rights on the profile and the recordings and nothing else"
    # Only the lines icacls and the wizard actually run: the prose in between explains what
    # an in-place write asks Windows for, and an assertion over prose passes while the
    # grant itself is missing.
    body = "\n".join(line for line in grant.group(0).splitlines()
                     if not line.strip().startswith("//"))
    assert "icacls" in body and '*S-1-5-32-545:(OI)(CI)' in body, \
        "the grant is not the household's group as a SID, or is not inherited onto the " \
        "files already in the folder"
    assert "'M'" in body and "(F)" not in body, \
        "these files are written again with new content, so the right has to be write, " \
        "and it does not have to be full control"
    assert "/T" in body, \
        "the rule would reach what gets written later and leave the squares and books that " \
        "came in with an older install exactly where they are stuck"
    assert "/inheritance" not in body, \
        "the grant would strip rights the household's files already carry"
    assert "DirExists(dir)" in body and "FileExists(path)" in body, \
        "a machine that has never drawn a map or made a promise is icacls'd anyway, and " \
        "the log has nothing useful to say about it"
    for name in (tiles, out, state, levels):
        assert f"'{name}'" in body, \
            f"the program writes {name} and the installer never names it, so its rights " \
            "are whatever the account that made it happened to give"

    called = re.search(r"(?ms)GrantHouseholdWrites\(ExtractFilePath\(profilePath\)\);"
                       r".*?user := '';", setup)
    assert called, "no install step hands these rights out, so the procedures never run"
    assert "PutServiceAccount" not in called.group(0), \
        "the rights are handed out after the account is written, so the service starts " \
        "unable to write the files it was pointed at"


def test_the_installer_reads_media_dir_the_way_the_daemon_reads_it():
    r"""The installer reads exactly one setting out of the household's profile, and it
    reads it with a scanner of its own: Inno's [Code] has no YAML parser, so MediaDirOf
    walks `media_dir:` by hand. Two parsers for one file is a drift waiting to happen, and
    it had already happened. Measured against `yaml.safe_load`, which is what the daemon
    reads the same file with at config.py:298, over thirteen spellings of this one line,
    four came out differently - and all four were the same shape: a quoted value with a
    note after it. The scanner cut the note off the end of the line first, which leaves the
    closing quote as the last character on the line with nothing after it to pair with, so
    the quote test no longer matched and both quotes stayed on the value:
    `media_dir: "media" # the library folder` answered `"media"`.

    That value is used as a folder name, and Windows has no folder named `"media"`: making
    one answers "Illegal characters in path", and `icacls` on the path MediaFolderOf builds
    from it answers "The filename, directory name, or volume label syntax is incorrect" and
    leaves at exit 123. This one setting decides which folder gets the delete right the
    page's **Delete** button depends on, and where a migration copies recordings to - the
    row C12 repair, which hands the right out on the folder the profile names rather than
    one the installer guessed at. So on a household that wrote its recordings folder as a
    quoted name with a remark beside it, that repair was silently not applied, and the only
    trace was one line about icacls leaving the recordings alone.

    A quoted value is therefore read up to its closing quote, and the note is whatever
    follows that quote - the same order that keeps `"my # library"` one folder rather than
    a folder followed by a sentence, because inside quotes a hash belongs to the name. One
    spelling the scanner still reads differently, said out loud in the .iss rather than left
    to be discovered: a Windows path in double quotes with doubled separators, where YAML
    unescapes the pair and this code does not. No profile in this project is written that
    way, and the two spellings a path is actually written with - quoted in single quotes, or
    not quoted at all - are pinned below."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    scanner = re.search(r"(?ms)^function MediaDirOf\(.*?^end;$", setup)
    assert scanner, \
        "the installer no longer reads media_dir by hand, so there is nothing left here to "\
        "compare with the parser the daemon uses"
    body = scanner.group(0)

    assert "while (p <= valueEnd) and (text[p] <> text[valueStart]) do" in body, \
        "a quoted value is read as running to the end of its line, so a note written after " \
        "the closing quote stays part of the folder's name"
    assert "(text[valueEnd] = text[valueStart]) then" not in body, \
        "the quote test has gone back to comparing the first character of the value with the " \
        "last one on the line, which is the order that leaves both quotes on the value"
    assert body.count("valueEnd := p - 2") == 1, \
        "the note cut happens in more than one place, which is two orders for the two cuts to " \
        "disagree about"
    assert body.count("valueStart := valueStart + 1") == 1, \
        "the quotes are taken off in more than one place, and one of them is going to be the " \
        "wrong one to trust"

    # The other half of the pair, pinned at the daemon's end: these are what the shipped
    # parser means by each spelling, and the installer is held to them rather than to
    # anything this test would like to believe.
    for line, want in (
        ("media_dir: media", "media"),
        ('media_dir: "media"', "media"),
        ("media_dir: 'media'", "media"),
        ("media_dir: media # the library folder", "media"),
        ('media_dir: "media" # the library folder', "media"),
        ("media_dir: 'media' # moved off the box", "media"),
        ('media_dir: "my # library"', "my # library"),
        ("media_dir: media#backup", "media#backup"),
        ("  media_dir: recordings # indented, and a note", "recordings"),
        ("# media_dir: not this one\nmedia_dir: media # this one", "media"),
    ):
        assert yaml.safe_load(line)["media_dir"] == want, \
            f"the daemon's own parser no longer reads {line!r} as {want!r}, so the installer " \
            "is being held to a meaning the program has moved"


def test_the_installer_copies_every_recording_the_library_offers():
    r"""A tick on the migration page moves the household's recordings, and which
    recordings that means is a list written out a second time in Pascal. The list
    this project asks about lives in one place - `AUDIO_SUFFIXES` at
    `src/muezzin/config.py:65`, whose comment says the media server, the upload
    box, the picker on the page and the random draws all ask it the same question
    and that "a suffix that is not in this set is not offered anywhere". A guard
    in `tests/test_web.py` already holds the page's own second copy of the list to
    it, because the web module had grown one and that is how a recording you can
    see in the library becomes one the page refuses to add. The installer was the
    third copy, and the only one nobody was watching: it named three of the eight.

    Measured with a scratch folder holding one recording of each kind, the patterns
    in `MigrateMedia` collected three of the eight and left behind every `.ogg`,
    `.oga`, `.flac`, `.aac` and `.opus`. Those are not exotic files as far as this
    build is concerned: the library lists them (`config.py:205-207`), the page's
    file picker offers them, a `random:` draw can pick one, and
    `backends._content_type` names the type a speaker is told for each of them -
    its docstring asking that it cover every suffix the panel accepts, "or a clip
    that uploads happily never plays on a speaker". Migration is also the only road
    a previous copy's recordings take into an installed service: the `[Files]`
    section lays down no media at all. So the household that had converted its
    adhan to `.ogg` once ended up with a library of two recordings where it used to
    have six, and the log gave no hint, because the line beside the copy counts
    what arrived and never mentions what stayed.

    One thing this deliberately does not hold the installer to: `CONTENT_TYPES` at
    `web.py:108`, which is smaller than the set on purpose. It answers what a
    browser can be handed for the page's own preview, and `web.py:104-108` says
    plainly that a kind missing from it is refused "with a reason in it". A
    recording the page cannot preview is still a recording the speakers can be sent,
    so the copy follows the library's list and not the preview's."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    copier = re.search(r"(?ms)procedure CopyOneExtension\(.*?^end;$", setup)
    assert copier, \
        "the copy loop is no longer its own procedure, so what it selects has moved and " \
        "this guard is reading the wrong place"
    migration = re.search(r"(?ms)procedure MigrateMedia\(.*?^end;$", setup)
    assert migration, \
        "the recordings tick no longer has a procedure of its own, so there is no list " \
        "here to compare with the one the program asks about"

    kinds = re.findall(r"CopyOneExtension\(MediaFrom, destDir, '\*\.([A-Za-z0-9]+)'",
                       migration.group(0))
    assert kinds, \
        "the recordings tick no longer selects by extension, so it is selecting by " \
        "something this file has not said out loud"
    assert len(kinds) == len({k.casefold() for k in kinds}), \
        "one kind is passed to the copy loop more than once, which is a second list " \
        "beginning beside the first"
    offered = {suffix[1:] for suffix in AUDIO_SUFFIXES}
    assert {k.casefold() for k in kinds} == offered, (
        "the installer and the library no longer agree about what a recording is; only "
        f"the installer is missing {sorted(offered - {k.casefold() for k in kinds})} and "
        f"only the library names {sorted({k.casefold() for k in kinds} - offered)}")


def test_the_media_page_names_every_kind_the_program_will_take():
    r"""`media/README.md` is the page standing in the folder a person fills, and until
    today it said "MP3, M4A, WAV, OGG and FLAC all work": five kinds, while the set this
    program asks about holds eight. The gap was not cosmetic, because the program answers
    a name it will not take by printing the whole set - the refusals at `web.py:1491`,
    `web.py:1688` and `web.py:2338` each end with `', '.join(sorted(AUDIO_SUFFIXES))`,
    eight names. So a person holding an `.opus` recording read a page listing five, put
    the file back, and never learned that naming it would have worked - while the same
    person, guessing instead, was told by the program that `.opus` is one of the eight.
    The installer had the same fault one layer down and the guard above holds it; this is
    the half that a human reads before deciding what to carry over.

    The page now writes its kinds as backticked suffixes, which is what makes the claim
    checkable in both directions: every kind the set offers has to be named, and the page
    cannot keep promising a kind the program has stopped taking. That also reserves a
    backticked word beginning with a dot in that page for exactly one purpose - saying
    what a recording may be called - which is the right use of the one document whose job
    is answering that question."""
    page = MEDIA_README.read_text(encoding="utf-8")
    named = set(re.findall(r"`(\.[a-z0-9]{2,4})`", page))
    assert named, \
        "media/README.md no longer writes its kinds as backticked suffixes, so there is " \
        "nothing here to hold against the set the program asks about"
    missing = sorted(AUDIO_SUFFIXES - named)
    extra = sorted(named - AUDIO_SUFFIXES)
    complaint = []
    if missing:
        complaint.append(f"only the program takes {' '.join(missing)}")
    if extra:
        complaint.append(f"only the page promises {' '.join(extra)}")
    assert not missing and not extra, (
        "the page standing in the media folder and the set the program lists back when it "
        "refuses a name no longer agree: " + "; ".join(complaint))


def test_the_media_page_names_the_port_the_recordings_are_served_on():
    """media/README.md:9 is the sentence a person reads while standing in the folder: "This
    directory is served over HTTP (port 8010 by default) so that Cast devices and `muezzin
    box` machines fetch the files themselves". The number is a copy of the profile's
    `http_port` fallback, and nothing read it back. The same number is pinned in the image's
    `EXPOSE`, in the compose example and in HOW-IT-WORKS, so a moved fallback left this page -
    the one in the folder itself, and the only one that explains why the folder is served at
    all - sending speakers and box machines to a port nothing listens on, with the files
    present and the daemon running.

    The number is paired, not frozen: moving the fallback and re-wording the sentence in one
    change is a decision, and the companion test below is what says so."""
    page = MEDIA_README.read_text(encoding="utf-8")
    stated = re.findall(r"served over HTTP \(port (\d+) by default\)", page)
    assert stated, (
        "media/README.md no longer says which port the folder is served on, which is the "
        "only place a person learns that the files in front of them are fetched over HTTP"
    )
    recordings = next(f.default for f in dataclasses.fields(Profile)
                      if f.name == "http_port")
    wrong = [n for n in stated if int(n) != int(recordings)]
    assert not wrong, (
        f"the page standing in the media folder names port {sorted(set(stated))}, and a "
        f"profile that never mentions `http_port:` serves the folder on {recordings}"
    )


def test_the_media_page_port_guard_follows_a_moved_fallback():
    """Nothing here insists on 8010. A sentence re-worded for a moved fallback reads as one
    thing to the guard above, and a page left on the old number does not. Built from pieces
    so this file cannot match the pattern it reads."""

    def agrees(page_port, fallback):
        hit = re.findall(r"served over HTTP \(port (\d+) by default\)",
                         f"served over HTTP (port {page_port} by default)")
        return bool(hit) and [int(n) for n in hit] == [fallback]

    assert agrees("80" + "10", 8010), "today's sentence and today's fallback were refused"
    assert not agrees("80" + "10", 8123), (
        "the folder page still naming the old port reads as current after the fallback moved")
    assert agrees("81" + "23", 8123), (
        "the sentence re-worded for the moved fallback was refused")


def test_the_two_ticks_on_the_migration_page_ask_for_what_they_are_ticked_on():
    r"""The page that offers the migration is an options page with two ticks, and
    what each tick does is decided by which box it is - not by what it says. The
    boxes are added one at a time and only when there is something to migrate, and
    the two procedures that act on them name their box by position: `Values[0]` for
    the profile, `Values[1]` for the recordings. `BuildMigrationPage` guards each
    `Add` with a condition, so the positions are only stable while two facts hold:
    the profile box is added first, and a recordings box never exists without a
    profile box beside it. The second is not luck: `FindSources` names exactly one
    recordings folder, built out of the path of a profile it actually found, and that
    is what the comment at the recordings tick leans on.

    Nothing about the boxes is matched by their words, so reordering the two `Add`
    calls, or adding a box above them, leaves a person ticking "Copy the recordings"
    and getting the profile moved while their recordings stay where they are - and
    the log for that install reads correctly either way. So the order, the count and
    the two positions are pinned here together.

    The other promise on that page is in its own caption, quoted rather than
    paraphrased: "Nothing is ever overwritten: a file already in the destination
    folder is kept." Both copies honour it the same way, by refusing to write a name
    that is already there and then asking the operating system to fail if the new
    file already exists - `CopyFile`'s third word is `FailIfNewExists`, the opposite
    sense of the older `FileCopy`'s, which is why the third argument is pinned here
    rather than the call's existence alone. Flipping it to `False` would overwrite a
    recording the household made in place of the one it came to fetch, silently, on a
    tick whose caption promises the reverse."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    page = re.search(r"(?ms)procedure BuildMigrationPage\(.*?^end;$", setup)
    assert page, "there is no migration page being built, so the ticks have no boxes"
    boxes = re.findall(r"MigrationPage\.Add\('([^']+)", page.group(0))
    assert len(boxes) == 2, \
        f"the migration page now offers {len(boxes)} box(es), and the two procedures that " \
        "act on it name them by position, 0 and 1"
    assert "profile" in boxes[0].lower(), \
        f"the box at position 0 is no longer the profile ({boxes[0]!r}), so the tick that " \
        "is named for recordings moves the household's timetable instead"
    assert "recording" in boxes[1].lower(), \
        f"the box at position 1 is no longer the recordings ({boxes[1]!r}), so the tick " \
        "named for the profile copies the household's sound instead"
    # The page's prose is Pascal, so its sentences are built out of quoted pieces
    # joined with +: the sentence both copies are written to is not one string in
    # this file, and comparing raw text against it reads a break that is not there.
    # The comments go first, because an apostrophe in a sentence written for a
    # reader would otherwise open a quote that runs into the next one.
    text = re.sub(r"(?m)//.*$", "", page.group(0))
    prose = " ".join(" ".join(re.findall(r"'([^']*)'", text)).split())
    assert "Nothing is ever overwritten" in prose, \
        "the page no longer says what it does to a file that is already there, and both " \
        "copies are written to that sentence"
    assert "a file already in the destination folder is kept" in prose, \
        "the page no longer names the one case a person would worry about, which is the " \
        "case both copy procedures handle by refusing"

    sources = re.search(r"(?ms)procedure FindSources\(.*?^end;$", setup)
    assert sources, "what counts as a previous copy is no longer decided in one place"
    fills = re.findall(r"MediaFrom := (?!'')(.+);", sources.group(0))
    assert fills == ["parent + 'media'"], \
        "a recordings folder is now looked for somewhere other than beside a profile that " \
        f"was found ({fills}), so the recordings box can exist on its own and box 1 is no " \
        "longer the one its tick reads"
    assert sources.group(0).count("parent := ConfigFrom") == 1, \
        "the recordings folder is no longer built from the profile that was found, which " \
        "is the only reason box 1 is safe to read"

    for procedure, box in (("MigrateConfig", 0), ("MigrateMedia", 1)):
        body = re.search(rf"(?ms)procedure {procedure}\(.*?^end;$", setup)
        assert body, f"{procedure} is no longer a procedure of its own"
        read = re.findall(r"MigrationPage\.Values\[(\d+)\]", body.group(0))
        assert read == [str(box)], \
            f"{procedure} reads box {read}, and box {box} is the one the page adds for " \
            f"what {procedure} copies"
    assert len(re.findall(r"MigrationPage\.Values\[", setup)) == 2, \
        "a third place now reads the migration boxes by position, and the two this file " \
        "knows about are the only ones whose meaning is pinned"

    assert re.search(r"CopyFile\(ConfigSource\(\), dest, True\)",
                     re.search(r"(?ms)procedure MigrateConfig\(.*?^end;$", setup).group(0)), \
        "the profile copy no longer refuses to replace a profile that is already there"

    # The recordings copy refuses twice, once for the first name FindFirst returns
    # and once for every name after it, and only one of the two is easy to spot.
    loop = re.search(r"(?ms)procedure CopyOneExtension\(.*?^end;$", setup).group(0)
    refusals = re.findall(r"CopyFile\(fromDir \+ '\\' \+ search\.Name, fileName, (\w+)\)", loop)
    assert refusals == ["True", "True"], \
        "one of the two recording copies no longer asks the system to fail rather than " \
        "replace, so a tick overwrites a recording the household already has"
    assert loop.count("if not FileExists(fileName) then") == 2, \
        "the copy no longer checks the destination for both the first name and the rest, " \
        "which is the half of the promise that is easiest to lose"


def test_the_installer_tells_a_profile_it_left_alone_from_a_profile_it_could_not_write():
    r"""The step that lays the files also writes a household's first profile, by
    running the program it just installed and looking at the number it answers with.
    That number means two opposite things, and only one of them was ever written
    down. `muezzin init` exits 1 when the profile is already there - the ordinary
    case, on an upgrade or on a machine that migrated one - and it also exits 1 when
    it never got as far as writing anything. Measured against this build: asked for a
    profile at `...\a-file\muezzin.yaml`, where `a-file` is a file and not a folder,
    `init` answers 1 with a `FileExistsError` traceback and leaves no profile on disk
    at all, while the ordinary case answers 1 and prints that the file exists and was
    not overwritten.

    The installer cannot tell those apart from the exit code, and it throws away the
    one thing that could: `Exec` is called with a hidden window and keeps the return
    code and nothing else, so the complaint went to a window nobody saw. What the log
    used to say in both cases was `a profile is already there; init left it alone`,
    which is the reassuring sentence - and the state it was covering up is the one the
    checklist's own C3 row names, that without a starter "the daemon exits on a
    missing profile and the service just restarts forever". A setup log that reads
    normally is the only record an install leaves, and this file writes lines for
    exactly that reason, so the case with no file on disk now has a sentence of its
    own: the exit code, the path, what it costs, and the command to run in a window to
    read what `init` actually said.

    The two sentences the checklist quotes as evidence, in rows C1, C6 and C20, are
    pinned here word for word - those rows are a record of what the shipped setup
    logged, and they stop being readable the moment the words drift. The
    `FileExists` test in front of the middle one is pinned too, because that sentence
    is only true on the far side of it."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    step = re.search(r"(?ms)procedure CurStepChanged\(.*?^end;$", setup)
    assert step, \
        "what happens after the files move is no longer one procedure, so the three " \
        "answers about a first profile are being written in more than one place"
    spine = step.group(0)

    for quoted in (
        "Log('muezzin: wrote a starter profile at ' + profilePath +",
        "Log('muezzin: a profile is already there; init left it alone')",
    ):
        assert quoted in spine, \
            f"the setup no longer logs {quoted!r} word for word, and the checklist rows " \
            "C1, C6 and C20 quote that sentence as the evidence they report on"

    left_alone = re.search(r"(?ms)else if FileExists\(profilePath\) then\s+Log\("
                           r"'muezzin: a profile is already there", spine)
    assert left_alone, \
        "the sentence about a profile being left alone is no longer reached by way of a " \
        "look at the file, so a first profile that could not be written logs exactly what " \
        "an ordinary upgrade logs"

    honest = re.search(r"(?ms)Log\('muezzin: muezzin init exited ' \+ "
                       r"IntToStr\(resultCode\)(?P<body>.*?);\n", spine)
    assert honest, \
        "a first profile that could not be written has no sentence of its own again, and " \
        "the exit code that means both things is read as the harmless one"
    says = honest.group("body")
    assert "profilePath" in says, \
        "the log line no longer names the file the household is missing, which is the " \
        "thing a person has to go and look at"
    assert "restarting" in says, \
        "the log line no longer says what a missing profile costs, and the cost is a " \
        "service that comes back every ten seconds and never speaks"
    assert "muezzin init -c " in says, \
        "the log line no longer points at the one command whose complaint is not thrown " \
        "away by a hidden window"
    assert spine.index("a profile is already there") < honest.start(), \
        "the case with a file already in place is no longer tried before the case with " \
        "nothing there, so the two sentences have changed places"


def test_the_uninstall_writes_down_everything_it_asked_for():
    r"""An uninstall leaves one record behind: the log file the person chose to hand
    it, which is why rows C11 and C16 of the checklist can be read against anything.
    Four commands run while it is happening - stop the service, unregister it, and
    close the two firewall rules - and all four used to answer a number that this
    file then threw away. They were the only four such calls in it: the same two
    wrapper calls on the upgrade path name their exit codes and say why, that "a
    failed stop shows up later as a file lock with nothing to explain it", and the
    uninstall runs them three steps before Inno deletes the folder.

    What that costs is the firewall. Asked without elevation on this machine, the
    netsh delete answered 1 and deleted nothing, which is what a refusal looks like;
    a rule left standing is an inbound allowance on the local network aimed at a
    program path that no longer exists, and none of the five closing messages says a
    word about anything except folders. The wrapper calls have a quieter version of
    the same hole: an uninstall run after somebody took the program files out by
    hand has no wrapper left to ask, and the service entry outlives that.

    The closing messages cannot take the sentence, and that is a decision rather than
    an oversight - the plain one is quoted word for word in row C11 of the checklist,
    the leftover one in the packaging README - so they are pinned here as they are,
    and the new detail goes to the log with the reading (`1060`) and the command that
    clears it. The rule names are pinned on both sides as well: the setup adds them
    in `[Run]`, where nothing it runs can be logged, and the uninstall closes them by
    name at the other end of the file, with two strings and no compiler between them."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    step = re.search(r"(?ms)procedure CurUninstallStepChanged\(.*?^end;$", setup)
    assert step, \
        "what the uninstall asks of the machine is no longer in one procedure, so the " \
        "answers this file keeps are being kept in more than one place"
    out = step.group(0)
    lines = out.splitlines()

    asked = [i for i, line in enumerate(lines) if line.strip().startswith("Exec(")]
    assert len(asked) == 4, \
        f"the uninstall now runs {len(asked)} commands instead of the four this file " \
        "accounts for, and an unaccounted one is a command nobody writes down"
    for i in asked:
        assert "IntToStr(resultCode)" in "\n".join(lines[i:i + 4]), \
            f"the command on line {i} of that procedure no longer has its answer in the " \
            "log, and the log is the only record an uninstall leaves"

    guard = re.search(r"(?ms)if not FileExists\(ServiceExe\(\)\) then\s+Log\("
                      r"(?P<body>.*?)\)\s*\n\s*else", out)
    assert guard, \
        "the uninstall no longer notices that the wrapper is gone, so a service entry " \
        "outliving the program files is silent again"
    says = guard.group("body")
    assert "1060" in says and "sc.exe delete muezzin" in says, \
        "the log says the wrapper is missing but not how to tell whether a service is " \
        "still registered, which is the half that turns a line into something to act on"

    run = re.search(r"(?ms)^\[Run\]\n.*$", setup)
    assert run, \
        "what the setup hands to the operating system is no longer a [Run] section, and " \
        "the firewall rules are opened from there and closed from here"
    opened = set(re.findall(r'add rule name=""([^"]+)""', run.group(0)))
    renamed = set(re.findall(r'delete rule name=""([^"]+)""', run.group(0)))
    closed = set(re.findall(r'delete rule name="([^"]+)"', out))
    assert opened == renamed == closed, (
        f"the rules are named {sorted(opened)} where they are opened, {sorted(renamed)} "
        f"where the setup clears them first and {sorted(closed)} where the uninstall "
        "closes them; a name that drifted leaves a rule open on the local network for a "
        "program that no longer exists")

    assert setup.count("ExplainUninstall(") == 6, \
        "the uninstall now has another closing message, or one of the five the checklist " \
        "and the packaging README quote has gone"
    for quoted in (
        "ExplainUninstall('muezzin is removed. Your profile, recordings and logs are "
        "still in '",
        "ExplainUninstall('muezzin is removed, but ' + appDir + ' is still there because "
        "it is not'",
    ):
        assert quoted in setup, \
            f"the closing message {quoted!r} no longer reads as row C11 of the checklist " \
            "and the packaging README quote it, which is why this finding went to the " \
            "log instead of to the message box"


def test_the_page_colours_every_kind_of_day_it_can_be_handed():
    r"""A day's occasions ride along as pills, and which kind of occasion it is picks
    the colour: ``mourn`` is the grey-blue of a mourning, ``celebrate`` the gold of a
    feast, ``plain`` the plain turquoise of everything else. That vocabulary lives in
    three places at once. The words are written into ``hijri.OBSERVANCES``, the page
    takes whatever kind a mark carries and puts it straight into the element's class -
    `class="mark ${esc(m.kind)}"` - and the stylesheet has one rule per word.

    Two of the three are already held. Row for row, ``test_hijri`` refuses a kind
    outside those three words, and ``test_web`` refuses one in what the panel is
    handed. Neither looks at the stylesheet, which is the only one of the three where
    a mistake is silent rather than loud: an observance added with a fourth kind, with
    both of those checks updated to let it through, draws that pill on every machine
    that ever sees the day with the bare `.mark` outline and no colour, and nothing
    fails to say so - the pill still carries a name, so it reads as the page working.
    The other direction is the same mistake arriving as furniture: a kind that stops
    appearing anywhere leaves a rule in the stylesheet that no element can match, and
    a rule nothing matches is a colour nobody can ask for and no test can reach."""
    kinds = {kind for (_, _, _, _, kind) in hijri.OBSERVANCES}
    assert kinds, \
        "no observance carries a kind at all, so there is nothing left to colour and " \
        "the pills have gone quiet rather than changed shape"

    sheet = re.search(r"<style>(.*?)</style>", PAGE, re.DOTALL)
    assert sheet, \
        "the page no longer carries its stylesheet where the page itself does, so the " \
        "colours this check is about are being written somewhere else now"
    painted = set(re.findall(r"\.mark\.([a-z]+)", sheet.group(1)))

    assert painted == kinds, (
        f"the page has a colour for {sorted(painted)} and hands out days of kinds "
        f"{sorted(kinds)}; a kind with no rule is a pill drawn without its colour, and a "
        "rule with no kind is a colour nothing can ask for")

    assert 'class="mark ${esc(m.kind)}"' in PAGE, \
        "the page no longer puts a mark's kind on the pill at all, so rules and kinds " \
        "can agree here while nothing on the page ever asks for either"


def test_the_media_page_recipe_rebuilds_the_tone_it_offers(tmp_path):
    r"""Two test tones are checked into `media/` on purpose, and the page that explains
    them carries a recipe: a dozen lines that remake `test-tone.wav`, in its own words,
    "sample for sample, with nothing installed". That is the kind of promise that rots
    quietly. A wav is a file nobody opens, so a regenerated tone, an edited recipe, or a
    Python that answers differently all leave the sentence standing while the bytes
    disagree - and this tone is the file a new install listens for first, the one the
    setup's "play this through the speaker and listen" step needs a fresh clone to have.

    So the recipe is run here and compared to the file the repository ships, byte for
    byte. The only thing changed on the way is where it writes: the page points it at the
    file it describes, and a test that overwrote a checked-in recording would be worse
    than the bug it was looking for. The header is then checked against the sentence next
    to the recipe - one second, 440 Hz, one channel, 16-bit - because the promise is only
    as good as the shape of the thing it rebuilds.

    The page also explains itself: the recipe spells `signed=` out instead of leaving it
    in position, because which form Python takes has changed once. That sentence is the
    part a future Python could quietly make untrue while every other line stayed right, so
    it is measured here rather than trusted. Measured on the Python running these tests,
    it still holds, and the page quotes the refusal as far as it goes: the real message
    goes on to add "(3 given)"."""
    page = MEDIA_README.read_text(encoding="utf-8")
    recipe = re.search(r"```python\n(?P<body>.*?)```", page, re.DOTALL)
    assert recipe, \
        "media/README.md no longer carries the recipe it offers for rebuilding its own " \
        "tone, so the file is shipped with no way to remake it"

    target = tmp_path / "tone.wav"
    code = recipe.group("body").replace('"media/test-tone.wav"', f'"{target.as_posix()}"')
    assert code != recipe.group("body"), \
        "the recipe no longer names media/test-tone.wav as what it writes, so what runs " \
        "here stopped being the instruction on the page"
    exec(compile(code, "media/README.md", "exec"), {})

    shipped = (HERE / "media" / "test-tone.wav").read_bytes()
    assert target.read_bytes() == shipped, \
        "the recipe printed on the page and the tone the repository ships are no longer " \
        "the same file, and the page promises them sample for sample"

    assert "`test-tone.wav` (one second, 440 Hz)" in page, \
        "the sentence describing the tone changed, and the header check below is written " \
        "against those words rather than against numbers of its own"
    with wave.open(str(HERE / "media" / "test-tone.wav"), "rb") as f:
        header = (f.getnframes(), f.getframerate(), f.getnchannels(), f.getsampwidth())
    assert header == (44100, 44100, 1, 2), \
        f"the tone is now {header}, which is not one second of 440 Hz in mono 16-bit " \
        "the page says it is - and a tone that is a different length changes what a " \
        "person hears when they press test"

    refused = None
    try:
        int(-1).to_bytes(2, "little", True)
    except TypeError as exc:
        refused = str(exc)
    assert refused is not None and refused.startswith(
        "to_bytes() takes at most 2 positional arguments"), \
        "the shorter to_bytes form is accepted again, or refuses with different words, " \
        "and either way the sentence explaining why the recipe spells signed= out is no " \
        "longer the reason"


def test_nothing_in_the_wizard_asks_where_the_folder_is_too_early():
    r"""`{app}` is the install folder, and in Inno it does not exist until the folder
    page has been answered. The installer's header records what that costs, learned the
    expensive way: a `[Code]` call that expands it earlier aborts the entire wizard with
    "Runtime error: Internal error: An attempt was made to expand the 'app' constant
    before it was initialized", a message that names no line of this file, and the cause
    was confirmed with a three-line installer whose only job was to ask for `{app}` in
    `InitializeWizard`. So the fault is not a wrong value or a refusal, it is a dead
    wizard with no pointer to the line that did it - the worst kind of thing to leave for
    whoever edits next, and exactly the kind a comment cannot prevent on its own.

    `InitializeWizard` is where Inno lets custom pages be built at all, so it is also
    where the temptation lives: this wizard writes a previous profile's path onto the
    welcome page, which sits *before* the folder page, and a later edit that tried to name
    the destination folder in that sentence would abort the install. One procedure saying
    the wrong thing is not the hazard, so this walks the call graph out of
    `InitializeWizard` and asks whether any procedure it can reach expands the constant -
    today the walk covers the wizard's two helpers and nothing that touches `{app}`, while
    the six procedures that do expand it are all on the far side, in `CurStepChanged`,
    `PrepareToInstall` and the uninstaller.

    The two page callbacks this wizard defines are not roots, and that is measured rather
    than assumed: every custom page here is created `after wpSelectDir`, so they only ever
    run once the folder is known. The walk and the constant are both checked against
    something first, because a guard that parsed nothing and asserted nothing would pass
    forever."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    section = re.search(r"(?ms)^\[Code\]\n(?P<body>.*?)^\[UninstallDelete\]", setup)
    assert section, \
        "the [Code] section no longer ends where this guard expects, so the procedures " \
        "below are read out of the wrong span"

    procs = {}
    for part in re.split(r"(?m)^(?=(?:function|procedure)\s)", section.group("body")):
        head = re.match(r"(?:function|procedure)\s+([A-Za-z_][A-Za-z0-9_]*)", part.strip())
        if head:
            procs[head.group(1)] = part

    def reaches(name):
        return {other for other in procs
                if other != name and re.search(rf"(?<![A-Za-z0-9_]){other}\s*\(", procs[name])}

    seen, stack = set(), ["InitializeWizard"]
    while stack:
        current = stack.pop()
        if current in seen or current not in procs:
            continue
        seen.add(current)
        stack.extend(reaches(current))

    assert {"InitializeWizard", "FindSources", "BuildMigrationPage"} <= seen, \
        "the wizard no longer calls the helpers it has, or they were renamed, and this " \
        "walk is now looking at less of the wizard than it means to"
    early = sorted(p for p in procs if "ExpandConstant('{app}" in procs[p])
    assert early, \
        "no procedure in the file expands {app} any more, which means this guard's own " \
        "notion of the fault has stopped matching the file rather than that the file is " \
        "clean"

    too_early = sorted(p for p in seen if "ExpandConstant('{app}" in procs[p])
    assert not too_early, (
        f"{too_early} expand the install folder, and the wizard reaches them from "
        "InitializeWizard, which runs before the folder page has been answered - Inno "
        "answers that with a runtime error naming no line, and the wizard never starts")


def test_the_installer_only_waits_for_a_step_inno_says_it_sends():
    r"""`PrepareToInstall` carries the most expensive lesson in this file. An earlier
    version put the upgrade's teardown in `CurStepChanged` under `ssPreInstall`, and it
    compiled: Inno Setup 6.7.3 accepts `ssPreInstall` as an identifier and never sends it,
    which a probe build proved by logging every `CurStepChanged` call on the machine -
    ordinals 1, 2 and 3 arrived, none of them `ssPreInstall`. The installer ran, the
    teardown silently did nothing, and an upgrade reached the file copy with the previous
    service still holding its executables open, which is the failure the header's first
    bullet describes. The compiler is no witness here and neither is the run: the only
    symptom is an install log that never mentions what did not happen.

    So the identifier is refused in statements. Comments may name it and must - the
    paragraph in `PrepareToInstall` is the reason anyone knows, and a guard that let that
    note be tidied away would be throwing away the evidence for its own rule. The positive
    half is pinned beside it: `ssPostInstall` has to still appear in a statement, because
    the `[Run]` section leans on it ("The service is registered and started in [Code], at
    ssPostInstall, not here") and a `CurStepChanged` that stopped acting on that step
    would take the service registration with it.

    Comments are cut at the first `//`, which is rough around a URL inside a string. The
    only tokens compared are step names, so that roughness cannot reach the answer."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    section = re.search(r"(?ms)^\[Code\]\n(?P<body>.*?)^\[UninstallDelete\]", setup)
    assert section, \
        "the [Code] section no longer ends where this guard expects, so the statements " \
        "below are read out of the wrong span"

    awaited = set()
    for line in section.group("body").splitlines():
        statement = line.split("//", 1)[0]
        awaited.update(re.findall(r"(?<![A-Za-z0-9_])ss[A-Za-z]+(?![A-Za-z0-9_])", statement))
    assert awaited == {"ssPostInstall"}, (
        f"the installer waits on {sorted(awaited)}, and only ssPostInstall is known to "
        "arrive: ssPreInstall is accepted by the compiler and never sent, which is how "
        "an upgrade once copied files under a running service")

    assert "accepts ssPreInstall as an" in setup, \
        "the paragraph explaining that ssPreInstall is accepted and never sent has gone, " \
        "and with it the only record of why that identifier is not to be used"


def test_a_retired_step_is_only_named_next_to_the_sentence_that_retires_it():
    r"""`ssPreInstall` is a constant that compiles and never arrives, and this repository
    shipped a bug because of it: the upgrade teardown hung on that step took nothing down,
    and the file copy met a running service holding two executables open. The record of how
    that was measured lives in the installer's own `PrepareToInstall` note - Inno Setup
    6.7.3 accepts the identifier, a probe build logging every `CurStepChanged` call printed
    ordinals 1, 2 and 3, none of them that step, and the shipped help names only
    `ssInstall`, `ssPostInstall` and `ssDone` as the steps that fire.

    The wrong idea about it keeps coming back, because it is the obvious idea. A comment in
    `CarryAccountBlock` said the pre-install step "is the only moment both" definitions
    exist to be told apart, which names as the design the constant that never fires; and
    the packaging page recorded a probe whose log had that step reaching, on the same page
    that later reports no log can show it. Both read as authority to a reader who did not
    run the probe, and both point at moving the teardown or the account carry back onto a
    step that does not run - the second one would leave an upgrade sliding from a named
    account to LocalSystem, which the installer's own note at :1081-1083 calls the
    difference between which speakers answer.

    So the name stays allowed wherever the retirement story travels with it: files are cut
    into blank-line-separated blocks, and a block naming the constant has to say in the
    same breath that it was never sent or never fires. That is a tripwire and not a proof
    - it cannot tell a measured probe from an invented one - and the floor below keeps the
    record itself from thinning: four blocks carried the story when this was written, two
    in the installer and two on the page, and the floor sits one short of that so a
    paragraph may be reworded or merged without tripping it."""
    read = [(PACKAGING / "muezzin-setup.iss", "utf-8-sig"), (PACKAGING / "README.md", "utf-8")]
    for rel in ("README.md", "SECURITY.md", "docs/HOW-IT-WORKS.md", "docs/UAT-CHECKLIST.md"):
        read.append((HERE / rel, "utf-8"))

    telling = 0
    for path, encoding in read:
        for block in re.split(r"\r?\n\s*\r?\n", path.read_text(encoding=encoding)):
            if "ssPreInstall" not in block:
                continue
            telling += 1
            assert re.search(r"never\s+(sent|sends|fired|fires)", block), (
                f"{path.name} names ssPreInstall with nothing saying it never arrives: "
                "6.7.3 accepts the constant and never sends it, which is exactly why the "
                "upgrade teardown and the account carry sit in PrepareToInstall, and a "
                "reader meeting the bare name will put them back where they silently did "
                "nothing")
    assert telling >= 3, (
        f"only {telling} blocks anywhere still pair the retired step with the probe that "
        "retired it: the measurement is what makes this rule knowable, and it is thinning "
        "out of the files that carry it")


def test_no_one_is_told_to_ask_the_wrapper_for_a_verb_it_does_not_have():
    r"""WinSW 2.12 takes a fixed set of commands, and every record of that set in this
    repository is prose. The x64 binary is gitignored (`*.exe`, .gitignore:59), so no test
    here can run `muezzin-service.exe --help` and read the twelve verbs off the tool the way
    they were read by hand. Four places quote what that run printed - muezzin-setup.iss:465,
    muezzin-setup.iss:1199-1201, packaging/windows-service/README.md:296-298 and this file's
    own :533 - and a fifth tells a person to type one: docs/UAT-CHECKLIST.md:125 asks for
    `muezzin-service.exe stop` and :148 for `muezzin-service.exe status`.

    A list that is copied rather than read drifts, and the drift is not harmless here. The
    setup used to call `muezzin-service.exe user <name> <password>`, and there is no such
    command; the measured note at :1198-1202 says the call would have "succeeded" as a
    process, done nothing, and left the wizard lying about the account it set. A service
    running as LocalSystem while the log names somebody else is the failure this repository
    has already paid for twice, so the four quotes are compared with each other, the verbs
    the scripts and the checklist actually use are checked against them, and the retired
    command is allowed to appear only beside the sentence that retires it.

    The comparison reads the files as they are rather than against a list copied in here:
    each is cut into blank-line-separated blocks, the installer's `//` markers are cut out so
    a list spanning three comment lines is one sentence again, and the quoted run is found by
    the words "lists ... help". The scripts are read as statements, and a checklist mention
    only counts when the word after the exe is four letters or longer, which is what keeps
    "the file named muezzin-service.exe in this folder" out of the set."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    quoted = {}
    plain = {}
    for name, path, encoding in (
        ("muezzin-setup.iss", PACKAGING / "muezzin-setup.iss", "utf-8-sig"),
        ("README.md", PACKAGING / "README.md", "utf-8"),
        ("test_release.py", pathlib.Path(__file__), "utf-8"),
    ):
        blocks = []
        for block in re.split(r"\r?\n\s*\r?\n", path.read_text(encoding=encoding)):
            lines = [ln.split("//", 1)[1] if ln.lstrip().startswith("//") else ln
                     for ln in block.splitlines()]
            blocks.append(" ".join(ln.strip() for ln in lines))
        plain[name] = blocks
        runs = set()
        for block in blocks:
            for quote in re.findall(r"lists ([a-z, !]+? help)", block):
                words = (w.strip() for w in re.split(r",|\band\b", quote) if w.strip())
                runs.add(frozenset(words))
        assert runs, (
            f"{name} no longer quotes the help output that names the wrapper's commands")
        assert len(runs) == 1, f"{name} quotes that list two ways, and one of them is wrong"
        quoted[name] = runs.pop()

    assert len({tuple(sorted(verbs)) for verbs in quoted.values()}) == 1, (
        "the four places that quote WinSW 2.12's commands have drifted apart: "
        + " / ".join(f"{n}:{len(v)}" for n, v in sorted(quoted.items()))
        + " - the tool cannot be run here to settle it, so the quotes have to agree")
    listed = quoted["muezzin-setup.iss"]
    assert len(listed) == 12, (
        f"the quoted list holds {sorted(listed)}, and twelve verbs is what the measured run "
        "printed - install, uninstall, start, stop, stopwait, restart, restart!, status, "
        "test, testwait, version and help")

    called = set(re.findall(r"Exec\(\s*ServiceExe\(\)\s*,\s*'([a-z!]+)'", setup))
    for script in ("install.ps1", "uninstall.ps1"):
        text = (PACKAGING / script).read_text(encoding="utf-8")
        called |= set(re.findall(r"\$svcExe\s+([a-z!]+)", text))
    assert called <= listed, (
        f"the scripts ask the wrapper for {sorted(called - listed)}, which its help does not "
        "list: an unknown verb still exits like a satisfied process and changes nothing, "
        "which is exactly how the retired account command hid")
    assert {"install", "start", "stop", "uninstall"} <= called, (
        "the scripts no longer install, start, stop and unregister the service through the "
        "wrapper, so the check above stopped covering the paths that matter")

    typed = set()
    for line in (HERE / "docs" / "UAT-CHECKLIST.md").read_text(encoding="utf-8").splitlines():
        typed |= set(re.findall(r"muezzin-service\.exe `?([a-z]{4,}!?)", line))
    assert typed <= listed, (
        f"the checklist tells a tester to run {sorted(typed - listed)} on the wrapper, and a "
        "row that cannot be carried out is a row that gets marked passed anyway")

    retired = 0
    for name in ("muezzin-setup.iss", "README.md"):
        for block in plain[name]:
            if "muezzin-service.exe user" in block:
                retired += 1
                assert "not a command" in block, (
                    f"{name} still names the account command the setup used to call, without "
                    "the sentence saying the wrapper has no such command - and that pair is "
                    "the only reason the next reader will not put it back")
    assert retired == 2, (
        f"the retired account command is paired with its explanation in {retired} places, and "
        "two is where it belongs: one in the installer where the call used to be, one on the "
        "page where the claim used to be, and the story has to survive in both")


def test_the_definition_this_installer_ships_names_no_account_of_its_own():
    r"""The service definition in this repository is the pristine one: the setup copies it
    over whatever is on disk and then, in `ssPostInstall`, writes an account into the copy if
    the person installing named one or a previous install had one. That order only works
    because the shipped file asks for nobody. `PutServiceAccount` at :457-499 does not remove
    an account before adding one - it finds `</service>` and inserts in front of it - so a
    definition that arrived with a `<serviceaccount>` element would end up with two, and
    which one WinSW obeyed would be a property of that parser rather than of this installer.
    The log line the setup writes on that path, "the service will run as ..." at :1234, and
    the fallback at :1248 that says it is on the Windows default, would then be describing an
    account the file did not agree with - and the installer's own comment at :1195-1196 says
    plainly that it ships a definition "which names no account and so runs as the Windows
    default".

    No test had ever opened the file to check that. The word does not appear in it at all,
    even in its comments, which matters as much as the element: a commented-out example of
    the account block is how a fixed log-on would creep back in, read as documentation and
    uncommented by whoever needed one, and the file ships to every machine. The installer's
    half of the pair is checked too, so the sentence and the file can only drift together."""
    definition = PACKAGING / "muezzin-service.xml"
    text = definition.read_text(encoding="utf-8-sig")
    root = ET.fromstring(definition.read_bytes())

    assert not [c.tag for c in root.iter() if c.tag == "serviceaccount"], (
        "the shipped definition names an account to run as: this installer only ever inserts "
        "a block in front of </service>, so the file would end up with two and the choice of "
        "which one wins would belong to WinSW rather than to whoever installed the program")
    assert "serviceaccount" not in text.lower(), (
        "the shipped definition mentions an account block even in prose: on a machine where "
        "the service runs as a named local account, an example in the file it reads is a "
        "fixed log-on one keystroke away")

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    assert "names no account" in setup, (
        "the installer no longer says the definition it ships names no account, and that "
        "sentence is the only place this fact is written down where a reader will meet it")
    write = re.search(r"function PutServiceAccount.*?\r?\nend;", setup, re.DOTALL)
    assert write and "'<serviceaccount>'" not in write.group(0), (
        "PutServiceAccount now looks for an existing account block: the insert is meant to be "
        "the only edit it makes, and the search is what CarryAccountBlock does for a "
        "different reason - if both start splicing, an upgrade can end up with two blocks in "
        "one file and no log line that says which one is live")


def test_the_setup_section_keeps_every_comment_off_its_lines():
    r"""The header of this installer ends with a note written by whoever found it the
    hard way: "The first version of this file carried a trailing comment on a [Setup] line
    and Inno read it as part of the value - 'PrivilegesRequired is invalid', at line 41,
    with nothing to say about the semicolon. Inno's own [Setup] section supports no inline
    comments at all." Unlike the other two notes in that header this one does get caught,
    eventually, by the compiler - but only on a Windows machine with Inno installed, at
    packaging time, and the message points at a directive rather than at the semicolon
    that caused it. A test can be the one that says the actual reason.

    The check is deliberately confined to `[Setup]`, and that boundary is measured rather
    than guessed. Elsewhere in this file the semicolon is not a comment at all: 21 lines in
    `[Dirs]`, `[Files]`, `[Icons]`, `[Run]` and `[UninstallDelete]` use it as Inno's
    parameter separator, which is why a blunt scan for semicolons in sections reported
    those and nothing wrong. Inside `[Setup]` the same character has no legal use, so any
    one there is the fault the note describes. Standalone comment lines are left alone in
    every section - 88 of them in this file, and they are how the reasoning survives."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    section = re.search(r"(?ms)^\[Setup\]\n(?P<body>.*?)(?=^\[[A-Za-z]+\])", setup)
    assert section, \
        "the [Setup] section no longer ends at the next section header, so this check is " \
        "reading an unknown span"

    trailing = [number for number, line in enumerate(section.group("body").splitlines(), 1)
                if ";" in line and not line.strip().startswith(";")]
    assert not trailing, (
        f"the [Setup] section carries a semicolon on line(s) {trailing} counted from its "
        "own header, and Inno reads everything after it as part of the value - the "
        "compiler will blame the directive and never mention the comment, which is the "
        "trap this file's header warns about")

    assert "supports no inline comments at all" in setup, \
        "the sentence explaining why a [Setup] line may not carry a comment has gone, and " \
        "the next editor has nothing left to learn from"


def test_the_build_page_promises_no_number_of_its_own():
    """This page has two kinds of text in it, and they fail in opposite directions.

    The Build it block shows the two commands and names the file each one makes. The
    number in that name is not the page's to hold: the paragraph two lines under the
    block says the version comes out of `pyproject.toml`, and `build.ps1` reads it from
    there. The block still read `muezzin-0.1.6-setup.exe` after the project moved to
    0.2.0, so anyone following it expected a setup file for a build that can no longer be
    made, and the same stale figure sat in the sentence about what the bottom of the panel
    prints - the one question the whole candidate machinery exists to make answerable. So
    the block says `<version>`, which is what the prose under it had been doing all along,
    and it holds no x.y.z at all: pasting today's number in would leave exactly the
    original fault, only fresher.

    "What has actually been run here" is the other kind. It records a Windows 11 pass
    against 0.1.6 and its eighth candidate - four mentions of the number, three of the
    candidate - and those have to stay as written: syncing a record to the current version
    turns a real observation into a description of a build nobody ran. Both halves are
    checked because the tempting repair for one is the fault in the other."""
    page = (PACKAGING / "README.md").read_text(encoding="utf-8")
    build = re.search(r"(?ms)^## Build it\n(.*?)^## ", page)
    record = re.search(r"(?ms)^## What has actually been run here.*?\n(.*?)^## ", page)
    assert build and record, \
        "the build page no longer has a Build it section followed by a record of what was " \
        "run, and those two sections are read differently on purpose"

    baked = re.findall(r"\b\d+\.\d+\.\d+\b", build.group(1))
    assert not baked, (
        f"the Build it block names {sorted(set(baked))} as its own, and the version is "
        "build.ps1's to read out of pyproject.toml - the block carried 0.1.6 through the "
        "bump to 0.2.0 and promised a setup file no build makes")

    version = re.search(r'^version = "([^"]+)"', (HERE / "pyproject.toml").read_text(
        encoding="utf-8"), re.MULTILINE).group(1)
    assert version not in build.group(1), \
        f"the Build it block now carries today's number ({version}), which is how it went " \
        "stale once already: write <version> and let the build name itself"

    for promise in ("muezzin-<version>-setup.exe", "muezzin-<version>-r7-setup.exe"):
        assert promise in build.group(1), \
            f"the block no longer shows what its own commands make ({promise} is gone), so " \
            "the page explains the pipeline without saying what comes out of it"
    assert "<version>-r7 · MIT" in build.group(1), \
        "the sentence about what the panel's bottom line prints has lost the string it " \
        "quotes, which is the one thing a household can be asked to read back"

    assert "0.1.6-r8" in record.group(1), \
        "the record of what was run no longer names the candidate it was run against, and " \
        "a finding with no build number attached cannot be repeated"
    assert version not in record.group(1), \
        f"the record has been synced to the current version ({version}): it says what was " \
        "observed on 0.1.6-r8, and rewriting that describes a build nobody ran"


def test_the_wrapper_the_build_fetches_is_the_one_the_page_says_was_read():
    """One third-party program, four spellings of which version of it.

    `build.ps1` fetches the service wrapper from a tagged GitHub release and calls that
    ordering deliberate in the comment above it. The packaging page states the same pin
    twice in prose - once where it says the binary downloads and stages fine, once where
    it says everything this project knows about the wrapper was established by reading
    that pinned version rather than trusting a memory. And a test in this file states what
    the wrapper can and cannot do by quoting its own help output, which is a sentence
    about one version of somebody else's program.

    Nothing joined the four. Move the tag - the obvious thing to do when the wrapper ships
    a fix - and the page goes on describing a download the build no longer makes, this
    file goes on asserting a help list nobody re-read, and the UAT row that rests on that
    help list becomes a claim about a wrapper no machine has. Carrying the number through
    all four places is what keeping it is supposed to look like, and that is what this
    asks for rather than a frozen version.

    The byte count in the page's pin sentence is deliberately left out of it: it describes
    a download this repository ignores (`*.exe` at .gitignore:59), and it was measured
    rather than assumed to be true - the copy on this machine is 18,243,033 bytes, exactly
    what the page says. A guard that reads a file only some machines have is a guard that
    goes quiet on the ones that do not."""
    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    page = (PACKAGING / "README.md").read_text(encoding="utf-8")

    urls = re.findall(r'"(https://github\.com/winsw/winsw/releases/[^"]+)"', build)
    assert urls, \
        "build.ps1 no longer fetches the wrapper from anywhere, so there is no pin to read"
    tagged = re.match(r"https://github\.com/winsw/winsw/releases/download/([^/]+)/", urls[0])
    assert tagged, (
        f"the first address build.ps1 tries is {urls[0]}, not a tagged release: fetching "
        "whatever is newest is what the comment above it rules out, because a release "
        "build that picks up a new wrapper silently is a UAT result about a program "
        "nobody tested")
    tag = tagged.group(1)

    claimed = [a or b for a, b in
               re.findall(r"pinned to (v\d[\w.]+)|the pinned (v\d[\w.]+)", page)]
    assert claimed, \
        "the packaging page no longer names the wrapper version it calls pinned, which is " \
        "the claim this pairing is about"
    stale = sorted({c for c in claimed if c != tag})
    assert not stale, (
        f"the page calls {stale} the pinned wrapper while build.ps1 fetches {tag}: that "
        "sentence describes a download the build no longer does, and the section under it "
        "says its findings came from reading that version")

    measured = set(re.findall(r"WinSW (\d+\.\d+)", pathlib.Path(__file__).read_text(
        encoding="utf-8")))
    assert measured, \
        "no sentence in this file claims anything about a wrapper version any more, and " \
        "the ones that did quoted its help output"
    unmoved = sorted({m for m in measured if not tag.lstrip("v").startswith(m)})
    assert not unmoved, (
        f"this file states what the wrapper does for {unmoved} while the build fetches "
        f"{tag}: those sentences quote one version's own help list, so a new tag has to be "
        "read before the sentence is kept")


def test_the_two_ways_onto_windows_open_and_close_the_same_two_rules():
    """Two ways put this daemon on a Windows machine: the setup program, and the script a
    person runs from the folder build.ps1 assembled. Each puts up its own pair of allow
    rules, through a different Windows API, and a third script is meant to be able to take
    either pair down. Nothing joined the three. Rename a rule on one path and the other
    path keeps the old name, and what follows is quiet: two machines running the same
    release stand behind different rules, the line SECURITY.md:100 tells a person to read
    back answers "No rules match the specified criteria", and the uninstall that comes
    later leaves an allow rule open to the whole local subnet on a machine where nobody
    wrote down that it is there.

    The three files have to agree on more than the names. The names have to add up to the
    two rules the documents describe; the rules have to stay inbound, permissive and scoped
    to the local subnet, which is what a household machine was measured printing; and both
    paths have to key the rules to the same file in the same folder. That last one is what
    makes a disagreement between the paths fatal rather than untidy, because a rule keyed
    to a path nothing installs matches nothing: it is invisible to the command that reads
    the rules back and it is not the rule the uninstall looks for. The ports the script's
    rules name come out of the code rather than out of the other script, since the setup
    program's rules name no port at all.

    One difference is recorded here rather than closed: the setup program's rules
    (muezzin-setup.iss:1500 and :1502) key on the exe and leave the port out, while
    install.ps1 (:75-84) keys on the exe and one port each. The last assert is the tripwire
    that keeps that sentence from going stale, and it asks to be rewritten along with the
    paragraph above and the sentence in docs/HOW-IT-WORKS.md if somebody closes the
    difference on a machine that can print the rule back."""
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8")
    remove = (PACKAGING / "uninstall.ps1").read_text(encoding="utf-8")
    how = (HERE / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")

    specs = dict(re.findall(r'@\{ name = "([^"]+)"; port = (\d+) \}', install))
    assert specs, "install.ps1 no longer spells out the rules it puts up"
    up = set(re.findall(r'add rule name=""([^"]+)""', setup))
    assert up, "the setup program opens nothing through the firewall"
    down = set()
    for line in remove.splitlines():
        if "-DisplayName" in line:
            down.update(re.findall(r'"([^"]+)"', line))
    assert down, "uninstall.ps1 takes no firewall rule down"

    assert set(specs) == up == down, (
        f"the paths in and out of the firewall no longer name the same pair: install.ps1 "
        f"{sorted(specs)}, the setup program {sorted(up)}, uninstall.ps1 {sorted(down)}")
    assert len(up) == 2, (
        f"{sorted(up)}: the pair is the page and the recordings, one rule each, which is "
        "what both documents describe and what both install paths promise")

    panel = inspect.signature(web.WebPanel.__init__).parameters["port"].default
    serves = inspect.signature(media.MediaServer.__init__).parameters["port"].default
    dialled = {int(p) for p in specs.values()}
    assert dialled == {int(panel), int(serves)}, (
        f"install.ps1 opens {sorted(dialled)} through the firewall, while a daemon nobody "
        f"tells stands on {panel} for the page and {serves} for the recordings")

    adds = [ln for ln in setup.splitlines() if "firewall add rule" in ln]
    assert len(adds) == 2, (
        f"{len(adds)} lines in the setup program add a firewall rule, where the documents "
        "describe two")
    widened = [ln.strip()[:70] for ln in adds
               if not all(w in ln for w in ("dir=in", "action=allow", "profile=any",
                                           "remoteip=localsubnet"))]
    assert not widened, (
        "a setup rule stopped saying it is inbound, permissive and limited to the local "
        f"subnet, which is what SECURITY.md describes and what the household machine "
        f"printed back: {widened}")

    # Written across three lines with backticks, so the statement goes back onto one line
    # before the words that scope it can be read off it.
    joined = re.sub(r"`\r?\n\s*", " ", install)
    assert "New-NetFirewallRule" in joined, "install.ps1 creates no firewall rule"
    at = joined.index("New-NetFirewallRule")
    block = joined[at:joined.index("\n", at)]
    narrowed = [w for w in ("-Direction Inbound", "-Action Allow", "-Profile Any",
                            "-RemoteAddress LocalSubnet", "-Program") if w not in block]
    assert not narrowed, (
        f"the manual install's rule stopped saying {narrowed}: the script and the setup "
        "program are one promise about how far the house is open, spelled twice")

    keyed = re.findall(r'program=""\{app\}\\([^"]+)""', setup)
    assert len(keyed) == len(adds), (
        f"{len(keyed)} of the {len(adds)} setup rules are keyed to a program path, and a "
        "rule keyed to anything else cannot be traced back to what opened it")
    into = re.search(r"DefaultDirName=\{autopf\}\\([A-Za-z0-9_-]+)", setup)
    hand_dir = re.search(r'\$installDir = Join-Path \$\{env:ProgramFiles\} "([^"]+)"',
                         install)
    hand_exe = re.findall(r'\$appExe = Join-Path \$installDir "([^"]+)"', install)
    svc_dir = re.search(r'\$svcExe = Join-Path \$\{env:ProgramFiles\} "([^\\"]+)\\', remove)
    assert into and hand_dir and hand_exe and svc_dir, (
        "one of the two install paths stopped saying which folder the exe goes in, and "
        "both firewall rules are keyed to that folder")
    assert set(keyed) == set(hand_exe) == {"muezzin.exe"}, (
        f"the setup rules key on {sorted(set(keyed))} and the script's rules on "
        f"{sorted(hand_exe)}: two spellings, one exe")
    assert into.group(1) == hand_dir.group(1) == svc_dir.group(1), (
        f"the setup program fills {into.group(1)}, install.ps1 keys its rules to "
        f"{hand_dir.group(1)} and uninstall.ps1 looks in {svc_dir.group(1)}: a rule keyed "
        "to a folder nothing installs into matches nothing and cannot be taken down")

    telling = re.search(r"The Windows installer's two rules.*?(?=^\* )", how, re.DOTALL | re.MULTILINE)
    assert telling, "HOW-IT-WORKS no longer tells a reader what the install opened"
    spelled = sorted(set(re.findall(r"`(muezzin [a-z]+)`", telling.group(0))))
    assert spelled == sorted(up), (
        f"HOW-IT-WORKS sends a reader to {' and '.join(spelled)}, while the install puts up "
        f"{' and '.join(sorted(up))} - and that paragraph is how anyone finds out which "
        "rules to look for before they change one")

    named_port = [ln.strip()[:70] for ln in adds if "localport" in ln.lower()]
    assert not named_port, (
        f"the setup program's rules name a port now ({named_port}), which closes the one "
        "difference the paragraph above records: rewrite that paragraph, this assert and "
        "the sentence in docs/HOW-IT-WORKS.md together")


def test_the_frozen_build_excludes_only_what_the_program_never_names():
    """muezzin.spec:71-75 explains why it lists exclusions at all: a build that carries
    less is a build that stopped importing something, which makes the list a claim about the
    program - "the excludes below are all modules this program never names". Nothing checks
    that claim. PyInstaller takes an exclusion at its word, so if a module the program comes
    to name is sitting on that list, the build still succeeds and the only thing that
    changes is the one-file exe failing at the moment it reaches the import - on the machine
    with the speakers attached, on the evening it is needed, while the checkout on the same
    machine runs fine.

    So the two lists get read and kept apart: the exclusions out of the spec, and every
    top-level import in every module the spec's own pathex points the build at, including
    the lazy forms that reach a module through a string. Measured before this test was
    written: the 19 modules under src plus the entry script the spec names, 42 distinct
    top-level imports between them, no overlap with the five exclusions, and nothing arriving
    through import_module or __import__ either."""
    spec = (PACKAGING / "muezzin.spec").read_text(encoding="utf-8")
    listed = re.search(r"excludes=\[([^\]]*)\]", spec)
    assert listed, "muezzin.spec excludes nothing now, which leaves the sentence above it " \
        "talking about a list that is not there"
    banned = {item.strip().strip("\"'") for item in listed.group(1).split(",")}
    banned = {name for name in banned if name}
    assert banned, f"the excludes list in muezzin.spec holds nothing: {listed.group(1)!r}"

    # ../src is where the spec tells PyInstaller the sources are, so the walk below has to
    # follow the same pointer or this guard is inspecting a folder the build never reads.
    pathex = re.search(r"pathex=\[([^\]]*)\]", spec)
    assert pathex and "src" in pathex.group(1), (
        f"muezzin.spec builds from {pathex.group(1) if pathex else 'nowhere'}, while this "
        f"test walks {HERE / 'src' / 'muezzin'}")

    entry = PACKAGING / "muezzin-service-entry.py"
    assert entry.exists(), "the entry script the spec names is not in the folder any more"

    named = {}
    for path in sorted((HERE / "src" / "muezzin").rglob("*.py")) + [entry]:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                tops = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                tops = [node.module.split(".")[0]]
            elif isinstance(node, ast.Call) and node.args and isinstance(
                    node.args[0], ast.Constant):
                func = node.func
                lazy = ((isinstance(func, ast.Attribute) and func.attr == "import_module")
                        or (isinstance(func, ast.Name) and func.id == "__import__"))
                tops = [str(node.args[0].value).split(".")[0]] if lazy else []
            else:
                tops = []
            for top in tops:
                if top:
                    named.setdefault(top, path.name)

    assert named, f"nothing under {HERE / 'src' / 'muezzin'} imports anything at all"
    met = sorted(banned & set(named))
    assert not met, (
        f"muezzin.spec excludes {met}, which "
        f"{', '.join(named[name] for name in met)} names: the frozen build drops "
        f"{'it' if len(met) == 1 else 'them'} out quietly, and the one-file exe fails at an "
        "import the checkout makes without comment")


def test_the_service_definition_names_the_one_service_everything_else_copies():
    """muezzin-service.xml is the only place the service's identity is defined: the id
    Windows files it under (:29), the program it starts (:38) and the program its stop
    helper is told to end (:172). Everything else that uses those names has them written
    out by hand, and the copies are everywhere - the installer's own uninstall log tells
    the reader to run `sc.exe query muezzin` and, if it answers anything other than 1060,
    `sc.exe delete muezzin` (:1375-1376); the packaging page says `sc qc muezzin` (:318);
    the definition's own note quotes the measured `sc.exe stop muezzin` (:149); the
    checklist names it in a dozen rows; and install.ps1 (:26-27) puts down a wrapper and a
    program whose names the definition then has to match.

    Two of those pairings carry an argument, not just a spelling. The `/IM` target and the
    `<executable>` name are one decision, argued at :140-146: the frozen app is two
    processes and `/IM muezzin.exe` takes both without needing an id substituted, which is
    why the two shapes tried before it failed on the household machine. Split the two names
    and the helper ends something else while the daemon goes on holding 8020 and 8010, the
    state that note records twice. The wrapper and its definition are one name written
    twice as well: WinSW reads the XML that carries its own name, which is why the setup
    program renames WinSW-x64.exe at :142 and says so at :138-140 instead of staging the
    name twice.

    The definition is read as XML rather than searched as text, and that is a measured
    choice: the first attempt at this scan took `<stoparguments>` as `/PID {PID} /T /F`,
    which is the retired shape the file's comment at :125-138 quotes at length. A regex
    finds the retired spelling first, because it comes earlier in the file and is longer
    than the element it replaced."""
    definition = ET.fromstring((PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8"))

    def saying(tag):
        node = definition.find(tag)
        assert node is not None and (node.text or "").strip(), \
            f"the service definition no longer says what its <{tag}> is"
        return node.text.strip()

    service = saying("id")
    daemon = saying("executable").split("\\")[-1]
    shown = saying("name")
    told_to_end = re.search(r"/IM\s+(\S+)", saying("stoparguments"))
    assert told_to_end, (
        f"the stop helper is handed {saying('stoparguments')!r}, which names no program: the "
        "note above it argues that naming one is the only shape that has ever worked here")
    assert told_to_end.group(1) == daemon, (
        f"the definition starts {daemon} and asks taskkill for {told_to_end.group(1)}, which "
        "leaves the daemon holding 8020 and 8010 with nothing left that can ask it - the "
        "state the note at muezzin-service.xml:140-146 says was measured twice")
    assert shown.startswith(service), (
        f"the display name {shown!r} no longer opens with the id, and the wrapper's own log "
        "line prints both together - quoted in the .iss at :303 and in the checklist rows "
        "that read that log back")

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8")

    hand = re.search(r'\$svcExe = Join-Path \$installDir "([^"]+)\.exe"', install)
    assert hand, "install.ps1 no longer says where it puts the service wrapper"
    hand_xml = re.findall(r'Copy-Item \(Join-Path \$here "([^"]+)\.xml"\)', install)
    assert hand_xml, "install.ps1 no longer copies a service definition beside the wrapper"
    wrong = sorted({stem for stem in hand_xml if stem != hand.group(1)})
    assert not wrong, (
        f"install.ps1 puts the wrapper down as {hand.group(1)}.exe beside {wrong}: WinSW reads "
        "the definition named after itself, so it would start a service with none")

    renamed = re.search(r'DestName: "([^"]+)\.exe"', setup)
    assert renamed, (
        "the setup program no longer renames the wrapper, which is the one place the name "
        "the whole install uses gets decided")
    packed_xml = re.findall(r'Source: "\{#StageDir\}\\([^"]+)\.xml"', setup)
    assert packed_xml, "the setup program no longer installs a service definition"
    off = sorted({stem for stem in packed_xml if stem != renamed.group(1)})
    assert not off, (
        f"the setup program renames the wrapper to {renamed.group(1)}.exe and installs "
        f"{packed_xml} as they are: {off} would be a definition no process ever reads")

    copied = re.search(r'\$appExe = Join-Path \$installDir "([^"]+)"', install)
    assert copied, "install.ps1 no longer names the program it puts down as the app"
    assert copied.group(1) == daemon, (
        f"install.ps1 copies {copied.group(1)} where the definition starts {daemon}, so the "
        "service that script registers points at a file that script never installed")
    assert daemon in re.findall(r'Source: "\{#StageDir\}\\([^"]+\.exe)"', setup), (
        f"the setup program installs no {daemon}, which is what the definition starts and "
        "what its stop helper is told to end")

    asking = re.compile(r"\bsc(?:\.exe)? (?:qc|query|stop|start|delete|failure|qfailure)"
                        r" ([A-Za-z0-9_-]+)")
    named = set()
    for rel in ("README.md", "SECURITY.md", "docs/HOW-IT-WORKS.md", "docs/UAT-CHECKLIST.md",
                "packaging/windows-service/README.md",
                "packaging/windows-service/muezzin-service.xml"):
        body = (HERE / rel).read_text(encoding="utf-8")
        named.update(asking.findall(body))
        named.update(re.findall(r"Get-Service ([A-Za-z0-9_-]+)", body))
    named.update(re.findall(r"sc\.exe (?:query|delete) ([A-Za-z0-9_-]+)", setup))
    assert named, (
        "nothing in the repository tells anyone to ask Windows about the service by name, "
        "and the installer's uninstall log still does")
    assert named == {service}, (
        f"the repository runs commands against {sorted(named)} while the definition registers "
        f"the service as {service!r}: every one of those commands would answer that nothing "
        "is installed, which is the answer the .iss treats as proof the service is gone")


def test_the_profile_the_service_reads_is_the_one_the_installer_writes():
    """The service is started with a profile path, the installer writes a profile to a
    path, and the two are written in different dialects by different people: WinSW expands
    %ProgramData% (muezzin-service.xml:39, and :50 and :71 for the folder it works and
    logs in), Inno expands {commonappdata} and spells the same folder 18 times across
    muezzin-setup.iss, and install.ps1 (:24, :32) and uninstall.ps1 (:19) reach it through
    $env:ProgramData. Measured before this test was written, all four agree: one folder
    called muezzin, one file called muezzin.yaml.

    Nothing says they have to keep agreeing, and the way this comes apart is quiet. Move
    one spelling and the service starts, finds no profile at its own path, writes a starter
    one there - which is the documented behaviour, "the service will write a starter on
    first start" - and the household's schedule stays in the folder the installer made and
    the page edits. The page would be showing one profile and the adhan would be playing
    from another, on the right machine, at times that look plausible.

    The definition's own header at :15-20 argues the split that makes this worth keeping
    honest: everything paths-related points at ProgramData and only the exe sits in the
    install folder, because "the exe is disposable and the profile is not". So the check
    that no other element in the definition points at %BASE% is the same claim, read back
    out of the file that makes it.

    The checklist and the two long documents that name the folder are deliberately left
    alone here: their rows quote what a machine printed during a run, which is the reason
    they exist, and a folder rename means re-running those rows rather than editing them."""
    xml_text = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    definition = ET.fromstring(xml_text)
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8")
    remove = (PACKAGING / "uninstall.ps1").read_text(encoding="utf-8")

    def saying(tag):
        node = definition.find(tag)
        assert node is not None and (node.text or "").strip(), \
            f"the service definition no longer says where its <{tag}> is"
        return node.text.strip()

    opened = re.search(r'-c "%ProgramData%\\([^"\\]+)\\([^"\\]+)"', saying("startarguments"))
    assert opened, (
        f"the service is started with {saying('startarguments')!r}, which names no profile "
        "under %ProgramData%: the header above says the profile never lives in the install "
        "folder, so there is nowhere else it could mean")
    folder, profile = opened.groups()

    in_front = sorted({node.tag for node in definition
                       if "%BASE%" in (node.text or "") and node.tag != "executable"})
    assert not in_front, (
        f"the definition now points {in_front} at %BASE%, the folder the exe is disposable "
        "in: the header at :15-20 says everything paths-related points at ProgramData "
        "instead, and that is the decision it calls hardest to change later")

    works = saying("workingdirectory")
    assert works == f"%ProgramData%\\{folder}", (
        f"the service works in {works!r} while the profile it reads sits in "
        f"%ProgramData%\\{folder}: the note above that element says pinning it exists so a "
        "stray relative path lands in the household's folder rather than in System32")
    logs = saying("logpath")
    assert logs == f"{works}\\logs", (
        f"the definition writes its logs to {logs!r}, which is not under the folder it runs "
        f"in ({works!r}): the move recorded at :52-70 was out of Program Files, not back "
        "towards it")

    written = sorted({found for found in re.findall(r"\{commonappdata\}\\([A-Za-z0-9_-]+)", setup)})
    assert written, "the setup program no longer builds a folder under common app data"
    assert written == [folder], (
        f"the setup program fills {written} under ProgramData while the service reads its "
        f"profile from {folder}: it would start, find nothing there and write a starter "
        "profile of its own, two doors away from the one the page edits")
    named = re.findall(r"\{commonappdata\}\\" + re.escape(folder) + r"\\([A-Za-z0-9_.-]+\.yaml)",
                       setup)
    assert named, (
        f"the setup program makes {folder} but never names a profile inside it, while the "
        f"service starts with {profile!r} in that folder")
    assert set(named) == {profile}, (
        f"the setup program writes {sorted(set(named))} into the folder the service reads "
        f"{profile} from: a profile that is created by one program and read by another is "
        "one profile, by name")

    hand = re.search(r'\$data = Join-Path \$env:ProgramData "([^"]+)"', install)
    hand_profile = re.search(r'\$configPath = Join-Path \$data "([^"]+)"', install)
    assert hand and hand_profile, (
        "install.ps1 no longer says where the folder and the profile are, and it is the "
        "route the packaging page keeps so that the four moving parts stay visible")
    assert (hand.group(1), hand_profile.group(1)) == (folder, profile), (
        f"install.ps1 puts the profile at {hand.group(1)}\\{hand_profile.group(1)} where the "
        f"service reads {folder}\\{profile}: that script's own service starts by asking for "
        "a file that script never put anywhere")

    kept = re.search(r"\$env:ProgramData\\([A-Za-z0-9_-]+)", remove)
    assert kept, (
        "uninstall.ps1 no longer tells the reader which folder survives, and its whole "
        "opening comment is a promise about that folder")
    assert kept.group(1) == folder, (
        f"uninstall.ps1 promises {kept.group(1)} survives the uninstall while everything "
        f"above lives in {folder}: it would leave the promise about a folder nothing wrote "
        "and take the one the household actually has")


HOUSEHOLD_FOLDER = re.compile(r"(?i)(?:%ProgramData%|C:\\+ProgramData|\$env:ProgramData)"
                             r"[\\/]+([A-Za-z0-9_-]+)")


def _household_names(page: str, folder: str):
    """Every folder a packaging page says a person's files live in, and whether the
    installer actually fills that one. The page is read, not the machine: everything here
    is written down by whoever assembled the build."""
    return [(page.count("\n", 0, m.start()) + 1, m.group(1))
            for m in HOUSEHOLD_FOLDER.finditer(page) if m.group(1) != folder]


def test_the_packaging_page_names_the_folder_the_installer_fills():
    r"""The packaging page tells a person two things about the folder under ProgramData:
    what an install left in it (README:99, right after the run that installed it), and
    which folder to delete once they are sure nothing in it is theirs (README:243-249,
    quoting the `usDone` message the setup prints - muezzin-setup.iss:1460-1461 builds that
    sentence out of `ExpandConstant('{commonappdata}\muezzin')`, which is why the quote on
    the page reads `C:\ProgramData\muezzin` rather than in the installer's own dialect).

    Measured on 2026-12-11, the two page spellings and the four places in the code agree on
    one folder called `muezzin`, and the four places in the code are pinned to each other by
    the test above. The page is the only one of the six that nothing reads back: a folder
    renamed in the installer leaves the page pointing a person at a folder that was never
    made, and the sentence that does it is in the uninstall section, which is exactly where
    somebody looks when they want their files back.

    So the folder is taken out of the shipped definition rather than written in here, and
    every folder the page names under ProgramData has to be that one. The checklist rows and
    the two long documents are left alone on purpose, for the reason the test above gives:
    those quote what a machine printed during a run, and this page's two sentences are what
    the installer does, which changes when the installer changes."""
    definition = ET.fromstring((PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8"))
    opening = re.compile(r'-c "%ProgramData%\\([^"\\]+)\\')
    started = opening.search(definition.findtext("startarguments"))
    assert started, "the definition no longer names a household folder in its start arguments"
    folder = started.group(1)

    page = (PACKAGING / "README.md").read_text(encoding="utf-8")
    named = HOUSEHOLD_FOLDER.findall(page)
    assert len(named) >= 2, (
        f"the packaging page names the household folder {len(named)} time(s), and its two "
        "sentences about what an install leaves and what to delete are the reason this "
        "comparison exists")
    wrong = _household_names(page, folder)
    assert not wrong, (
        f"the packaging page names {wrong} under ProgramData while the service definition "
        f"opens its profile from {folder}\\muezzin.yaml and the setup fills {folder}: a "
        "person following the page would search a folder nothing wrote, and the folder they "
        "were warned about would be the one still holding their profile")


def test_the_folder_the_packaging_page_promises_moves_with_the_installer():
    """Rebuilt from pieces so this file's own prose cannot be read as the page's: the
    uninstall sentence, with the folder the installer puts in it.

    A page that says `muezzin` while the definition opens `azansp` is refused, because that
    is the rename nobody carried through. And the same page rewritten to `azansp` is
    accepted against that definition, which is what makes this a pairing rather than a rule
    about the word muezzin: renaming the folder is allowed, silently is not."""
    bs = chr(92)
    page = ("None of that is muezzin, and none of it is your profile, which is in C:" + bs
            + "ProgramData" + bs + "muezzin. Look inside, and delete the folder once you are "
            "sure nothing in it is yours.")
    assert not _household_names(page, "muezzin"), "the page as shipped was refused"
    moved = _household_names(page, "azansp")
    assert moved and moved[0][1] == "muezzin", (
        f"a page still promising muezzin was accepted for a definition that opens azansp: "
        f"{moved}")
    carried = page.replace("ProgramData" + bs + "muezzin", "ProgramData" + bs + "azansp")
    assert not _household_names(carried, "azansp"), (
        "the page carried through to the renamed folder was still refused")


def test_the_install_script_tells_you_where_the_logs_landed():
    r"""`install.ps1` ends by telling a person what to dial and where to look if the page
    never answers, and the second half of that sentence used to read "the log lives in this
    folder (out.log / err.log)". Both halves of that were wrong in the same direction: the
    script is run from the assembled build folder, which its own header at :1-2 says is the
    one `build.ps1` printed and which is neither folder the service ever wrote a log into, and
    the shipped definition has sent its logs elsewhere since the move recorded at
    muezzin-service.xml:52-70 - `<logpath>` at :71 names one folder, and the UAT preamble at
    docs/UAT-CHECKLIST.md:137-140 says the wrapper file and "the two log files beside it" are
    in `%ProgramData%\muezzin\logs` from `r20` on. The installer agrees in two places,
    muezzin-setup.iss:296 and :1474. A tester who believed the old sentence would open the
    program folder, the one the uninstall sweep has already emptied by design - the guard at
    :357-367 exists precisely so that sweep does not reach into the logs folder - and find
    nothing there, on a build whose daemon had been writing for weeks a few directories away.

    So the folder in that sentence is compared with the folder in the definition rather than
    with a string copied in here: the script builds the household folder at :24 and is
    required to compose the log folder out of it, which is what keeps the sentence honest if
    someone renames the folder, and the three stream names it offers have to be the three the
    uninstall sweep waits for. The old wording is not merely banned as a phrase; the sentence
    may not point at the install folder either, because that is the specific wrong answer this
    one was."""
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8")
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8-sig")
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")

    logpath = re.search(r"(?m)^\s*<logpath>([^<]*)</logpath>$", xml)
    assert logpath, "the shipped definition no longer names one folder for its logs"
    folder = logpath.group(1).strip()
    assert folder.upper().startswith("%PROGRAMDATA%\\"), (
        f"the definition sends its logs to {folder!r}, outside the household folder, while "
        "the installer and the checklist both describe them as sitting under it")
    under_programdata = folder[len("%ProgramData%\\"):].lower()

    made = re.search(r'\$data\s*=\s*Join-Path\s+\$env:ProgramData\s+"([^"]+)"', install)
    composed = re.search(r"\$\(Join-Path\s+\$data\s+'([^']+)'\)", install)
    assert made and composed, (
        "install.ps1 no longer builds the log folder out of the household folder it already "
        f"made - the definition names {folder!r}, and a sentence that spells a path out by "
        "hand is a sentence that cannot follow a rename")
    assert (made.group(1) + "\\" + composed.group(1)).lower() == under_programdata, (
        f"install.ps1 sends a reader to {made.group(1)}\\{composed.group(1)} while the "
        f"definition writes its logs to {folder}: the one line a stuck install is told to "
        "read would name a folder nothing has ever written in")

    spoken = [line for line in install.splitlines()
              if "Write-Host" in line and "log" in line.lower()]
    assert spoken, "install.ps1 no longer tells the person installing where to look for logs"
    said = " ".join(spoken)
    pointing_away = "this folder" in said or "$installDir" in said or "Program Files" in said
    assert not pointing_away, (
        "install.ps1 points at the folder it runs from or the folder the exe lives in: the "
        "logs have been out of both since the definition grew a logpath, and the program "
        "folder is the one the uninstall sweep clears on purpose")

    names_line = r"(?m)^\s*names\[\d+\] := '[A-Za-z0-9_-]+\.([a-z]+)\.log';"
    streams = set(re.findall(names_line, setup))
    assert streams, "the installer no longer names the streams it waits for by name"
    missing = {s + ".log" for s in streams} - set(re.findall(r"([a-z]+\.log)", said))
    assert not missing, (
        f"the sweep waits for {sorted(streams)} streams and the sentence offers everything "
        f"except {sorted(missing)}: the one a service that never started usually needs is the "
        "wrapper log, which is the file that records that WinSW could not launch the daemon")


def test_the_shipped_commands_leave_the_panel_port_to_the_environment():
    """Three files argue the same rule about the port the page answers on, in three shapes:
    the Dockerfile at :62-66, docker-compose.yml at :34-40 and the service definition at
    :73-76. A number written into the command outranks a variable, so every command this
    repository ships carries a bare --web and the number lives in MUEZZIN_WEB_PORT.
    Measured: the image's CMD is ["daemon", "-c", "/app/config/muezzin.yaml", "--web"] at
    Dockerfile:67, the <startarguments> ends in a bare --web while :77 sets
    MUEZZIN_WEB_PORT, and docker-compose.yml carries no command of its own.

    What makes the bare spelling load-bearing is the parser, and that half is already
    pinned: cli.py:960 gives --web a const that reads the environment, and
    tests/test_cli.py:357 proves a number typed out loud beats the variable. Neither one
    looks at the two commands that decide this on other people's machines. Pin a number in
    one of them and nothing complains: the container comes up, the page answers, and the
    commented port lines at docker-compose.yml:41-42 - the documented way to run a second
    muezzin beside the first - become a knob that turns and changes nothing. Dropping
    --web is the same mistake from the other side: the flag decides whether there is a page
    at all, so an installed daemon without it serves nothing while the wizard's last tick
    still dials the address it would be on.

    Saying the number out loud stays legal wherever a person is typing it themselves, which
    is what README.md:413 documents with `--web 8080` on the daemon. So this reads only the
    files that decide the port for someone who never sees the command line."""
    started = ET.fromstring((PACKAGING / "muezzin-service.xml").read_text(
        encoding="utf-8")).find("startarguments")
    assert started is not None and (started.text or "").strip(), \
        "the service definition no longer says what it runs"
    asked = started.text.split()
    assert "--web" in asked, (
        f"the installed daemon starts with {started.text.strip()!r}, which opens no page at "
        "all: the flag decides whether there is one, and the install still ends by dialling "
        "the address the page would have been on")
    following = asked[asked.index("--web") + 1:]
    assert not (following and following[0].isdigit()), (
        f"the definition pins the page to {following[0]} inside the command, and a port said "
        "there outranks MUEZZIN_WEB_PORT (cli.py:960), which is the line another test in "
        "this file insists the definition sets")

    image = (HERE / "Dockerfile").read_text(encoding="utf-8")
    launched = re.search(r"(?m)^CMD (\[.*\])$", image)
    assert launched, "the image no longer says what it runs when it is started without one"
    asked = json.loads(launched.group(1))
    assert "--web" in asked, (
        f"the published image runs {asked}, which serves no page: docker-compose.yml:4 opens "
        "with 'then open http://<this machine>:8020', and nothing would be listening")
    following = asked[asked.index("--web") + 1:]
    assert not (following and following[0].isdigit()), (
        f"the image pins the page to {following[0]}, and a port in the command outranks the "
        "variable: the commented MUEZZIN_WEB_PORT at docker-compose.yml:41 is the only knob "
        "left to someone who already has a muezzin on that port, and it would stop working")

    compose = (HERE / "docker-compose.yml").read_text(encoding="utf-8")
    pinned = [line.strip() for line in compose.splitlines()
              if not line.lstrip().startswith("#") and re.search(r'"--web",\s*"\d', line)]
    assert not pinned, (
        f"docker-compose.yml now pins the page in its own command ({pinned[0]}): the "
        "Dockerfile's own note at :62-66 says a port pinned in the image leaves nothing for "
        "the variable to change, and the same holds one file later")


def test_the_restart_ladder_a_tester_is_told_to_expect_is_the_one_registered():
    """What happens when the daemon dies is written once, in the service definition:
    <resetfailure>1 hour</resetfailure> and two <onfailure action="restart"> steps, measured
    at 10 seconds and 60. Five other places repeat those numbers in their own words, and
    none of them is generated from the definition: the definition's own comment at :108-109
    ("the 60-second back-off is the one written twice in effect"), the packaging page at
    :88-89 ("restart at 10 seconds, restart at 60") and at :290, which quotes the 10-second
    element verbatim as the spelling the pinned wrapper reads, and the story the packaging
    page tells at :103 and the setup program repeats in its own log at :1252 - the install
    that started the service a second before it wrote the profile, which the ten-second step
    papered over - and docs/UAT-CHECKLIST.md:121, whose row C13 tells a tester to kill the
    process and expect the service back "within about ten seconds".

    The last of those is the reason this is worth a test rather than a comment. C13 is the
    row that decides whether a machine is safe to hand to a household, and its pass
    condition is a window measured against a number that lives in another file. Move the
    first step and the row keeps demanding ten seconds while the install waits a minute, or
    passes a build whose crash loop nobody would ever notice. Move the last step and the
    definition's own comment describes a back-off that is no longer the one Windows repeats
    on the third crash and every crash after it, which is exactly the crash-loop case the
    comment at :99-101 exists for.

    The action is checked too, because "comes back when it dies" is the sentence the
    packaging page at :292 names as the thing a wrong spelling silently loses: an
    <onfailure> that does not restart is a definition that still parses and still boots and
    never comes back."""
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    definition = ET.fromstring(xml)
    readme = (PACKAGING / "README.md").read_text(encoding="utf-8")
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    uat = (HERE / "docs" / "UAT-CHECKLIST.md").read_text(encoding="utf-8")

    units = {"sec": 1, "secs": 1, "second": 1, "seconds": 1, "min": 60, "mins": 60,
             "minute": 60, "minutes": 60, "hour": 3600, "hours": 3600}
    spelled_out = {5: "five", 10: "ten", 15: "fifteen", 20: "twenty", 30: "thirty",
                   60: "sixty", 90: "ninety"}

    steps = definition.findall("onfailure")
    assert steps, (
        "the definition no longer says what happens when the daemon dies, and the row a "
        "tester works from promises the service comes back by itself")
    ladder = []
    for step in steps:
        assert step.get("action") == "restart", (
            f"a failure action reads {step.get('action')!r}, and the packaging page at :292 "
            "names 'comes back when it dies' as the thing a wrong spelling here loses "
            "silently")
        words = (step.get("delay") or "").split()
        assert len(words) == 2 and words[1] in units, (
            f"the delay {step.get('delay')!r} is spelled in a way this test cannot count, "
            "while five other files quote that same number in prose")
        ladder.append(int(words[0]) * units[words[1]])
    assert ladder == sorted(ladder), (
        f"the ladder is {ladder}, which stops backing off at some point, and the note above "
        "it says the point of two steps is to back off rather than spam the event log")

    own_words = re.findall(r"the (\d+)-second back-off", xml)
    assert own_words == [str(ladder[-1])], (
        f"the definition says {own_words} is the back-off Windows repeats beyond the listed "
        f"steps, while the last step it registers is {ladder[-1]} seconds away: the repeated "
        "one is what a crash loop actually runs on")

    retold = [int(n) for n in re.findall(r"restart at (\d+)", readme)]
    assert retold == ladder, (
        f"the packaging page walks a stuck person through restart at {retold}, and the "
        f"install registers {ladder}: the page is how somebody finds out what to wait for")

    quoted = re.findall(r'<onfailure action="restart" delay="(\d+) sec"/>', readme)
    assert quoted and set(quoted) <= {str(step) for step in ladder}, (
        f"the packaging page holds up {quoted} as the spelling the pinned wrapper reads, and "
        f"the definition carries delays of {ladder}")

    first = ladder[0]
    assert first in spelled_out, (
        f"the first step is {first} seconds, which this test cannot say in words, and two "
        "comments and a checklist row say it in words rather than in digits")
    telling = set(re.findall(r"([a-z]+)-second restart", readme))
    telling.update(re.findall(r"([a-z]+)-second restart", setup))
    assert telling == {spelled_out[first]}, (
        f"{' and '.join(sorted(telling)) or 'nothing'} is the restart delay the install's own "
        f"story blames for covering a missing profile, but the registered first step is "
        f"{first} seconds: that story is the reason the order of the two steps is what it is")

    rows = [line for line in uat.splitlines() if line.startswith("| C13 |")]
    assert len(rows) == 1, (
        f"the row that decides whether a crash brings the daemon back appears {len(rows)} "
        "times, and it is the row a person works from at the machine")
    assert f"{spelled_out[first]} second" in rows[0], (
        f"row C13 tells a tester to expect the service back without mentioning the "
        f"{first} seconds the install actually waits, so a build can pass that row by "
        "waiting a different length of time than the definition asks for")

    reset = definition.find("resetfailure")
    assert reset is not None and (reset.text or "").strip(), (
        "the definition no longer says when the failure count is cleared, which is what makes "
        "the repeated last step apply to a crash loop instead of only to this boot")




def _the_rules_the_setup_installer_opens() -> set[str]:
    """The firewall rules `muezzin-setup.iss` creates, by display name."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    return set(re.findall(r'add rule name=""([^"]+)""', setup))


def _the_ports_the_manual_install_opens() -> dict:
    """The ports install.ps1 opens through the firewall, read out of the loop that opens
    them, and the words it uses for each one."""
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8-sig")
    return {name: int(port) for name, port in
            re.findall(r'@\{ name = "([^"]+)"; port = (\d+) \}', install)}


def test_what_the_manual_install_tells_a_person_to_dial_is_the_port_it_opened():
    """install.ps1 finishes by printing the address to try from a phone, and the number in
    that address is typed out again rather than taken from the rule two lines above it. The
    same file's firewall comment names both numbers a third time. Nothing joined them: moving
    the page's port in the loop that opens the rule would leave the script greeting a person
    with an address it had not opened a way to, and the comment beside the loop still reading
    as though it matched. What the loop's numbers should be in the first place - the ports a
    daemon nobody tells stands on - is pinned by the test that joins the service definition,
    the firewall rules and the Start Menu entry; this one only joins the halves of this file.

    The rule names used to be typed out here as `muezzin panel` and `muezzin media`, which
    froze the wording: renaming the rules in both installers and in SECURITY.md together - a
    housekeeping edit that changes nothing about what is open - failed the suite and made the
    next person edit a test. So the names are paired instead: install.ps1 has to open the
    rules the setup installer opens, and which of them is the page comes from the comment
    that explains them, not from a name remembered here.
    """
    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8-sig")
    opened = _the_ports_the_manual_install_opens()
    assert opened, "install.ps1 no longer spells out the rules it puts up"
    created = _the_rules_the_setup_installer_opens()
    assert created, "the setup installer no longer opens anything through the firewall"
    assert set(opened) == created, (
        f"the manual install opens {' and '.join(sorted(opened))}, while the setup installer "
        f"opens {' and '.join(sorted(created))}: the two installers are meant to leave the "
        "same machine, and SECURITY.md describes one list of names")

    dialled = re.findall(r"http://\$\{lan\}:(\d+)", install)
    assert dialled, (
        "install.ps1 no longer prints an address to try from another device, which is the "
        "only thing that tells whoever installed it what to type on a phone"
    )

    spelled = re.findall(r"(\d{4}) is the page, (\d{4}) the clip", install)
    assert spelled, (
        "the comment above the firewall loop stopped naming which port is which, which is "
        "the only place the two rules are explained to a reader"
    )
    pages = {int(page) for page, _ in spelled}
    clips = {int(clip) for _, clip in spelled}
    assert len(pages) == 1 and len(clips) == 1, (
        f"the comment calls {sorted(pages)} the page and {sorted(clips)} the clip, which is "
        "more than one answer to which rule is which")
    page, clip = pages.pop(), clips.pop()
    assert {page, clip} == set(opened.values()), (
        f"the comment above the loop says {page} is the page and {clip} the clip, while the "
        f"loop opens {sorted(opened.values())}")
    assert set(dialled) == {str(page)}, (
        f"the install tells a person to dial {sorted(set(dialled))}, while the rule the "
        f"comment calls the page is open on {page}")


def test_the_dialled_address_guard_follows_a_port_the_install_moved():
    """Nothing freezes 8020. The number in the printed address is read as current exactly
    while it is the number the same script opened a rule on. Built from pieces so this file
    cannot match its own patterns."""
    def agrees(loop_port, printed, comment):
        return {printed} == {str(loop_port)} and int(comment) == loop_port

    assert agrees(8020, "80" + "20", "80" + "20"), (
        "an address matching the rule the script opened was refused")
    assert not agrees(8090, "80" + "20", "80" + "20"), (
        "the old address read as current after the loop started opening a different one")
    assert agrees(8090, "80" + "90", "80" + "90"), (
        "the moved address carried through the comment was refused")
    assert not agrees(8090, "80" + "90", "80" + "20"), (
        "a comment left on the old number read as current")


def test_the_two_installer_guards_follow_rules_the_project_renamed():
    """The rule names are paired between the installers, not frozen at today's spelling: a
    pair renamed in both files in one edit is a decision about wording, not a broken install.

    Built from pieces so this file cannot match the patterns it reads.
    """

    def agrees(manual, setup):
        return bool(setup) and set(manual) == setup

    panel, media = "muezzin " + "panel", "muezzin " + "media"
    assert agrees([panel, media], {panel, media}), (
        "the pair the two installers open today was refused")
    assert not agrees([panel], {panel, media}), (
        "the manual install opening one rule while the setup installer opens two reads "
        "as the same machine")
    moved_panel, moved_media = "muezzin " + "page", "muezzin " + "clip"
    assert not agrees([moved_panel, moved_media], {panel, media}), (
        "names changed in one installer only still reads as matched")
    assert agrees([moved_panel, moved_media], {moved_panel, moved_media}), (
        "the same rename carried through both installers has to read as fine")


def _the_ports_the_installed_daemon_is_told_to_stand_on():
    """(the page port and the recording port, as `muezzin-service.xml` tells the daemon)."""

    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    env = dict(re.findall(r'(?m)^\s*<env name="([A-Z_]+)" value="([^"]*)"', xml))
    page, clip = env.get("MUEZZIN_WEB_PORT"), env.get("MUEZZIN_HTTP_PORT")
    assert page and clip, "the service definition stopped naming the ports to listen on"
    return int(page), int(clip)


def test_the_manual_install_opens_the_door_the_installed_daemon_stands_in():
    """`install.ps1` is the other way onto the same machine: no wizard, no Start Menu entry,
    but the same service definition and the same two rules. Its loop at :75-84 opens a rule
    per port, the comment at :71 explains which is which, and the line at :92 prints the
    address to try from a phone. Measured today the loop opens 8020 and 8010, which is what
    the definition puts the daemon on - and that definition's pair is itself pinned to the
    ports a daemon nobody tells stands on by the test that joins the service definition with
    the Start Menu entry.

    Nothing joined the manual install to that pair. The guards here compared the script only
    with itself (the loop against its own comment and its own printed address) and its rule
    names against the setup installer's. So a port moved in the definition, or in the code
    behind it, would leave the scaffolding opening the firewall on a door the daemon no longer
    stands behind, while every test in this file stayed green and the phone was still told to
    dial the new number - a household whose speakers were found, added, and handed a URL that
    nothing answers on, which is the failure the packaging notes already describe once. So the
    two numbers in the loop are compared with the two the definition sets."""

    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8-sig")
    opened = _the_ports_the_manual_install_opens()
    assert len(opened) == 2, f"the manual install opens {opened}, and two rules is the pair"

    spelled = re.findall(r"(\d{4}) is the page, (\d{4}) the clip", install)
    assert spelled, "the comment above the firewall loop no longer names which port is which"
    page, clip = int(spelled[0][0]), int(spelled[0][1])

    defined_page, defined_clip = _the_ports_the_installed_daemon_is_told_to_stand_on()
    assert {page, clip} == set(opened.values()), (
        f"the comment calls {page} the page and {clip} the clip while the loop opens "
        f"{sorted(opened.values())}")
    assert page == defined_page, (
        f"the manual install opens the page's door on {page}, while the service definition "
        f"puts the page on {defined_page}: the rule is open for a port nothing listens on")
    assert clip == defined_clip, (
        f"the manual install opens the clip's door on {clip}, while the service definition "
        f"serves recordings on {defined_clip}: a speaker handed a clip URL would be refused")


def test_the_opened_door_guard_follows_a_port_the_daemon_moved():
    """Pairing, not two frozen numbers: the definition moved alone reads wrong, and the loop
    moved along with it is one change. Built from pieces so this file cannot match its own
    patterns."""

    def agrees(loop_page, loop_clip, defined_page, defined_clip):
        return loop_page == defined_page and loop_clip == defined_clip

    shipped = (int("80" + "20"), int("80" + "10"))
    assert agrees(*shipped, *shipped), "the loop and the definition as shipped were refused"
    assert not agrees(*shipped, int("80" + "90"), int("80" + "10")), (
        "the definition moved the page to a new port while the install still opens the old "
        "one: the phone is told to dial a door that is shut")
    moved = (int("80" + "90"), int("80" + "10"))
    assert agrees(*moved, *moved), \
        "the same move carried through the loop is a change, and it has to pass"


KIND_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}


def _the_kind_sentence_the_media_page_writes():
    """The one sentence in media/README.md that says how many kinds work, as three pieces:
    the spelled count before the list, the backticked suffixes themselves, and the spelled
    count after it. Returns None when the page stopped writing it that way."""

    page = MEDIA_README.read_text(encoding="utf-8")
    flat = " ".join(page.split())
    hit = re.search(r"The (\w+) kinds that work are (.*?) the same (\w+) the program lists",
                    flat)
    if not hit:
        return None
    return ([hit.group(1), hit.group(3)],
            re.findall(r"`(\.[a-z0-9]{2,4})`", hit.group(2)))


def test_the_media_page_counts_the_kinds_it_names():
    """media/README.md:4-6 makes one claim twice in one sentence: "The eight kinds that work
    are `.mp3`, `.m4a`, `.ogg`, `.oga`, `.opus`, `.wav`, `.flac` and `.aac` - the same eight
    the program lists when it refuses a name." The eight names are held against
    `AUDIO_SUFFIXES` by the guard above; the word "eight" was held by nothing.

    Measured on 2026-12-12 the set holds eight, the sentence lists eight, and both spelled
    counts say eight, so nothing is wrong today. What is unpinned is the counting itself. A
    ninth suffix - `.aiff`, say, or `.webm` once the players take it - lands in `config.py`
    and in that backticked list, the guard above stays green because it compares sets, and
    the page goes on telling a reader "eight ... the same eight" above a list they can count
    to nine. The sentence's whole promise is that the number matches the program's refusal,
    and the number is the part a person actually reads.

    So the spelled counts have to say the same number as the set the program asks about, and
    the list between them has to be that long too. Adding a suffix to both sides and
    rewriting the two words in the same change is a decision, and the companion test below
    is what says so."""

    offered = len(AUDIO_SUFFIXES)
    assert offered in KIND_COUNT_WORDS.values(), (
        f"the program now takes {offered} kinds, and this test's word list does not spell "
        "that many")

    found = _the_kind_sentence_the_media_page_writes()
    assert found, (
        "media/README.md no longer writes its kinds as one sentence that states a count "
        "before the list and repeats it after, which is the claim a reader trusts"
    )
    spelled, listed = found
    assert spelled and listed, (
        f"the kind sentence reads as {spelled} / {listed}, which is not the shape this "
        "pairing can check")

    astray = sorted({word for word in spelled if KIND_COUNT_WORDS.get(word) != offered})
    assert not astray, (
        f"media/README.md says {' and '.join(astray)} kinds work while the program offers "
        f"{offered} ({' '.join(sorted(AUDIO_SUFFIXES))}): the number in the sentence and "
        "the list a reader can count no longer match")
    assert len(listed) == offered, (
        f"the media page names {len(listed)} kinds inside a sentence that counts them as "
        f"{' and '.join(spelled)}")


def test_the_kind_count_guard_follows_a_kind_the_program_added():
    """Pairing, not a frozen eight: a ninth suffix added to the set and written into the
    sentence, with both spelled counts rewritten to match, reads as fine. Built from pieces
    so this file cannot match the patterns it reads."""

    def verdict(spelled, listed, offered):
        wrong = sorted({word for word in spelled if KIND_COUNT_WORDS.get(word) != offered})
        return wrong or ([] if len(listed) == offered else ["length"])

    eight = ["eig" + "ht"]
    names = [".mp3", ".m4a", ".wav", ".ogg", ".oga", ".flac", ".aac", ".opus"]
    assert verdict(eight, names, 8) == [], "the page as shipped was refused"
    assert verdict(eight, names + [".aif" + "f"], 9) == ["eight"], (
        "a ninth suffix added to the set and to the list, with the words left behind, still "
        "read as counted correctly")
    nine = ["ni" + "ne"]
    assert verdict(nine, names + [".aif" + "f"], 9) == [], (
        "the same suffix carried through the set, the list and both spelled counts is a "
        "change, and it has to read as fine")


def _the_longest_line_in_the_package():
    """(length, file) for the longest physical line in `src/muezzin`, the package the lint
    configuration is written for."""

    best = (0, "")
    for module in sorted((HERE / "src" / "muezzin").glob("*.py")):
        for line in module.read_text(encoding="utf-8").splitlines():
            if len(line) > best[0]:
                best = (len(line), module.name)
    return best


def test_the_line_length_the_lint_config_presents_is_the_real_one():
    """pyproject.toml:88-89 is the sentence that explains why E501 is off: "The page module
    carries whole rules of CSS and the table rows the page builds on one line each - the
    longest line in the package is 1199 characters". That figure is the whole argument: a
    reviewer deciding whether to switch width checking back on reads a number, not a
    feeling, and `select = ["E4", "E7", "E9", "F"]` right above it is written to match.

    Measured on 2026-12-12 the longest line in `src/muezzin` is 1199 characters, in
    `page.py`, so the sentence is true today and nothing anywhere had checked it. The claim
    sits in the one file a contributor opens to change lint rules, several folders away from
    the page module that sets the record, and the page grows by design: a longer sentence
    under a card, one more column in a table row, and the number is quietly wrong in both
    directions - too small, and the comment justifies a width rule that would still fail;
    too large, and it defends slack nobody has.

    So the number the configuration states has to be the length of the longest line in the
    package. Lengthening a page line and restating the figure in the same change is an
    ordinary edit, which is what the companion test below says."""

    pyproject = (HERE / "pyproject.toml").read_text(encoding="utf-8")
    stated = re.findall(r"the longest line in the package is[\s#]*?(\d+)[\s#]*?characters",
                        pyproject)
    assert stated, (
        "pyproject.toml no longer states how long the longest line in the package is, which "
        "is the reason its `select` list leaves E501 out"
    )
    longest, holder = _the_longest_line_in_the_package()
    assert longest > 200, (
        f"the longest line in src/muezzin is {longest}, which is short enough that E501 "
        "would not hurt: this pairing and the decision it records both need re-reading")
    wrong = [value for value in stated if int(value) != longest]
    assert not wrong, (
        f"pyproject.toml says the longest line in the package is {' '.join(wrong)} "
        f"characters while {holder} now carries {longest}: the sentence that justifies "
        "leaving width checking off no longer describes this package")


def test_the_longest_line_guard_follows_a_page_line_that_grew():
    """Pairing, not a frozen 1199: a longer line in the package with the figure restated in
    pyproject.toml reads as fine. Built from pieces so this file cannot match the pattern it
    reads."""

    def verdict(stated, longest):
        return [value for value in stated if int(value) != longest]

    assert verdict(["119" + "9"], 1199) == [], "a figure and a length that agree read as fine"
    assert verdict(["119" + "9"], 1199 + 40) == ["1199"], (
        "a line grew past the stated figure and the sentence kept the old number, which has "
        "to read as out of step")
    assert verdict(["123" + "4"], 1234) == [], (
        "the same growth restated in the configuration is a change, and it has to read as "
        "fine")


def _the_notes_the_chime_actually_has():
    """Read `media/test-chime.wav` the way its description reads it: where sound starts and
    stops, how high each note sits, and whether each one is faded at the end. Returns
    [(frequency, faded), ...] in the order they are heard."""
    with wave.open(str(HERE / "media" / "test-chime.wav"), "rb") as f:
        rate, width = f.getframerate(), f.getsampwidth()
        frames = f.readframes(f.getnframes())
    step = width
    samples = [int.from_bytes(frames[i:i + step], "little", signed=True)
               for i in range(0, len(frames), step)]
    peak = max(abs(value) for value in samples)
    block = rate // 100                      # 10 ms, finer than any note here

    def level(chunk):
        return sum(abs(value) for value in chunk) / max(1, len(chunk))

    edges, loud = [], False
    for start in range(0, len(samples), block):
        now = level(samples[start:start + block]) > peak * 5 // 100
        if now != loud:
            edges.append((start, now))
            loud = now
    notes = []
    for index, (start, on) in enumerate(edges):
        if not on:
            continue
        end = next((edge for edge, state in edges[index + 1:] if not state), len(samples))
        middle = (start + end) // 2
        window = samples[middle - rate // 20:middle + rate // 20]
        crossings = sum(1 for i in range(1, len(window))
                        if (window[i - 1] < 0) != (window[i] < 0))
        hz = crossings * rate / (2 * len(window))
        tail = max(abs(value) for value in samples[max(start, end - block):end])
        notes.append((round(hz), tail < max(abs(value) for value in samples[start:end]) // 4))
    return notes


def test_the_media_page_describes_the_chime_the_file_actually_is():
    """`media/README.md:15` says the second checked-in tone is "`test-chime.wav` (three
    rising notes, each with a short fade)". The tone next to it has a recipe on the page, so
    a test can run it and compare bytes; the chime has no recipe at all, and this sentence
    is the only record of what is in the file.

    Measured on 2026-12-12 the file holds three notes, at 790 Hz, 990 Hz and 1321 Hz, each
    ending 10 ms of near-silence after a peak, so all three words - three, rising, fade -
    are true, and nothing anywhere had checked any of them. A wav is a file nobody opens:
    a re-cut chime, a different note order, or a longer final note leaves the sentence
    standing while the sound disagrees, and this is the file the page holds up as proof that
    what ships is "sine waves written out by this project, not recordings".

    So the sentence is read back out of the page and held against the file: the spelled
    count against the number of notes, the word `rising` against whether the pitches
    actually climb, and `fade` against whether each note really is quiet at its end."""
    page = MEDIA_README.read_text(encoding="utf-8")
    claim = re.search(r"`test-chime\.wav` \((?P<count>[a-z]+) (?P<shape>[a-z ]+) notes?", page)
    assert claim, \
        "media/README.md no longer describes the chime as a counted number of notes, which " \
        "is the only record in the repository of what that file contains"

    stated = claim.group("count")
    shape = claim.group("shape")
    notes = _the_notes_the_chime_actually_has()
    assert stated in KIND_COUNT_WORDS and len(notes) >= 2, \
        "neither the count on the page nor the notes in the file could be read"
    assert KIND_COUNT_WORDS[stated] == len(notes), \
        f"media/README.md says the chime is {stated} notes while the file plays " \
        f"{len(notes)}: the page describes a sound that is not in `media/` any more"
    pitches = [hz for hz, _ in notes]
    climbing = all(pitches[i] < pitches[i + 1] for i in range(len(pitches) - 1))
    assert ("rising" in shape) == climbing, \
        f"the page calls the notes {'rising' if 'rising' in shape else 'not rising'} while " \
        f"they measure {pitches}: the shape of the chime and its description came apart"
    faded = all(flag for _, flag in notes)
    assert ("fade" in page.split("test-chime.wav")[1][:200]) == faded, \
        f"the page promises each note a short fade; measured, every note faded: {faded}"


def test_the_chime_description_guard_follows_a_recut_chime():
    """Pairing, not a frozen three: a chime cut to four notes with the page counting four
    reads as fine, and one cut so the notes fall reads as out of step. Built from pieces and
    from numbers so this file never contains the words it looks for."""

    def verdict(count, shape, pitches, says_fade):
        notes = [(hz, True) for hz in pitches]
        wrong = []
        if KIND_COUNT_WORDS[count] != len(notes):
            wrong.append("count")
        climbing = all(pitches[i] < pitches[i + 1] for i in range(len(pitches) - 1))
        if ("ris" + "ing" in shape) != climbing:
            wrong.append("shape")
        if ("fa" + "de" in shape) != all(flag for _, flag in notes):
            wrong.append("fade")
        return wrong

    assert verdict("three", "rising notes with a fade", [790, 990, 1321], True) == [], \
        "the page and the file as shipped were refused"
    assert verdict("three", "rising notes with a fade", [1321, 990, 790], True) == ["shape"], \
        "a chime re-cut so the notes fall keeps the word rising, and that has to read wrong"
    assert verdict("three", "falling notes with a fade", [1321, 990, 790], True) == [], \
        "the same re-cut note order described the other way is a change, and it has to pass"
    assert verdict("thr" + "ee", "rising notes with a fade", [790, 990, 1321, 1760], True) == \
        ["count"], "a fourth note added without touching the sentence has to read wrong"
    assert verdict("four", "rising notes with a fade", [790, 990, 1321, 1760], True) == [], \
        "the same fourth note carried through the sentence is a change, and it has to pass"
    assert verdict("three", "rising notes, cut off flat", [790, 990, 1321], True) == ["fade"], \
        "a page that stops promising a fade while every note still fades has to read wrong"


def _the_folder_and_the_inventory_the_page_prints():
    """(the files sitting in `packaging/windows-service`, the names its 'What is here'
    table lists, the icon file the two build files ask for by name)."""

    page = (PACKAGING / "README.md").read_text(encoding="utf-8")
    lines = page.splitlines()
    heading = [i for i, line in enumerate(lines) if line.strip() == "## What is here"]
    assert len(heading) == 1, (
        f"the packaging page spells its inventory heading on {len(heading)} lines, not one")
    rows = []
    for line in lines[heading[0] + 1:]:
        if line.startswith("## "):
            break
        if line.startswith("| ") and "---" not in line and "What it is" not in line:
            rows.append(line)
    assert len(rows) >= 5, f"the inventory table is down to {len(rows)} rows: {rows}"

    named = set()
    for row in rows:
        named.update(re.findall(r"`([^`]+)`", row.split("|")[1]))
    on_disk = {p.name for p in PACKAGING.iterdir() if p.is_file() and p.name != "README.md"}

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    spec = (PACKAGING / "muezzin.spec").read_text(encoding="utf-8")
    asked = set(re.findall(r"(?m)^SetupIconFile=(.+)$", setup))
    asked |= set(re.findall(r'"([^"]+\.ico)"', spec))
    return on_disk, named, asked, rows


def test_the_packaging_page_lists_every_file_in_the_folder_it_documents():
    """`packaging/windows-service/README.md:14` is the "what is here" list a person rebuilding
    the installer works from, and the folder is what it claims to describe.

    Measured on 2026-12-13: the folder holds nine files and the table names seven. Missing are
    `make-icon.py` and the `muezzin.ico` it writes out - and the build asks for that file twice,
    as `SetupIconFile=` in the `.iss` and as the `icon=` argument in the `.spec`, which even
    says the drawing "is drawn in this folder by make-icon.py". So the one file whose absence
    silently ships a Python logo on a muezzin exe, and the only way to redraw it, are the two
    rows the inventory does not carry: a reader told to rebuild by hand is never told the mark
    comes from a script next to the wizard, and never learns they can run it."""

    on_disk, named, asked, rows = _the_folder_and_the_inventory_the_page_prints()
    assert len(asked) == 1, (
        f"the two build files ask for the mark by {len(asked)} names: {asked}")
    unlisted = sorted(on_disk - named)
    assert not unlisted, (
        f"the packaging folder holds {' and '.join(unlisted)}, which its own inventory table "
        f"of {len(rows)} files never names: a build input nobody is told exists")
    gone = sorted(name for name in named if name not in on_disk)
    assert not gone, (
        f"the packaging inventory lists {' and '.join(gone)}, which is not in the folder: "
        "a person following the table to rebuild the installer reaches for a file that is gone")
    assert asked <= named, (
        f"the installer and the spec both put {sorted(asked)} on the exe, and the inventory "
        "table that is supposed to say where it came from does not name it")


def test_the_folder_inventory_guard_follows_a_file_the_folder_added():
    """Pairing, not a frozen seven. A script added to the folder with no row reads as out of
    step; the same script with its row is a change, and it passes. Built from literal names so
    this file never reads its own folder."""

    def agrees(on_disk, named):
        return sorted(on_disk - named), sorted(n for n in named if n not in on_disk)

    shipped = {"wizard" + ".iss", "make" + "-mark.py"}
    assert agrees(shipped, {"wizard.iss", "make-mark.py"}) == ([], []), \
        "a folder and a table that name the same files were refused"
    added = shipped | {"stamp" + "-it.ps1"}
    assert agrees(added, {"wizard.iss", "make-mark.py"})[0] == ["stamp-it.ps1"], \
        "a file added to the folder while the table stayed behind has to read wrong"
    assert agrees(added, {"wizard.iss", "make-mark.py", "stamp" + "-it.ps1"}) == ([], []), \
        "the same file carried through the table is a change, and it has to pass"
    left = agrees(shipped, {"wizard.iss", "make-mark.py", "gone" + ".ps1"})[1]
    assert left == ["gone.ps1"], \
        "a row left behind by a file that moved out of the folder has to read wrong"


def _the_icon_colours_and_the_claims_their_comments_make():
    """(the panel's palette as page.py spells it, and every colour make-icon.py sets next to
    a comment naming a palette entry, with the relation that comment claims)."""

    page = (HERE / "src" / "muezzin" / "page.py").read_text(encoding="utf-8")
    palette = dict(re.findall(r"(--[a-z0-9]+)\s*:\s*(#[0-9a-f]{6})", page))
    icon = (PACKAGING / "make-icon.py").read_text(encoding="utf-8")
    claims = []
    for line in icon.splitlines():
        made = re.match(r'([A-Z_0-9]+) = "(#[0-9a-f]{6})"\s*#\s*(.*)$', line)
        if not made:
            continue
        name, colour, note = made.groups()
        named = re.findall(r"--[a-z0-9]+", note)
        if not named:
            continue
        if re.fullmatch(r"--[a-z0-9]+", note.strip()):
            kind = "exactly"
        elif "lighter than" in note:
            kind = "lighter"
        elif "under" in note or "darker than" in note:
            kind = "darker"
        elif "between" in note:
            kind = "between"
        else:
            kind = "says nothing"
        claims.append((name, colour, note, kind, named))
    return palette, claims


def test_the_icon_says_what_it_took_from_the_panels_own_palette():
    """`packaging/windows-service/make-icon.py:37` opens with "The panel's palette, spelled the
    same way page.py spells it", and each colour below it names the entry it came from, in a
    comment: `CREAM = "#ece7d9"  # --fg`, `RIM = ... # between --line and --turq`.

    Measured on 2026-12-13 the relation one of those comments claims is false: `BG_BOT =
    "#0a1310"` carries the bare note `--bg`, which reads as the same colour, while the panel's
    `--bg` is `#0b1411` - one unit off on every channel. The icon is drawn, shipped and looked
    at; the note is the only place that says where the colour came from, and a note that lies
    about an exact match is how a palette moved in the panel quietly stops being the palette the
    mark wears. So this reads the relation out of the comment and measures it: an exact note has
    to match channel for channel, "lighter" and "under" have to move every channel the way they
    say, "between" has to land between, and every entry named has to exist in page.py at all."""

    palette, claims = _the_icon_colours_and_the_claims_their_comments_make()
    assert len(palette) >= 8, f"page.py's palette came out as {len(palette)} entries: {palette}"
    assert len(claims) >= 6, f"only {len(claims)} colour notes were read: {claims}"

    def rgb(colour):
        return tuple(int(colour[index:index + 2], 16) for index in (1, 3, 5))

    wrong = []
    for name, colour, note, kind, named in claims:
        missing = [entry for entry in named if entry not in palette]
        if missing:
            wrong.append(f"{name} names {missing}, no such entry in page.py")
            continue
        if kind == "says nothing":
            continue
        mine = rgb(colour)
        if kind == "exactly":
            if mine != rgb(palette[named[0]]):
                wrong.append(f"{name} = {colour} is noted as {named[0]}, which page.py spells "
                             f"{palette[named[0]]}")
        elif kind in ("lighter", "darker"):
            other = rgb(palette[named[0]])
            up = all(a >= b for a, b in zip(mine, other)) and mine != other
            down = all(a <= b for a, b in zip(mine, other)) and mine != other
            if (up, down) != ((True, False) if kind == "lighter" else (False, True)):
                wrong.append(f"{name} = {colour} is noted as {kind} {named[0]} = "
                             f"{palette[named[0]]}, which it is not channel by channel")
        elif kind == "between":
            low, high = (rgb(palette[named[0]]), rgb(palette[named[1]]))
            if not all(min(a, b) < m < max(a, b) for a, b, m in zip(low, high, mine)):
                wrong.append(f"{name} = {colour} is noted as between {named[0]} = "
                             f"{palette[named[0]]} and {named[1]} = {palette[named[1]]}")
    assert not wrong, ("the icon's own notes about the panel palette are wrong: "
                       + "; ".join(wrong))


def test_the_palette_note_guard_follows_a_colour_the_panel_moved():
    """Pairing, not a frozen palette: a colour moved in the panel alone reads as a broken note,
    and the same move carried through the icon - the colour, or the relation the note claims -
    reads as a change. Built from literal values so this file never reads its own notes."""

    def verdict(palette, colour, note_kind, panel_entry):
        def rgb(value):
            return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))

        mine, other = rgb(colour), rgb(palette[panel_entry])
        if note_kind == "exactly":
            return [] if mine == other else ["drifted"]
        if note_kind == "under":
            stays = all(a <= b for a, b in zip(mine, other)) and mine != other
            return [] if stays else ["drifted"]
        return []

    dark = {"--bg": "#0b1411"}
    assert verdict(dark, "#0a1310", "under", "--bg") == [], \
        "a note that says a shade under, next to a colour that is one, was refused"
    moved = {"--bg": "#0d1a16"}
    assert verdict(moved, "#0a1310", "exactly", "--bg") == ["drifted"], \
        "the panel's colour moved and the note still claims an exact match: has to read wrong"
    assert verdict(moved, "#0d1a16", "exactly", "--bg") == [], \
        "the same panel move carried into the icon's colour is a change, and has to pass"
    assert verdict(moved, "#0a1310", "under", "--bg") == [], \
        "the same panel move carried into what the note claims is a change, and has to pass"


def _the_winsw_build_grabs_and_the_versions_the_prose_names():
    """(the version `build.ps1` downloads by, and every version a nearby sentence names as the
    wrapper's, as `major.minor` with the file and line it came from)."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8-sig")
    grabbed = re.findall(r"releases/download/v(\d+\.\d+(?:\.\d+)?)/WinSW", build)
    assert len(grabbed) == 1, (
        f"build.ps1 names {grabbed} as the WinSW release it downloads, and this test reads "
        "one pinned URL")

    named = []
    for name in ("README.md", "muezzin-service.xml", "muezzin-setup.iss"):
        text = (PACKAGING / name).read_text(encoding="utf-8-sig")
        for hit in re.finditer(r"(?<![\d:.])v?(\d+\.\d+(?:\.\d+)?)(?![\d])", text):
            around = text[max(0, hit.start() - 120):hit.end() + 120]
            if "WinSW" not in around and "wrapper" not in around:
                continue
            named.append((".".join(hit.group(1).split(".")[:2]), name,
                          text[:hit.start()].count("\n") + 1))
    assert len(named) >= 5, (
        f"only {named} name a wrapper version now: this test stopped reading the prose")
    return grabbed[0], named


def test_the_wrapper_version_the_prose_blames_is_the_one_the_build_downloads():
    """`build.ps1:103` fetches `releases/download/v2.12.0/WinSW-x64.exe`, and nine sentences
    across three files reason from that number: `muezzin-service.xml:47` "expanded by WinSW,
    not by cmd.exe: the v2.12" line, :68 "the 2.12 wrapper", :106 "WinSW 2.12 documents the
    failure actions as repeatable", :137 "WinSW 2.12's own config page spells…",
    muezzin-setup.iss:417 "WinSW 2.12's own spelling, from the config docs for the version
    build.ps1 pins", :464 "The only way to set an account in WinSW 2.12 is the config file",
    :1199 "the 2.12 wrapper's own help was run here", and `README.md:66` "WinSW is pinned to
    v2.12.0" with :291 "reading the pinned v2.12.0 rather than by trusting a memory".

    Measured on 2026-12-13 every one of them is 2.12, matching the URL. Nothing pinned any of
    it, and each is a claim about behaviour, not decoration: the setup script's decision not to
    call `user`, the XML's decision to write the account into the definition, and the note that
    the `releases/latest` URL 404s all rest on which release was watched. A pin bumped to a new
    release in build.ps1 alone leaves eight sentences certifying what a version nobody ran here
    does. So the number in the URL and the number in the prose have to be the same release."""

    pinned, named = _the_winsw_build_grabs_and_the_versions_the_prose_names()
    want = ".".join(pinned.split(".")[:2])
    wrong = [f"{name}:{line} says {said}" for said, name, line in named if said != want]
    assert not wrong, (
        f"build.ps1 downloads WinSW {pinned} while the prose names {want}: " + "; ".join(wrong))


def test_the_winsw_version_guard_follows_a_pin_moved_in_build_ps1():
    """Pairing, not a frozen 2.12: a pin moved in the script alone reads wrong, and the same
    pin with the sentences carried along with it reads as one change. Built from literal
    pieces so this file cannot match its own patterns."""

    def verdict(pinned, sentences):
        want = ".".join(pinned.split(".")[:2])
        return [s for s in sentences if s != want]

    shipped = ["2" + ".12"] * 3
    assert verdict("2.12.0", shipped) == [], "the script and the prose as shipped were refused"
    assert verdict("2" + ".13.0", shipped) == ["2.12"] * 3, (
        "a pin moved in build.ps1 while every sentence still blames 2.12 has to read wrong")
    moved = ["2" + ".13"] * 3
    assert verdict("2.13.0", moved) == [], \
        "the same pin with the sentences carried onto it is a change, and it has to pass"


def _flat(name):
    """One shape for a setup-file name: whichever candidate number a page is using as an
    example - `-r7`, `-r8` - stands in for `<N>`, so a run of prose and a run of commands
    name the same file."""
    return re.sub(r"-r\d+", "-r<N>", name)


def _the_setup_name_the_build_prints_and_the_names_the_page_promises():
    """(the file `build.ps1` tells the person running it that it made, and every setup-file
    name the packaging page prints, as the page would write them)."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    printed = re.findall(r'Write-Host "installer: \$\(Join-Path \$here "([^"]+)"\)"', build)
    assert len(printed) == 1, (
        f"build.ps1 prints {printed} as the file it made, and this test reads exactly one")
    rc = re.findall(r'\$release = if \(\$RC\) \{ "\$version(-r)\$RC"', build)
    assert len(rc) == 1, (
        f"the candidate form of the version is spelled {rc} in build.ps1, and this test "
        "reads one such line")

    made = printed[0].split("\\")[-1]
    plain = _flat(made.replace("$release", "<version>"))
    candidate = _flat(made.replace("$release", "<version>" + rc[0] + "<N>"))

    page = (PACKAGING / "README.md").read_text(encoding="utf-8")
    promised = {_flat(m) for m in re.findall(r"[\w<>.\-]*muezzin[\w<>.\-]*\.exe", page)}
    assert promised, "the packaging page no longer promises a setup file by name"
    return {plain, candidate}, promised


def test_the_setup_file_the_build_names_is_the_one_the_page_promises():
    """The last line `build.ps1` prints is `installer: ...dist\\muezzin-$release-setup.exe`,
    and the page tells a person to expect that name in five places: "The thing a user runs is
    one file: `dist\\muezzin-<version>-setup.exe`", the two commands in the Build it block
    with what each makes, and "That prints one line that matters", which quotes both the
    release name and the `-r<N>` form a candidate gets.

    Measured, they are the same name: the script's `$release` becomes `<version>`, and its
    `"$version-r$RC"` candidate spelling becomes the `<version>-r<N>` the page writes. But
    nothing compared the two, and they sit in files nobody edits together. The existing guards
    only check each file against itself - that build.ps1 derives the version, and that the
    Build it block still names what its commands make - so a script whose output file was
    renamed would leave the page directing a person to a file no build produces, with its own
    tests still green. So the name the script prints and the names the page promises are
    compared, with the example candidate number in the prose treated as `<N>`."""

    expected, promised = _the_setup_name_the_build_prints_and_the_names_the_page_promises()
    missing = sorted(expected - promised)
    assert not missing, (
        f"build.ps1 names {sorted(expected)} as the file it makes while the page only "
        "promises " + ", ".join(sorted(promised)) + f": {missing} is nowhere on it")


def test_the_setup_name_guard_follows_a_renamed_build_output():
    """Pairing, not a frozen filename: the build script's output renamed alone reads wrong,
    and the page renamed along with it is one change. Written from literal pieces so this
    file cannot match its own patterns."""

    def verdict(printed, promises):
        expected = {_flat(printed.replace("$ver" + "sion", "<version>"))}
        return sorted(expected - {_flat(p) for p in promises})

    shipped = "muezzin-$ver" + "sion-setup.exe"
    page = ["muezzin-<version>-setup.exe", "muezzin-<version>-r7-setup.exe"]
    assert verdict(shipped, page) == [], "the script and the page as shipped were refused"
    renamed = "muezzin-setup-$ver" + "sion.exe"
    assert verdict(renamed, page) == ["muezzin-setup-<version>.exe"], (
        "the build renamed its output while the page still promises the old name: the page "
        "would send a person looking for a file no build makes")
    carried = ["muezzin-setup-<version>.exe", "muezzin-setup-<version>-r7.exe"]
    assert verdict(renamed, carried) == [], \
        "the same rename carried into the page is a change, and it has to pass"


def _the_target_the_package_declares(pyproject: str):
    """The (module, attribute) the `muezzin` console script starts, as pyproject spells it."""

    lines = pyproject.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.strip() == "[project.scripts]"), None)
    assert start is not None, "pyproject.toml declares no [project.scripts] any more"
    pairs = []
    for line in lines[start + 1:]:
        if not line.strip() or line.strip().startswith("["):
            break
        made = re.match(r'\s*[\w-]+\s*=\s*"([\w.]+):(\w+)"', line)
        if made:
            pairs.append((made.group(1), made.group(2)))
    assert len(pairs) == 1, f"the package now declares more than one console script: {pairs}"
    return pairs[0]


def _the_target_the_frozen_build_calls(entry: str):
    """The (module, attribute) the frozen build's entry script imports and then calls."""

    imported = re.findall(r"^from ([\w.]+) import (\w+)", entry, re.MULTILINE)
    assert len(imported) == 1, (
        f"muezzin-service-entry.py imports in a shape this test cannot read: {imported}")
    module, name = imported[0]
    assert re.search(rf"\b{re.escape(name)}\(\)", entry), (
        f"muezzin-service-entry.py imports {name} and never calls it")
    return module, name


def _the_target_the_packaging_page_names(page: str):
    """The (module, attribute) the packaging page's own table says that script runs."""

    rows = [ln for ln in page.splitlines()
            if ln.lstrip().startswith("|") and "service-entry.py" in ln]
    assert len(rows) == 1, f"the packaging page names the entry script in {len(rows)} rows"
    named = re.findall(r"`([\w.]+):(\w+)`", rows[0])
    assert len(named) == 1, f"that row spells its entry target as: {named}"
    return named[0]


def test_the_frozen_service_starts_the_target_the_console_script_starts():
    """Three files spell one entry target. pyproject.toml:39 declares the installed command
    as `muezzin = "muezzin.cli:main"`; packaging/windows-service/muezzin-service-entry.py is
    the frozen build's entry and reads `from muezzin.cli import main`; and the packaging
    page's own table at :19 promises "`muezzin-service-entry.py` | The frozen build's entry:
    the same `muezzin.cli:main` the console script runs".

    The claim in that row is the only reason the frozen service and an installed wheel can
    be treated as the same program, and the entry script is the one file the build actually
    runs - PyInstaller never reads pyproject's scripts table. Move the console script to
    another attribute - a `run()` wrapper that installs signal handling, say - and the wheel
    starts the wrapper while the service starts the old one: same version number, same log
    file, two different startups, and the page still swearing they match. Nothing compared
    the three spellings, so that drift was a passing test. The page is checked against the
    declaration too, so a row that quietly stops making the claim counts as drift."""

    declared = _the_target_the_package_declares((HERE / "pyproject.toml").read_text("utf-8"))
    called = _the_target_the_frozen_build_calls(
        (PACKAGING / "muezzin-service-entry.py").read_text("utf-8"))
    named = _the_target_the_packaging_page_names(
        (PACKAGING / "README.md").read_text(encoding="utf-8"))

    assert declared == called, (
        f"the installed command starts {'.'.join(declared)} and the frozen service starts "
        f"{'.'.join(called)}: two entry points, one version number, and the packaging page "
        "still calls them the same program")
    assert declared == named, (
        f"the packaging page promises the entry is `{'.'.join(named)}` while the package "
        f"declares `{'.'.join(declared)}`: the row no longer describes what the build runs")


def test_the_entry_target_guard_follows_the_console_script_being_moved():
    """Pairing, not a frozen `main`: a target moved in the package alone reads as two
    programs, and the entry script and the page moved with it read as one change. Built from
    pieces so this file cannot match its own patterns."""

    def verdict(declared, called, named):
        return [label for label, pair in (("build", called), ("page", named))
                if pair != declared]

    here = ("muezzin." + "cli", "main")
    assert verdict(here, here, here) == [], "the three as shipped were refused"
    moved = ("muezzin." + "cli", "run")
    assert verdict(moved, here, here) == ["build", "page"], (
        "a console script moved while the frozen entry and the page stayed behind read as "
        "the same program")
    assert verdict(moved, moved, moved) == [], (
        "the same move carried into the entry script and the page is one change, and it has "
        "to pass")


def _the_log_sweep_the_packaging_page_describes(page: str):
    """What packaging/windows-service/README.md:213-215 states about the uninstall sweep:
    (spelled count, streams, highest rolled number, keepFiles it quotes)."""

    made = re.search(r"It names up to (\w+) files\s*\(`(\w+)`/`(\w+)`/`(\w+)`, each with "
                     r"`\.1` through `\.(\d+)`, which is the ceiling\s+"
                     r"`keepFiles (\d+)`", page)
    assert made, ("the packaging page no longer spells how many log names the uninstall "
                  "sweep waits for, which streams it covers, how many rolled copies it "
                  "reaches, or the roll policy it says that follows from")
    return made.group(1), (made.group(2), made.group(3), made.group(4)), int(
        made.group(5)), int(made.group(6))


def _the_names_the_sweep_waits_for(setup: str):
    """The log names ClearWrapperLogs writes out, split into (stem, stream, rolled index)."""

    dest = re.search(r'DestName: "([^"]+)"', setup)
    assert dest, "the wrapper has no name of its own, so its logs have no prefix"
    stem = dest.group(1)[:-4] if dest.group(1).endswith(".exe") else dest.group(1)
    listed = re.findall(r"(?m)^\s*names\[\d+\] := '([^']+)';", setup)
    assert listed, "ClearWrapperLogs waits for no file at all, so it waits for nothing"
    parsed = []
    for name in listed:
        assert name.startswith(stem + "."), f"{name} is not named after the installed wrapper"
        middle = name[len(stem) + 1:-len(".log")]
        stream, _, roll = middle.partition(".")
        parsed.append((stream, int(roll) if roll.isdigit() else 0))
    return parsed


def test_the_packaging_page_describes_the_log_sweep_the_installer_carries():
    """packaging/windows-service/README.md:213-215 tells whoever uninstalls muezzin what the
    uninstaller does: "It names up to eighteen files (`wrapper`/`err`/`out`, each with `.1`
    through `.5`, which is the ceiling `keepFiles 5` in the service definition allows)".
    Every figure in that sentence is a fact about two other files - the eighteen names are
    written out by hand in the installer's [Code], and the range of rolled copies is decided
    by <keepFiles> in the service definition. test_release.py already compares those two
    files to each other; nothing compared the sentence anyone reads.

    So the page's count, its three stream names, its highest rolled number and the roll
    policy it quotes are each checked against the installer list and the service definition.
    None of the four is frozen: raise keepFiles to 7, write the extra names, and a page that
    says twenty-four files and `.1` through `.7` passes, because the pairing holds."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    xml = (PACKAGING / "muezzin-service.xml").read_text(encoding="utf-8")
    page = (PACKAGING / "README.md").read_text(encoding="utf-8")

    said, streams, rolled, keep = _the_log_sweep_the_packaging_page_describes(page)
    names = _the_names_the_sweep_waits_for(setup)
    policy = re.search(r"<keepFiles>(\d+)</keepFiles>", xml)
    assert policy, "the service definition sets no roll policy, so nothing bounds the sweep"

    assert _spelled(said, "the packaging page") == len(names), (
        f"the page says the sweep names up to {said} files and the installer names "
        f"{len(names)}")
    assert set(streams) == {stream for stream, _ in names}, (
        f"the page says the sweep waits on {'/'.join(streams)} logs and the names in the "
        f"installer cover {'/'.join(sorted({s for s, _ in names}))}")
    assert max(roll for _, roll in names) == rolled, (
        f"the page says the rolled copies run to .{rolled} and the highest one the sweep "
        f"names is {max(roll for _, roll in names)}")
    assert keep == int(policy.group(1)), (
        f"the page quotes a ceiling of keepFiles {keep} and the service definition sets "
        f"{policy.group(1)}")
    assert rolled == int(policy.group(1)), (
        f"the roll policy keeps {policy.group(1)} copies of each stream, the sweep reaches "
        f"to .{rolled}, and the page says the two are the same number")


def test_the_log_sweep_page_guard_follows_the_roll_policy_being_raised():
    """Pairing, not a frozen eight: a page quoting a range that stops short of the policy
    reads wrong, and the same page counting the names that policy now needs reads as one
    change. Built from literal pieces so this file cannot match its own patterns."""

    def verdict(said, total, streams, rolled, keep, names, policy):
        problems = []
        if said != total:
            problems.append("count")
        if set(streams) != {stream for stream, _ in names}:
            problems.append("streams")
        if max(roll for _, roll in names) != rolled:
            problems.append("range")
        if keep != policy:
            problems.append("policy")
        return problems

    shipped = [("wrapper", 0), ("wrapper", 5), ("err", 0), ("err", 5),
               ("out", 0), ("out", 5)]
    assert verdict(18, 18, ("wrapper", "err", "out"), 5, 5, shipped, 5) == [], \
        "the page, the installer and the policy as shipped were refused"
    assert verdict(18, 21, ("wrapper", "err", "out"), 6, 5, shipped, 5) == ["count", "range"], \
        "a page reaching past the highest rolled name the sweep waits for, and counting the " \
        "names that policy would need, has to read wrong"
    raised = [("wrapper", 0), ("wrapper", 6), ("err", 0), ("err", 6),
              ("out", 0), ("out", 6)]
    assert verdict(21, 21, ("wrapper", "err", "out"), 6, 6, raised, 6) == [], \
        "a policy raised to six, with the names written out and the page counting them, is " \
        "one change, and it has to pass"
    assert verdict(21, 21, ("wrapper", "err", "out"), 6, 5, raised, 6) == ["policy"], \
        "a page that adds the names but still quotes the old roll policy has to read wrong"


def _the_firewall_rules_the_readme_describes(readme: str):
    """The Windows-install bullet in README.md:638-643, read as the claims it makes:
    (rule names in the order named, {rule: port it is said to open}, the rule the netsh
    command names, whether it says any profile, whether it says the local subnet)."""

    bullet = re.search(r"(?m)^\* A Windows install opens.*?(?=^\*|\Z)", readme, re.DOTALL)
    assert bullet, ("the README no longer carries the bullet that tells a reader what the "
                    "Windows install left open on the network")
    body = bullet.group(0)
    named = re.findall(r"`(muezzin [a-z]+)`", body)
    assert named, "the README's firewall bullet names no rule at all"
    ports = {rule: int(port) for rule, port in
             re.findall(r"`(muezzin [a-z]+)` for [^.;]*?(\d{4})", body)}
    dialed = re.findall(r'show rule name="([^"]+)"', body)
    return (named, ports, dialed, "any firewall profile" in body,
            "local subnet" in body)


def test_what_the_readme_says_the_windows_install_opened_is_what_it_opened():
    """README.md:638-643 is where someone who installed muezzin on a Windows box reads what
    the installer did to their network: "A Windows install opens both ports to the local
    subnet on any firewall profile... The two rules are named for what they let through:
    `muezzin panel` for the page on 8020, and `muezzin media` for the recordings on 8010.
    So what the installer actually did is one line to read back: `netsh advfirewall firewall
    show rule name="muezzin panel"`". Every piece of that is a fact about lines in two other
    files, and none of it was joined to them: the names come from the add lines in
    `muezzin-setup.iss`, the ports from the loop in install.ps1 that opens the same rules by
    number, and the profile and subnet wording from `profile=any` and `remoteip=localsubnet`
    on those add lines.

    The quiet direction is the rename and the move. Rename a rule in the installer, and the
    README sends the reader to `show rule name="muezzin panel"`, which answers "No rules
    match" while a rule under the new name sits open on the local subnet. Move the page to
    another port and the bullet goes on calling 8020 the page. Narrow a rule to one profile
    and the paragraph keeps explaining that a home network filed as Public is covered.

    Nothing here is frozen: the names are read from the installer rather than remembered, the
    ports from the manual install's own loop, and the profile and subnet checks only fire on
    the wording the README actually uses - so renaming the rules in both installers,
    SECURITY.md and the README together is one edit that passes."""

    readme = (HERE / "README.md").read_text(encoding="utf-8-sig")
    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    named, ports, dialed, any_profile, local_subnet = (
        _the_firewall_rules_the_readme_describes(readme))

    opened = _the_rules_the_setup_installer_opens()
    assert opened, "the setup installer no longer opens anything through the firewall"
    assert set(named) == opened, (
        f"the README explains {' and '.join(sorted(set(named)))} as what the install opened, "
        f"while the installer opens {' and '.join(sorted(opened))}")

    manual = _the_ports_the_manual_install_opens()
    assert manual, "install.ps1 no longer spells out the rules it puts up"
    assert set(ports) == set(manual), (
        f"the README numbers the rules {' and '.join(sorted(ports))}, and the manual install "
        f"opens {' and '.join(sorted(manual))}")
    for rule, said in ports.items():
        assert said == manual[rule], (
            f"the README calls {rule} the thing on {said} and the install opens that rule on "
            f"{manual[rule]}")

    assert dialed, ("the README stops handing the reader a line to read the rules back with, "
                    "which is the only place the install's firewall work is checkable")
    assert set(dialed) <= set(named), (
        f"the README tells a reader to ask the firewall for {' and '.join(sorted(dialed))}, "
        f"names it never introduced: {' and '.join(sorted(named))}")

    adds = [line for line in setup.splitlines() if "firewall add rule" in line]
    if any_profile:
        wide = [line for line in adds if "profile=any" in line]
        assert len(wide) == len(adds), (
            f"the README says the install opens its rules on any firewall profile and "
            f"{len(adds) - len(wide)} of its {len(adds)} add lines no longer does, which is "
            "the sentence explaining why a network Windows files as Public still works")
    if local_subnet:
        scoped = [line for line in adds if "remoteip=localsubnet" in line]
        assert len(scoped) == len(adds), (
            f"the README says the rules reach the local subnet and {len(adds) - len(scoped)} "
            f"of the installer's {len(adds)} add lines no longer scope themselves that way")


def test_the_readme_firewall_guard_follows_the_rules_being_renamed():
    """Pairing, not frozen names: a README naming a rule the installer never opens reads
    wrong, and the same edit carried through both installers and the page reads as one
    change. Built from literal pieces so this file cannot match its own patterns."""

    def verdict(named, ports, dialed, opened, manual, adds):
        problems = []
        if set(named) != opened:
            problems.append("names")
        if set(ports) != set(manual):
            problems.append("portset")
        if any(ports[rule] != manual[rule] for rule in set(ports) & set(manual)):
            problems.append("ports")
        if not set(dialed) <= set(named):
            problems.append("dial")
        if sum(1 for line in adds if "profile=any" in line) != len(adds):
            problems.append("profile")
        return problems

    shipped_names = ["muezzin " + "panel", "muezzin " + "media"]
    shipped_adds = ['add rule name=""muezzin panel"" profile=any',
                    'add rule name=""muezzin media"" profile=any']
    assert verdict(shipped_names, {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   [shipped_names[0]], set(shipped_names),
                   {shipped_names[0]: 8020, shipped_names[1]: 8010}, shipped_adds) == [], \
        "the page and the installers as shipped were refused"
    assert verdict(["muezzin " + "radio"], {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   ["muezzin " + "radio"], set(shipped_names),
                   {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   shipped_adds) == ["names"], \
        "a page naming a rule nobody opens has to read wrong"
    assert verdict(shipped_names, {shipped_names[0]: 8080, shipped_names[1]: 8010},
                   [shipped_names[0]], set(shipped_names),
                   {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   shipped_adds) == ["ports"], \
        "a page calling a rule the thing on a port the install does not open it on has to " \
        "read wrong"
    renamed = ["muezzin " + "page", "muezzin " + "clips"]
    renamed_adds = ['add rule name=""muezzin page"" profile=any',
                    'add rule name=""muezzin clips"" profile=any']
    assert verdict(renamed, {renamed[0]: 8020, renamed[1]: 8010}, [renamed[0]],
                   set(renamed), {renamed[0]: 8020, renamed[1]: 8010},
                   renamed_adds) == [], \
        "the rules renamed in both installers and in the page are one edit, and it has to pass"
    assert verdict(renamed, {renamed[0]: 8020, renamed[1]: 8010}, [shipped_names[0]],
                   set(renamed), {renamed[0]: 8020, renamed[1]: 8010},
                   renamed_adds) == ["dial"], \
        "a page that renamed its rules but still hands the reader the old name to ask the " \
        "firewall for has to read wrong"
    assert verdict(shipped_names, {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   [shipped_names[0]], set(shipped_names),
                   {shipped_names[0]: 8020, shipped_names[1]: 8010},
                   ['add rule name=""muezzin panel"" profile=private',
                    'add rule name=""muezzin media"" profile=any']) == ["profile"], \
        "a rule narrowed to one profile under a page still promising any profile has to " \
        "read wrong"


def _the_figure_the_pyproject_prices():
    """pyproject.toml:80-84 justifies writing the rule set out by naming what the default set
    would add: "ruff 0.17.6's own set reports 246 further findings here".

    Returns (the ruff version named, the number of findings it claims), or None when the comment
    no longer states both."""

    text = (HERE / "pyproject.toml").read_text(encoding="utf-8-sig")
    claim = re.search(r"ruff (\d+\.\d+\.\d+)'s own set reports (\d+) further findings", text)
    if not claim:
        return None
    return claim.group(1), int(claim.group(2))


def _what_the_default_set_reports():
    """The same two facts measured: the ruff this environment runs, and what it reports over the
    repository when pyproject.toml is ignored (`--isolated`), which is its own default set.

    Returns (version, number of findings), or None if ruff is not installed here."""

    import subprocess
    import sys

    version = subprocess.run([sys.executable, "-m", "ruff", "--version"], cwd=HERE,
                             capture_output=True, text=True, check=False)
    if version.returncode != 0:
        return None
    report = subprocess.run([sys.executable, "-m", "ruff", "check", "--isolated",
                            "--statistics"], cwd=HERE, capture_output=True,
                            text=True, check=False)
    named = re.search(r"ruff (\d+\.\d+\.\d+)", version.stdout or "")
    counted = re.search(r"Found (\d+) errors", report.stdout or "")
    if not named or not counted:
        return None
    return named.group(1), int(counted.group(1))


def test_the_default_set_the_pyproject_prices_is_the_one_ruff_reports():
    """pyproject.toml:73-85 turns its back on ruff's default rule set, and the argument is a
    number: "ruff 0.17.6's own set reports 246 further findings here", followed by "a job that
    reports 246 things nobody intends to fix reports nothing at all".

    That number is why a contributor accepts a four-family rule set instead of asking for the
    defaults. It was written down once and nothing measured it again, so the claim drifted: the
    repository has grown, and the 141 findings in the comment until now - attributed to an
    unnamed 0.17 - is not what the default set reports over this tree.

    So the figure and the version it is attributed to are compared with what the ruff in this
    environment actually reports over the repository with `--isolated`. The guard is a pairing,
    not a freeze: a rule set widened, a ruff upgraded, or a few dozen lines of code added all
    move the number, and the comment has to be moved with them in the same change."""

    priced = _the_figure_the_pyproject_prices()
    assert priced is not None, (
        "the comment no longer states a ruff version and the findings its default set "
        "reports, and those two figures are what this check measures")
    reported = _what_the_default_set_reports()
    assert reported is not None, (
        "ruff is not runnable here, and the number in pyproject.toml is a claim about ruff")
    named, claimed = priced
    installed, found = reported
    assert named == installed, (
        f"pyproject.toml prices the default set of ruff {named} while this environment runs "
        f"{installed}: the figure below that version is nobody's measurement")
    assert claimed == found, (
        f"pyproject.toml says ruff's own set reports {claimed} further findings here and it "
        f"reports {found}: the number is the whole argument for the four families above, and a "
        "stale one argues for nothing")


def test_the_default_set_figure_guard_follows_an_upgraded_ruff():
    """Pairing, not a frozen count: code that gains findings while the comment still states the
    old number reads wrong, and so does a comment pricing a version nobody runs; a number
    a version moved together with the code read right. Built from literal pieces so this file
    cannot match the comment it quotes."""

    def verdict(named, claimed, installed, found):
        return named == installed and claimed == found

    shipped = ("0.17" + ".6", 246, "0.17" + ".6", 246)
    assert verdict(*shipped), "the file as shipped was refused"
    assert not verdict("0.17" + ".6", 141, "0.17" + ".6", 246), \
        "a figure that no longer matches what the default set reports reads wrong"
    assert not verdict("0.16" + ".9", 246, "0.17" + ".6", 246), \
        "a figure priced against a ruff nobody runs reads wrong"
    assert verdict("0.18" + ".0", 246 + 12, "0.18" + ".0", 246 + 12), \
        "an upgrade and a recount in one change have to pass"


def _the_version_words_the_build_demands():
    """The two halves of one sentence, written in two files.

    `build.ps1:87-89` asks the finished exe `--version` and refuses the build unless the
    answer is exactly `muezzin $release`, because the name on disk proves nothing about the
    bytes under it. `cli.py:867` is what answers, as argparse's `version=` string:
    `f"muezzin {release_version()}"`. Both files write the words before the number by
    hand.

    Returns (the words the build script demands, the words the program prints), or None
    when either half stopped being readable."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8-sig")
    demanded = re.search(r'\$says -ne "([^"]*)\$release"', build)
    cli = (HERE / "src" / "muezzin" / "cli.py").read_text(encoding="utf-8-sig")
    printed = re.search(r'version=f"([^"]*)\{release_version\(\)\}"', cli)
    if not demanded or not printed:
        return None
    return demanded.group(1), printed.group(1)


def test_the_version_the_build_script_asks_for_is_the_version_the_program_gives():
    """A build that cannot say which try it is gets thrown away by build.ps1:90, and that
    refusal is only worth having if the string it compares against is the string the
    program actually prints. Three places hold that sentence: the words before
    `$release` in build.ps1:88, the words before `{release_version()}` in cli.py:867, and
    the answer `--version` gives from this checkout. Nothing joined them, so a rewording
    of the version line - the kind of thing that goes in while fixing how the panel's
    bottom line reads - leaves every future Windows build dying on `refusing to build a
    setup file that names it`, naming the exe as a liar when only the two spellings of the
    prefix moved.

    So the two literals are read back against each other, and against the live answer, and
    the prefix has to be the whole line up to the version the stamp carries."""

    from muezzin import release_version

    words = _the_version_words_the_build_demands()
    assert words is not None, (
        "either build.ps1's `--version` self-check or cli.py's `version=` string stopped "
        "being readable, and those two are what this compares")
    demanded, printed = words
    assert demanded == printed, (
        f"build.ps1 refuses anything but {demanded!r}+the release, and the program calls "
        f"itself {printed!r}+the release: the build would refuse its own output")

    import subprocess
    import sys

    answer = subprocess.run([sys.executable, "-m", "muezzin", "--version"],
                            capture_output=True, text=True, cwd=HERE, check=False)
    assert answer.returncode == 0, f"`muezzin --version` failed: {answer.stderr.strip()}"
    said = answer.stdout.strip()
    assert said == demanded + release_version(), (
        f"`muezzin --version` answers {said!r}, which is not what build.ps1 holds the exe "
        f"to: {demanded!r} then {release_version()!r}")


def test_the_version_line_guard_follows_the_words_being_reworded():
    """Pairing, not a frozen prefix. Built from literal pieces so this file cannot match
    the two strings it is comparing."""

    def verdict(demanded, printed, answer):
        problems = []
        if demanded != printed:
            problems.append(f"{demanded!r} against {printed!r}")
        if answer != demanded + "0.2.0":
            problems.append(f"the program answers {answer!r}")
        return problems

    today = ("muezzin ", "muezzin ", "muezzin " + "0.2.0")
    assert not verdict(*today), f"the repo as shipped was refused: {verdict(*today)}"
    assert verdict("muezzin ", "muezzin version ", "muezzin version 0.2.0"), \
        "a version line reworded in the program alone reads wrong"
    assert verdict("muezzin build ", "muezzin ", "muezzin 0.2.0"), \
        "a self-check demanding more than the program says reads wrong"
    assert verdict("muezzin ", "muezzin ", "muezzin 0.2.0-r9"), \
        "the answer's own version moving away from what is stamped reads wrong"
    together = ("muezzin version ", "muezzin version ", "muezzin version 0.2.0")
    assert not verdict(*together), \
        "the words reworded in the build script and in the program together has to pass"


def _the_payload_names_the_build_script_stages():
    """The names build.ps1 copies into its stage folder, as {line: name}.

    Stage is a build leftover with no schema: the script decides the names, and the only prose
    about it is the comment at the top of the stage block in build.ps1, which says the wrapper
    keeps its own name there and the setup program renames it later."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    staged = {}
    for number, line in enumerate(build.splitlines(), 1):
        for hit in re.finditer(r'\(Join-Path \$stage "([^"]+)"\)', line):
            staged[number] = hit.group(1)
    return staged


def _the_payload_names_the_setup_program_reaches_for():
    """The names the `.iss` reads out of the stage folder with `{#StageDir}`, as {line: name}.

    The other `[Files]` rows read the licence and the documents straight from the repository,
    and the guard ignores those: only the stage is built rather than shipped."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    asked = {}
    for number, line in enumerate(setup.splitlines(), 1):
        for hit in re.finditer(r'Source: "\{#StageDir\}\\([^"]+)"', line):
            asked[number] = hit.group(1)
    return asked


def test_the_payload_the_build_stages_is_the_payload_the_setup_program_installs():
    """`build.ps1` fills its stage folder with three files and then hands the folder to Inno's
    compiler; `muezzin-setup.iss` reaches into it by name under `[Files]`. Those two name lists
    are the whole interface between the two files, and nothing compared them.

    Rename one side and the build stays green until someone actually runs it: `iscc` fails on a
    missing `Source:` with a message about the `.iss`, so the failure names the wrong file, and
    the other direction - a payload quietly dropped from `[Files]` - produces an installer that
    compiles, ships, and starts a service whose wrapper is not in the program folder.

    So the two lists have to be the same set: everything the build stages is installed, and
    everything the installer installs is staged."""

    staged = set(_the_payload_names_the_build_script_stages().values())
    asked = set(_the_payload_names_the_setup_program_reaches_for().values())
    assert len(staged) >= 3, (
        f"the build script came out staging {sorted(staged)}: this test stopped reading it")
    assert len(asked) >= 3, (
        f"the setup program came out reaching for {sorted(asked)}: this test stopped reading it")

    uninstalled = sorted(staged - asked)
    assert not uninstalled, (
        f"the build stages {uninstalled}, which the setup program never installs: the payload "
        "folder holds a file no installer ever ships")
    missing = sorted(asked - staged)
    assert not missing, (
        f"the setup program installs {missing}, which the build never stages: iscc would fail on "
        "a missing Source, naming the .iss rather than the script that stopped putting it there")


def test_the_stage_payload_guard_follows_a_payload_being_renamed():
    """The pairing is not a ban on the three names. A payload renamed in the build script and in
    the setup program together reads as one thing; renamed on one side only does not. Built from
    pieces so neither file can hold this test's own name."""

    def disagrees(staged, asked):
        return sorted(staged - asked) + sorted(asked - staged)

    today_staged = set(_the_payload_names_the_build_script_stages().values())
    today_asked = set(_the_payload_names_the_setup_program_reaches_for().values())
    assert not disagrees(today_staged, today_asked), (
        f"today's stage and today's installer already disagree: {disagrees(today_staged, today_asked)}")

    wrapper = "WinSW" + "-x64.exe"
    moved = (today_staged - {wrapper}) | {"winsw" + "-x64.exe"}
    assert disagrees(moved, today_asked), (
        "the wrapper was renamed in the build script alone and the setup program still reaches "
        "for the old name")
    carried = (today_asked - {wrapper}) | {"winsw" + "-x64.exe"}
    assert not disagrees(moved, carried), (
        "the same name was written into both files and this has to read as fine")


def _the_files_the_ignore_file_carries_back():
    """The `!media/...` exceptions in `.gitignore`, as {line: path}.

    The folder is ignored wholesale (`media/*`) because it holds other people's recitations,
    and the exceptions are the only way anything in it can be committed at all."""

    ignore = (HERE / ".gitignore").read_text(encoding="utf-8")
    carried = {}
    for number, line in enumerate(ignore.splitlines(), 1):
        hit = re.fullmatch(r"!(media/[A-Za-z0-9_.-]+)", line.strip())
        if hit:
            carried[number] = hit.group(1)
    return carried


def _the_files_the_media_folder_commits():
    """The paths git actually tracks under `media/`, read from the index."""

    import subprocess

    listed = subprocess.run(["git", "ls-files", "media"], cwd=HERE, capture_output=True,
                            text=True, check=True)
    return set(listed.stdout.split())


def test_the_files_the_ignore_file_carries_back_are_the_files_the_media_folder_commits():
    """`media/*` is gitignored - the folder holds recordings of real qaris, and the repository
    has no business carrying them - and three `!media/...` lines are what let anything at all
    into it: the folder's own README and the two short generated tones the README tells a
    first-time user to play.

    Nothing joined the exceptions to the index. Drop a tone from the repository and the
    exception, with its sentence explaining why the file is checked in, stays behind as a fossil
    that promises a file the clone does not have; add a third tone without writing its exception
    and `git add media` declines it silently, so the README walks a reader to a file that only
    exists on the machine that generated it.

    So the two lists have to be the same set, the folder's own README excepted because it is the
    page standing in the folder rather than one of the files the folder is for."""

    carried = set(_the_files_the_ignore_file_carries_back().values())
    committed = _the_files_the_media_folder_commits()
    assert len(carried) >= 2, (
        f"the ignore file came out carrying back {sorted(carried)}: this test stopped reading it")
    assert len(committed) >= 2, (
        f"the index came out holding {sorted(committed)} under media/: this test stopped reading it")

    fossil = sorted(carried - committed)
    assert not fossil, (
        f"the ignore file carries back {fossil}, which is not in the index: the exception and its "
        "sentence explain a file no clone gets")
    untracked = sorted(committed - carried - {"media/README.md"})
    assert not untracked, (
        f"the index holds {untracked} under media/, which the ignore file never carries back: the "
        "file is tracked by accident or was added before the folder was ignored")


def test_the_media_exception_guard_follows_a_tone_being_added():
    """The pairing is not a ban on the two tone names. A tone added with its exception written in
    the same edit reads as one thing; a tone added without one does not. Built from pieces so
    this file cannot match the ignore file's own patterns."""

    def disagrees(carried, committed):
        return sorted(carried - committed) + sorted(committed - carried - {"media/READ" + "ME.md"})

    today_carried = set(_the_files_the_ignore_file_carries_back().values())
    today_committed = _the_files_the_media_folder_commits()
    assert not disagrees(today_carried, today_committed), (
        f"today's exceptions and today's index already disagree: {disagrees(today_carried, today_committed)}")

    tone = "media/test-bell" + ".wav"
    assert disagrees(today_carried, today_committed | {tone}), (
        "a tone was committed with no exception carrying it back and this has to read as wrong")
    assert not disagrees(today_carried | {tone}, today_committed | {tone}), (
        "the exception was written in the same edit and this has to read as fine")


def _the_packages_the_package_declares():
    """The distribution names pyproject lists under `[project] dependencies`."""

    pyproject = (HERE / "pyproject.toml").read_text(encoding="utf-8")
    project = pyproject.split("[project]", 1)[1]
    body = re.search(r"dependencies\s*=\s*\[(.*?)\]", project, re.DOTALL)
    assert body, "pyproject no longer lists dependencies where this test reads them"
    return {hit.group(1) for hit in re.finditer(r'"([A-Za-z0-9_.-]+)[^"]*"', body.group(1))}


def _the_modules_those_packages_provide():
    """The import names behind those distribution names, read from each installed package's
    own metadata rather than guessed from its spelling - `PyYAML` is imported as `yaml`."""

    from importlib import metadata

    provided = set()
    for dist in _the_packages_the_package_declares():
        names = []
        try:
            names = (metadata.distribution(dist).read_text("top_level.txt") or "").split()
        except metadata.PackageNotFoundError:
            raise AssertionError(
                f"{dist} is declared but not installed, so this test cannot ask what it imports as")
        if not names:
            names = [dist.lower().replace("-", "_")]
        provided.update(name for name in names if not name.startswith("_"))
    return provided


def _the_third_party_modules_the_code_imports():
    """Every top-level module `src/muezzin` imports that is neither the standard library nor
    this package itself."""

    import ast
    import sys

    library = set(sys.stdlib_module_names)
    imported = set()
    for source in sorted((HERE / "src" / "muezzin").glob("*.py")):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                roots = [node.module.split(".")[0]]
            else:
                continue
            imported.update(root for root in roots if root not in library and root != "muezzin")
    return imported


def _the_modules_the_build_collects():
    """The package names the PyInstaller spec hands to `collect_data_files` or
    `collect_submodules` - how a dependency earns a place without being imported."""

    spec = (HERE / "packaging" / "windows-service" / "muezzin.spec").read_text(encoding="utf-8")
    return {hit.group(1) for hit in re.finditer(
        r"collect_(?:data_files|submodules)\(\s*[A-Za-z_]*[\"']([A-Za-z0-9_.-]+)[\"']", spec)}


def test_the_modules_the_code_imports_are_the_packages_the_package_declares():
    """pyproject's `dependencies` is the only thing standing between an import in `src/muezzin`
    and a machine that has nothing installed: pip reads it, `pip install -e .` builds from it,
    and the container image installs the package rather than this repository's wishes.

    Nothing joined it to the source. Add an import to a backend and the suite still passes - it
    runs in a working venv - while the built exe and the image both die at start with
    `ModuleNotFoundError`, in the exe case on a machine nobody can walk over to. The other
    direction matters too: a dependency nobody imports any more is installed on every
    container and frozen into every exe forever.

    So each third-party module the source imports has to be provided by a declared package, and
    each module a declared package provides has to be imported by the source or handed to
    `collect_data_files`/`collect_submodules` in the PyInstaller spec, which is where `tzdata`
    earns its place: it carries no import, it is collected as data files because Windows has no
    system zone database."""

    imported = _the_third_party_modules_the_code_imports()
    provided = _the_modules_those_packages_provide()
    assert len(imported) >= 3, (
        f"the source came out importing {sorted(imported)} third-party modules: this test "
        "stopped reading the imports")
    assert len(provided) >= 3, (
        f"the declared packages came out providing {sorted(provided)}: this test stopped "
        "reading pyproject")

    missing = sorted(imported - provided)
    assert not missing, (
        f"src/muezzin imports {missing}, which no package in pyproject's dependencies provides: "
        "the suite passes in a working venv while the built exe and the image fail at import")
    unasked = sorted(m for m in provided - imported
                     if m not in _the_modules_the_build_collects())
    assert not unasked, (
        f"pyproject declares {unasked}, which the source never imports and the build never "
        "collects: it is installed and frozen for nothing")


def test_the_dependency_guard_follows_an_import_being_added():
    """The pairing is not a ban on new dependencies. A package added with its import written in
    the same edit reads as one thing; an import with nothing declaring it does not. Built from
    pieces so this file cannot name a real dependency."""

    def disagrees(imported, provided, collected):
        return (sorted(imported - provided)
                + sorted(m for m in provided - imported if m not in collected))

    imported = _the_third_party_modules_the_code_imports()
    provided = _the_modules_those_packages_provide()
    collected = _the_modules_the_build_collects()
    assert not disagrees(imported, provided, collected), (
        f"today's imports and today's dependencies already disagree: "
        f"{disagrees(imported, provided, collected)}")

    fresh = "colour" + "-picker"
    assert disagrees(imported | {fresh}, provided, collected), (
        "an import was added with nothing declaring it and this has to read as wrong")
    assert not disagrees(imported | {fresh}, provided | {fresh}, collected), (
        "the dependency was written in the same edit and this has to read as fine")
    assert disagrees(imported, provided | {fresh}, collected), (
        "a package is declared that the source never imports and the build never collects, "
        "and this has to read as wrong")
    assert not disagrees(imported, provided | {fresh}, collected | {fresh}), (
        "the package is collected by the build in the same edit, which has to read as fine")


def _the_payload_the_build_leaves_for_the_scaffolding():
    """What step 3 of build.ps1 puts in the scaffolding folder, as {name: [lines]}.

    Only the copies that name a destination - `Copy-Item $exe (Join-Path $out "muezzin.exe")` -
    count as payload. The line that carries install.ps1 and uninstall.ps1 along hands them over
    under their own names, and nobody reads them back out."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    staged = {}
    for number, line in enumerate(build.splitlines(), 1):
        for hit in re.finditer(r'\(Join-Path \$out "([^"]+)"\)', line):
            staged.setdefault(hit.group(1), []).append(number)
    return staged


def _the_payload_the_scaffolding_script_copies():
    """What install.ps1 reaches for in the folder it is standing in, as {name: [lines]}."""

    install = (PACKAGING / "install.ps1").read_text(encoding="utf-8")
    asked = {}
    for number, line in enumerate(install.splitlines(), 1):
        for hit in re.finditer(r'\(Join-Path \$here "([^"]+)"\)', line):
            asked.setdefault(hit.group(1), []).append(number)
    return asked


def test_the_payload_the_build_leaves_is_the_payload_the_scaffolding_script_installs():
    """build.ps1 has two routes out. Step 4 stages a folder for Inno, which round 86 paired with
    the setup program; step 3 assembles `dist/muezzin-service/muezzin-service-<release>` with the
    program, the wrapper renamed to its service name, and the wrapper's xml, because a tester who
    wants to see the four moving parts separately runs install.ps1 from that folder.

    Nothing joined that folder to the script standing in it. Drop a `Copy-Item` from step 3 and
    install.ps1 throws at its copy with a message about a path, three steps after the build that
    stopped producing it; add a fifth file to the folder that the script never copies, and the
    scaffolding route quietly installs something the wizard route does not, which is the whole
    reason both routes exist to be compared."""

    staged = _the_payload_the_build_leaves_for_the_scaffolding()
    asked = _the_payload_the_scaffolding_script_copies()
    assert len(staged) >= 3, (
        f"the build came out leaving {sorted(staged)} in the scaffolding folder: this test "
        "stopped reading step 3")
    assert len(asked) >= 3, (
        f"install.ps1 came out copying {sorted(asked)}: this test stopped reading it")

    uninstalled = sorted(set(staged) - set(asked))
    assert not uninstalled, (
        f"the build leaves {uninstalled} in the scaffolding folder, which install.ps1 never "
        "copies: the folder holds a part the scaffolding route leaves on disk unused")
    unbuilt = sorted(set(asked) - set(staged))
    assert not unbuilt, (
        f"install.ps1 copies {unbuilt} from its own folder, which the build never assembles: "
        "the script fails at the copy line, naming a path rather than the build step")


def test_the_scaffolding_payload_guard_follows_a_file_being_renamed():
    """The pairing is not a ban on renaming the payload. A name changed in build.ps1 and
    install.ps1 in the same edit reads as one thing; a name changed on one side does not. Built
    from pieces so this file cannot match either script's own strings."""

    def disagrees(staged, asked):
        return sorted(set(staged) - set(asked)) + sorted(set(asked) - set(staged))

    staged = set(_the_payload_the_build_leaves_for_the_scaffolding())
    asked = set(_the_payload_the_scaffolding_script_copies())
    assert not disagrees(staged, asked), (
        f"today's folder and today's script already disagree: {disagrees(staged, asked)}")

    moved = "muezzin" + "-service.exe"
    assert disagrees(staged - {moved}, asked), (
        "the build stopped leaving one payload file and this has to read as wrong")
    assert not disagrees(staged - {moved}, asked - {moved}), (
        "the same file was dropped from both halves in one edit, which has to read as fine")
    extra = "muezzin" + "-service-helper.xml"
    assert disagrees(staged | {extra}, asked), (
        "a file was added to the folder the script never copies and this has to read as wrong")


def _the_names_the_setup_program_reads():
    """Every `{#Name}` the Inno source reads, as {name: [lines]}."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8")
    read = {}
    for number, line in enumerate(setup.splitlines(), 1):
        for hit in re.finditer(r"\{#([A-Za-z][A-Za-z0-9_]*)\}", line):
            read.setdefault(hit.group(1), []).append(number)
    return read


def _the_names_the_setup_program_defends():
    """The names the Inno source supplies for itself, from its own `#define` and `#ifndef`
    lines, as {name: [lines]}. Those are the names that survive a build that does not pass them."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8")
    guarded = {}
    for number, line in enumerate(setup.splitlines(), 1):
        hit = re.match(r"\s*#(?:ifndef|define)\s+([A-Za-z][A-Za-z0-9_]*)", line)
        if hit:
            guarded.setdefault(hit.group(1), []).append(number)
    return guarded


def _the_names_the_build_hands_the_setup_program():
    """The `/DName=value` arguments build.ps1 puts on the ISCC command line, as
    {name: [lines]} - the only way the release the build was told to stamp reaches the
    installer."""

    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    handed = {}
    for number, line in enumerate(build.splitlines(), 1):
        for hit in re.finditer(r'"/D([A-Za-z][A-Za-z0-9_]*)=', line):
            handed.setdefault(hit.group(1), []).append(number)
    return handed


def test_the_names_the_setup_program_reads_are_the_names_the_build_hands_it():
    """`build.ps1:149` runs ISCC with `/DVersion=$release` and `/DStageDir=$stage`; the
    .iss reads `{#Version}` and `{#StageDir}`, and keeps an `#ifndef` fallback for both.

    The two halves are spelled by hand in two files, and the failure is quiet in both
    directions. Rename the read side - `{#Version}` to `{#Release}` - and ISCC still
    compiles: the fallback at :57 supplies `0.0.0-dev`, so the setup file calls itself
    `muezzin-0.0.0-dev-setup.exe` and Programs and Features repeats it, while the build
    printed `dist/muezzin-0.2.0-r3-setup.exe` and the stamp inside the exe says r3. The
    other way, a `/D` the .iss stopped reading is a release nobody can find on the
    artifact. And a name read with no `/D` and no fallback is the one loud case: ISCC
    refuses to compile it."""

    read = _the_names_the_setup_program_reads()
    guarded = _the_names_the_setup_program_defends()
    handed = _the_names_the_build_hands_the_setup_program()
    assert len(read) >= 3, (
        f"the setup program came out reading {sorted(read)}: this test stopped reading it")
    assert len(handed) >= 2, (
        f"the build came out handing {sorted(handed)}: this test stopped reading its ISCC line")

    unexplained = sorted(name for name in read if name not in handed and name not in guarded)
    assert not unexplained, (
        f"the setup program reads {unexplained}, which the build never hands it and its own "
        "#define block never supplies: ISCC refuses to compile the file")
    ignored = sorted(name for name in handed if name not in read)
    assert not ignored, (
        f"the build hands the setup program {ignored}, which it never reads: whatever the build "
        "was told to stamp is dropped on the floor and the artifact names itself by its fallback")


def test_the_setup_program_define_guard_follows_a_rename():
    """A name renamed on both sides stays fine; renamed on one side does not. Built from
    literal pieces so this file cannot match either file's own strings."""

    def disagreements(read, guarded, handed):
        missing = sorted(name for name in read if name not in handed and name not in guarded)
        dropped = sorted(name for name in handed if name not in read)
        return missing + dropped

    read = set(_the_names_the_setup_program_reads())
    guarded = set(_the_names_the_setup_program_defends())
    handed = set(_the_names_the_build_hands_the_setup_program())
    assert not disagreements(read, guarded, handed), (
        f"today's two files already disagree: {disagreements(read, guarded, handed)}")

    version = "Ver" + "sion"
    assert not disagreements(read - {version}, guarded | {version}, handed - {version}), (
        "the fallback block took over the name and the build stopped handing it, which is one "
        "decision and has to read as fine")
    assert disagreements(read - {version}, guarded, handed), (
        "the setup program stopped reading the name the build stamps and this has to read as wrong")
    assert disagreements(read | {"St" + "age"}, guarded, handed), (
        "the setup program read a name nobody hands it and has no fallback for, and that has to "
        "read as wrong")


def _the_documents_the_setup_program_ships_from_the_repo():
    """The `[Files]` rows that read straight out of the repository rather than out of the
    stage folder, as {path as the .iss spells it: [lines]}.

    The `{#StageDir}` rows are the built payload, and another guard already pairs those with
    what `build.ps1` stages; these rows are checked-in files, copied as they sit."""

    setup = (PACKAGING / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    shipped = {}
    for number, line in enumerate(setup.splitlines(), 1):
        hit = re.search(r'Source: "([^"{][^"]*)"', line)
        if hit:
            shipped.setdefault(hit.group(1), []).append(number)
    return shipped


def test_the_documents_the_setup_program_ships_are_files_the_repository_has():
    """`muezzin-setup.iss:146-150` copies the licence and four documents out of the
    repository, by a path written relative to the `.iss` itself: `..` `..` LICENSE, and so on.

    Nothing checked that those paths lead somewhere. Inno treats a missing `Source:` as a hard
    error, but it treats it at the last step of the build, after PyInstaller has frozen the exe
    and `iscc` has already run for a minute, and the message names the `.iss` instead of the
    file that moved. So a document renamed during a docs cleanup costs someone a full build
    before they find out which name the setup program is still holding - and on a machine
    without Inno at all it costs nothing until the release simply never appears.

    The paths are therefore resolved the way Inno resolves them, against the folder the `.iss`
    stands in, and each one has to be a file that is there today."""

    shipped = _the_documents_the_setup_program_ships_from_the_repo()
    assert len(shipped) >= 5, (
        f"the setup program came out shipping {sorted(shipped)}: this test stopped reading its "
        "[Files] rows")

    iss = PACKAGING / "muezzin-setup.iss"
    missing = sorted(path for path in shipped if not (iss.parent / path).exists())
    assert not missing, (
        f"the setup program ships {missing}, which is not in the repository: iscc fails on the "
        "last step of the build and blames the .iss")


def test_the_shipped_document_guard_follows_a_file_being_moved():
    """A row that still leads at a real file reads fine; the same row aimed at a name the
    repository does not have does not. Built from literal pieces so this file cannot match
    the `.iss` rows it is checking."""

    back = chr(92)

    def resolve(iss: pathlib.Path, paths):
        return sorted(path for path in paths if not (iss.parent / path).exists())

    iss = PACKAGING / "muezzin-setup.iss"
    shipped = set(_the_documents_the_setup_program_ships_from_the_repo())
    assert not resolve(iss, shipped), (
        f"today's setup program already points at a file that is not there: {resolve(iss, shipped)}")

    licence = ".." + back + ".." + back + "LICENS" + "E"
    assert not resolve(iss, {licence}), "the licence is in the repository, so it has to resolve"
    assert resolve(iss, {licence + "Es.md"}), (
        "a document the setup program still names after it was renamed has to read as wrong")
