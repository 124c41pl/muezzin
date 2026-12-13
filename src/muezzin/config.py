"""Configuration model: everything muezzin does is data, not enums.

A profile is a YAML file (see muezzin.example.yaml). The important design
decision: `method` is not a pick-from-a-list. It is a named preset that any single
number may override, so a community's own published angles are representable
without waiting for an upstream release.
"""
from __future__ import annotations

import os
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import yaml

from . import calc
from .calc import Adjustments, Location, MethodParams, method_from_config

# A `host:` ends up inside a URL the daemon builds when it talks to a LAN box, so
# keep it to what a hostname or an IP literal is actually allowed to contain.
# Spaces, `@`, `/`, `?` and control characters are not address characters; they
# are what an attacker-chosen value looks like.
_HOST_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]{1,253}$")


def valid_host(text: str) -> bool:
    """Is this a plausible host or address to send a request to?

    The profile is a local file, but it decides where the daemon opens
    connections, and a stray "http://" or a space in a `host:` field is far more
    likely a paste gone wrong than a working device. Checked at load time so the
    mistake surfaces as a sentence, not as silence at 5 am.
    """
    return bool(_HOST_RE.fullmatch(str(text)))


# The coordinates the starter profile ships with: a placeholder for New York, so
# a profile still carrying all three is one nobody has set up yet.
STARTER_LATITUDE = 40.7128
STARTER_LONGITUDE = -74.006
STARTER_TIMEZONE = "America/New_York"


def uses_starter_location(loc: Location) -> bool:
    """Is this profile still sitting on the starter's placeholder coordinates?

    This is the one kind of wrong that produces no error: the arithmetic is
    impeccable and the city is somebody else's. Kept deliberately narrow, so a
    profile whose author changed any one of the three values never hears from
    this function.
    """
    return (round(float(loc.latitude), 4) == STARTER_LATITUDE
            and round(float(loc.longitude), 4) == STARTER_LONGITUDE
            and str(loc.timezone) == STARTER_TIMEZONE)


def zone_of(name: str):
    """The machine's tz entry for a profile's zone name.

    The schedule and the panel both ask the same question - what day is it, what hour is
    it, in the zone the profile names - and both need a tz object to ask it with. Whether
    the name exists at all is settled when the profile is read, so this one does not
    catch anything: it is the construction, in one place.
    """
    return ZoneInfo(name)


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# What counts as a recording. The media server, the upload box, the picker on the page and
# the random picks all ask the same question - is this file something a speaker can be sent?
# - so they ask it once, here, and a suffix that is not in this set is not offered anywhere.
AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".flac", ".aac", ".opus"}

# How many recordings one event may ask the library for. An event that "randomly" plays
# two hundred files has no ending, and nobody means that; the number is a typo until it is
# about this big, so it is refused where it is typed rather than at 5 am.
MAX_RANDOM_PICKS = 50

# How far an event may be shifted from the prayer time it hangs off. Bigger than
# a day and it is no longer "the adhan, twenty minutes later", it is a typo that
# lands on some other weekday.
MAX_OFFSET_MIN = 1440

# `lead_seconds:` on an output: how early to start playing, so the sound is
# already going when the moment arrives. A few seconds covers a speaker finding
# its way onto the network; somebody who wants the call to be a heads-up ten
# minutes early is asking for something else, and that belongs on the event as
# `offset_min`, where the printed time moves with it. Past ten minutes the
# number is almost certainly a typo, so it is refused where it is typed.
MAX_LEAD_SECONDS = 600.0


def _inside(root: Path, rel) -> Path:
    """Resolve `rel` under `root`, and refuse if the result escapes it."""
    p = (root / str(rel)).resolve()
    if p != root and root not in p.parents:
        raise ValueError(f"{rel!r} is outside {root}; keep the files inside that folder and "
                         "name them relative to it")
    return p


@dataclass
class OutputConfig:
    """One place sound can end up: a Cast speaker, a group, the PC, a LAN box."""
    name: str
    kind: str                      # google_cast | lan_box | pc_speakers | file
    target: Optional[str] = None   # speaker/group name (Cast) or host (lan_box)
    host: Optional[str] = None
    port: Optional[int] = None
    volume: Optional[float] = None   # a speaker's level; a computer's is never touched
    # For a Cast group: one speaker inside it, and the level it gets for the length of a
    # call. A group has no level of its own that anybody hears, so a group's rooms are
    # named here one at a time - and each one is put back where it was afterwards.
    members: dict = field(default_factory=dict)
    lead_seconds: Optional[float] = None  # start this many seconds before the moment
    enabled: bool = True


@dataclass
class EventConfig:
    """What to play, when, and where."""
    name: str
    at: str                 # fajr|sunrise|dhuhr|asr|maghrib|isha|midnight|true_night|shurf|sunset
    offset_min: int = 0                      # play this many minutes after `at`
    media: list[str] = field(default_factory=list)
    random: int = 0                          # ask the library for this many, picked as it fires
    targets: list[str] = field(default_factory=list)   # output names; empty = all enabled
    volume: Optional[float] = None           # overrides the output's own volume
    # One level deeper than that: a speaker's own name on the network and the level to ask
    # that one for at this event alone. Under an output, `members:` says what a room is
    # asked for at every call; here it says what it is asked for at this one, and it
    # outranks every other number written for that name. A room this event says nothing
    # about is asked for whatever the output says (see backends._wanted_levels), which is
    # how a prayer leaves three of a group's four rooms at the house's usual level while
    # the kitchen gets woken for Fajr.
    members: dict = field(default_factory=dict)
    days: Optional[list[str]] = None         # e.g. ["fri"] to restrict


# What the page is allowed to draw for "where is this house". `osm`, the default,
# shows map squares that the daemon fetches from tile.openstreetmap.org on the
# owner's behalf - asked for with this program's name on the request, kept on
# disk, one request per square. `off` answers from the coordinates and the table
# of city centres muezzin carries, so that nothing at all leaves the network: the
# times, the schedule and playback are identical either way. This is the only
# thing muezzin fetches by itself, which is why it is spelled out here and named
# on the page under the map.
MAP_TILES = ("off", "osm")

# YAML 1.1, which safe_load follows, reads off, on, yes, no, true and false as
# booleans, so the documented opt-out line `map_tiles: off` arrives here as False and
# not as a word. A profile that will not load because of the one line written to switch
# something off is a bug in the reader, not in the person who typed it, so those
# spellings are translated here and the error is kept for words that mean neither.
TILE_WORDS = {"off": "off", "false": "off", "no": "off", "none": "off",
              "osm": "osm", "openstreetmap": "osm", "true": "osm", "yes": "osm",
              "on": "osm"}


@dataclass
class Profile:
    location: Location
    params: MethodParams
    asr_shadow: float
    adjustments: Adjustments
    media_dir: Path
    outputs: list[OutputConfig]
    events: list[EventConfig]
    library_exclude: list[str] = field(default_factory=list)
    http_port: int = 8010            # media port; MUEZZIN_HTTP_PORT overrides it
    hijri_offset: int = 0            # shift the displayed Hijri date to match your moon
    attribution: Optional[str] = None  # whose name the page shows in its credit line
    map_tiles: str = "osm"           # off, or osm: let the page show a map made by others
    out_dir: Optional[Path] = None   # the only directory `kind: file` outputs may write into
    path: Optional[Path] = None

    def output(self, name: str) -> Optional[OutputConfig]:
        return next((o for o in self.outputs if o.name == name), None)

    def nothing_assigned(self) -> bool:
        """True when no event names a recording and none asks the library for one.

        A starter profile sits in this state on purpose: its media_dir is empty, so
        an event naming `fajr.mp3` would be an appointment that fires on time into
        silence and produces no error anywhere. Left unassigned, the same morning
        says so in the log - and the page and the `times` table both ask this one
        question so that the first answer arrives before 5 am.
        """
        return all(not ev.media and not ev.random for ev in self.events)

    def media_path(self, rel) -> Path:
        """Resolve one entry of an event's `media:` list.

        Everything that reads a recording goes through here, so a profile that
        names `../../whatever.wav` is rejected where it is written rather than
        read out of nowhere at 5 am.
        """
        return _inside(self.media_dir, rel)

    def library(self) -> list[str]:
        """Every recording in media_dir, named the way an event would name it.

        The folder is the library: there is no database and no copy of anything, so what
        is in it is what you have, and a page that lists it, an upload box that adds to
        it and an event that picks from it are all looking at the same folder. Only the
        top level of it, which is the folder the media server serves and the upload box
        writes into: a recording in a subfolder is one the page cannot offer and a
        speaker cannot be sent to hear.
        """
        if not self.media_dir.is_dir():
            return []
        return sorted(p.name for p in self.media_dir.iterdir()
                      if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES)

    def random_picks(self, count: int) -> list[str]:
        """`count` recordings from the library, chosen now, never the excluded ones.

        Chosen when the event fires rather than when the profile is read, which is the
        point: the same Friday dhuhr sounds different next week, and putting a recording
        in the folder is all it takes to offer it. `library: exclude:` is how something
        stays out of the drawing without being deleted, because "do not play this by
        accident" and "I do not have this any more" are different intentions, and only
        one of them is served by deleting a file.

        Nothing remembers what was picked. A pool that kept its own history would stop
        surprising you, and surprising you is the only thing it is for.
        """
        if count <= 0:
            return []
        held_out = set(self.library_exclude)
        pool = [n for n in self.library() if n not in held_out]
        return random.sample(pool, min(count, len(pool)))

    def enabled_outputs(self) -> list[OutputConfig]:
        return [o for o in self.outputs if o.enabled]

    def targets_for(self, ev: EventConfig) -> list[OutputConfig]:
        if ev.targets:
            return [o for o in (self.output(n) for n in ev.targets) if o and o.enabled]
        return self.enabled_outputs()


def _member_levels(path, label, raw_members) -> dict:
    """Read a `members:` block: a speaker's name on the network, and the level to ask for.

    The same words for the same mistake wherever the block is written - under an output,
    where it is what a room is asked for at every call, or under an event, where it is
    what it is asked for at one - because the fix is the same either way: a name, a
    number between 0 and 1, one per line.

    Which names are legal is a question about the speakers, not about this file: a room
    can be renamed in the Google Home app tomorrow. So nothing here looks a name up. The
    page refuses a name the speakers are not answering to while they are answering, and
    the log at the next call says which name it could not find and what it can see.
    """
    if not isinstance(raw_members, dict):
        raise ValueError(f"{path}: {label} has a `members:` block that is not speaker names "
                         "with levels under them, like `members:` with `Kitchen speaker: 0.4` "
                         "on the line after")
    levels: dict[str, float] = {}
    for who, level in raw_members.items():
        if isinstance(level, bool):
            # `off:` and `yes:` parse as booleans in YAML, and float() would quietly turn
            # them into 0.0 and 1.0: the room silenced or at full blast on a line that
            # never asked for either. Words are not levels.
            raise ValueError(f"{path}: {label} gives the speaker {who!r} the level {level!r}, "
                             "which is a yes-or-no, not a number between 0 and 1. If that is "
                             "what you mean, write 0.0 or 1.0.")
        try:
            value = float(level)
        except (TypeError, ValueError):
            raise ValueError(f"{path}: {label} gives the speaker {who!r} the level {level!r}, "
                             "which is not a number between 0 and 1") from None
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"{path}: {label} gives the speaker {who!r} the level {value:g}. "
                             "A speaker's level is a number between 0 and 1, the same way the "
                             "Google Home app writes it.")
        levels[str(who)] = value
    return levels


def _port(value, label: str) -> int:
    """A port number, with the error naming where the value came from: this file,
    or the variable that overrode it.

    Checked here because the alternative is worse for whoever reads it. A port that
    is not a number, found later, is a socket error about an address family or an
    "invalid literal for int()" traceback from inside the media server; a port out
    of range is a server that binds something nobody meant to open. Either way the
    message names a socket, not the word that was typed.
    """
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a port number between 0 and 65535, got {value!r}. "
                         "0 means pick a free port.") from None
    if not 0 <= port < 65536:
        raise ValueError(f"{label} must be between 0 and 65535, got {port}. "
                         "0 means pick a free port.")
    return port


def load_profile(path) -> Profile:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")

    locraw = raw.get("location") or {}
    try:
        latitude = float(locraw["latitude"])
        longitude = float(locraw["longitude"])
    except (KeyError, TypeError, ValueError):
        # A KeyError here would be a traceback over a missing decimal point, and
        # the person reading it would not be told which line to fix.
        raise ValueError(f"{path}: location needs latitude and longitude as numbers; "
                         f"this one says {locraw if isinstance(locraw, dict) else locraw!r}") from None
    if not -90.0 <= latitude <= 90.0 or not -180.0 <= longitude <= 180.0:
        raise ValueError(f"{path}: location latitude must be between -90 and 90 and longitude "
                         f"between -180 and 180, got {latitude}, {longitude}")
    tzname = str(locraw["timezone"])
    try:
        ZoneInfo(tzname)
    except (KeyError, ValueError):
        # Nothing checks the zone again before the daemon has already started, so
        # a typo here would end as a traceback and a silent morning.
        raise ValueError(f"{path}: location timezone {tzname!r} is not a zone this machine "
                         "knows. Use an IANA name like America/New_York.") from None
    loc = Location(
        latitude=latitude,
        longitude=longitude,
        timezone=tzname,
        elevation_m=float(locraw.get("elevation_m", 0.0)),
    )

    mraw = dict(raw.get("method") or {})
    preset = mraw.pop("preset", None) or mraw.pop("method", "mwls")
    shadow_raw = mraw.pop("asr_shadow", "standard")
    # minute offsets are part of "how the times for this house are worked out", so
    # people write them inside the method block as often as at the top level. Read
    # either place - and never drop a name quietly, because an offset that reaches
    # no prayer is worse than an offset nobody asked for.
    margin = mraw.pop("adjustments", None) or {}
    params = method_from_config({"method": preset, **mraw})

    shadow = (calc.ASR_SHADOW_HANAFI if str(shadow_raw).lower().startswith("hana")
              else calc.ASR_SHADOW_STANDARD)

    araw = raw.get("adjustments") or {}
    for label, table in (("method.adjustments", margin), ("adjustments", araw)):
        if not isinstance(table, dict):
            raise ValueError(f"{path}: {label} should name prayers with minutes, "
                             f"not {table!r}")
    clash = sorted(set(margin) & set(araw))
    if clash:
        raise ValueError(f"{path}: {', '.join(clash)} is adjusted twice, once under method: "
                         f"and once at the top level; keep the one you mean")
    merged = {**margin, **araw}
    unknown = sorted(k for k in merged if k not in Adjustments.__dataclass_fields__)
    if unknown:
        raise ValueError(f"{path}: {', '.join(unknown)} is not a prayer time that can be "
                         f"nudged; the names are {', '.join(Adjustments.__dataclass_fields__)}")
    try:
        adj = Adjustments(**{k: int(v) for k, v in merged.items()})
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: adjustments want whole minutes per prayer; {exc}") from None

    media_dir = (path.parent / str(raw.get("media_dir", "media"))).resolve()
    # `kind: file` outputs copy recordings somewhere. That is a genuinely useful
    # feature and a genuine way to write into any directory on the machine, so the
    # profile names one root and the outputs live inside it.
    out_dir = (path.parent / str(raw.get("out_dir", "out"))).resolve()

    # The library is the media folder itself, so the only thing the profile gets to say
    # about it is what to keep out of random picks. A name with a path in it is a mistake
    # about which file is meant, so it is an error rather than a rule that quietly never
    # matches anything.
    libraw = raw.get("library") or {}
    if not isinstance(libraw, dict):
        raise ValueError(f"{path}: library: holds an exclude: list of names, not {libraw!r}")
    stray = sorted(k for k in libraw if k != "exclude")
    if stray:
        raise ValueError(f"{path}: library: has no {', '.join(stray)}; the one thing it holds is "
                         "exclude:, the names that random picks never reach")
    exclude = []
    for held in libraw.get("exclude") or []:
        name = str(held)
        if not name or Path(name).name != name:
            raise ValueError(f"{path}: library exclude: takes the name of a file in media_dir, "
                             f"not {name!r}; the folder is one level deep and there is nothing to "
                             "look inside")
        try:
            _inside(media_dir, name)
        except ValueError as exc:
            raise ValueError(f"{path}: library exclude: {exc}") from None
        exclude.append(name)

    outputs = []
    from .backends import KINDS          # lazy: keeps config importable without the players
    for item in raw.get("outputs") or []:
        kind = str(item["kind"])
        if kind not in KINDS:
            raise ValueError(f"{path}: output {item.get('name')!r} has unknown kind {kind!r}; "
                             f"known kinds: {', '.join(sorted(KINDS))}")
        host = item.get("host")
        if kind == "file":
            dest = Path(str(host or item.get("target") or "out"))
            dest = dest.resolve() if dest.is_absolute() else (path.parent / dest).resolve()
            if dest != out_dir and out_dir not in dest.parents:
                raise ValueError(f"{path}: output {item.get('name')!r} writes to {dest}, which is "
                                 f"outside out_dir ({out_dir}). Set out_dir in the profile if you "
                                 "want the copies somewhere else.")
            host = str(dest)            # already absolute, so the backend cannot reinterpret it
        elif host is not None and not valid_host(host):
            raise ValueError(f"{path}: output {item.get('name')!r} has host {host!r}, which is not "
                             "a plain hostname or IP address")
        port = item.get("port")
        if port is not None:
            port = int(port)
            if not 0 < port < 65536:
                raise ValueError(f"{path}: output {item.get('name')!r} has port {port}, which is "
                                 "not between 1 and 65535")
        lead = item.get("lead_seconds")
        if lead is not None:
            lead = float(lead)
            if not 0.0 <= lead <= MAX_LEAD_SECONDS:
                raise ValueError(
                    f"{path}: output {item.get('name')!r} has lead_seconds {lead:g}, which is not a "
                    f"number of seconds between 0 and {MAX_LEAD_SECONDS:g}. A lead is how early the "
                    "sound starts so that the first note lands on the moment; for longer notice, put "
                    "offset_min on the event, where the printed time moves with it.")
        # A group's rooms are written down one at a time, because a group has no level
        # of its own that anybody hears (see backends). Written for any other kind of
        # output it is a mistake worth stopping over: the name would never be looked up.
        raw_members = item.get("members") or {}
        members = _member_levels(path, f"output {item.get('name')!r}", raw_members)
        if raw_members and kind != "google_cast":
            raise ValueError(f"{path}: output {item.get('name')!r} is kind {kind} and carries "
                             "`members:`. Speakers inside a group are a Cast thing; for this kind "
                             "there is one thing to play through, and `volume:` is the level for it.")
        outputs.append(OutputConfig(
            name=str(item["name"]),
            kind=kind,
            target=item.get("target"),
            host=host,
            port=port,
            volume=(float(item["volume"]) if item.get("volume") is not None else None),
            members=members,
            lead_seconds=lead,
            enabled=bool(item.get("enabled", True)),
        ))

    events = []
    for item in raw.get("events") or []:
        name = str(item.get("name") or item["at"])
        offset = int(item.get("offset_min", 0))
        if not -MAX_OFFSET_MIN <= offset <= MAX_OFFSET_MIN:
            raise ValueError(f"{path}: event {name!r} has offset_min {offset}; a shift has to stay "
                             f"within one day ({MAX_OFFSET_MIN} minutes), otherwise the event "
                             "lands on a different weekday and never fires")
        # `random: 2` is the event asking the library for two recordings, drawn as it
        # fires. A number outside this range is a typo, and a typo here is a morning that
        # does not stop playing, so the ceiling is said out loud with the number that
        # broke it.
        try:
            picks = int(item.get("random", 0))
        except (TypeError, ValueError):
            raise ValueError(f"{path}: event {name!r} has random {item.get('random')!r}, which is "
                             "not a number of recordings to draw from the library") from None
        if not 0 <= picks <= MAX_RANDOM_PICKS:
            raise ValueError(f"{path}: event {name!r} has random: {picks}, which is not a number "
                             f"between 0 and {MAX_RANDOM_PICKS}. This is how many to pick out, not "
                             "how much to play; the library is what it is, so a big number here is "
                             "a typo rather than a long afternoon.")
        days = None
        if item.get("days"):
            raw_days = item["days"]
            if isinstance(raw_days, str):
                # `days: fri` reads as one weekday in YAML, so accept it as one;
                # iterating the string instead would check the letters f, r, i.
                raw_days = [raw_days]
            days = [str(d).lower()[:3] for d in raw_days]
            bad = [d for d in days if d not in WEEKDAYS]
            if bad:
                raise ValueError(f"{path}: event {name!r} has days it does not name: "
                                 f"{', '.join(bad)}; use {', '.join(WEEKDAYS)}")
        targets = [str(t) for t in (item.get("targets") or [])]
        # A prayer's own levels, for the house that wants Fajr to wake the kitchen and
        # leave the study at its usual level. The names are read the same way they are
        # under an output, and refused the same way; what is checked here instead is
        # whether this event reaches anything that has a level to be asked for at all.
        members = _member_levels(path, f"event {name!r}", item.get("members") or {})
        if members:
            reached = [o for o in outputs if o.enabled and (not targets or o.name in targets)]
            if not any(o.kind == "google_cast" for o in reached):
                names = [f"{o.name} (kind {o.kind})" for o in reached]
                what = ", ".join(names) if names else "nothing enabled"
                raise ValueError(
                    f"{path}: event {name!r} names speakers under `members:`, but nothing it plays "
                    f"through is a speaker muezzin casts to. What it reaches: {what}. "
                    "A level is only ours to ask over a Cast connection; the level of a computer "
                    "belongs to whoever is sitting at it.")
        events.append(EventConfig(
            name=name,
            at=str(item["at"]),
            offset_min=offset,
            media=[str(m) for m in (item.get("media") or [])],
            random=picks,
            targets=targets,
            volume=(float(item["volume"]) if item.get("volume") is not None else None),
            members=members,
            days=days,
        ))

    # A typo in a config file otherwise shows up as silence at 5 am, which is the
    # worst possible time to discover it, so reject the file now instead.
    from .scheduler import PRAYER_KEYS
    known_outputs = {o.name for o in outputs}
    for ev in events:
        if ev.at not in PRAYER_KEYS:
            raise ValueError(f"{path}: event {ev.name!r} has unknown `at: {ev.at}`; "
                             f"known times: {', '.join(PRAYER_KEYS)}")
        unknown = [t for t in ev.targets if t not in known_outputs]
        if unknown:
            raise ValueError(f"{path}: event {ev.name!r} targets output(s) that do not exist: "
                             f"{', '.join(unknown)}. Outputs you defined: "
                             f"{', '.join(sorted(known_outputs)) or 'none'}")
        # An event with neither `media:` nor `random:` is deliberately not an error,
        # and this is the record of why not. The check used to raise here, which read
        # like the right call - a typo in a profile should not surface as a silent
        # morning at 5 am. But it decided that a schedule cannot be written before
        # its audio arrives, and that is a lie about how a household gets built:
        # `muezzin init` makes an empty media folder, so the only starter that passed
        # this check named five recordings that did not exist. That version shipped,
        # and it is the worse of the two failures - five appointments firing on time
        # into silence on a machine where every part of the setup was correct, with
        # the profile itself claiming each one had something to play.
        # Unassigned is therefore legal, and what it costs is paid for by being said
        # out loud in three places: `starter_warnings` when the command line loads a
        # profile, a notice at the top of the page, and a line in the daemon's log
        # naming the folder it looked in at the minute it would have played.
        for m in ev.media:
            try:
                _inside(media_dir, m)
            except ValueError as exc:
                raise ValueError(f"{path}: event {ev.name!r}: {exc}") from None

    # Display-only, but a typo here silently moves every Hijri date on the page,
    # so keep it in the small range where it means "our moon and your moon
    # disagreed by a day".
    offset_raw = raw.get("hijri_offset", 0)
    try:
        offset = int(offset_raw)
    except (TypeError, ValueError):
        raise ValueError(f"{path}: hijri_offset must be a whole number of days, "
                         f"got {offset_raw!r}") from None
    if not -3 <= offset <= 3:
        raise ValueError(f"{path}: hijri_offset must be between -3 and 3, got {offset}. "
                         "It shifts the Hijri date the page shows, not the prayer times.")

    # The media port belongs to the profile, because which port this household's
    # recordings are served over is part of its setup. MUEZZIN_HTTP_PORT says
    # otherwise for this one run, and it wins: a container image carries the
    # profile it is about to read, so whoever starts a second muezzin on a machine
    # that already runs one has no file to edit before the bind happens, and the
    # second daemon would otherwise fail on the port the first one is holding.
    # `0` still means "take a free one", which is the answer when several
    # containers share a machine and nobody wants to keep a port ledger.
    http_port = _port(raw.get("http_port", 8010), f"{path}: http_port")
    env_http = (os.environ.get("MUEZZIN_HTTP_PORT") or "").strip()
    if env_http:
        http_port = _port(env_http, "MUEZZIN_HTTP_PORT")

    # The position diagram on the page is arithmetic and always available. Map tiles are
    # a different kind of thing: they come from somebody else's machine. So the knob is
    # spelled out, the default is said out loud on the page, and a typo is an error
    # rather than an accident that quietly stops - or starts - sending requests away
    # from this network.
    tiles = TILE_WORDS.get(str(raw.get("map_tiles", "osm")).strip().casefold())
    if tiles is None:
        raise ValueError(f"{path}: map_tiles is one of {', '.join(MAP_TILES)}, got "
                         f"{raw.get('map_tiles')!r}. osm is the default and draws the "
                         "position on squares from tile.openstreetmap.org, which the page "
                         "then has to credit; off keeps every request inside this network "
                         "and draws the position from the coordinates alone.")

    return Profile(location=loc, params=params, asr_shadow=shadow, adjustments=adj,
                   media_dir=media_dir, outputs=outputs, events=events,
                   library_exclude=exclude,
                   http_port=http_port, hijri_offset=offset,
                   attribution=(str(raw["attribution"]) if raw.get("attribution") else None),
                   map_tiles=tiles,
                   out_dir=out_dir, path=path)
