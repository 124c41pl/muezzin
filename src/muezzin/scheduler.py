"""Scheduling: turn a profile's events into wall-clock wakeups and run them.

Times come from calc.compute_times as decimal hours measured against one civil offset:
the offset the zone had at the middle of that day. They may fall past midnight (a late
isha, a Reykjavik maghrib at 00:04). On an ordinary day that scale and the clock on the
wall are the same thing and nothing needs saying about it. On a day when the zone changed
offset they are not, so the hours here are turned into instants using the offset they were
measured against and then read back through ZoneInfo: the tz database, and not hand-rolled
arithmetic, is what knows that a spring-forward morning has no half-past two in it and
that an hour appears twice on the other day.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import queue
import threading
import time
from pathlib import Path
from typing import Iterable, Optional

from . import calc, localplay, release_version
from .config import EventConfig, OutputConfig, Profile, zone_of

# How late an event may be and still be worth playing. A speaker that is asleep
# or buffering can hold the queue up, and an adhan that arrives forty minutes
# after the time it belongs to is not a reminder, it is a wrong claim about the
# prayer times - so it gets logged and skipped instead.
LATE_GRACE = dt.timedelta(minutes=15)

# Where the daemon keeps the moments it has already dealt with, in the folder the
# profile itself lives in. The look-back just above is what saves a call that was
# held up behind a busy speaker, and it cannot tell that from a daemon that has
# only just started: a process that begins with no memory of its own says the last
# adhan again. Measured twice on 2026-11-30, 9 minutes and 12 minutes after asr had
# already gone out, both times by an install that had just finished - which is why
# the answer is a file and not a variable. It sits beside the profile rather than
# in some system folder because the profile's folder is the one place the installer
# guarantees the service can write to, whichever account it runs as.
STATE_NAME = "muezzin-state.json"

# How far back that file is worth keeping: the look-back window covers a call that
# is still worth saying, so entries older than a couple of days answer no question
# anyone will ask, and the file does not grow for as long as the machine lives.
STATE_KEEP = dt.timedelta(days=2)

# The other promise a mid-call restart can leave hanging in the house: speakers still at
# the level an adhan borrowed, because the hand-back runs when the call ends and the
# process that promised it may not be there when it does. Measured on 2026-12-05, when
# an upgrade at 18:08:31 killed the daemon two minutes into isha and all four rooms woke
# up at the borrowed 0.2. Same folder, same reason as the note above.
LEVELS_NAME = "muezzin-levels.json"

# How much time an event must still have before the daemon will do housekeeping
# while it waits - closing the players a reload parked. That work means talking to
# speakers, and a speaker that has gone quiet answers slowly. Doing it inside the
# last half-minute before a call is one of the ways a call ends up late, so the
# daemon stops tidying when the moment gets close.
IDLE_TIDY = 30.0

log = logging.getLogger("muezzin.scheduler")

PRAYER_KEYS = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha",
               "midnight", "true_night", "shurf", "sunset")


class ScheduledEvent:
    def __init__(self, when: dt.datetime, event: EventConfig):
        self.when = when
        self.event = event

    def __repr__(self):
        return f"<{self.when:%Y-%m-%d %H:%M} {self.event.name}>"


def events_for_date(profile: Profile, date: dt.date) -> list[ScheduledEvent]:
    tzname = profile.location.timezone
    times = calc.compute_times(profile.location, date, profile.params,
                               asr_shadow=profile.asr_shadow, adjustments=profile.adjustments)
    out: list[ScheduledEvent] = []
    for ev in profile.events:
        if ev.days and date.weekday() not in _day_names_to_index(ev.days):
            continue
        hours = getattr(times, ev.at, None)
        if hours is None:
            log.warning("%s: %s has no computable time on %s (high-latitude rule? skipping)",
                        ev.name, ev.at, date)
            continue
        when = _wall_clock(date, hours + ev.offset_min / 60.0, tzname,
                           times.utc_offset_hours)
        out.append(ScheduledEvent(when, ev))
    return sorted(out, key=lambda e: e.when)


def clock_hours(times: calc.PrayerTimes, tzname: str) -> dict:
    """Each time from `times` as the reading a clock on the wall will show.

    On an ordinary day every number comes back unchanged, which is what the test for an
    ordinary day checks. Where the zone moved its own clock during the day they do not: a
    raw value can name a minute no clock ever showed, or name one that showed twice, and a
    table printing it would be promising a call at a time that did not exist. Going through
    the instant and back is what makes the row a person reads and the moment the speakers
    sound be the same event, which is the whole promise a timetable makes.

    The past-midnight convention the tables already use is kept: a time belonging to the
    evening before comes back negative and one in the next morning above 24, so the same
    formatter that marks an isha at 00:24 marks these too.
    """
    day = dt.date.fromisoformat(times.date)
    out: dict = {}
    for key in PRAYER_KEYS:
        value = getattr(times, key, None)
        if value is None:
            continue
        stamp = _wall_clock(day, value, tzname, times.utc_offset_hours)
        hours = stamp.hour + (stamp.minute * 60 + stamp.second) / 3600.0
        if stamp.date() > day:
            hours += 24.0
        elif stamp.date() < day:
            hours -= 24.0
        out[key] = hours
    return out


def printed_minute(when: dt.datetime) -> dt.datetime:
    """The minute to tell a person about, taken from the instant the speakers sound at.

    Most of what a person reads about an appointment is a decimal hour that has been
    through `clock_hours` and rounded to the nearest minute: the page's prayer table,
    `muezzin times`. The appointment lines used to print the instant itself with `%H:%M`,
    which cuts the seconds off instead of rounding them, so one screen could name the same
    call by two different minutes. Measured on 2026-12-03: this house's maghrib fell at
    16:48:52, the page's own table said 16:49 and the page's own list of what is coming
    said 16:48, with nothing on the screen to say which minute to listen for. Which minute
    a call belongs to is not a thing a person should have to work out, so every appointment
    that gets printed or put in the page's state comes through here.

    The rule is the one the tables use, spelled out: the nearest minute, and a moment
    sitting on the half-minute belongs to the minute after it. `cli._fmt` and `web._fmt`
    now say the same thing about the decimal hours `clock_hours` hands them, because the
    float there used to decide which way an exact half-minute went: on that same day true
    night fell at 23:28:30.6, the tables said 23:29 and rounding the instant carefully
    said 23:28, which is how this was caught. The instant itself is left alone: the
    recording is still handed to the speakers a few seconds ahead of it, and lateness is
    still measured against the true moment.
    """
    base = when.replace(second=0, microsecond=0)
    if when.second * 1_000_000 + when.microsecond >= 30_000_000:
        return base + dt.timedelta(minutes=1)
    return base


def _day_names_to_index(names: Iterable[str]) -> set[int]:
    table = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    return {table[str(n).lower()[:3]] for n in names}


def _wall_clock(date: dt.date, hours: float, tzname: str,
                offset_hours: Optional[float] = None) -> dt.datetime:
    """The instant a decimal-hours value describes.

    With offset_hours the value is on calc's scale: hours past midnight measured against
    one fixed civil offset, the one the zone had at the middle of the day. That is the
    only reading that keeps a call on the right moment on a day the clock moved, because
    it is the scale the sun's position was solved against. The same hours read as wall
    clock time land an hour off on a spring-forward morning, and on a fall-back morning
    the minute they name happened twice, with nothing in the number to say which.

    Without offset_hours the value is taken as wall-clock time on that date, spilling into
    the next day when it has to, and an ambiguous or impossible minute is resolved by the
    tz database's default (fold=0).
    """
    zone = zone_of(tzname)
    naive = dt.datetime(date.year, date.month, date.day) + dt.timedelta(hours=hours)
    if offset_hours is None:
        return naive.replace(tzinfo=zone)
    scale = dt.timezone(dt.timedelta(hours=offset_hours))
    return naive.replace(tzinfo=scale).astimezone(zone)


def upcoming(profile: Profile, now: Optional[dt.datetime] = None, days: int = 2) -> list[ScheduledEvent]:
    """Events from today through `days` ahead, in chronological order, past ones dropped."""
    now = now or dt.datetime.now(dt.timezone.utc)
    local_today = now.astimezone(zone_of(profile.location.timezone)).date()
    out: list[ScheduledEvent] = []
    # start one day back: a maghrib that falls at 00:38 belongs to yesterday's
    # row, and a window that begins at today never sees it. The filter below
    # drops the parts of that row that have already gone by.
    for i in range(-1, days + 1):
        out.extend(events_for_date(profile, local_today + dt.timedelta(days=i)))
    return [e for e in out if e.when >= now]


def lead_of(targets: Iterable) -> float:
    """Seconds before the moment a set of speakers should start playing: the cost
    of the slowest one, or what the profile says for it. `Runner.lead` and
    `muezzin next` both read this, so what the daemon does and what the command
    line promises are the same number."""
    from . import backends as B
    leads = [B.lead_for(out) for out in targets]
    return max(leads) if leads else 0.0


def tidy_is_safe(deadline: float, now: float) -> bool:
    """Is there enough slack before the next moment to bother shutting down the
    players that a reload parked?

    Closing one means talking to a speaker, and a speaker that has gone quiet
    answers slowly: tens of seconds has been measured on a real LAN. Doing that
    in the last half-minute before a call is on its own enough to make the call
    late, so the daemon stops tidying as the moment gets close and lets parked
    players wait for the next quiet stretch. Waking on time outranks tidying up.
    """
    return deadline - now >= IDLE_TIDY


def _let_the_retired_go(retired: list) -> None:
    """Empty the list of things a reload took out of service.

    A backend closes and a media server stops: both mean "let go of the socket", and a
    reload can hand either one to this list, which is why the closer is looked for under
    both names. One that will not close cleanly is named and passed over: the thing it
    was holding is going away with it either way, and a reload that stopped halfway
    through would leave the schedule in the state nobody is looking at.
    """
    while retired:
        thing = retired.pop(0)
        closer = getattr(thing, "close", None) or getattr(thing, "stop", None)
        try:
            if closer is not None:
                closer()
        except Exception as exc:
            log.warning("a retired player did not close cleanly: %s", exc)


class Runner:
    """Resolves backends once and fires events until stopped."""

    def __init__(self, profile: Profile):
        from .media import MediaServer

        self.profile = profile
        # only start the media server if some output can only play a URL it fetches
        self.media = None
        if self._needs_urls(profile):
            self.media = MediaServer(profile.media_dir, profile.http_port)
            self.media.start()
        self.backends = {}
        self.backends = self._build_backends()
        # Bumped whenever the running config changes. run_forever computes its
        # queue once per pass and then sleeps for hours, so this is how an edit
        # made while the daemon sleeps reaches the schedule.
        self.generation = 0
        self._stop = threading.Event()
        # One thing out of the speakers at a time: a test file from the web page
        # must not play on top of the adhan that is due.
        self._play_lock = threading.Lock()
        # players a reload or a toggle took out of service, waiting for the
        # player thread to come up for air
        self._retired: list = []
        # Playing happens on its own thread. A sleeping or buffering speaker can
        # hold one play for minutes, and the schedule has to keep advancing while
        # that happens instead of losing the prayers that come due during it.
        self._pending: queue.Queue = queue.Queue()
        # The moments this daemon has already dealt with, each keyed by its event
        # and its minute: played, or refused out loud for being too late. Read back
        # from the file named by STATE_NAME before the player thread starts, so a
        # service that has just been upgraded, rebooted or crash-restarted knows
        # what the speakers have already heard. See STATE_NAME for why that is a
        # file at all.
        self._said: dict = {}
        self._settled: dict = {}
        self._state_path: Optional[Path] = None
        if getattr(profile, "path", None) is not None:
            self._state_path = Path(profile.path).parent / STATE_NAME
        self._read_state()
        if self._state_path is not None:
            # The other book a mid-call restart inherits: borrowed speaker levels. Open
            # it beside the note and settle what it says is still owed, before this
            # process starts making promises of its own.
            from . import backends as B
            B.open_level_ledger(self._state_path.parent / LEVELS_NAME)
            B.keep_left_promises()
        threading.Thread(target=self._drain, daemon=True, name="muezzin-player").start()

    def _needs_urls(self, profile: Profile) -> bool:
        from . import backends as B
        return any(getattr(B.KINDS.get(o.kind), "needs_urls", False)
                   for o in profile.enabled_outputs())

    def _build_backends(self) -> dict:
        from . import backends as B
        return {o.name: B.build(o, self.media) for o in self.profile.enabled_outputs()}

    def _media_matches(self, profile: Profile, server) -> bool:
        """Is the media server we already have the one this profile wants?"""
        if server is None or Path(server.media_dir) != Path(profile.media_dir):
            return False
        # `http_port: 0` means "any free port", which the server answered with a
        # real number - only compare when the profile asks for a specific port.
        return not profile.http_port or server.port == profile.http_port

    def reload(self, profile: Profile) -> None:
        """Swap in a re-read profile - the web panel does this after you edit the
        YAML while the daemon is running.

        Everything new is built before anything old is closed, and if building
        the new set fails the previous one is put back. A half-swapped daemon is
        worse than a refused edit: the old backends would be holding a media
        server that has already stopped answering, and every play after that
        would fail until someone restarted the process.
        """
        from .media import MediaServer

        old_backends, old_media, old_profile = self.backends, self.media, self.profile
        try:
            self.profile = profile
            if self._needs_urls(profile):
                if self._media_matches(profile, old_media):
                    self.media = old_media
                else:
                    self.media = MediaServer(profile.media_dir, profile.http_port)
                    self.media.start()
            self.backends = self._build_backends()
        except Exception:
            self.profile, self.backends, self.media = old_profile, old_backends, old_media
            raise
        # The new server is listening and the new backends point at it, so the old
        # ones can go - but "go" means when the player thread is between plays. A
        # Cast backend that is closed stops the stream it is holding, so pulling it
        # down while an adhan is mid-note cuts the adhan short, and a speaker still
        # downloading from the old media server loses the rest of its file.
        self._retire(old_backends.values(),
                     old_media if old_media is not self.media else None)
        # A new profile may have added or moved events, and every event carries the
        # minute it belongs to, so what has been dealt with is remembered minute by
        # minute rather than as one "up to here" mark: an event that moved to a new
        # minute is a new moment and will fire, and one that did not move does not
        # fire again merely because somebody saved the page.
        self.generation += 1
        log.info("profile reloaded (generation %d): %d outputs, %d events",
                 self.generation, len(profile.outputs), len(profile.events))

    def _want_output(self, name: str) -> OutputConfig:
        """The output the person named, or the refusal that says nobody by that name is here.

        The toggle, the test button and the stop button all begin by looking an output up, and
        all three refused with the same sentence written three times. The sentence is what the
        person reads, so it is written once here: a rewording cannot leave one of the three
        answering differently, and a lookup that grew a second reason to fail has one place to
        grow it.
        """
        out = self.profile.output(name)
        if out is None:
            raise ValueError(f"no output named {name!r} in this profile")
        return out

    def set_enabled(self, name: str, enabled: bool) -> None:
        """Turn one output on or off for the running daemon only. To make it
        permanent, change the profile file (`muezzin web` shows you the YAML)."""
        out = self._want_output(name)
        out.enabled = enabled
        backend = self.backends.pop(name, None)
        if enabled:
            from . import backends as B
            self.backends[name] = B.build(out, self.media)
        if backend is not None:
            self._retire([backend], None)

    def _retire(self, backends, media) -> None:
        """Park players that a reload or a toggle has taken out of service.

        Shutting a player down is neither instant nor harmless: closing a Cast
        backend stops whatever it is streaming, and stopping a media server
        strangles a download in flight. So the retired objects wait here and the
        player thread closes them the first time it comes up between plays. Saving
        the YAML in the middle of an adhan cannot truncate the adhan, and the panel
        never blocks waiting for a speaker to finish.
        """
        self._retired.extend(backends)
        if media is not None:
            self._retired.append(media)

    def _close_retired(self) -> bool:
        """Close the parked players if nobody is playing. True means some still wait."""
        if not self._retired:
            return False
        if not self._play_lock.acquire(blocking=False):
            return True          # someone is mid-note; try again when they are done
        try:
            _let_the_retired_go(self._retired)
        finally:
            self._play_lock.release()
        return bool(self._retired)

    def play_now(self, name: str, media: list[str], volume: Optional[float] = None) -> list[str]:
        """Play files through one output right now - what the web panel's test
        button and `muezzin play-now` use.

        The answer is the names this output skipped because their files had gone
        missing between listing and playing; an empty answer means every named
        recording went out. Whoever pressed owes the person who pressed the
        difference between those two sentences.
        """
        out = self._want_output(name)
        backend = self.backends.get(name)
        if backend is None:
            raise RuntimeError(f"output {name!r} is disabled, so it has no player to send to")
        paths = [self.profile.media_path(p) for p in media]
        named = dict(zip(paths, media, strict=True))
        with self._play_lock:
            skipped = backend.play(paths, out.volume if volume is None else volume) or []
        return [named.get(p, str(p)) for p in skipped]

    def stop_playing(self, name: str) -> list[str]:
        """End whatever one output is playing right now, and say which ones were told.

        The thread doing the playing cannot be interrupted: it is blocking inside a
        speaker, or inside a player, until the recording ends. So the ask goes to the
        output itself, because that is the thing making the sound - a speaker on the
        network is told to stop, a machine's own player is ended, a box across the house
        is told to go quiet.

        Nothing else moves. An output that had already finished is not an error, it is an
        empty answer to the question that was asked; a disabled output has no player to
        ask, which is worth putting into words; and the schedule keeps every event it was
        going to play, so the next adhan still arrives at its time.

        The parked players are asked too, and that is not a detail. A reload parks the
        player that was carrying the sound rather than closing it, because closing one
        mid-call would truncate the adhan - so the thread doing the playing stays with
        the parked object while `backends` already holds the new one, whose idea of what
        is live is empty. Measured on the household LAN on 2026-11-28: a test began on a
        group at 17:20:12, four saves of the profile by 17:20:23 (the group's level
        slider, then a room under it) moved that player out of service while it was
        still streaming, and thirty-five presses of stop between 17:20:24 and 17:22:11
        were each answered `nothing was playing` while the recitation went on until the
        file ended on its own at 17:24:26. The button stayed on the row because a test
        really was still going; the ask simply could not reach the thing making the
        sound. Every parked player carrying this output's name is therefore asked along
        with the current one.
        """
        backend = self.backends.get(name)
        # `cfg.name` is how a parked player still says whose sound it was carrying.
        # A parked media server sits on the same list and has no `cfg`, which is the
        # reason for the careful getattr rather than an attribute walk.
        parked = [b for b in list(self._retired)
                  if getattr(getattr(b, "cfg", None), "name", None) == name]
        players = ([] if backend is None else [backend]) + parked
        if not players:
            self._want_output(name)
            raise ValueError(f"{name!r} is disabled, so nothing of ours is playing on it")
        # Asked one by one, not searched for the first one that says yes: an `any()`
        # here would stop at the first true answer and leave the second player
        # streaming into the same room. The reply the page wants is still one word
        # wide - did anything of ours under this name go quiet.
        return [name] if any([player.stop() for player in players]) else []

    def _to_play(self, ev: EventConfig) -> list[Path]:
        """What this event plays, in order: the files it names, then whatever the library draws.

        The drawing happens here, once, and belongs to the event rather than to an output.
        A house with three speakers should hear one sequence of recordings, not three
        sequences that happen to start at the same minute.

        A library that cannot cover the ask plays what it can and says so in the log. The
        alternative is a morning that goes quiet because a number was too big, and the
        one line in the log is where that would have to be looked for anyway.
        """
        names = list(ev.media)
        if ev.random:
            picked = self.profile.random_picks(ev.random)
            if picked:
                log.info("%s drew %d from the library: %s", ev.name, len(picked), ", ".join(picked))
            if len(picked) < ev.random:
                # Say what the folder actually was, in the two numbers that explain a
                # short draw: how many recordings are in it, and how many names the
                # profile keeps out of the drawing.
                log.warning("%s wanted %d recordings at random and got %d: the media folder has "
                            "%d recording(s) and the profile holds back %d of them by name",
                            ev.name, ev.random, len(picked), len(self.profile.library()),
                            len(self.profile.library_exclude))
            names += picked
        return [self.profile.media_path(p) for p in names]

    def fire(self, sev: ScheduledEvent) -> None:
        ev = sev.event
        media = self._to_play(ev)
        if not media:
            # Nothing to send: the event named no files and the library drew none.
            # Say which of those it was, because "the schedule works and nothing
            # happened" is the hardest kind of silence to read.
            log.warning("%s has nothing to play: it names no files and the drawing found none "
                        "in %s, where %d name(s) are held back by library exclude",
                        ev.name, self.profile.media_dir, len(self.profile.library_exclude))
            return
        targets = self.profile.targets_for(ev)
        if not targets:
            log.warning("%s: no enabled output matched %s", ev.name, ev.targets or "(all)")
            return
        with self._play_lock:
            wanted = []
            for out in targets:
                backend = self.backends.get(out.name)
                if backend is None:
                    # The profile says it should be playing and the daemon has no
                    # player for it: that is worth a line in the log, because the
                    # alternative is a silent morning and no clue why.
                    log.error("%s: %s is named as a target but has no player (disabled?), "
                              "so it stays quiet", ev.name, out.name)
                    continue
                wanted.append((out, backend))
            if len(wanted) < 2:
                for out, backend in wanted:
                    self._play_one(ev, out, backend, media)
                return
            # Several speakers to reach, so each gets its own thread: a Nest that
            # takes six seconds to be found on the network must not make the wired
            # box in the kitchen start six seconds behind it, because then one
            # house hears the call twice. The event as a whole still holds the play
            # lock, so a test click from the page waits for the adhan instead of
            # landing on top of it, and a speaker that fails is logged while the
            # others play on.
            threads = [threading.Thread(target=self._play_one, args=(ev, out, backend, media),
                                        name=f"muezzin-{out.name}", daemon=True)
                       for out, backend in wanted]
            for player in threads:
                player.start()
            for player in threads:
                player.join()

    def _play_one(self, ev: EventConfig, out, backend, media: list[Path]) -> None:
        """One speaker's share of one event. Errors stop at this speaker."""
        try:
            log.info("%s -> %s (%s)", ev.name, out.name, out.kind)
            # The prayer's own levels travel with it: `volume` is what this event asks of
            # everything it plays through, `members` what it asks of one named speaker.
            # Both are borrowed for the length of the call and handed back after it, so a
            # morning that wanted the kitchen at 60% leaves the kitchen where its owner
            # had it. `play_now` deliberately does not pass them: a test click asks what
            # the output would be asked on any other morning.
            backend.play(media, ev.volume, ev.members)
        except localplay.Stopped as exc:
            # Somebody asked for this one to stop, which is not a speaker that broke.
            # The line is still worth having in the morning's log, because a call to
            # prayer that is missing its end is a thing a household should be able to
            # see happened.
            log.info("%s on %s stopped: %s", ev.name, out.name, exc)
        except Exception as exc:                    # one dead speaker must not stop the rest
            log.error("%s on %s failed: %s", ev.name, out.name, exc)

    def lead(self, sev: ScheduledEvent) -> float:
        """How early to start, in seconds: whatever the slowest speaker this event
        wants needs to get itself going.

        A Cast speaker has to be looked up by name on the network, connected to,
        and told to fetch a URL before anybody hears a note, and muezzin cannot
        know how long that takes until it has happened. Paying for it a little
        early is what puts the first note at the time instead of after it. The
        biggest number among the targets wins, so a house with one slow speaker
        hears everything a few seconds early rather than hearing that speaker
        late; `lead_seconds:` on an output sets it by hand, and `0` on all of them
        means start exactly on the minute. The timetable everybody reads is
        untouched: the page and `muezzin next` still print the computed time.
        """
        return lead_of(self.profile.targets_for(sev.event))

    def _drain(self) -> None:
        """The player thread: fire queued events one at a time."""
        while True:
            sev = self._pending.get()
            if sev is None:
                return
            try:
                self.fire(sev)
            except Exception as exc:
                log.error("%s failed: %s", sev.event.name, exc)
            finally:
                self._pending.task_done()
                # the lock has just been let go of, so whatever a reload parked
                # can be closed here without stepping on a play
                self._close_retired()

    def stop(self) -> None:
        """Ask run_forever to come back at its earliest convenience."""
        self._stop.set()

    def _sleep(self, seconds: float, generation: int, tidy: bool = True) -> bool:
        """Sleep up to `seconds`, coming back early if the config changed or we
        were asked to stop. True means: the queue you are holding is stale.

        `tidy` says whether housekeeping (closing players a reload parked) may be
        done here. It is off for the "nothing is scheduled" sleep, where there is
        no moment to be late for and the loop should sleep its full hour.
        """
        deadline = time.monotonic() + max(0.0, seconds)
        while not self._stop.is_set() and self.generation == generation:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self._stop.wait(min(remaining, 5.0))
            if tidy and not tidy_is_safe(deadline, time.monotonic()):
                break
            # the daemon spends most of its life in this loop, so this is where
            # parked players get shut down while the speakers are idle
            self._close_retired()
        return self.generation != generation or self._stop.is_set()

    @staticmethod
    def _moment_key(sev: ScheduledEvent) -> str:
        """What makes one scheduled moment itself rather than another: the event
        and the minute, both. The same prayer on two different days is two moments;
        an event moved to a new minute is a new moment, free to fire again."""
        return f"{sev.event.name}@{sev.when.astimezone(dt.timezone.utc).isoformat()}"

    def _dealt_with(self, sev: ScheduledEvent) -> bool:
        key = self._moment_key(sev)
        return key in self._said or key in self._settled

    def _read_state(self) -> None:
        """Read back the note of which moments have been dealt with. Nothing in it
        is trusted: no file, an unreadable file, or one whose contents are no longer
        ours leaves the daemon with no memory of the day, which is what it had before
        this note existed - and says so, rather than arriving silent."""
        if self._state_path is None:
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except OSError as exc:
            log.warning("cannot read %s: %s", self._state_path, exc)
            return
        except ValueError as exc:
            log.warning("%s is not something this program wrote (%s); starting without it",
                        self._state_path, exc)
            return
        if not isinstance(raw, dict):
            log.warning("%s holds %s, not the note this program writes; starting without it",
                        self._state_path, type(raw).__name__)
            return
        keep = dt.datetime.now(dt.timezone.utc) - STATE_KEEP
        for name, book in (("said", self._said), ("settled", self._settled)):
            entries = raw.get(name)
            if not isinstance(entries, dict):
                continue
            for key, when in entries.items():
                try:
                    moment = dt.datetime.fromisoformat(when)
                except (TypeError, ValueError):
                    continue
                if moment >= keep:
                    book[str(key)] = moment
        if self._said or self._settled:
            log.info("%s says %d moment(s) the speakers have already been through",
                     self._state_path.name, len(self._said) + len(self._settled))

    def _note_said(self, sev: ScheduledEvent) -> None:
        self._said[self._moment_key(sev)] = sev.when
        self._write_state()

    def _note_settled(self, sev: ScheduledEvent) -> None:
        """Too late to say, and refused out loud: not heard, and not to be offered
        to the speakers again on this pass or the next."""
        self._settled[self._moment_key(sev)] = sev.when
        self._write_state()

    def _write_state(self) -> None:
        """Put the note down where the next process can read it.

        Written in place, not written beside and moved over: a move needs the right
        to delete the file it replaces, and an account that did not create this file
        does not hold that right - the shape of failure by which this would quietly
        stop working. So a refusal is said out loud: a daemon that cannot keep its
        note will repeat the house's last adhan the next time it restarts.
        """
        if self._state_path is None:
            return
        keep = dt.datetime.now(dt.timezone.utc) - STATE_KEEP
        payload = {name: {key: when.isoformat()
                          for key, when in book.items() if when >= keep}
                   for name, book in (("said", self._said), ("settled", self._settled))}
        try:
            self._state_path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n",
                                        encoding="utf-8")
        except OSError as exc:
            log.warning("cannot write %s: %s - so if this daemon restarts within %d minutes "
                        "of a call, that call will be played again",
                        self._state_path, exc, int(LATE_GRACE.total_seconds() // 60))

    def _not_yet_dealt_with(self, events, now) -> list:
        """The events from a window that this daemon has no record of dealing with.

        The window reaches a little way into the past as well as forward, and a
        moment in that past which the note says has been dealt with is dropped here -
        saying it again is the fault this note exists to stop. It is named in the log
        when it is dropped, because the person who has just upgraded a machine and
        heard its last adhan a second time is the person this answer is for, and a
        log line saying it was looked at and left alone is how they can tell the fix
        is working.
        """
        left = []
        for sev in events:
            if not self._dealt_with(sev):
                left.append(sev)
            elif sev.when <= now:
                log.info("%s at %s was dealt with already; not saying it again",
                         sev.event.name,
                         printed_minute(sev.when).strftime("%Y-%m-%d %H:%M %Z"))
        return left

    def _still_worth_saying(self, sev: ScheduledEvent, now=None) -> bool:
        """Whether an event whose moment has passed should still be played.

        A few minutes late is a speaker that was still busy with the previous
        adhan: the call is still the call, and a house that hears nothing is the
        worse outcome. An hour late makes a different claim about what time it
        is, so it is refused out loud instead of played quietly.
        """
        now = now or dt.datetime.now(dt.timezone.utc)
        return (now - sev.when) <= LATE_GRACE

    def run_forever(self) -> None:
        # The build number goes on the first line the daemon writes, because that
        # line is the one a person reads when a machine three rooms away is
        # behaving like an older build: the page says the same number and so does
        # the entry in Installed apps, but neither of those is reachable from a
        # machine whose page will not open. It is logged and not printed, too -
        # WinSW keeps stdout and stderr in separate files, and what a person is
        # told to read is the one this goes to.
        log.info("muezzin %s daemon: %s / %s / asr=%s", release_version(),
                 self.profile.location, self.profile.params.label,
                 "hanafi" if self.profile.asr_shadow == calc.ASR_SHADOW_HANAFI else "standard")
        while not self._stop.is_set():
            # one pass per generation: a config edit bumps the counter and this
            # loop recomputes the whole queue instead of waiting on the old one
            generation = self.generation
            # Look a little way back as well as two days forward: an event that
            # came due while a speaker was still busy with the previous one is
            # still worth playing, and dropping it is how a whole day goes quiet.
            here = dt.datetime.now(dt.timezone.utc)
            floor = here - LATE_GRACE
            due = self._not_yet_dealt_with(upcoming(self.profile, now=floor), here)
            if not due:
                log.warning("nothing scheduled in the next two days")
                self._sleep(3600.0, generation, tidy=False)
                continue
            sev = due[0]
            lead = self.lead(sev)
            # The instant the recording gets handed to the speakers, which is a
            # little earlier than the instant the recording is about. Everything
            # anyone reads - the page, `muezzin next`, LATE_GRACE below - still
            # measures against sev.when, the computed time.
            start = sev.when - dt.timedelta(seconds=lead)
            delay = (start - dt.datetime.now(dt.timezone.utc)).total_seconds()
            if delay >= 0:
                log.info("next: %s at %s (%.0f min%s)", sev.event.name,
                         printed_minute(sev.when).strftime("%Y-%m-%d %H:%M %Z"), delay / 60.0,
                         f", handed to the speakers {lead:g} s early" if lead > 0 else "")
                while delay > 0:
                    if self._sleep(min(delay, 3600.0), generation):
                        break
                    delay = (start - dt.datetime.now(dt.timezone.utc)).total_seconds()
            else:
                late = (dt.datetime.now(dt.timezone.utc) - sev.when).total_seconds() / 60.0
                log.warning("%s came due %.0f min ago, playing it now",
                            sev.event.name, max(0.0, late))
            if self.generation != generation or self._stop.is_set():
                continue
            if not self._still_worth_saying(sev):
                # Late enough that playing it would say something untrue about the
                # time, so say so loudly rather than pretend nothing happened.
                log.error("%s was due at %s and the speakers were still busy: skipped",
                          sev.event.name, printed_minute(sev.when).strftime("%H:%M"))
                self._note_settled(sev)
                continue
            self._note_said(sev)
            self._pending.put(sev)
            if delay > 0:
                self._sleep(60.0, generation)   # never fire two events on top of each other

    def shutdown(self) -> None:
        self._stop.set()
        self._pending.put(None)
        for b in list(self.backends.values()):
            b.close()
        _let_the_retired_go(self._retired)
        if self.media:
            self.media.stop()
