"""A web page for the running daemon: times, schedule, speakers, and the YAML.

This is deliberately not a management "platform". It is one page, served by the
daemon itself, that answers the four questions a setup session actually asks:
did I get the times right, what is going to fire and when, is this speaker
alive, and can I change my mind without opening an editor. The YAML stays the
source of truth - the page edits the file rather than a database, so everything
here is also what `muezzin times` and `muezzin next` would show you.

No auth: like the media server, it is a LAN tool and binds 0.0.0.0. Start it on
a trusted network, or with --read-only on a shared one. Writes are refused if a
browser sends them from another origin, which stops a page your family happens
to visit from editing the profile - it is a guard, not access control.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import http.server
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import yaml

from . import calc, fileserve, geocode, hijri, localplay, net, release_version, yamledit
from .backends import KINDS, call_level, lead_for, scan_speakers
from .config import (
    AUDIO_SUFFIXES,
    MAX_RANDOM_PICKS,
    STARTER_LATITUDE,
    STARTER_LONGITUDE,
    STARTER_TIMEZONE,
    load_profile,
    uses_starter_location,
    valid_host,
    zone_of,
)
from .page import PAGE
from .scheduler import PRAYER_KEYS, Runner, clock_hours, printed_minute, upcoming

log = logging.getLogger("muezzin.web")

# The page is for one household, and a port with no auth should not allocate
# whatever a client asks for, so an upload stops well short of a feature film.
MAX_UPLOAD = 64 * 1024 * 1024

# A profile is a few hundred lines of YAML, so anything bigger on the wire is not
# an edit. It also bounds what the parser is asked to hold; see the alias check
# below for why the size alone is not enough.
MAX_CONFIG_BYTES = 64 * 1024

# PyYAML expands an alias into a copy with no limit, so a couple of kilobytes of
# nested anchors is enough to reach a Pi's memory ceiling before the loader can
# object to anything. muezzin profiles do not use aliases - the comment-preserving
# editor would lose them anyway - so the shape is refused rather than parsed.
#
# An anchor or alias only counts where a value may start: after `key:`, after a
# list dash, or inside a flow list. That is what keeps an asterisk in somebody's
# comment, or in the name of a recording, from being mistaken for YAML syntax.
_VALUE_POSITION = r"(?:^[\t ]*[^:#\s][^:]*:[\t ]*|^[\t ]*-[\t ]+|\[[\t ]*|,[\t ]*)"
_ANCHOR_RE = re.compile(_VALUE_POSITION + r"&[\w-]", re.MULTILINE)
_ALIAS_RE = re.compile(_VALUE_POSITION + r"\*[\w-]", re.MULTILINE)


def _uses_aliases(text: str) -> bool:
    """Both halves of the shape that multiplies a document past its own size."""
    body = "\n".join(line.split(" #", 1)[0] for line in text.splitlines())
    return bool(_ANCHOR_RE.search(body)) and bool(_ALIAS_RE.search(body))


# What a recording has to begin with to be believed at all. The suffix is a hint
# the uploader chose; these bytes are what gets handed to a speaker.
_MAGIC = {b"fLaC": "flac", b"OggS": "ogg", b"ID3": "mp3"}


# What the panel writes into `method:` itself. Anything else in that block - an
# angle, an interval - belongs to the person who typed it, so the reply after a
# method change names those rather than letting a number go quietly.
_METHOD_OWN = ("preset", "asr_shadow", "adjustments")


def _sniff_audio(data: bytes) -> str | None:
    """Return the kind of audio the bytes look like, or None if they do not.

    Each test asks for the signature at the offset the format actually puts it
    at, which is not always 0: an mp4-family file starts with a length, and
    `ftyp` only appears at byte 4.
    """
    if data[4:8] == b"ftyp" or data[:4] == b"ftyp":
        return "m4a"                      # m4a, mp4, and most aac files
    if data[:4] == b"RIFF":
        return "wav" if data[8:12] == b"WAVE" else None
    for magic, kind in _MAGIC.items():
        if data[:len(magic)] == magic:
            return kind
    # an mp3 with no ID3 tag starts with a frame sync: 11 set bits
    if len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0:
        return "mp3"
    return None


# What to tell a browser a recording of each kind is. The file's suffix is what
# someone chose to call it; the header is what a decoder is actually being handed,
# so the header decides this - and a kind that is not here is one no browser in
# the house is likely to play, so the answer is a refusal with a reason in it.
CONTENT_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg",
                 "flac": "audio/flac", "m4a": "audio/mp4"}


def _slug(text: str) -> str:
    """An output name a human can read, from a device name."""
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in text.strip())
    return out.strip("-").replace("--", "-") or "output"


def _an_output_named(text: str, name: str) -> str:
    """The one `outputs:` entry in this profile text that carries this name.

    Asking by name is how the page reaches an output - a person types or clicks the name
    they gave it, never a position in the file - so the answer when there is no such
    entry has to be the sentence that says so. It is asked in three places (an output
    being deleted, an output being renamed, and a level being asked for), and each of
    them means the same sentence: the profile the page is holding has no output of that
    name in it.
    """
    row = next((r for r in yamledit.entries(text, "outputs")
                if yamledit.entry_scalar(r, "name") == name), None)
    if row is None:
        raise ValueError(f"no output called {name} in this profile")
    return row


def _fmt(hours) -> str:
    """Decimal local hours -> 'HH:MM', keeping the day marker on times past
    midnight, because an isha at 00:24 is tomorrow and the page should say so."""
    if hours is None:
        return "--:--"
    day = ""
    if hours >= 24.0:
        day, hours = " +1", hours - 24.0
    elif hours < 0:
        day, hours = " -1", hours + 24.0
    h = int(hours)
    # Nearest minute, halves up - the same rule `scheduler.printed_minute` uses for the
    # instant a call is actually handed over at, so the table row here and the "what is
    # coming" row below cannot name two different minutes for one appointment.
    m = int((hours - h) * 60 + 0.5)
    if m == 60:
        h, m = h + 1, 0
        if h == 24:                      # 23:59.6 rounds up a day, and the marker follows
            day = day or " +1"           # a value already marked -1 stays yesterday
    return f"{h % 24:02d}:{m:02d}{day}"


def _numbers(payload: dict) -> tuple[float, float]:
    """Latitude and longitude out of a request, or a reason why there are none.

    Bounded and rounded here, once, because these come from a browser and from a text
    box a person is typing into. A latitude of 91 is a slip of a finger, and letting it
    through would produce a timetable that looks normal for a place that does not exist.
    """
    try:
        latitude = float(payload["latitude"])
        longitude = float(payload["longitude"])
    except (KeyError, TypeError, ValueError):
        raise ValueError('give latitude and longitude as numbers, like "latitude": '
                         '42.1292, "longitude": -80.0851') from None
    if not (abs(latitude) <= 90.0 and abs(longitude) <= 180.0):
        raise ValueError("latitude runs -90 to 90 and longitude -180 to 180, north and "
                         "east being positive")
    return round(latitude, 6), round(longitude, 6)


def _lead_shown(seconds: float):
    """How early this speaker gets the recording, spelled the way a person reads it.

    Eight seconds is 8 on the page, not 8.0; a speaker that was told to start a
    third of a second early still gets its third.
    """
    value = float(seconds)
    return int(value) if value.is_integer() else round(value, 2)


def _asked_level(asked):
    """Turn what the page sent into a level, or say what is wrong with it.

    Checked here, in the request, and not at 5 am: a `volume:` of 40 loads perfectly
    well and a Cast device clamps it to full scale, so the house gets a shout at Fajr
    instead of the background level somebody meant. An empty string or None means not
    saying anything, which is a different sentence from 0 and the only way back to a
    speaker's own default.
    """
    if asked in (None, ""):
        return None
    try:
        level = float(asked)
    except (TypeError, ValueError):
        raise ValueError(f"{asked!r} is not a level; it is a number between 0 and 1")
    if not 0.0 <= level <= 1.0:
        raise ValueError(f"{level} is not a level: a speaker level is a number "
                         "between 0 and 1, like 0.6")
    return level


# The three marks Windows uses to say which part of a file's security it is being
# asked about, and the revision of the text form those parts travel in. The values
# are fixed by the operating system and appear in every example of these calls
# ever written; naming them here is what keeps the calls below readable.
OWNER_SECURITY = 0x00000001
GROUP_SECURITY = 0x00000002
DACL_SECURITY = 0x00000004
ALL_THE_RIGHTS = OWNER_SECURITY | GROUP_SECURITY | DACL_SECURITY
SDDL_REVISION = 1


def _profile_rights(path: Path) -> str | None:
    r"""The rights on the profile, as text an operating system can put back.

    Windows keeps a file's access rules in one object - the owner, the primary
    group, and the access list - and the call for it takes the file's name:
    `GetFileSecurityW` reads that object, `SetFileSecurityW` writes it. (The text
    form, an SDDL string, is what `icacls` and every PowerShell example on the
    internet show, and it is what a person reads in a bug report; going between
    the two forms is what `Convert*SecurityDescriptor*` calls are for.)

    The name of the file matters more than it sounds. The same job can be done
    through an open handle, with `GetSecurityInfo`, and that version is the one
    most code on the internet shows - and on the household machine it was tried on
    on 2026-12-02 it answered `5`, refused, on a file the same process could open,
    read and replace. Asking by name has no such snag, and needs no handle to
    close afterwards.

    None means there is nothing to put back, and the save goes ahead without it.
    Everywhere that is not Windows has no such object on an ordinary file, and a
    file whose rights cannot be read - a profile on a share, a caller with no
    right to ask - is not ours to rewrite either.

    Why this is worth two ctypes calls: a replace does not update a file, it
    retires it, and what takes its place is muezzin's scratch copy with
    muezzin's own rights, inherited from whatever folder the profile sits in.
    Every rule somebody else laid on the profile goes with the old file, and the
    rule an installer grants so the service can write its profile at all is the
    most important rule anybody lays on it. On the household machine on
    2026-12-02 that arrived as a mystery: `BUILTIN\Users:(M)` was on
    `C:\ProgramData\muezzin\muezzin.yaml` after the r26 setup, ordinary saves went
    through all afternoon, and the listing showed the rule gone afterwards with no
    error anywhere - because the first save had quietly taken it off. The machine
    did not notice, because the service's own account also held full control by
    inheritance; a machine that was relying on that one rule would have met
    `muezzin could not save the profile` the morning after its own first save.
    """
    windows = _windows_rights_calls()
    if windows is None:
        return None
    advapi32 = windows.advapi32
    # The first call is a question, not a request: pass no buffer, and Windows
    # says how many bytes the answer would need.
    needed = ctypes.c_uint32(0)
    advapi32.GetFileSecurityW(str(path), ALL_THE_RIGHTS, None, 0,
                              ctypes.byref(needed))
    if not needed.value:
        return None
    buffer = ctypes.create_string_buffer(needed.value)
    written = ctypes.c_uint32(0)
    if not advapi32.GetFileSecurityW(str(path), ALL_THE_RIGHTS, buffer,
                                     needed.value, ctypes.byref(written)):
        return None
    text = ctypes.c_wchar_p()
    if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            buffer, SDDL_REVISION, ALL_THE_RIGHTS, ctypes.byref(text), None):
        return None
    rights = text.value
    windows.kernel32.LocalFree(ctypes.cast(text, windows.handle))
    return rights


def _put_rights_back(path: Path, rights: str) -> None:
    """Hand the profile the rights it had, after the replace moved a new file in.

    Best effort by design, and loud when it fails: the save the person pressed a
    button for has already happened by this point, and losing their change to
    rescue a rule is the worse of the two mistakes. The profile that is left is
    the one muezzin would have created itself, which is a profile the next
    install's grant fixes, so the log says what to look at rather than leaving a
    silent difference between the listing and the installer's promise.

    The owner is the part a service often cannot hand back. Windows only lets an
    account set an owner it is, or belongs to, and a profile laid down by an
    install running as LocalSystem is owned by SYSTEM - which is exactly the
    profile in this story. So the whole descriptor is tried first, and if Windows
    refuses it the access list goes back on its own, because the access list is
    what the incident was about and ownership is not what makes a save fail.
    """
    windows = _windows_rights_calls()
    if windows is None:
        return
    advapi32 = windows.advapi32
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            rights, SDDL_REVISION, ctypes.byref(descriptor), None):
        log.warning("the profile at %s was saved but the access rules it had "
                    "could not be read back as text; if muezzin later says it "
                    "cannot save the profile, its rights need checking", path)
        return
    if not advapi32.SetFileSecurityW(str(path), ALL_THE_RIGHTS, descriptor):
        said = windows.kernel32.GetLastError()
        if not advapi32.SetFileSecurityW(str(path), DACL_SECURITY, descriptor):
            windows.kernel32.LocalFree(descriptor)
            log.warning("the profile at %s was saved but its access rules could "
                        "not be put back (Windows said %d); if muezzin later says "
                        "it cannot save the profile, its rights need checking",
                        path, said)
            return
        windows.kernel32.LocalFree(descriptor)
        log.warning("the profile at %s kept its access rules but not its owner "
                    "(Windows said %d): whoever runs muezzin is not allowed to "
                    "hand ownership of the file back to whoever had it", path, said)
        return
    windows.kernel32.LocalFree(descriptor)


def _windows_rights_calls():
    r"""The handful of Windows calls that read and write a file's access rules.

    They live in one place for two reasons. A test needs to lay an access rule on
    a scratch file and read it back, and a test running on any operating system
    should not have to reach through this much ctypes to do it; and the argument
    types matter enough that declaring them once, correctly, beats trusting each
    caller to remember them. The buffer is where it bites: the object holding a
    file's rights has no size until Windows has been asked for it, so the read is
    two calls and one allocation, and passing a buffer the wrong size in the
    second call is answered by a refusal that reads like a permissions problem.

    Returns None anywhere that is not Windows, so a caller has one question to
    ask. advapi32 owns the four security calls; kernel32 owns the memory those
    calls hand back, which has to be handed back to it, and the number it keeps
    for why a call was refused.
    """
    if sys.platform != "win32" or not hasattr(ctypes, "windll"):
        return None
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    handle_type = ctypes.c_void_p
    out_handle = ctypes.POINTER(ctypes.c_void_p)
    size_type = ctypes.c_uint32
    out_size = ctypes.POINTER(size_type)

    advapi32.GetFileSecurityW.restype = ctypes.c_bool
    advapi32.GetFileSecurityW.argtypes = [ctypes.c_wchar_p, size_type, handle_type,
                                          size_type, out_size]
    advapi32.SetFileSecurityW.restype = ctypes.c_bool
    advapi32.SetFileSecurityW.argtypes = [ctypes.c_wchar_p, size_type, handle_type]
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = ctypes.c_bool
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        handle_type, size_type, size_type, ctypes.POINTER(ctypes.c_wchar_p),
        handle_type]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = ctypes.c_bool
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        ctypes.c_wchar_p, size_type, out_handle, handle_type]
    kernel32.LocalFree.argtypes = [handle_type]
    kernel32.GetLastError.argtypes = []
    return SimpleNamespace(advapi32=advapi32, kernel32=kernel32,
                           handle=handle_type)


def _lay_a_rule_for_a_test(path: Path, rule: str) -> bool:
    """Put an access rule on a file the way `icacls` would, from inside a test.

    Only a test has any use for this, so it is named for that: the point is a
    rule no ordinary file would ever have - the Users group allowed to change one
    particular file - which is what an installer grants, and what a save must
    not quietly take away. It answers whether it managed, rather than raising, so
    the test that cannot do it on the machine it is running on can say so and be
    skipped instead of failing over a thing Windows refused to let the test set
    up.
    """
    windows = _windows_rights_calls()
    if windows is None:
        return False
    security = ctypes.c_void_p()
    if not windows.advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            rule, SDDL_REVISION, ctypes.byref(security), None):
        return False
    laid = windows.advapi32.SetFileSecurityW(str(path), DACL_SECURITY, security)
    windows.kernel32.LocalFree(security)
    return bool(laid)


def _replace_config(tmp: Path, path: Path) -> None:
    r"""Move the written copy over the profile, keeping the profile's rights.

    A seam rather than a habit: `os.replace` is the one call in a save that the
    operating system can refuse over a file it will not let go of, and a test has
    to be able to refuse it without pretending to be somebody else.

    Worth knowing what Windows asks of the target: a move over an existing file
    needs DELETE on that file, not merely write in its folder. On the household
    machine on 2026-12-01 the service ran as a named local account, could create
    its own copy beside the profile, and was refused here seven times over -
    `PermissionError: [WinError 5] Access is denied` on
    `C:\ProgramData\muezzin\muezzin.yaml.<random>.webtmp` -> `muezzin.yaml` -
    because the profile had been laid down by an earlier install running as
    LocalSystem and gave everyone but its owner read and execute.

    And what the move takes with it: the file that leaves is the one somebody may
    have laid rules on, and the one that arrives is muezzin's scratch copy with
    the rights of the folder it was made in. The fix for the paragraph above - an
    installer granting the service the right to replace its own profile - was
    therefore undone by the first save afterwards, silently. Hence the two lines
    below the move: read the rights while the old file is still there, put them on
    the new one. `_profile_rights` says why that is worth the ctypes.
    """
    rights = _profile_rights(path)
    os.replace(tmp, path)
    if rights is not None:
        _put_rights_back(path, rights)


def _os_refusal(exc: OSError, path: Path) -> str:
    """What the operating system said about a file it would not act on, in words to read.

    A permission refusal is spelled from the operating system's own words rather than
    from the exception's, because `PermissionError`'s string names the two files a
    replace was juggling - and a scratch name like `muezzin.yaml.yg0gojyt.webtmp` is
    nobody's to read, the same reason a refused YAML edit is made to name the person's
    file instead. Other refusals - a full disk, a volume that went away - keep the
    exception's words, because there is no scratch name in them to hide and their
    message is the useful part.

    The Windows error number rides along only where one exists: `PermissionError`
    carries no `winerror` off Windows, and a number made up for another system would be
    worse than no number. It is written down once because two answers need it - a
    refused save and a refused delete - and a person who meets both in one afternoon
    should be told about them in the same words.
    """
    if isinstance(exc, PermissionError):
        detail = exc.strerror or "it was denied access"
        if getattr(exc, "winerror", None):
            detail = f"{detail} (Windows error {exc.winerror})"
        return f"{detail}: {path}"
    return str(exc)


def _save_refused(path: Path, attempted: str, exc: OSError) -> ValueError:
    """The sentence for a save the operating system would not carry out.

    The daemon's log gets the traceback, which is the right thing for whoever
    reads a log; a person standing at the page needs the file, the thing that was
    tried, and what the operating system actually said. On 2026-12-01 seven
    profile writes on an installed machine came back as the bare 500 - "something
    went wrong on the daemon; its log has the detail" - and the tester's words
    for that were buttons that "do not seem to do anything": a name they could
    not see, a reason they could not see, and a log file they had no way to open
    from a phone.

    `_os_refusal` is where the operating system's half of the sentence comes from.
    """
    detail = _os_refusal(exc, path)
    return ValueError(
        f"muezzin could not save the profile at {path}: it could not {attempted}. "
        f"The operating system said: {detail}. The file is still as it was. Whoever "
        f"runs muezzin needs write access to that file, so either give this "
        f"program that access or run the service as an account that already has "
        f"it, and press the button again.")


def _named_by(events) -> dict[str, list[str]]:
    """Which events name each recording, in the order the profile writes them.

    Two questions ask this, and the answer has to be one answer. The folder listing
    publishes it so the page's row can say who plays a file; the guard in front of
    the one press with no undo speaks it as the reason a delete was refused. Read
    separately they can disagree, and a person standing at the button is then told to
    clear events that do not play this clip at all, or hears nothing about one that
    does. The order is the order the file writes them, which is the order they play
    in - which is why the listing can be read as a playlist.
    """
    named: dict[str, list[str]] = {}
    for ev in events:
        for item in ev.media:
            named.setdefault(item, []).append(ev.name)
    return named


def _remove_recording(path: Path) -> None:
    r"""Take one recording out of the media folder.

    A seam rather than a habit, for the same reason `_replace_config` is one: this
    is the one call in a delete that the operating system can refuse, and a test
    has to be able to refuse it without pretending to be somebody else.

    What Windows asks of a delete is worth writing down, because there are two
    doors and either one is enough: DELETE on the file itself, or FILE_DELETE_CHILD
    on the folder holding it. On the installed machine at 16:27:09 on 2026-12-07
    neither was open. The service ran as a named account; the recordings the setup
    had migrated in grant everyone but their owner `BUILTIN\Users:(I)(RX)`; and the
    folder grants its users write-data, append-data, extended attributes and
    attributes - everything an upload needs - and not delete-child. The Delete
    button had no way through, and the press ended as a traceback.
    """
    path.unlink()


def _delete_refused(name: str, path: Path, exc: OSError) -> ValueError:
    """The sentence for a delete the operating system would not carry out.

    The same rule `_save_refused` learned, learned the same way over again: the log
    gets the traceback, and the person standing at the button gets the file, the
    folder, and what the operating system actually said - that last part from
    `_os_refusal`, which both answers now share. Row C12's press on
    2026-12-07 met a refusal and was answered with the bare 500 - "something went
    wrong on the daemon; its log has the detail" - while Windows had already said
    *Access is denied*, and the household's word for a button like that is one that
    "does not seem to do anything".

    The folder is named as well as the file, which a save does not have to do: a
    delete can be refused by the file or by the folder around it, and they are two
    different moves to make.
    """
    detail = _os_refusal(exc, path)
    return ValueError(
        f"muezzin could not delete {name} from {path.parent}: it could not take the "
        f"file out of that folder. The operating system said: {detail}. The recording "
        f"is still in the folder and nothing else was changed. Whoever runs muezzin "
        f"needs the right to remove files from that folder, so either give this "
        f"program that right or run the service as an account that already has it, "
        f"and press the button again.")


def _folder_write_probe(profile_path: object) -> str | None:
    """Try to make one scratch file beside the profile and delete it again, and
    return what the operating system said if it would not: the folder's name
    beside the OS's own words, or None when the folder let the file happen.

    This is the only way the panel can know whether the profile's folder will
    take writes, because the flag in the command line is not the same fact. The
    container press of A13 on 2026-12-04, on a `--read-only` mount: `read_only`
    reported false, the page went on offering its edit controls, and every save
    came back as a bare 500 over an `Errno 30, Read-only file system` the daemon
    had met and not mentioned. A flag says what the person meant; a scratch file
    says what the machine allows.
    """
    path = Path(str(profile_path or ""))
    if not str(path):
        return None
    folder = path.parent if str(path.parent) else Path(".")
    try:
        fd, name = tempfile.mkstemp(dir=str(folder),
                                    prefix=(path.name or "muezzin.") + ".writetest")
    except OSError as exc:
        # The folder and the OS's sentence, and not the scratch name: nobody owns
        # a `muezzin.yaml.writetestab12cd`, least of all a person being told about
        # a folder. `strerror` is the part of the exception a person reads.
        return f"{folder}: {exc.strerror or exc}"
    try:
        os.close(fd)
    finally:
        try:
            Path(name).unlink()
        except OSError:
            pass   # it was only ever a probe; its own disappearance is not news
    return None


def _folder_refused(reason: str) -> str:
    """The answer for every write when the folder the profile lives in is not
    taking files: 403, the folder named, the operating system quoted, and the
    one thing the person can do about it said."""
    return ("the machine will not let muezzin write in the folder its profile lives "
            f"in ({reason}); nothing was saved and the profile is still as it was. "
            "The page keeps showing its times and refuses its changes until whoever "
            "runs muezzin can write in that folder again - give the program that "
            "access, or run the service as an account that already has it - and the "
            "controls come back on their own once the folder lets go.")


class WebPanel:
    def __init__(self, runner: Runner, port: int = 8020, allow_edit: bool = True,
                 allow_hosts: tuple[str, ...] = ()):
        self.runner = runner
        self.port = port
        self.allow_edit = allow_edit
        # Whether this machine is refusing writes to the folder the profile lives
        # in, and what it said when asked. The flag above is what a person meant;
        # this is what the operating system allows, and the panel learns it by
        # trying - one scratch file beside the profile, deleted again - before it
        # ever promises a page a save. See check_profile_writable.
        self.unwritable: str | None = None
        self.check_profile_writable()
        # Extra names this page agrees to answer to, beyond localhost and the
        # address the media server is using. See serves_host for why the page
        # cares what name was typed at all.
        self.allow_hosts = tuple(str(h).strip() for h in allow_hosts if str(h).strip())
        self.lock = threading.RLock()   # config writes and speaker changes: one at a
                                        # time. Reentrant because a change reads the
                                        # file, edits the text, and hands it to save.
        self.saving = threading.Lock()  # one save, and one scratch file, at a time
        self.testing = threading.Lock()  # one test playback at a time
        # Which output that one test is playing on, or nothing when no test is going.
        # The page needs this word rather than its own memory of the click: the outputs
        # table is rebuilt every time anything on it changes, and a row that has to
        # remember on its own loses its stop button the moment a level is moved. Said
        # from here, the button is on the row the daemon is actually busy with, in every
        # window open on this panel and one that has just been reloaded.
        self.testing_on: str | None = None
        self.scan_lock = threading.Lock()  # one speaker scan at a time
        self._scan = None                 # last scan_speakers() result, and when
        self.scan_at = None
        # Map squares: one ask out at a time, a beat apart. The browser sends the nine
        # squares of a view all at once and the public tile layer asks to be treated like
        # one person browsing, which means about one request a second. This is not
        # self.lock: a queue of pictures has nothing to do with a config write, and a
        # square held up behind a speaker scan should not hold up an edit either.
        self.tile_lock = threading.Lock()
        self.tile_spacing = geocode.TILE_SPACING
        self._tile_next = 0.0             # when the next square may be asked for
        self._httpd = None
        self._thread = None

    def check_profile_writable(self) -> None:
        """Ask the machine, once, whether the folder beside the profile takes files,
        and let the whole panel live by the answer.

        While the folder refuses, state() says read_only, the write gate answers
        with the folder named, and the page stops offering controls that lead to a
        refusal - which is what the A13 press of 2026-12-04 asked for after a
        read-only mount left the page promising saves it could never carry out.
        While it lets go again - the mount came back, the rights were fixed - the
        probe stops running and the controls return by themselves, because a page
        that has taken the controls away should not need a restart to hand them
        back over a folder that is now willing.
        """
        reason = _folder_write_probe(self.runner.profile.path)
        if reason == self.unwritable:
            return
        if reason:
            log.warning("the machine will not let muezzin write in the folder its profile "
                        "lives in (%s): the page will show its times and refuse its "
                        "changes with those words until the folder lets go", reason)
        else:
            log.info("the folder the profile lives in is taking writes again; the page's "
                     "controls come back")
        self.unwritable = reason

    @property
    def writable(self) -> bool:
        """Can a write asked of this panel possibly land on disk?"""
        return self.allow_edit and self.unwritable is None

    # ---- who is allowed to ask ---------------------------------------------

    @staticmethod
    def _bare(value) -> str:
        """An address with the brackets and port taken off: [::1]:8020 -> ::1."""
        value = str(value or "").strip().lower()
        if value.startswith("["):
            value = value[1:].split("]", 1)[0]
        elif value.count(":") == 1:
            value = value.split(":", 1)[0]
        return value.strip("[]")

    def host_names(self) -> set:
        """Every name a browser here could legitimately be asking for."""
        names = {"localhost", "127.0.0.1", "::1"}
        media = getattr(self.runner, "media", None)
        ip = getattr(media, "host_ip", None)
        if ip:
            names.add(str(ip))
        names.update(self.allow_hosts)
        return {self._bare(n) for n in names if str(n).strip()}

    def serves_host(self, header) -> bool:
        """Does the Host header name this machine, or somebody else's domain?

        This is the one defence against DNS rebinding, which is what a device
        with no password on a home network is most exposed to: a page at
        evil.com arranges for that name to resolve to 192.168.0.5, the browser
        loads our page from inside your network while still believing it is on
        evil.com, and its script reads the schedule, the speaker names and the
        latitude and longitude. Every origin check then passes, because as far as
        the browser is concerned it is all one site. The tell is the name in the
        request, which is not a name anyone in this house typed.
        """
        return self._bare(header) in self.host_names()

    @contextmanager
    def _editing(self):
        """Read the profile, change it, write it back: as one uninterruptible step.

        Without this, two people clicking on the same page at the same moment
        both read the same text, and whoever saves last quietly undoes the other
        one's change - the file would say one thing while both were told they had
        succeeded.
        """
        with self.lock:
            yield self._text()

    # ---- state -----------------------------------------------------------

    def notices(self) -> list[str]:
        """The three things that make a muezzin play nothing, said where a new
        install will actually read them.

        A fresh profile has no speakers in it, its coordinates are the starter's
        placeholder for New York, and none of its events names a recording. All
        three are correct YAML and none of them produces an error, so the page -
        which a new user opens before they ever see a log - has to be the one that
        says so.
        """
        p = self.runner.profile
        notes = []
        if uses_starter_location(p.location):
            notes.append(f"The location is still the starter's placeholder "
                         f"({STARTER_LATITUDE}, {STARTER_LONGITUDE}, {STARTER_TIMEZONE}), so "
                         f"every time on this page is New York's until you set it in the "
                         f"Where section below. A time zone labels the clock; the "
                         f"coordinates are what move the times. Checking numbers there "
                         f"asks nobody anything; finding a place by its words asks "
                         f"{geocode.provider()}, and only when you press find-it.")
        if not p.outputs:
            notes.append("No speakers are configured yet, so nothing can play: look again "
                         "below and use a speaker, or write an outputs entry in the profile.")
        elif not p.enabled_outputs():
            notes.append(f"All {len(p.outputs)} speakers in the profile are switched off, "
                         f"so nothing can play.")
        if p.nothing_assigned():
            notes.append(f"Nothing is assigned to play yet: the schedule holds "
                         f"{len(p.events)} appointments and none of them names a recording, so "
                         f"every one of them fires on time into silence. Put a recording in "
                         f"the sound card below, then give a prayer that recording by name or "
                         f"let it draw from the folder at random.")
        if self.unwritable:
            notes.append(f"This machine will not let muezzin write in the folder its profile "
                         f"lives in ({self.unwritable}), so the page shows its times and "
                         f"refuses its changes until that folder lets go again.")
        return notes

    def state(self) -> dict:
        # While the folder is refusing, keep asking it whether it has changed its
        # mind - the page asks once a minute, and a probe is one scratch file. Once
        # it lets go, the flag clears, the controls come back, and this question
        # stops being asked.
        if self.allow_edit and self.unwritable:
            self.check_profile_writable()
        p = self.runner.profile
        now = dt.datetime.now(dt.timezone.utc)
        local_now = now.astimezone(zone_of(p.location.timezone))
        days = []
        for i in range(3):
            date = local_now.date() + dt.timedelta(days=i)
            times = calc.compute_times(p.location, date, p.params,
                                       asr_shadow=p.asr_shadow, adjustments=p.adjustments)
            # Read off the wall, not off the calculation's scale. The two are the same
            # number on an ordinary day and differ on the two days a year the zone moves
            # its own clock, and this row has to agree with the "next" list below, which
            # is built from the instants the speakers will actually sound at.
            hours = clock_hours(times, p.location.timezone)
            row = {"date": date.isoformat(),
                   # No weekday of its own here: the calls below carry "%a %d %b %H:%M",
                   # and the day strip above the list is cut out of that, so a second
                   # weekday would be a name the page never reads.
                   "times": {k: _fmt(hours.get(k)) for k in PRAYER_KEYS}}
            row.update(hijri.day_info(date, p.hijri_offset))
            days.append(row)
        next_events = []
        for sev in upcoming(p, now, days=2):
            ev = sev.event
            # One rounding for the whole row. A call whose moment falls at 23:59:30 is put
            # at 00:00 by the table, so its own date field has to move with it or the page
            # files tonight's late isha under today and tomorrow's under the day before.
            stamp = printed_minute(sev.when)
            next_events.append({"when": stamp.strftime("%a %d %b %H:%M"),
                                "date": stamp.date().isoformat(),
                                "name": ev.name,
                                "at": ev.at,
                                "offset_min": ev.offset_min,
                                "targets": [o.name for o in p.targets_for(ev)],
                                "media": ev.media,
                                # How many it will draw from the media folder when it
                                # fires. The drawing has no answer yet, so the page says
                                # that instead of leaving the cell blank.
                                "random": ev.random})
        text = ""
        if p.path and Path(p.path).exists():
            # a config saved as cp1252 by a notepad must not take the whole page
            # down with it: replace the odd bytes so the times still render
            text = Path(p.path).read_text(encoding="utf-8", errors="replace")
        media_dir = Path(p.media_dir)
        # What is in the folder is asked of the profile, because that is the same
        # list an event drawing at random picks from and the same list the library
        # card shows. It was copied here once, which is how two answers to "what
        # recordings do we have" could have drifted apart.
        files = p.library()
        # The folder is the library, so the page needs to know what is in it beyond
        # the names. Which events point at a recording decides whether it can be
        # deleted at all - a name still in an event's playlist would fire into a
        # missing file at 5 am - and the hold list decides whether an event drawing
        # at random may pick it. The sizes are here because a 400 kB chime and a
        # 4 MB recitation are not the same thing to lose.
        named_by = _named_by(p.events)
        held = set(p.library_exclude)
        library = []
        for name in sorted(set(files) | held):
            try:
                size = (media_dir / name).stat().st_size
            except OSError:               # someone removed it from under us
                size = None
            library.append({"name": name, "bytes": size,
                            "excluded": name in held,
                            "named_by": named_by.get(name, []),
                            # held back by a name whose file is gone: it can be let
                            # go from here, but there is nothing to delete or play.
                            "missing": size is None})
        # Which preset the file names, read back from the file rather than
        # inferred from the numbers: a profile may set the angles by hand and
        # then the honest answer is that there is no preset in it.
        preset = yamledit.block_value(text, "method", "preset")
        # One pass over the outputs, because the events below read the same two answers
        # about the network - which of these targets is a group, and which rooms the
        # speakers say are inside it - and a page that polls every few seconds should not
        # ask for them twice per speaker.
        today = hijri.day_info(local_now.date(), p.hijri_offset)
        outputs = [self._output_row(o) for o in p.outputs]
        return {
            "now": local_now.strftime("%Y-%m-%d %H:%M %Z"),
            # The page's bottom line, and the only place a household running a Windows
            # service can see which build it is holding: a release build of the frozen
            # exe says `0.1.6-r7`, everything else says `0.1.6`.
            "version": release_version(),
            # The two labels only. The occasion pills are worn in the day strip of the
            # Events card, which takes them from that day's own row, and today is one of
            # those rows - the year likewise, already inside the label.
            "today": {key: today[key] for key in ("hijri", "hijri_ar")},
            "hijri_offset": p.hijri_offset,
            "attribution": p.attribution,
            # The position as the file holds it. Two decimals used to be sent here, on
            # the reasoning that an unauthenticated page on the LAN should not print the
            # house's exact address - but that page also serves the profile YAML, which
            # says it in full, and the Where boxes are filled from these two numbers, so
            # all the rounding achieved was that pressing write-it without touching them
            # moved the position by up to a kilometre. The header line shortens them
            # where shortening is what is wanted, and nothing else has to lose digits.
            "location": {"latitude": round(p.location.latitude, 6),
                         "longitude": round(p.location.longitude, 6),
                         # No elevation: the page has no box for it, as the README says
                         # out loud, and the Where card writes these three back, so this
                         # block is the answer to "what can I change here".
                         "timezone": p.location.timezone},
            # What the page may show that other people made, and who made it. off means
            # no map appears and no tile request leaves the house at all.
            "map_tiles": p.map_tiles,
            "map_credit": geocode.MAP_CREDIT,
            # Named on the page before any asking happens, so a person knows whose door
            # they are about to knock on.
            "geocoder": geocode.provider(),
            "method": {"label": p.params.label, "preset": preset,
                       # No `jafari` of its own: the word below says which midnight the
                       # file solves for, and a boolean beside it is the same answer in
                       # a form the page cannot print.
                       # The angles themselves are not answered here. The panel says
                       # which preset the file names, which lines of the file outrank
                       # it, and which midnight it solves for; the numbers a person
                       # wrote are in the text the same page prints a card later. A
                       # second copy of them here - the engine's effective numbers, with
                       # a preset's defaults filled in - was never read by anything.
                       # The header prints this beside the word midnight, so the pair
                       # reads "solar midnight" or "jafari midnight" and says which
                       # night the file is using without a sentence about it.
                       "midnight": "jafari" if p.params.midnight_from_fajr else "solar",
                       "asr": "hanafi" if p.asr_shadow == calc.ASR_SHADOW_HANAFI else "standard"},
            # what the file pins that a preset name would otherwise decide, so the
            # panel can say so instead of implying a dropdown did something it did not.
            "overridden": [f for f in yamledit.block_fields(text, "method")
                           if f not in _METHOD_OWN],
            "config_path": str(p.path) if p.path else None,
            "config_text": text,
            "read_only": not self.writable,
            "media_dir": str(media_dir),
            "media_files": files,
            "media_library": library,
            "media_url": (f"http://{self.runner.media.host_ip}:{self.runner.media.port}/"
                          if self.runner.media else None),
            "days": days,
            "upcoming": next_events,
            "events": [self._event_data(e, outputs) for e in p.events],
            # the picker's choices, from the same table `muezzin methods` prints. The
            # flag is the engine's own: which midnight a method solves for. The page
            # groups on it, so it cannot drift out of step with the numbers.
            "presets": [{"name": key, "label": value.label,
                         "jafari": value.midnight_from_fajr}
                        for key, value in sorted(calc.PRESETS.items())],
            "scan_at": self.scan_at,
            # what the page should say out loud before anything else: an empty
            # profile is a valid profile, and a silent one
            "notices": self.notices(),
            "max_upload": MAX_UPLOAD,
            # Which speaker a test is playing on right now, or nothing. The row under
            # test is the row that gets the stop button, and the page redraws that table
            # whenever anything on it moves - so the word has to come from the daemon,
            # which is the only thing that knows whether the sound is still going.
            "testing": self.testing_on,
            "outputs": outputs,
        }

    def _output_row(self, o) -> dict:
        """One output as the page sees it: the profile's fields, plus the two answers
        only the network can give (is that name a group, and which rooms are inside it).

        A method rather than a comprehension in the middle of the state, because the
        rooms and whether they are known come from one lookup and a page that polls
        every few seconds should not make it twice per output.
        """
        cast = o.kind == "google_cast"
        kind = self.cast_target_kind(str(o.target or "")) if cast else ""
        rooms, known = self.cast_rooms(str(o.target or ""), o.members) if cast else ([], False)
        return {"name": o.name, "kind": o.kind, "target": o.target, "host": o.host,
                "port": o.port, "volume": o.volume, "enabled": o.enabled,
                # which kinds may be asked for a level at all: the answer comes
                # from the backend class, so the page cannot offer a slider for a
                # computer whose level belongs to the person using it
                "takes_volume": bool(getattr(KINDS.get(o.kind), "takes_volume", False)),
                # ... and what the LAN said that particular target is, because a
                # speaker group is not a speaker: it is several of them, each at
                # whatever level the Google Home app left them at, and nobody
                # outside that app moves them together. "" means the last scan did
                # not see the name, which the page says as itself.
                "target_kind": kind,
                # ... and the rooms inside that name, each with the level this profile
                # already asks it for and whether a speaker by that name is still out
                # there. A group's row grows one slider per room out of this.
                "rooms": rooms,
                "rooms_known": known,
                # the rooms this profile asks for a level of their own, which the
                # drawer under a prayer reads so it can say what a room is asked for
                # with nothing written under the prayer and with something written
                "members": dict(o.members or {}),
                # how early this speaker gets handed the recording, so the
                # first note is in the air when the printed time arrives
                "lead": _lead_shown(lead_for(o))}

    def _event_data(self, ev, outputs: list) -> dict:
        """One prayer as the page sees it: the profile's fields, plus the rooms this prayer
        can be asked about and what each of them is asked for at this prayer.

        A prayer's `members:` is the map under an output's row one level deeper, so the
        page needs the same rooms here - but reached through this event's `targets:`, and
        with two numbers per room rather than one: what the room is asked for if this prayer
        says nothing about it, which is the house's own number and the reason a prayer that
        nobody tuned reads as plain text, and what it is actually asked for with this
        prayer's numbers in play. Both come from `backends.call_level`, so the figure beside
        a slider is the figure the speaker will be asked for at 5 am.
        """
        rows = []
        shown = set()
        # A speaker the profile points at directly and a room of a group can answer to the
        # same name, and then which row wins must not be decided by the order the outputs
        # happen to be written in. The direct one goes first on purpose: if this prayer can
        # reach that name over its own connection, the promise the page makes about what
        # happens after the call - that it keeps the level - is the direct path's promise.
        for o in sorted(outputs, key=lambda o: o["target_kind"] == "group"):
            if not self._reaches(ev, o) or not o["takes_volume"]:
                continue
            group = o["target_kind"] == "group"
            written = o["members"]
            for room in self.level_rooms(str(o["target"] or ""), o["target_kind"], written):
                name = str(room["name"])
                if name in shown:
                    # One name is one speaker, and a prayer's `members:` is keyed by that
                    # name and not by the output it came in through: the profile here points
                    # at one speaker both as itself and as a room of a group, so the drawer
                    # gets one control for it, holding the line both paths read.
                    continue
                shown.add(name)
                asked = call_level(name, ev.members, ev.volume, written, o["volume"])
                rows.append({"name": name, "output": o["name"], "group": group,
                             "seen": bool(room["seen"]),
                             "written": (ev.members or {}).get(name),
                             "usual": call_level(name, None, ev.volume, written, o["volume"]),
                             "tonight": asked})
        named = {r["name"] for r in rows}
        # A name this prayer wrote that the scan cannot put in front of the page - a typo,
        # or a speaker that is asleep - is still in the file and still has to be undoable
        # here, so it is listed as itself rather than left for someone to find in the YAML.
        rows += [{"name": str(who), "output": "", "group": False, "seen": False,
                  "written": value,
                  "usual": call_level(str(who), None, ev.volume, {}, None),
                  "tonight": call_level(str(who), ev.members, ev.volume, {}, None)}
                 for who, value in (ev.members or {}).items() if str(who) not in named]
        return {"name": ev.name, "at": ev.at, "offset_min": ev.offset_min,
                "media": ev.media, "random": ev.random,
                "targets": ev.targets, "volume": ev.volume,
                "members": dict(ev.members or {}), "days": ev.days, "levels": rows}

    @staticmethod
    def _reaches(ev, row: dict) -> bool:
        """Does this prayer play through that output? The same question the loader asks
        when it refuses a prayer that names rooms it will never reach, answered from the
        row the page is already showing so the drawer cannot offer a speaker that this
        call will not sound from."""
        return bool(row["enabled"]) and (not ev.targets or row["name"] in ev.targets)

    def level_rooms(self, target: str, kind: str, written: dict) -> list:
        """The names this output's target can be asked for a level by.

        A group is asked room by room, so its names come from the scan. A single speaker
        has one name, which is the name the profile wrote in `target:`, and that is what a
        prayer's `members:` line has to say to reach it. A target the last scan did not
        see gets the names already written to it and nothing else: nothing here claims to
        know what else lives behind that name, and a drawer that invented a room would be
        a drawer that wrote a line the backend will never use.
        """
        if kind == "group":
            rooms, _known = self.cast_rooms(target, written)
            return rooms
        if kind == "speaker":
            return [{"name": target, "volume": None, "seen": True}]
        return [{"name": who, "volume": value, "seen": False}
                for who, value in (written or {}).items()]

    # ---- actions the page can take ---------------------------------------
    def toggle_output(self, name: str, enabled: bool) -> dict:
        with self.lock:
            self.runner.set_enabled(name, enabled)
        log.info("output %s %s", name, "enabled" if enabled else "disabled")
        return {"name": name, "enabled": enabled}

    def _inside_media_dir(self, media: list[str]) -> None:
        """The page may pick any file the daemon is willing to play, which is
        media_dir and nothing else. Without this a handcrafted request could ask
        the daemon to read - and for a `file` output to copy - any path it can see."""
        root = Path(self.runner.profile.media_dir).resolve()
        for item in media:
            p = Path(item)
            full = (p if p.is_absolute() else root / p).resolve()
            if not full.is_relative_to(root):
                raise ValueError(f"{item} is outside media_dir ({root}); "
                                 f"put the file there and pick it from the list")

    def _in_the_library(self, media: list[str]) -> None:
        """A test names a recording the daemon owns, so a name whose file is not in the
        media folder is refused in words at the door - the answer `muezzin play-now` has
        always given from the console.

        Measured on 2026-12-04 at 17:58:19, a press that named `b-does-not-exist.mp3`
        came back `HTTP 200 -> {"played": ["b-does-not-exist.mp3"]}` while the speaker
        never fetched a byte and the only trace was a log line nobody was looking at.
        Listing a recording nobody played as `played` is the one thing this answer must
        never do, so the refusal names the file and the folder it should have been in.
        """
        root = Path(self.runner.profile.media_dir).resolve()
        missing = []
        for item in media:
            p = Path(item)
            full = (p if p.is_absolute() else root / p).resolve()
            if not full.exists():
                missing.append(item)
        if missing:
            raise ValueError(f"media not found: {', '.join(missing)}. The media folder "
                             f"is {root}; pick a recording from the list on this page")

    def _draw_from_library(self, count: int) -> list[str]:
        """What the random drawing would hand out right now, or words about why it cannot.

        This is the schedule's own picker, not a second one: `library()` is the media
        folder and `library: exclude:` holds names out of the draw, so a test hears the
        same pool a prayer would hear at its time. A folder that is empty, or one whose
        every recording is held back, is an answer the person at the page needs in words -
        otherwise the test is a speaker that stays quiet and a log nobody is looking at.
        """
        profile = self.runner.profile
        picked = profile.random_picks(count)
        if picked:
            log.info("test drew %d from the library: %s", len(picked), ", ".join(picked))
            return picked
        in_folder = len(profile.library())
        raise ValueError(
            f"the drawing had nothing to pick in {profile.media_dir}: "
            + (f"all {in_folder} recording(s) there are held out of the drawing"
               if in_folder else "there are no recordings in it to draw from"))

    def test_play(self, name: str, media: list[str], draw: object = 0) -> dict:
        """Play something through one output now, because someone wants to hear it.

        `draw` is what the page sends when the person did not choose a recording but asked
        what the random drawing would give them - which is the one thing a test could not
        do before 2026-12-02, leaving the drawing audible only at the moment a prayer
        fired. It goes through `_draw_from_library`, so the same exclusions apply, and it
        answers with the name it picked in `played` so the page can say what came out.
        One recording at a time: how many a prayer draws is that prayer's own business in
        the profile, and a test is one person listening for one thing.
        """
        draws = self._draw_count(draw)
        if draws:
            if draws != 1:
                raise ValueError("a test draws one recording at a time; how many a prayer "
                                 "draws is written under that prayer")
            if media:
                raise ValueError("a test plays either the recordings you named or one the "
                                 "library draws, not both at once")
            media = self._draw_from_library(1)
        if not media:
            raise ValueError("no media file chosen")
        self._inside_media_dir(media)
        self._in_the_library(media)
        if not self.testing.acquire(blocking=False):
            raise RuntimeError("a test is still playing; wait for it to finish")
        self.testing_on = name
        try:
            # deliberately not self.lock: a Cast file can take minutes, and a
            # toggle or an edit must not queue behind it. Runner serialises the
            # speakers itself, so a test cannot talk over an adhan that is due.
            skipped = self.runner.play_now(name, media) or []
        except localplay.Stopped:
            # The page pressed Stop, so this is the answer it wants rather than a red
            # line about a speaker that broke: the test ended, and it ended because it
            # was asked to.
            return {"played": media, "output": name, "stopped": True}
        finally:
            # Before the lock goes, so a test that starts the moment this one ends can
            # never have its name reported while this one still looked like it was going.
            self.testing_on = None
            self.testing.release()
        if skipped:
            # The door check above catches the file that is already gone; these are the
            # ones that went missing while the press was in the air. `played` then holds
            # only what a speaker was really handed, and `skipped` says out loud what was
            # not, so no answer can list a silent recording as though it played.
            return {"played": [m for m in media if m not in skipped],
                    "skipped": skipped, "output": name}
        return {"played": media, "output": name}

    @staticmethod
    def _draw_count(raw: object) -> int:
        """How many recordings the `draw` field asks for, said in words if it is not a number."""
        if raw in (None, "", 0, False):
            return 0
        try:
            return int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"'draw' of {raw!r} is not a number of recordings; the page "
                             "asks for 1, which is one recording picked for you") from None

    def stop_test(self, payload: dict) -> dict:
        """End what one output is playing right now.

        A test is a recording about to come out of a real speaker in a house, so the
        page has to be able to call it back: someone pressed test on the wrong
        recitation, or a speaker is holding a stream that will not end. The ask goes to
        the output rather than to the thread that started the test, because that thread
        is sitting inside the speaker until the file finishes - which is exactly why a
        test could otherwise not be interrupted at all.

        Nothing here touches the schedule or the profile: the next adhan is still coming
        at its time, and a speaker that was asked to be quiet stays enabled. An output
        that was not playing anything answers with an empty list, which is the reply to
        the question that was asked.
        """
        name = str(payload.get("output") or "").strip()
        if not name:
            raise _Status(400, "which output should stop? one of the names in the Outputs table")
        try:
            stopped = self.runner.stop_playing(name)
        except ValueError as exc:
            raise _Status(404, str(exc)) from None
        log.info("stop asked for %s: %s", name, ", ".join(stopped) or "nothing was playing")
        return {"stopped": stopped, "output": name}

    def save_config(self, text: str) -> dict:
        """Validate before writing: load_profile rejects a typo that would
        otherwise only be heard as silence at 5 am, so a bad edit can never be
        saved into the file the daemon reads."""
        if not self.runner.profile.path:
            raise ValueError("this profile has no file path to write back to")
        path = Path(self.runner.profile.path)
        data = text.encode("utf-8")
        if len(data) > MAX_CONFIG_BYTES:
            raise ValueError(f"that is {len(data)} bytes of profile text, and a household "
                             f"schedule is not more than {MAX_CONFIG_BYTES} bytes")
        if _uses_aliases(text):
            # Anchors and aliases are ordinary YAML and muezzin reads them fine
            # when you put them in the file yourself; what the page refuses is to
            # feed a document full of them to the parser over a network port,
            # because PyYAML expands them without any limit while it reads.
            raise ValueError("the page will not save YAML that uses aliases (*name); "
                             "write the values out, or edit the file and press reload")
        # The lock is taken first and held across the whole change, so this is the
        # only door through which the file moves.
        #
        # Everything inside this try is a file the daemon is trying to make the
        # household's, and the operating system can refuse any of it on rights.
        # An OSError leaving this function arrives at the page as a bare 500 and
        # reads as a broken program; it is turned into a sentence naming the file,
        # the attempt and the OS's own words instead.
        with self.lock, self.saving:
            try:
                if path.exists() and b"\r\n" in path.read_bytes():
                    # A browser sends LF. A profile that already uses CRLF - the
                    # usual thing when it is checked out on Windows - keeps its
                    # line endings, so renaming a speaker is one changed line in
                    # git instead of the whole file.
                    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                try:
                    fd, name = tempfile.mkstemp(dir=str(path.parent or "."),
                                                prefix=path.name + ".", suffix=".webtmp")
                except OSError as exc:
                    # Not the file refusing its replace: the folder refusing a scratch
                    # copy at all. Say which, hold up the folder's name rather than the
                    # scratch name the OS names in its message, and let the panel know
                    # for next time. (The gate answers before this is ever reached once
                    # the startup probe has seen it; this is the folder that changed its
                    # mind while the page was open.)
                    self.unwritable = f"{path.parent}: {exc.strerror or exc}"
                    raise _Status(403, _folder_refused(self.unwritable)) from None
                tmp = Path(name)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)                      # no newline translation
                    try:
                        load_profile(tmp)
                    except (KeyError, ValueError, TypeError, yaml.YAMLError) as exc:
                        # name the file the person is editing, not our scratch copy.
                        # A YAML parse error says '<unicode string>', which tells them
                        # nothing about which of their own files to go and fix.
                        message = str(exc).replace(str(tmp), str(path))
                        raise ValueError(message.replace("<unicode string>", path.name)) from None
                    if path.exists():
                        shutil.copymode(str(path), str(tmp))   # keep the file's modes
                    # _replace_config, not write_text(): a crash or a full disk
                    # mid-write must leave the old profile intact, not a
                    # half-written YAML
                    _replace_config(tmp, path)
                finally:
                    tmp.unlink(missing_ok=True)         # already gone if the move won
            except PermissionError as exc:
                raise _save_refused(path, "replace it with the copy muezzin had just written",
                                    exc) from None
            except OSError as exc:
                # A copy that never got made has no name worth printing, so this
                # one speaks through the exception's own words.
                raise _save_refused(path, "write a new copy beside it", exc) from None
            # re-read from the real path, not the scratch copy we validated: the
            # daemon must end up running exactly what is on disk, with the right
            # path on it (the page reads that file back to show you the editor).
            self.runner.reload(load_profile(path))
            new = self.runner.profile
        log.info("profile reloaded from %s (%d outputs, %d events)", path,
                 len(new.outputs), len(new.events))
        # The save landed whatever it said: a person hand-writing a profile is entitled
        # to write anything, and the editor's job is to name what looks wrong, not to
        # hold the household's adhan hostage. See _profile_overlaps for why the
        # sentence is worth saying at all.
        overlaps = self._profile_overlaps(new.outputs)
        for line in overlaps:
            log.warning("the saved profile asks one speaker twice: %s", line)
        reply = {"saved": str(path), "outputs": len(new.outputs), "events": len(new.events)}
        if overlaps:
            reply["overlaps"] = overlaps
        return reply

    def reload(self) -> dict:
        path = self.runner.profile.path
        if not path:
            raise ValueError("this profile has no file path to reload")
        with self.lock:
            self.runner.reload(load_profile(path))
        return {"reloaded": str(path)}

    # ---- writing the profile from a button ---------------------------------
    #
    # Everything below builds new text and hands it to save_config, which is the
    # one door to the file: it runs the real loader over the result, refuses the
    # write if the loader is unhappy, and reloads the daemon. So a button can only
    # ever leave behind a profile that `muezzin times` would accept. And because
    # yamledit moves lines instead of re-rendering the document, the comments that
    # document the profile - the reason it is readable at all - survive the click.

    def _text(self) -> str:
        path = Path(self.runner.profile.path or "")
        if not self.runner.profile.path or not path.is_file():
            raise ValueError("this profile has no file to write back to")
        return path.read_text(encoding="utf-8", errors="replace")

    def _local_today(self) -> dt.date:
        now = dt.datetime.now(dt.timezone.utc)
        return now.astimezone(zone_of(self.runner.profile.location.timezone)).date()

    def set_method(self, payload: dict) -> dict:
        """Change which table the times come from.

        Only preset and asr_shadow are written here. An angle the person set by
        hand stays set - it is what they asked for when they typed it, and
        quietly deleting a number would be worse than a stale one - so the reply
        says which knobs are still in force and the page repeats it.
        """
        preset = str(payload.get("preset") or "").strip().lower()
        if preset not in calc.PRESETS:
            raise ValueError(f"no method called {preset!r}; the page offers "
                             f"{', '.join(sorted(calc.PRESETS))}")
        edits = {"preset": preset}
        shadow = str(payload.get("asr_shadow") or "").strip().lower()
        if shadow:
            if shadow not in ("standard", "hanafi"):
                raise ValueError("asr_shadow is either standard or hanafi")
            edits["asr_shadow"] = shadow
        with self._editing() as before:
            still = [f for f in yamledit.block_fields(before, "method") if f not in _METHOD_OWN]
            saved = self.save_config(yamledit.set_in_block(before, "method", edits))

        params = self.runner.profile.params
        saved["method"] = params.label
        saved["asr"] = "hanafi" if self.runner.profile.asr_shadow == calc.ASR_SHADOW_HANAFI else "standard"
        if still:
            saved["still_overridden"] = still
        return saved

    def set_hijri_offset(self, days) -> dict:
        """Nudge the tabular Hijri date. The calendar is arithmetic, the moon is
        not, so this is the one knob that lets a person agree with their own
        community about what today is called."""
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise ValueError("the offset has to be a whole number of days")
        if not -3 <= days <= 3:
            raise ValueError("keep the offset between -3 and +3 days; further than that "
                             "means the calendar you follow is not this one")
        with self._editing() as text:
            saved = self.save_config(yamledit.set_scalar(text, "hijri_offset", days))
        saved["hijri_offset"] = days
        saved["today"] = hijri.day_info(self._local_today(), days)
        return saved

    def near(self, payload: dict) -> dict:
        """What a set of numbers means, worked out from the table this program carries.

        No request leaves the machine. A person checking that they typed the right
        coordinates should not have to ask a stranger whether the numbers look right, and
        should be able to check when the internet is out.
        """
        latitude, longitude = _numbers(payload)
        near = geocode.nearest_named(latitude, longitude, 4)
        answer = {"latitude": latitude, "longitude": longitude, "near": near}
        if near and near[0]["km"] <= geocode.ZONE_NEAR_KM:
            # The borrowed clock is named inside the nearest entry, never at the top.
            answer["zone_note"] = (f"the clock would be {near[0]['name']}'s, "
                                   f"{near[0]['km']:g} km away")
        else:
            answer["zone_note"] = ("no city muezzin knows is near enough to lend its "
                                   "clock: use find-it, or write the timezone line "
                                   "yourself")
        if near and near[0]["km"] > geocode.FAR_KM:
            answer["far_note"] = (f"that is {near[0]['km']:,.0f} km from "
                                  f"{near[0]['name']}, the nearest city in the table. If "
                                  "you did not mean somewhere that remote, a number has "
                                  "been transposed or copied from the wrong place.")
        return answer

    def find(self, payload: dict) -> dict:
        """Ask the lookup - the one request in this program that leaves the network.

        The page reaches here only from a button someone presses, and the button says who
        will be asked first. What was typed is not stored, not logged, and not quoted back
        if the answer is bad.
        """
        text = str(payload.get("q") or "").strip()
        postcode = str(payload.get("postcode") or "").strip()
        if text or postcode:
            hits = geocode.search(text, postcode)
        elif payload.get("latitude") is not None:
            latitude, longitude = _numbers(payload)
            hits = geocode.reverse(latitude, longitude)
        else:
            raise ValueError("type a street or a postal code, or give latitude and "
                             "longitude")
        # An empty answer is the only case an offer is worth making. Measured on the public
        # lookup: a line that already answers is beaten by the shorter one - "1600
        # pennsylvania ave nw washington dc" answers with the White House, while the same
        # words without the town answer with two avenues in Florida and Texas. So the offer
        # appears when the town is the thing that stopped the answer, and not otherwise.
        again = "" if (hits or not text) else (geocode.shorter(text) or "")
        return {"provider": geocode.provider(), "credit": geocode.MAP_CREDIT,
                "try_again": again,
                "hits": [{"label": hit.label, "latitude": hit.latitude,
                          "longitude": hit.longitude, "timezone": hit.timezone,
                          "note": hit.zone_note} for hit in hits]}

    def set_location(self, payload: dict) -> dict:
        """Write the three location lines, once each of them is known to mean something.

        The coordinates move the times and the time zone only names the clock they land
        on, so all three are checked before anything is written. A zone name this machine
        does not have is not a slightly wrong guess but a profile that will not load, and
        finding that out at the next restart is the worst time to learn it.
        """
        latitude, longitude = _numbers(payload)
        zone = str(payload.get("timezone") or "").strip()
        if not zone:
            raise ValueError("the coordinates need a time zone with them: they decide "
                             "where in the day those times land on the clock")
        if not geocode.zone_known(zone):
            raise ValueError(f"this machine does not know a time zone called {zone!r}, so "
                             "the profile would not load. Use the exact name your area "
                             "uses, like America/New_York")
        with self._editing() as text:
            saved = self.save_config(yamledit.set_in_block(text, "location", {
                "latitude": latitude, "longitude": longitude, "timezone": zone}))
        location = self.runner.profile.location
        # Full precision, the same shape /api/state sends: one shape for a location
        # across this API, so nothing that fills a box from a reply has to know which
        # digits that reply threw away.
        saved["location"] = {"latitude": round(location.latitude, 6),
                             "longitude": round(location.longitude, 6),
                             "timezone": location.timezone}
        saved["notices"] = self.notices()
        log.info("location set to %.6f, %.6f (%s)", location.latitude, location.longitude,
                 location.timezone)
        return saved

    def _tile_dir(self) -> Path:
        """Where the map squares are kept, next to the profile that asked for them."""
        profile = self.runner.profile
        base = profile.path.parent if profile.path else Path(profile.media_dir)
        return base / "muezzin-tiles"

    def tile(self, zoom, x, y) -> bytes:
        """One square of the map, for a profile that asked for a map.

        The daemon fetches it rather than the browser, for three reasons: a LAN page then
        never makes somebody's phone reach the internet on its own; the request carries
        the name of this program, which is what the tile users' policy asks of an
        application instead of a browser's default string; and each square is fetched once
        for the house instead of once per screen. What comes back is checked to be a
        picture before this origin serves it, so an error page or a hijacked answer does
        not arrive at the browser looking like it came from here.

        The asks go out one at a time, a beat apart: a view of the page is nine squares
        and a browser sends all nine at once, while the public layer asks to be treated
        like a person browsing; and a square that never came, refused or answered by a
        server too busy to answer, is a 502 with a reason in it, which the page marks as
        a square that is missing rather than as a pale patch of ground. Nothing is done
        here about how big a square ought to be, because measuring it says not to: the
        square of lake west of Erie is 103 bytes at zoom 12 and the one beside it, with
        a shoreline in it, is 4,687, so a small picture is not evidence of anything.
        """
        if self.runner.profile.map_tiles != "osm":
            raise _Status(403, "this profile keeps the map off: map_tiles: off. Put "
                               "map_tiles: osm there and the daemon will fetch the squares "
                               "itself, and say whose map they are")
        try:
            zoom, x, y = int(zoom), int(x), int(y)
        except (TypeError, ValueError):
            raise _Status(400, "the map wants whole numbers for zoom and square") from None
        try:
            geocode.tile_url(zoom, x, y)      # checked before anything is asked for
        except geocode.TileMissing as exc:
            # A square that does not exist is the page's mistake, not the map server's
            # silence, and the two deserve different statuses.
            raise _Status(400, str(exc)) from None
        try:
            target = self._tile_dir() / str(zoom) / f"{x}-{y}.png"
            if target.is_file():
                return target.read_bytes()
        except OSError:
            pass                              # a cache that will not read is not fatal
        with self.tile_lock:
            wait = self._tile_next - time.monotonic()
            if wait > 0:
                time.sleep(wait)             # the others in this view wait their turn
            self._tile_next = time.monotonic() + self.tile_spacing
            try:
                body = geocode.fetch_tile(zoom, x, y)
            except geocode.GeocodeError as exc:
                raise _Status(502, str(exc)) from None
        scratch = target.with_name(f"{x}-{y}.writing")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            scratch.write_bytes(body)
            os.replace(scratch, target)       # never a half-written square on disk
        except OSError as exc:
            # The map is a courtesy; a read-only volume or a full disk should not cost
            # anyone the picture they asked for right now.
            log.info("the map square was not kept: %s", exc)
            try:
                scratch.unlink(missing_ok=True)   # a refused keep leaves no litter
            except OSError:
                pass                            # the folder itself is the problem
        return body

    def _event_row(self, rows: list[dict], at: str, friday: bool) -> dict | None:
        """The event entry that owns this prayer time.

        Day-scope is part of the identity, not an attribute of it: a Friday dhuhr
        and an everyday dhuhr are two different entries, and the everyday one is
        the one with no `days:` at all. Getting this wrong would write a Friday
        clip into the daily adhan.
        """
        for row in rows:
            if yamledit.entry_scalar(row, "at") != at:
                continue
            days = yamledit.entry_list(row, "days")
            in_friday = bool(days and any(d.lower().startswith("fri") for d in days))
            if in_friday == friday:
                return row
        return None

    def set_audio(self, payload: dict) -> dict:
        """Which clip plays for which prayer, including a Friday-only variant, and
        how many recordings that prayer draws from the library as it fires.

        Empty `media` removes the entry rather than writing an entry with nothing
        to play: the loader rejects an event with no media, so "no clip" and "an
        event with no files" are not the same statement. The exception is a prayer
        that draws: an event with `random: 2` and no named files is a whole plan,
        so taking its named clip away takes the `media:` line out and leaves the
        drawing, and the entry stays.

        `media` being in the payload at all is the statement. The page leaves it
        out when it is only changing how many to draw, so a drawing change cannot
        be misread as "this prayer plays nothing"; `random` being absent likewise
        means "leave the drawing alone".
        """
        at = str(payload.get("at") or "").strip().lower()
        if at not in PRAYER_KEYS:
            raise ValueError(f"{at or 'nothing'} is not one of {', '.join(PRAYER_KEYS)}")
        friday = bool(payload.get("friday"))
        named = "media" in payload
        media = [str(m) for m in (payload.get("media") or [])]
        if named:
            for item in media:
                if Path(item).suffix.lower() not in AUDIO_SUFFIXES:
                    raise ValueError(f"{item} is not audio this daemon can play "
                                     f"({', '.join(sorted(AUDIO_SUFFIXES))})")
            self._inside_media_dir(media)
        # The count is checked here rather than left for the loader because the page
        # asked for it by number, and a refusal that names the ceiling is shorter than
        # one that says the file no longer loads. 0 is "stop drawing", which writes
        # no line at all rather than a zero the loader would ignore anyway.
        draws = None
        raw = payload.get("random")
        if raw not in (None, ""):
            try:
                draws = int(str(raw))
            except ValueError:
                raise ValueError(f"{raw!r} is not a number of recordings to draw from the "
                                 "library") from None
            if not 0 <= draws <= MAX_RANDOM_PICKS:
                raise ValueError(f"{draws} is not a number of recordings between 0 and "
                                 f"{MAX_RANDOM_PICKS}. This is how many to pick out of the "
                                 "library, not how much to play; the library is what it is, "
                                 "so a big number here is a typo rather than a long afternoon.")
        with self._editing() as text:
            row = self._event_row(yamledit.entries(text, "events"), at, friday)
            held = 0
            if row is not None:
                try:
                    held = int(yamledit.entry_scalar(row, "random") or 0)
                except ValueError:
                    held = 0
            keep = draws if draws is not None else held
            # Only an asserted-empty `media:` can take an entry away: a payload that
            # says nothing about named clips is only talking about the drawing, and
            # deleting somebody's prayer because a dropdown moved is not what a
            # dropdown does. A new entry needs something to play, named or drawn.
            if not (media or (draws and draws > 0)) and (not named or not keep):
                if row is None:
                    return {"at": at, "friday": friday, "unchanged": True}
                if named and not keep:
                    saved = self.save_config(yamledit.delete_entry(text, "events",
                                                                   row["index"]))
                    saved["removed_event"] = row["name"]
                    saved["at"] = at
                    saved["friday"] = friday
                    return saved
            fields: dict = {}
            if media:
                fields["media"] = media
            if draws and draws > 0:
                fields["random"] = draws
            for knob in ("offset_min", "volume"):
                if payload.get(knob) not in (None, ""):
                    fields[knob] = float(payload[knob]) if knob == "volume" else int(payload[knob])
            if row is None:
                name = f"{at}-friday" if friday else f"{at}-adhan"
                new = yamledit.append_entry(text, "events",
                                            {"name": name, "at": at}
                                            | ({"days": ["fri"]} if friday else {})
                                            | fields,
                                            comment=("Friday only: the Jumu'ah slot, or a "
                                                     "different adhan for Fridays"
                                                     if friday else None))
                saved = self.save_config(new)
                saved["added_event"] = name
            else:
                edit = yamledit.edit_entry(text, "events", row["index"], fields)
                if named and not media:
                    edit = yamledit.drop_field(edit, "events", row["index"], "media")
                if draws == 0:
                    edit = yamledit.drop_field(edit, "events", row["index"], "random")
                saved = self.save_config(edit)
                saved["updated_event"] = row["name"]
        saved["at"] = at
        saved["friday"] = friday
        return saved

    # ---- working on the folder of recordings --------------------------------
    #
    # `media_dir` is the whole library: there is no second list of recordings kept in
    # step with it, which is why everything below writes the profile instead of a
    # database. Holding a recording out of the random drawing and putting one at the
    # end of a playlist are profile edits, so they go through the same door the clip
    # picker uses and a refusal from the loader stops the write. Deleting one is the
    # only call here that touches the disk, and the only edit in this app with no undo.

    def _recording_name(self, payload: dict) -> str:
        """One plain file name, as the folder lists it, with nothing else in it."""
        plain = str(payload.get("name") or "").replace("\\", "/")
        if not plain or "/" in plain or plain.startswith("."):
            raise ValueError("needs a plain file name from the list, with no path in it")
        return plain

    def _recording_path(self, name: str) -> Path:
        """The file behind that name, if the folder really has it."""
        root = Path(self.runner.profile.media_dir).resolve()
        full = (root / name).resolve()
        if not full.is_relative_to(root) or not full.is_file():
            raise ValueError(f"there is no {name} in {root} to work on")
        return full

    def hold_recording(self, payload: dict) -> dict:
        """Keep a recording out of the random drawings, or put it back in.

        A hold is not a deletion and not a mute: the file stays in the folder, and an
        event that names it in its playlist plays it whenever it is due. What changes
        is the drawing - the pick from the folder that happens when an event says
        `random: N` - which will not choose it. That is the whole reason the list
        exists: a household that has recordings it does not want heard unasked still
        wants them on hand for the prayer they choose themselves.
        """
        name = self._recording_name(payload)
        excluded = bool(payload.get("excluded"))
        with self._editing() as text:
            if excluded:
                # Nothing to hold back: the pool is the folder, so a name that is not
                # in it can never be drawn anyway. Letting it in would be a row in the
                # profile that means nothing and explains nothing.
                self._recording_path(name)
            held = [str(h) for h in (yamledit.block_list(text, "library", "exclude") or [])]
            wanted = sorted(set(held) | {name}) if excluded else [h for h in held if h != name]
            if wanted == held:
                return {"name": name, "excluded": excluded, "unchanged": True}
            if wanted:
                if yamledit.find_block(text, "library") is None:
                    edited = yamledit.set_block(text, "library", [])
                else:
                    edited = text
                edited = yamledit.set_in_block(edited, "library", {"exclude": wanted})
            else:
                # The last name is back in the drawing, so the list has nothing left to
                # say and the block written around it has nothing left to hold. Leaving
                # `exclude: []` behind is what the household machine was left with on
                # 2026-12-03, and no control on the page could take it back out.
                edited = yamledit.drop_block_field(text, "library", "exclude")
            saved = self.save_config(edited)
        saved["name"] = name
        saved["excluded"] = excluded
        saved["held_back"] = wanted
        return saved

    def delete_recording(self, payload: dict) -> dict:
        """Take a recording out of the folder for good.

        Because nothing undoes this, the guard sits in front of it: a recording an
        event still names would leave that event firing into a missing file, and being
        there at the right minute is the one thing this program is for. So the page is
        told to give those events something else first, in the words of the event that
        is in the way - words taken from `_named_by`, which is the same answer the
        folder listing publishes a row away, so the refusal and the row cannot name
        different events at each other. If the file was held out of the drawings, its
        name leaves the hold list in the same breath - a name with no file behind it is
        a row that can never mean anything again, and it would outlive the recording it
        explained.

        The file goes first and the profile second, which is the order that fails
        kindly. Row C12's press on 2026-12-07 found it the other way round: the hold
        list was rewritten and only then did the operating system refuse the unlink,
        which on a held-back recording would have put a clip the household had
        deliberately silenced back into the draw while its file sat there unchanged.
        Reversed, the most a refusal can leave behind is a hold list naming a
        recording that is gone - a line that explains nothing and plays nothing, and
        the folder itself makes that obvious the next time anything is drawn. A
        refusal is also a sentence now rather than a 500: see `_delete_refused`.
        """
        name = self._recording_name(payload)
        full = self._recording_path(name)
        keepers = _named_by(self.runner.profile.events).get(name, [])
        if keepers:
            raise ValueError(f"{name} is what {', '.join(keepers)} still plays; give "
                             f"{'them' if len(keepers) > 1 else 'it'} something else "
                             f"first, or delete the event")
        with self._editing() as text:
            held = [str(h) for h in (yamledit.block_list(text, "library", "exclude") or [])]
            try:
                _remove_recording(full)
            except FileNotFoundError:
                raise ValueError(f"{name} is already gone from {full.parent}") from None
            except OSError as exc:
                raise _delete_refused(name, full, exc) from None
            if name in held:
                rest = [h for h in held if h != name]
                if rest:
                    edited = yamledit.set_in_block(text, "library", {"exclude": rest})
                else:
                    edited = yamledit.drop_block_field(text, "library", "exclude")
                self.save_config(edited)
        log.info("deleted the recording %s from %s", name, full.parent)
        return {"deleted": name, "was_held_back": name in held}

    def insert_recording(self, payload: dict) -> dict:
        """Put a recording at the end of one event's playlist.

        The clip picker in the Sound card decides which recording a prayer starts
        with; this adds one after it, which is what "and then the dua as well" means.
        Named files play in the order they are written, so the end of the list is the
        end of what plays. An event that also draws at random keeps both: what it is
        given by name plays first, then the drawing.
        """
        name = self._recording_name(payload)
        event = str(payload.get("event") or "").strip()
        if not event:
            raise ValueError("which event should play it? pick one of the names in the list")
        self._recording_path(name)
        if Path(name).suffix.lower() not in AUDIO_SUFFIXES:
            raise ValueError(f"{name} is not audio this daemon can play "
                             f"({', '.join(sorted(AUDIO_SUFFIXES))})")
        with self._editing() as text:
            rows = yamledit.entries(text, "events")
            row = next((r for r in rows if r["name"] == event), None)
            if row is None:
                raise ValueError(f"no event called {event} in this profile")
            have = yamledit.entry_list(row, "media") or []
            if name in have:
                raise ValueError(f"{event} already plays {name}"
                                 + (f", after {have[0]}" if len(have) > 1 else ""))
            saved = self.save_config(yamledit.edit_entry(text, "events", row["index"],
                                                         {"media": have + [name]}))
        saved["event"] = event
        saved["name"] = name
        saved["playlist"] = have + [name]
        return saved

    def speakers(self, refresh: bool = False) -> dict:
        """What is on the network right now, groups unpacked into members.

        Cached because a scan is ten seconds of mDNS and four HTTPS round trips,
        and a page that rescans on every poll would spend its life scanning. The
        cache says when it was taken, so stale is visible rather than implied.

        A scan is a broadcast on the LAN, so two of them at once is waste, not
        speed: whoever asks second while one is already under way gets the last
        result with `scanning` set, rather than making the network do it twice.
        """
        busy = False
        if refresh or self._scan is None:
            if self.scan_lock.acquire(blocking=False):
                try:
                    self._scan = scan_speakers()
                except Exception as exc:                     # discovery is never fatal
                    log.exception("speaker scan failed")
                    raise RuntimeError(f"the speaker scan failed: {exc}") from exc
                finally:
                    self.scan_lock.release()
                self.scan_at = dt.datetime.now().strftime("%H:%M:%S")
            else:
                busy = True
        used = {}
        for out in self.runner.profile.outputs:
            if out.kind in ("google_cast", "lan_box"):
                used[str(out.target or out.host)] = out.name
        reply = {"found": self._scan or [], "seen_at": self.scan_at, "in_profile": used}
        if busy:
            reply["scanning"] = True
        return reply

    def cast_target_kind(self, target: str) -> str:
        """What the last speaker scan called a Cast target: "group", "speaker", or "".

        A group is not a speaker with more speakers behind it. Measured on a real
        LAN: ask a group's own receiver for a level and it replies with the speakers it
        leads and each of their levels, and not one of those numbers moves - the ask
        lands on a channel that has nothing to do with the four rooms. So a level
        written for a group is a promise about its rooms, not about the group: the
        backend asks every room inside it over a connection of that room's own and
        hands each one back when the call ends. The page still has to know which of the
        two a `target:` names, because the number means something different there and
        the sentence beside the slider has to say so.

        Answered from the cache, never with a scan of its own: this runs while
        building the state the page polls every few seconds, and one scan is ten
        seconds of broadcasts. "" means the last scan did not see that name, which is
        different news from being a group and keeps its own words on the page.
        """
        scan = self._scan or {}
        if any(r.get("name") == target for r in scan.get("groups", [])):
            return "group"
        if any(r.get("name") == target for r in scan.get("speakers", [])):
            return "speaker"
        return ""

    def cast_rooms(self, target: str, written: dict) -> tuple[list, bool]:
        """Which rooms sit inside a group's name, and what this profile asks each of them for.

        The names are not in the group: neither its mDNS record nor its own receiver lists
        the speakers inside it. What does answer is each speaker's setup endpoint, naming the
        groups *it* belongs to, so the last scan built the list by turning that inside out
        (see attach_group_members). The levels come from the profile, and a room with no line
        of its own is reported with no level rather than a number made up for it, because
        "follows the group's number" is the truth about what it will be asked for.

        A name somebody wrote a level for that the scan cannot see stays in the list, marked
        as not seen: it is the same name the backend warns about when it plays, and the page
        that hid it would leave a typo to be found out at Fajr.

        The second answer is whether the rooms are known at all. A group whose speakers all
        stayed quiet has no list to offer, which is different news from a group that really
        has no speakers in it, and the page has to say which of the two it is looking at.
        """
        scan = self._scan or {}
        named = {str(who): value for who, value in (written or {}).items()}
        group = next((g for g in scan.get("groups", []) if g.get("name") == target), None)
        if group is None:
            # No record for that name in the last scan: either it is a single speaker, or
            # the group is asleep, or nobody has looked yet. The levels somebody wrote are
            # still facts about the profile, and a page that hides them cannot undo them.
            return [{"name": who, "volume": value, "seen": True}
                    for who, value in named.items()], False
        inside = [str(name) for name in (group.get("members") or [])]
        known = bool(group.get("membership_known"))
        rooms = [{"name": who, "volume": named.get(who), "seen": True} for who in inside]
        # A name in the profile that no speaker claims: absent, when the speakers were
        # saying who was in what, and merely unconfirmed when none of them would say,
        # which is not a second helping of the same news.
        rooms += [{"name": who, "volume": value, "seen": not known}
                  for who, value in named.items() if who not in inside]
        return rooms, known

    def warm_cast_scan(self) -> None:
        """Take the first speaker scan if this daemon has never taken one.

        Only for a question that cannot be answered without it, and only once:
        whether a target is a group decides which speakers a written level actually
        reaches, and finding that out is worth one scan the first time somebody asks.
        The answer then sits in the same cache the page's speaker card reads.
        """
        if self._scan is not None:
            return
        try:
            self.speakers()
        except Exception:                            # discovery is never fatal
            log.info("no speaker scan, so nobody can say whether a target is a group")

    def _scan_before_editing_if_cast(self, name: str):
        """Settle, in advance, the network question a written level will ask.

        Whether an output's target is a group decides what the level being written
        reaches, and the answer can cost a speaker scan. A scan is a broadcast, so it
        happens before the profile is locked: nobody else's edit waits on it. The loaded
        profile is only read here, never written - the write comes afterwards, out of the
        profile text the lock hands back.

        The output the running daemon has under this name is handed back, because the
        caller is about to ask the same output something else of it.
        """
        prior = next((o for o in self.runner.profile.outputs if o.name == name), None)
        if prior is not None and prior.kind == "google_cast" and prior.target:
            self.warm_cast_scan()
        return prior

    def _asked_twice(self, target: str) -> str:
        """Why this Cast name would ask one speaker twice in one adhan, or "" when it would not.

        A group call lands on every speaker inside it, so a speaker the profile also
        points at directly - or a room that sits in two of the profile's groups - gets
        two load commands a call, seconds apart. Measured on this house's own speakers
        on 2026-12-05, where the panel's scan had added an output for a speaker that was
        already a room of the group output: from the day that output was added the
        speaker reported playing at no adhan at all, days later the group itself started
        failing too, and the retry churn poked the speaker with dozens of launch and
        volume commands per call. One room, one ask. The rooms inside a group are a fact
        about the network, not the file, so this is only answered when the last scan
        heard them say it: a group whose speakers would not say what is inside is nobody's
        business to refuse.
        """
        scan = self._scan or {}
        known = [g for g in (scan.get("groups") or []) if g.get("membership_known")]
        cast = [o for o in self.runner.profile.outputs
                if o.kind == "google_cast" and o.enabled and o.target]
        if not known or not cast:
            return ""
        low = target.lower()

        def groups_named(name: str) -> list:
            return [g for g in known if str(g.get("name") or "").lower() == name.lower()]

        # The name is a room inside a group this profile already plays through.
        for o in cast:
            for g in groups_named(o.target):
                for room in g.get("members") or []:
                    if str(room).lower() == low:
                        return (f"{target} already sounds through {g['name']} as output "
                                f"{o.name}: one adhan would ask that speaker twice, and the "
                                f"two asks knock each other off the speaker. Take {o.name} "
                                f"out of the profile first, or leave {target} in the group.")
        # The name is a group that would swallow a speaker, or a room, that the profile
        # already plays through another way.
        for g in groups_named(target):
            for room in [str(m) for m in (g.get("members") or [])]:
                for o in cast:
                    if o.target.lower() == room.lower():
                        return (f"{target} contains {room}, which this profile already plays "
                                f"through on its own as output {o.name}: one adhan would ask "
                                f"that speaker twice. Take {o.name} out of the profile first.")
                    for other in groups_named(o.target):
                        if other is not g and any(str(m).lower() == room.lower()
                                                  for m in (other.get("members") or [])):
                            return (f"{target} and {other['name']} both play through {room}, "
                                    f"which output {o.name} already carries: one adhan would "
                                    f"ask that speaker twice. Use one of the two groups and "
                                    f"take the other out of the profile.")
        return ""

    def _profile_overlaps(self, outputs) -> list[str]:
        """Sentences for the ways a saved profile asks one speaker twice in one adhan.

        The scan door (_asked_twice) can refuse at the door because it is asked before
        anything is written; this door is the YAML editor, where a person hand-writing
        a profile is entitled to write anything at all and the save always lands. So
        this says, it does not refuse: the sentences come back in the reply and into
        the log, and the adhan plays anyway - the same bargain the call-time warning
        in backends._Carrying keeps, for the same measured reason: two asks landing on
        one speaker knock each other off it, and a profile is the household's to fix.

        Two outputs aiming at the same name are visible in the text alone. Group
        membership is a fact about the network, not the file, so a group/room pair is
        only named when the last scan heard the rooms say it - this never runs a scan
        of its own, because a save should not wait on the LAN to finish. Text written
        blind is not left uncalled: muezzin works the same rooms out again at every
        call, and says it there instead.
        """
        cast = [o for o in outputs if o.kind == "google_cast" and o.enabled and o.target]

        def key(text: str) -> str:
            # "Office speaker", "office-speaker" and "Office  Speaker" are one speaker
            # spelled three ways; find_cast matches them loosely, so this has to as well.
            return re.sub(r"[\s\-_]+", " ", str(text or "").strip().lower())

        said: list[str] = []
        for i, a in enumerate(cast):
            for b in cast[i + 1:]:
                if key(a.target) == key(b.target):
                    said.append(f"outputs {a.name} and {b.name} both point straight at "
                                f"{a.target}: one adhan asks that speaker twice, and the two "
                                f"asks knock each other off the speaker. Take one of the two "
                                f"out of the profile.")
        scan = self._scan or {}
        rooms_of = {key(str(g.get("name") or "")): [str(m) for m in (g.get("members") or [])]
                    for g in (scan.get("groups") or []) if g.get("membership_known")}
        for i, a in enumerate(cast):
            a_rooms = rooms_of.get(key(a.target))
            for b in cast[i + 1:]:
                b_rooms = rooms_of.get(key(b.target))
                if a_rooms is not None and b_rooms is not None:
                    for room in a_rooms:
                        if any(key(room) == key(m) for m in b_rooms):
                            said.append(f"outputs {a.name} and {b.name} both play through "
                                        f"{room}, which is inside both {a.target} and {b.target}: "
                                        f"one adhan asks that speaker twice, and the two asks "
                                        f"knock each other off the speaker. Use one of the two "
                                        f"groups and take the other out of the profile.")
                elif a_rooms is not None and any(key(room) == key(b.target) for room in a_rooms):
                    said.append(f"output {b.name} plays through {b.target} on its own, while "
                                f"output {a.name} plays through {a.target}, which the last scan "
                                f"heard {b.target} inside: one adhan asks that speaker twice, and "
                                f"the two asks knock each other off the speaker. Take one of the "
                                f"two outputs out of the profile.")
                elif b_rooms is not None and any(key(room) == key(a.target) for room in b_rooms):
                    said.append(f"output {a.name} plays through {a.target} on its own, while "
                                f"output {b.name} plays through {b.target}, which the last scan "
                                f"heard {a.target} inside: one adhan asks that speaker twice, and "
                                f"the two asks knock each other off the speaker. Take one of the "
                                f"two outputs out of the profile.")
        return said

    def _free_name(self, rows: list, name: str) -> str:
        """A name the profile does not already use. The panel makes one up from the address
        it found, and two speakers on one street collide; the second gets a trailing -2."""
        taken = {(yamledit.entry_scalar(r, "name") or "").lower() for r in rows}
        while name in taken:
            name = f"{name}-2"
        return name

    def add_speaker(self, payload: dict) -> dict:
        """Point an output at a speaker the scan just saw.

        Playback re-resolves a Cast target by name every time it plays, so a
        speaker that was only switched on this afternoon needs no config change to
        be used; this is about telling muezzin you *want* that one.

        A speaker that already sounds through a group this profile plays through is
        refused at the door: see _asked_twice for the house that learned why.
        """
        target = str(payload.get("target") or "").strip()
        if not target:
            raise ValueError("which speaker?")
        # Who sits inside a group is a fact about the network, so the question is asked
        # of the last scan - before the profile is locked, taking one scan only if
        # there has never been one, the same bargain the level editors keep.
        self.warm_cast_scan()
        twice = self._asked_twice(target)
        if twice:
            raise ValueError(twice)
        with self._editing() as text:
            rows = yamledit.entries(text, "outputs")
            for row in rows:
                if (yamledit.entry_scalar(row, "target") or "").lower() == target.lower():
                    raise ValueError(f"{target} is already an output called {row['name']}")
            name = _slug(target)
            name = self._free_name(rows, name)
            fields = {"name": name, "kind": "google_cast", "target": target}
            if payload.get("volume") not in (None, ""):
                fields["volume"] = float(payload["volume"])
            saved = self.save_config(yamledit.append_entry(
                text, "outputs", fields, comment=f"{target}, added from the panel's speaker scan"))
        saved["output"] = name
        return saved

    def add_box(self, payload: dict) -> dict:
        """Point an output at a box that advertises itself on the LAN."""
        host = str(payload.get("host") or "").strip()
        if not host:
            raise ValueError("which box?")
        if not valid_host(host):
            raise ValueError(f"{host!r} is not a plain hostname or IP address, and a box has "
                             "to be reached by one of those")
        # The scan reports what kind of box it found, and this writes what the
        # loader will read - so the two have to be checked against each other
        # here, not one here and one in the reply.
        kind = str(payload.get("kind") or "lan_box").strip().lower()
        if kind != "lan_box":
            raise ValueError(f"the panel adds boxes as lan_box, not {kind}")
        port = None
        if payload.get("port") not in (None, ""):
            try:
                port = int(payload["port"])
            except (TypeError, ValueError):
                raise ValueError("the box's port has to be a number")
            if not 0 < port < 65536:
                raise ValueError(f"{port} is not between 1 and 65535")
        name = _slug(str(payload.get("name") or host))
        with self._editing() as text:
            rows = yamledit.entries(text, "outputs")
            for row in rows:
                if (yamledit.entry_scalar(row, "host") or "") == host:
                    raise ValueError(f"{host} is already an output called {row['name']}")
            name = self._free_name(rows, name)
            fields = {"name": name, "kind": "lan_box", "host": host}
            if port is not None:
                fields["port"] = port
            saved = self.save_config(yamledit.append_entry(
                text, "outputs", fields, comment=f"{name}, added from the panel's speaker scan"))
        saved["output"] = name
        return saved

    def remove_output(self, name: str) -> dict:
        """Delete an output, and say plainly which events that just orphaned.

        An event naming a target that no longer exists makes the whole profile
        unreadable - the loader refuses it, on purpose - so deleting the output
        and leaving the reference behind would take the daemon's schedule down.
        The reference is taken out in the same write, and the page reports it.
        """
        with self._editing() as text:
            row = _an_output_named(text, name)
            orphaned = []
            for ev in yamledit.entries(text, "events"):
                targets = yamledit.entry_list(ev, "targets") or []
                if name not in targets:
                    continue
                left = [t for t in targets if t != name]
                if not left:
                    raise ValueError(f"{name} is the only speaker for the event "
                                     f"{ev['name']}; give that event another target first, "
                                     f"or delete the event")
                orphaned.append(ev["name"])
            edited = text
            for ev_name in orphaned:                      # indices are stable: no entry
                ev = next(r for r in yamledit.entries(edited, "events") if r["name"] == ev_name)  # is added or removed
                targets = [t for t in (yamledit.entry_list(ev, "targets") or []) if t != name]
                edited = yamledit.edit_entry(edited, "events", ev["index"], {"targets": targets})
            saved = self.save_config(yamledit.delete_entry(edited, "outputs", row["index"]))
        saved["removed_output"] = name
        saved["events_rewritten"] = orphaned
        return saved

    def rename_output(self, payload: dict) -> dict:
        """Give an output the name this house calls it by, without anyone opening a file.

        A name is not a label: it is what events point at. So one rename has to land in
        two places, the output's own `name:` and every event `targets:` list that names
        it. Changing only the first leaves an event naming a speaker that no longer
        exists, and the loader refuses such a profile - the schedule would go down for a
        word. This is the same trap as deleting an output, arrived at from the other
        side, so it is handled the same way: rewrite the references in the one write and
        tell the page which events moved.
        """
        old = str(payload.get("from") or "").strip()
        asked = str(payload.get("to") or "").strip()
        # The guard is on what was typed, not on the slug: _slug has a fallback name for
        # a word with no letters or digits in it, and silently renaming somebody's
        # speaker to `output` because their box was empty would be a surprise at Fajr.
        if not asked or not any(c.isalnum() for c in asked):
            raise ValueError("what should it be called? one word, like kitchen-box")
        new = _slug(asked)
        with self._editing() as text:
            row = _an_output_named(text, old)
            taken = {(yamledit.entry_scalar(r, "name") or "").lower()
                     for r in yamledit.entries(text, "outputs")}
            if new.lower() in taken:
                raise ValueError(f"there is already an output called {new}")
            moved = [ev["name"] for ev in yamledit.entries(text, "events")
                     if old in (yamledit.entry_list(ev, "targets") or [])]
            edited = text
            for ev_name in moved:                          # indices stay put: nothing is
                ev = next(r for r in yamledit.entries(edited, "events") if r["name"] == ev_name)
                targets = [new if t == old else t          # added or removed, so an
                           for t in (yamledit.entry_list(ev, "targets") or [])]
                edited = yamledit.edit_entry(edited, "events", ev["index"], {"targets": targets})
            saved = self.save_config(yamledit.edit_entry(edited, "outputs", row["index"],
                                                         {"name": new}))
        saved["renamed"] = new
        saved["was_called"] = old
        saved["events_rewritten"] = moved
        return saved

    def set_output_volume(self, payload: dict) -> dict:
        """Ask one of our speakers for a level, and write that ask into the profile.

        The level a test comes out at was, until now, whatever the speaker or the
        computer sitting in front of it happened to be set to - so two households
        pressing **test** heard two different loudnesses and neither could say why.
        `volume:` is the profile's word for it and the backend already applies it to
        everything it plays through that output, a test included, so the page only has
        to write the number honestly:

        * only a kind of output whose `takes_volume` is true gets one. A computer's own
          level - the machine running muezzin, or the Pi in the attic - belongs to
          whoever is sitting at it, which is the same rule the preview on this page
          follows.
        * a speaker group is not one speaker but several, and the number written for it is
          what every room inside is asked for, for the length of a call. Measured on a LAN:
          aimed at the group's own receiver the ask moves a number inside it that its
          speakers ignore, so muezzin asks each room over a connection of that room's own and
          hands each one back to the level its owner had left it at when the call ends. A room
          at a level of its own is written in the profile under `members:`.
        * `null` puts it back to not saying anything, which on a Cast device means
          "whatever it is at right now".
        * the number is checked here, not at 5 am: a `volume:` of 40 loads, and a Cast
          device clamps it to full scale, so the house gets a shout instead of the
          background level somebody meant.
        """
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("which output?")
        level = _asked_level(payload.get("volume"))
        # Whether this output's target is a group is a question about the network, and the
        # answer can cost a scan, so it is asked before the profile is locked.
        self._scan_before_editing_if_cast(name)
        with self._editing() as text:
            row = self._row_that_takes_a_level(text, name)
            asked_of = (yamledit.entry_scalar(row, "target") or "").strip()
            if level is not None and self.cast_target_kind(asked_of) == "group":
                # Worth one line in the log, because the number means something different
                # here than it does beside a single speaker: it is what each room inside the
                # group will be asked for while a call plays, and every one of them goes back
                # afterwards. A room that wants a level of its own has a slider of its own
                # under this row, and that one writes the `members:` line.
                log.info("%s: %s is a speaker group, so %g is the level every room inside it "
                         "is asked for while a call plays; each goes back to the level it was "
                         "at when the call ends. A room at a level of its own has its own "
                         "slider under this row", name, asked_of, level)
            saved = self.save_config(yamledit.edit_entry(text, "outputs", row["index"],
                                                         {"volume": level}))
        saved["output"] = name
        saved["volume"] = level
        return saved

    def set_output_member(self, payload: dict) -> dict:
        """Ask one room inside a speaker group for a level of its own, and write that ask.

        This is the half of a group's level that a single number cannot say: the kitchen at
        50% over what was 10%, the study at 40% over what was 80%, each of them back at 10%
        and 80% the moment the call ends. The room's name is what the speaker answers to on
        the network, not a name invented here, which is why the list of rooms comes from the
        last scan and a name outside it is refused while the speakers are still saying what
        group they belong to: a typo written into `members:` is a room that plays at whatever
        level the Home app left it at, and the only notice of that is a line in the log at
        Fajr. Once the speakers are not talking, nothing here claims to know the rooms, and
        writing is allowed again.

        An empty level takes the room's line out, which puts it back to following the group's
        number: there is no level that means "as it was", because the level it was at is a
        fact about the room, not a choice the profile can make in advance.
        """
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("which output?")
        room = str(payload.get("speaker") or "").strip()
        if not room:
            raise ValueError("which room? the name a speaker inside that group answers to")
        level = _asked_level(payload.get("volume"))
        prior = self._scan_before_editing_if_cast(name)
        with self._editing() as text:
            row = self._row_that_takes_a_level(text, name)
            asked_of = (yamledit.entry_scalar(row, "target") or "").strip()
            if self.cast_target_kind(asked_of) == "speaker":
                raise ValueError(f"{asked_of} is one speaker and not a group, so it has no rooms "
                                 f"to set one by one: {name} is asked for its level on its own row")
            written = {str(who): value
                       for who, value in ((prior.members if prior else {}) or {}).items()}
            rooms, known = self.cast_rooms(asked_of, written)
            if level is not None and known and not any(r["name"] == room for r in rooms):
                raise ValueError(f"{asked_of} has no room called {room} on this network. The "
                                 f"speakers that say they are inside it: "
                                 f"{', '.join(r['name'] for r in rooms) or 'none would say'}")
            saved = self.save_config(yamledit.edit_entry_map(
                text, "outputs", row["index"], "members", room, level))
        if level is None:
            log.info("%s: %s has no level of its own again, so it follows what %s is asked for",
                     name, room, asked_of)
        else:
            log.info("%s: %s inside %s will be asked for %g while a call plays, and goes back to "
                     "the level it was at when the call ends", name, room, asked_of, level)
        saved["output"] = name
        saved["speaker"] = room
        saved["volume"] = level
        return saved

    def set_event_member(self, payload: dict) -> dict:
        """Ask one speaker for a level at one prayer, and write that ask under the prayer.

        This is what a house asks for when the same group is not wanted at the same level
        every time: the kitchen woken harder for Fajr, the study left alone, and the prayer
        that wants nothing extra left with nothing written under it at all. The room's name
        is the same name the group's own `members:` uses - what the speaker answers to on
        the network - and it is refused here for the same reason: a name the speakers are
        not claiming, typed while they are talking, would become a line the backend only
        notices as a warning at Fajr.

        An empty level takes the line out, which puts the room back to whatever the house
        asks of it: there is no number that means "as it was", because where the room was
        left is a fact about the room and not a choice the profile can make in advance.
        """
        at = str(payload.get("at") or "").strip()
        if not at:
            raise ValueError("which prayer?")
        friday = bool(payload.get("friday"))
        room = str(payload.get("speaker") or "").strip()
        if not room:
            raise ValueError("which room? the name a speaker answers to on the network")
        level = _asked_level(payload.get("volume"))
        ev = self._profile_event(at, friday)
        reached = [o for o in (self.runner.profile.targets_for(ev) if ev else [])
                   if getattr(KINDS.get(o.kind), "takes_volume", False)]
        # A scan is a broadcast, so it happens before the profile is locked, and only when
        # there is a speaker behind this prayer to ask.
        if reached:
            self.warm_cast_scan()
        with self._editing() as text:
            row = self._event_row(yamledit.entries(text, "events"), at, friday)
            if row is None:
                raise ValueError(f"no prayer at {at}{' on Fridays' if friday else ''} "
                                 "in this profile")
            if ev is None:
                # The text has this prayer and the running profile does not: the two got
                # out of step, and "plays through nothing askable" would blame the outputs
                # for a prayer the daemon has not even loaded.
                raise ValueError(f"the profile file has a prayer at {at}{' on Fridays' if friday else ''} "
                                 "but the running daemon has not loaded it; press reload and try again")
            if not reached:
                raise ValueError(f"{at} plays through nothing muezzin can ask for a level. "
                                 "A level is only ours to ask over a Cast connection; the "
                                 "level of a computer belongs to whoever is sitting at it")
            # A name is refused only when every output this prayer plays through has
            # actually answered about its rooms. What the scan knows about one speaker says
            # nothing about what a group that would not say contains, and a refusal built
            # on the first answer while a later output stayed silent would turn a guess
            # into a verdict. Silence anywhere is treated as not knowing, which is the same
            # bargain the group's own room slider keeps.
            certain, names, as_room = True, [], False
            for o in reached:
                target = str(o.target or "")
                kind = self.cast_target_kind(target)
                if kind == "group":
                    rooms, inside = self.cast_rooms(target, o.members)
                    certain = certain and inside
                else:
                    rooms = self.level_rooms(target, kind, o.members)
                    certain = certain and kind == "speaker"
                names += [str(r["name"]) for r in rooms]
                if kind == "group" and any(str(r["name"]) == room for r in rooms):
                    as_room = True
            if level is not None and certain and room not in names:
                seen = ", ".join(dict.fromkeys(names)) or "not one room in any group it reaches"
                raise ValueError(f"{room} is not a speaker this prayer plays through. The "
                                 f"speakers it plays through: {seen}")
            saved = self.save_config(yamledit.edit_entry_map(
                text, "events", row["index"], "members", room, level))
        if level is None:
            log.info("%s: %s has no level for this prayer of its own, so it follows what the "
                     "profile asks of it", at, room)
        elif as_room:
            log.info("%s: %s will be asked for %g for this prayer alone, and goes back to the "
                     "level it was at when the call ends", at, room, level)
        else:
            # A speaker the profile points at directly has a level of its own, and asking it
            # for another one is what the output's own `volume:` has always done: it stays.
            # Only a group's rooms are borrowed and handed back, because only they were
            # taken over a connection of their own for the length of one call.
            log.info("%s: %s will be asked for %g for this prayer alone, and keeps that level "
                     "after the call the way a speaker of its own does", at, room, level)
        saved["at"] = at
        saved["friday"] = friday
        saved["speaker"] = room
        saved["volume"] = level
        return saved

    def _profile_event(self, at: str, friday: bool):
        """The prayer in the loaded profile that the page is pointing at.

        The text has the entry the write goes into and the profile has what that entry
        reaches, which is the question a scan answers. Same bargain as `_event_row`, and
        the same reason: a Friday prayer and the everyday one are two entries, and writing
        the numbers of one under the other would be a quiet weekday.
        """
        for ev in self.runner.profile.events:
            if ev.at != at:
                continue
            in_friday = bool(ev.days and any(str(d).lower().startswith("fri") for d in ev.days))
            if in_friday == friday:
                return ev
        return None

    def _row_that_takes_a_level(self, text: str, name: str) -> dict:
        """The entry for one output, insisting it is a kind muezzin may ask for a level.

        Shared by the two level asks, because both are refused for the same reason: the
        message a person needs is about the kind of thing the output is, not about which
        of the two sliders they reached for.
        """
        row = _an_output_named(text, name)
        kind = (yamledit.entry_scalar(row, "kind") or "").strip().lower()
        cls = KINDS.get(kind)
        if cls is None:
            raise ValueError(f"{name} says it is {kind}, which is not one of "
                             f"{', '.join(sorted(KINDS))}")
        if not getattr(cls, "takes_volume", False):
            raise ValueError(f"{name} is {kind}: muezzin only asks a speaker it casts to "
                             "for a level, and the level of a computer belongs to whoever "
                             "is sitting at it")
        return row

    def save_upload(self, filename: str, data: bytes) -> dict:
        """Put a recording in media_dir, if it really is a recording.

        The suffix is what the uploader decided to call it; the first few bytes are
        what a speaker would be handed, so a file called adhan.mp3 that is really
        something else is refused here rather than at 5 am. It never overwrites:
        silently replacing the clip someone is already playing is not a reply a
        person can recover from, so a clash is an error and a new name is the fix.
        """
        root = Path(self.runner.profile.media_dir)
        name = Path(str(filename).replace("\\", "/")).name
        if not name or name != str(filename).replace("\\", "/"):
            raise ValueError("needs a plain file name, with no path in it")
        if name.startswith(".") or len(name) > 120:
            raise ValueError(f"{name} is not a name this will accept")
        suffix = Path(name).suffix.lower()
        if suffix not in AUDIO_SUFFIXES:
            raise ValueError(f"{name} is not one of {', '.join(sorted(AUDIO_SUFFIXES))}")
        if not data:
            raise ValueError(f"{name} is empty")
        kind = _sniff_audio(data)
        expected = {".mp3": "mp3", ".wav": "wav", ".ogg": "ogg", ".oga": "ogg",
                    ".opus": "ogg", ".flac": "flac", ".m4a": "m4a", ".aac": "m4a"}[suffix]
        if kind != expected:
            raise ValueError(f"{name} looks like {kind or 'not audio'} by its header, "
                             f"which is not the {expected} the name claims")
        root.mkdir(parents=True, exist_ok=True)
        dest = root / name
        try:
            with open(dest, "xb") as fh:      # exclusive: never overwrite
                fh.write(data)
        except FileExistsError:
            raise ValueError(f"{name} is already in {root}; pick it from the list, "
                             f"or upload it under a different name") from None
        log.info("uploaded %s (%d bytes) to %s", name, len(data), root)
        saved = {"uploaded": name, "bytes": len(data), "kind": kind}
        if self.runner.media:
            # the absolute path, because url_for resolves a bare name against the
            # working directory and would then refuse a file it just wrote
            saved["url"] = self.runner.media.url_for(dest)
        return saved

    def clip(self, name: str) -> tuple[Path, str]:
        """Which recording the browser should fetch for itself, and as what type.

        This is the preview: someone collecting recordings wants to know what one
        sounds like before assigning it to a prayer, so the page asks for the bytes
        and the sound comes out of the machine the page is open on. Nothing is sent
        to a speaker, and no machine's level is touched - the page has no volume
        control, because the level on a computer belongs to whoever is in front of
        it. That is also why this is a read and not a write: a guest should be able
        to hear the library on a read-only panel.

        Only a plain file name from `media_dir` answers. The header decides the
        type, so a file called adhan.mp3 that is really something else is served as
        what it is, or refused if the header is not audio at all.
        """
        plain = str(name).replace("\\", "/")
        if "/" in plain or not plain or plain.startswith("."):
            raise _Status(400, "needs a plain file name from the list, with no path in it")
        root = Path(self.runner.profile.media_dir).resolve()
        full = (root / plain).resolve()
        if not full.is_relative_to(root) or not full.is_file():
            raise _Status(404, f"{plain} is not one of the recordings in media_dir")
        with open(full, "rb") as handle:
            head = handle.read(12)
        kind = _sniff_audio(head)
        if kind not in CONTENT_TYPES:
            raise _Status(415, f"{plain} does not look like audio by its first bytes, so "
                               f"this browser would only fail at it")
        return full, CONTENT_TYPES[kind]

    # ---- serving ---------------------------------------------------------

    def start(self) -> None:
        # BaseHTTPRequestHandler's constructor takes only (request, address, server),
        # so the panel reaches the handler as a class attribute, not a kwarg.
        class Bound(_Handler):
            panel = self

        # LANServer rather than the standard library's class: see net.py.
        self._httpd = net.LANServer(("0.0.0.0", self.port), Bound)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        name="muezzin-web", daemon=True)
        self._thread.start()
        log.info("web panel at http://%s:%s", self.runner.media.host_ip if self.runner.media
                 else "127.0.0.1", self.port)

    def serve_forever(self) -> None:
        if not self._httpd:
            self.start()
        self._thread.join()

    def stop(self) -> None:
        net.let_go_of_the_listener(self)


class _Status(Exception):
    """An error that knows which HTTP status the page should see."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class _Handler(http.server.BaseHTTPRequestHandler):
    panel: WebPanel
    server_version = "muezzin"
    MAX_BODY = 256 * 1024
    _sent = False                 # at most one response per connection
    # One browser tab left open on a flaky wifi should not tie up a thread for
    # the rest of the day; if no bytes arrive for this long, the connection dies.
    timeout = 30

    def log_message(self, fmt, *args):
        log.debug("web http: " + fmt, *args)

    # helpers
    def _json(self, obj, status=200) -> None:
        body = json.dumps(obj).encode("utf-8")
        self._sent = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _write(self, content: bytes, content_type: str, status=200) -> None:
        self._sent = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _send_file(self, path: Path, content_type: str) -> None:
        """A recording, copied through in pieces rather than read into memory: a
        whole recitation runs to a hundred megabytes, and a browser previewing one
        should not need this process to hold all of it at once.

        The byte range the client asked for is honoured. That is what lets the
        page's slider jump to the middle of a clip: a browser only offers to seek in
        something it can ask part of, and a server that always answers from byte
        zero leaves the sound where it started with no word about why. An
        unsatisfiable ask is a 416 with the file's real length in it, because a
        client with the wrong idea about a file should be told, not quietly given
        the whole thing.
        """
        try:
            span = fileserve.plan(self.headers.get("Range"), path.stat().st_size)
        except fileserve.BadRange as exc:
            # Answered here rather than raised as an error, because the answer needs
            # the file's length in it and the generic error path has no idea what
            # length to name.
            self._sent = True
            fileserve.refuse(self, path.stat().st_size, str(exc))
            return
        self._sent = True
        fileserve.deliver(self, path, content_type, span, cache="no-store")

    def _fail(self, status: int, message: str) -> None:
        """Report an error - but never a second time on one connection, which is
        how a browser ends up parsing a status line out of the middle of a
        response and seeing nonsense."""
        if self._sent:
            return
        try:
            self._json({"error": message}, status)
        except Exception:
            self.close_connection = True

    def _host_ok(self) -> bool:
        """Is the name in the Host header a name this machine was asked for by?

        See WebPanel.serves_host: this is the check that stops somebody else's
        website from resolving its own domain to this LAN address and then
        reading the page - and the API behind it - as if it were its own.
        """
        return self.panel.serves_host(self.headers.get("Host"))

    def _same_origin(self) -> bool:
        """A browser always sends Origin on a POST, so a write from some other
        page - a form on a site someone in the house is visiting - is refused
        here. curl has no Origin and stays allowed; this is a guard for browsers,
        not access control."""
        if (self.headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "cross-origin"):
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        if origin == "null":            # a sandboxed or opaque-origin page
            return False
        return urlparse(origin).netloc.lower() == (self.headers.get("Host") or "").lower()

    def _declared_length(self) -> int | None:
        """How many bytes the client says it is sending, or None if it said something that
        is not a number.

        This page speaks HTTP/1.0 with a declared length, so the number is the only thing
        that says where a request ends; a body read past it leaves the remainder to be
        parsed as the next request. None rather than an answer here, because the three
        readers of the number part ways on a bad one: a request being answered is refused
        with a sentence, and a request that has already been refused just gets its socket
        closed, since there is no reply left to send.
        """
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None

    def _body(self) -> dict:
        if self.headers.get("Transfer-Encoding"):
            # Not implemented on purpose. This handler speaks HTTP/1.0, and a
            # chunked body read as though it were not chunked ends the request
            # early and leaves the rest of it to be parsed as the next one.
            raise _Status(501, "this page speaks HTTP/1.0 with Content-Length only")
        length = self._declared_length()
        if length is None:
            raise _Status(400, "Content-Length has to be a number")
        if length < 0:
            raise _Status(400, "Content-Length cannot be negative")
        if length > self.MAX_BODY:
            # an unauthenticated port should not allocate whatever a client asks for
            self._discard(length, self.MAX_BODY)
            raise _Status(413, f"a {length} byte body is more than this page needs")
        if length == 0:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise _Status(400, f"expected Content-Type: application/json, got {ctype or 'nothing'}")
        data = self.rfile.read(length)
        if len(data) != length:
            self.close_connection = True    # the rest of this socket is unknowable
            raise _Status(400, "the request body was cut short")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"expected a JSON body: {exc}")
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object, like {}")
        return payload

    def _discard(self, length: int, cap: int) -> None:
        """Read and throw away a body this handler has already refused.

        A client that is still writing when the socket closes takes a reset rather
        than the reply, and the browser then shows "network error" where the truth
        was "that file is too big". Draining up to the limit we just enforced costs
        bandwidth on a request that was failing anyway, and buys back the sentence
        that explains it.
        """
        remaining = min(length, cap)
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
        self.close_connection = True     # whatever follows is not ours to parse

    def _raw(self, limit: int) -> bytes:
        """A body that is the file itself, not JSON wearing a filename."""
        if self.headers.get("Transfer-Encoding"):
            raise _Status(501, "an upload needs Content-Length; this page does not read "
                               "chunked bodies")
        length = self._declared_length()
        if length is None:
            raise _Status(400, "Content-Length has to be a number")
        if length <= 0:
            raise _Status(400, "an upload needs the file in the body")
        if length > limit:
            self._discard(length, limit)
            raise _Status(413, f"{length} bytes is more than the {limit} byte limit "
                               f"for a recording")
        data = self.rfile.read(length)
        if len(data) != length:
            self.close_connection = True    # the rest of this socket is unknowable
            raise _Status(400, "the upload was cut short")
        return data

    def _drain(self, cap: int) -> None:
        """Throw away a body this handler has already refused.

        Refusing without reading leaves the bytes on the socket, and the next
        request on that connection - which a browser sends without waiting to be
        asked - then starts in the middle of the last one's file.
        """
        length = self._declared_length()
        if length is None:
            self.close_connection = True
            return
        if self.headers.get("Transfer-Encoding"):
            # A chunked body has no declared size, so there is nothing safe to
            # count out and throw away. Close instead of guessing where it ends.
            self.close_connection = True
            return
        if length > 0:
            self._discard(length, cap)

    # routes
    def do_GET(self) -> None:
        try:
            if not self._host_ok():
                self._json({"error": "this page answers to its own address, not to the name "
                                     "in that request"}, 403)
                return
            if self.path in ("/", "/index.html"):
                self._write(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self._json(self.panel.state())
            elif self.path.startswith("/api/speakers"):
                # ?refresh=1 rescans; without it the page gets the last scan and
                # is told when that was, so "cached" is visible instead of implied.
                # The key is matched exactly, because a query that merely happens
                # to contain the word somewhere else must not trigger a broadcast.
                wanted = (parse_qs(urlparse(self.path).query).get("refresh") or [""])[0]
                refresh = wanted.lower() not in ("", "0", "false", "no")
                self._json(self.panel.speakers(refresh))
            elif self.path.startswith("/api/clip"):
                # A recording for the browser to play by itself. A read, so it works
                # on a read-only panel: hearing what a clip sounds like changes
                # nothing, anywhere.
                site = (self.headers.get("Sec-Fetch-Site") or "").casefold()
                if site not in ("", "same-origin", "none"):
                    # The one read that hands over a file, so it gets the same
                    # courtesy the writes get: a browser says honestly whether the
                    # request came from this page or from somebody else's, and a
                    # library of recordings is not a public share. curl says
                    # nothing, and stays allowed; this is a browser guard.
                    self._json({"error": "recordings are only handed to this page"}, 403)
                    return
                name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
                clip, content_type = self.panel.clip(name)
                self._send_file(clip, content_type)
            elif self.path.startswith("/api/near"):
                # "What are these numbers near?" is a read, and an offline one: it works
                # on a read-only panel, and it asks nobody anything.
                query = parse_qs(urlparse(self.path).query)
                self._json(self.panel.near({
                    "latitude": (query.get("lat") or [""])[0],
                    "longitude": (query.get("lon") or [""])[0]}))
            elif self.path.startswith("/api/tile"):
                # One square of a map this daemon fetched, on a profile that asked for a
                # map. The browser never talks to the tile server itself: the page keeps
                # being a page from this address and nothing else.
                site = (self.headers.get("Sec-Fetch-Site") or "").casefold()
                if site not in ("", "same-origin", "none"):
                    self._json({"error": "map squares are only handed to this page"}, 403)
                    return
                query = parse_qs(urlparse(self.path).query)
                self._write(self.panel.tile((query.get("z") or [""])[0],
                                            (query.get("x") or [""])[0],
                                            (query.get("y") or [""])[0]), "image/png")
            else:
                self._json({"error": f"no such path: {self.path}"}, 404)
        except _Status as exc:
            # A refusal this side chose - a name that is not in media_dir, a file
            # whose header is not audio. It has a status and a reason already, and
            # turning it into a 500 with a traceback in the log would hide both.
            self._json({"error": str(exc)}, exc.status)
        except ValueError as exc:
            # Coordinates that are not coordinates: the read routes never reach the
            # write paths, so this is where their bad input gets a 400 with the reason
            # instead of a 500 and a line in a log nobody reads.
            self._fail(400, str(exc))
        except ConnectionError:
            pass  # the page went away mid-response, which is normal
        except Exception:                                         # never kill the thread
            # The exception's text names paths and values out of the profile; what
            # the page needs is that this side broke, and where to go for the rest.
            log.exception("GET %s failed", self.path)
            self._fail(500, "something went wrong on the daemon; its log has the detail")

    def do_POST(self) -> None:
        try:
            if not self._host_ok():
                # Nothing in the body is interpreted, but it is still read off the
                # socket and thrown away, bounded: a connection left half-read
                # reaches the page as a reset rather than as the reason for the
                # refusal, and the next thing on that connection becomes nonsense.
                self._drain(MAX_UPLOAD)
                self._json({"error": "this page answers to its own address, not to the name "
                                     "in that request"}, 403)
                return
            if not self._same_origin():
                self._drain(MAX_UPLOAD)
                self._json({"error": "this page only takes writes from its own origin"}, 403)
                return
            if self.path == "/api/geocode" and not self.panel.allow_edit:
                # The one path that is allowed past the read-only gate, because it is
                # not a change: it asks a question of a machine elsewhere and writes
                # nothing here. A household running a locked panel should still be able
                # to see what its coordinates mean, in the same way it can listen to a
                # recording or look at a scanned speaker.
                self._json(self.panel.find(self._body()))
                return
            if not self.panel.allow_edit:
                # Answered before any of the body is interpreted, but still read
                # off the socket and thrown away: a connection left half-read turns
                # whatever the browser sends next into nonsense.
                self._drain(MAX_UPLOAD)
                self._json({"error": "this panel is read-only; restart without --read-only "
                                     "to change the profile, add recordings or play test "
                                     "files"}, 403)
                return
            if self.panel.unwritable:
                # The same courtesy as the flag above, for a machine that says no on
                # its own: the folder named, the OS quoted, and no save asked to try.
                # A13, 2026-12-04: on a read-only mount this gate did not exist, and
                # every press walked into an `Errno 30` and heard back a bare 500.
                self._drain(MAX_UPLOAD)
                self._json({"error": _folder_refused(self.panel.unwritable)}, 403)
                return
            if self.path.startswith("/api/media/upload"):
                # Not JSON, so it does not go through _body(); and the body is read
                # before anything is answered - a socket left half-read turns the
                # next request on this connection into nonsense.
                data = self._raw(MAX_UPLOAD)
                name = (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
                self._json(self.panel.save_upload(name, data))
                return
            body = self._body()
            if self.path == "/api/output":
                self._json(self.panel.toggle_output(str(body["name"]), bool(body["enabled"])))
            elif self.path == "/api/test":
                self._json(self.panel.test_play(str(body["output"]),
                                                [str(m) for m in (body.get("media") or [])],
                                                body.get("draw")))
            elif self.path == "/api/test/stop":
                self._json(self.panel.stop_test(body))
            elif self.path == "/api/config":
                self._json(self.panel.save_config(str(body.get("text", ""))))
            elif self.path == "/api/reload":
                self._json(self.panel.reload())
            elif self.path == "/api/method":
                self._json(self.panel.set_method(body))
            elif self.path == "/api/geocode":
                # The one request this panel makes to a machine that is not on this
                # network, and it happens only because someone pressed find-it.
                self._json(self.panel.find(body))
            elif self.path == "/api/location":
                self._json(self.panel.set_location(body))
            elif self.path == "/api/hijri":
                self._json(self.panel.set_hijri_offset(body.get("days")))
            elif self.path == "/api/audio":
                self._json(self.panel.set_audio(body))
            elif self.path == "/api/speaker/add":
                self._json(self.panel.add_speaker(body))
            elif self.path == "/api/box/add":
                self._json(self.panel.add_box(body))
            elif self.path == "/api/output/remove":
                self._json(self.panel.remove_output(str(body["name"])))
            elif self.path == "/api/output/rename":
                self._json(self.panel.rename_output(body))
            elif self.path == "/api/output/volume":
                self._json(self.panel.set_output_volume(body))
            elif self.path == "/api/output/room":
                self._json(self.panel.set_output_member(body))
            elif self.path == "/api/event/room":
                self._json(self.panel.set_event_member(body))
            elif self.path == "/api/library/hold":
                self._json(self.panel.hold_recording(body))
            elif self.path == "/api/library/delete":
                self._json(self.panel.delete_recording(body))
            elif self.path == "/api/library/insert":
                self._json(self.panel.insert_recording(body))
            else:
                self._json({"error": f"no such path: {self.path}"}, 404)
        except _Status as exc:
            self._json({"error": str(exc)}, exc.status)
        except KeyError as exc:
            self._fail(400, f"missing field: {exc}")
        except ValueError as exc:
            self._fail(400, str(exc))
        except RuntimeError as exc:            # busy testing, or a disabled output
            self._fail(409, str(exc))
        except geocode.NeedsInternet as exc:
            # The page asked this daemon to ask somebody further away, and that further
            # away machine could not be reached at all.
            self._fail(504, str(exc))
        except geocode.GeocodeError as exc:
            # Reached, but would not answer honestly: a redirect, an error status, a
            # certificate this side could not verify. The reason is the whole message.
            self._fail(502, str(exc))
        except ConnectionError:
            pass  # the page went away mid-response, which is normal
        except Exception:
            log.exception("POST %s failed", self.path)
            self._fail(500, "something went wrong on the daemon; its log has the detail")
