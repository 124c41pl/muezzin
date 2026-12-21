# How muezzin works

The long version, for whoever reads the code or the profile and wants to know
why a thing is built the way it is. Start at `README.md` if you are setting this
up; this file is the reference, not the front door.

It covers what the page will and will not answer, how a calculation is expressed
as data, how speakers are found and used, running on a Pi or in a container, and
how the engine is checked against published timetables.
## Who the page answers, and what it refuses to read

An unauthenticated port on a network is a thing other people on that network will
find, so the page is strict about what it will work under:

* **It answers to its own address, and to names you named.** If the Host header
  says something else — `evil.example`, say — the request is refused. This is the
  one that stops DNS rebinding: somebody else's website is made to resolve to your
  LAN address, your browser dutifully sends `Host: evil.example`, and a page that
  only checked the IP would have just handed a stranger your schedule, your
  speakers and a write button. If you serve the page under a name, or behind a
  reverse proxy, say so: `muezzin daemon -c muezzin.yaml --web --allow-host azan.local`.
* **A browser's own headers are checked, and that is all they are good for.**
  `Origin` and `Sec-Fetch-Site` stop a form on a page someone in your house
  happened to visit; `curl` sends neither, so this is a guard against browsers and
  not a way to keep a person out. The Host rule above is the one with teeth.
* **A refused request is refused before its body is used, and the body is still
  drained.** Otherwise the bytes sit on the socket and the browser's *next*
  request — which it sends without waiting — starts in the middle of the last
  one's file. Chunked bodies get a 501 instead: this handler speaks HTTP/1.0 with
  a length, and a chunked body read as if it were not chunked turns one request
  into two.
* **The page will not save YAML that uses anchors and aliases** (`key: &name`,
  `key: *name`). Aliases are ordinary YAML and muezzin reads them happily when you
  put them in the file yourself; what the page refuses is to feed a document full
  of them to a parser over a network port, because PyYAML expands an alias into a
  copy without any limit and a couple of kilobytes of them is enough to finish a
  Pi's memory before the loader can object. Write the values out, or edit the file
  in your editor and press reload — which is also what an editor that cares about
  your comments would do anyway.
* **A speaker scan does not stack.** One is ten seconds of mDNS and a few HTTPS
  round trips, so while one is running the page gets the last result with
  `scanning: true` rather than making the network do it again.

## What the page looks like

Deep green and gold, over a khatam — an eight-point star lattice — drawn into the
page as an inline SVG. There is no figurative imagery anywhere, and no Qur'anic text
used as decoration. Prayer names appear in Arabic beside the English labels — الفجر، الشروق،
الظهر، العصر، المغرب، العشاء، نصف الليل، الشفع — and the Hijri date sits in the header.
The occasions of a day — a fast, a mourning, a feast — are pills, and they ride beside
that day's name wherever the page names a day.

The page used to say the same minutes twice: one card wrote out each day's prayer times,
and the other wrote out the calls that happen at some of them. It says them once now, in
the **Events** card, which shows one day at a time, opens on today, and walks to the day
before and the day after with two arrows or the left and right keys of a keyboard. What
that costs is worth naming: a prayer the profile makes no call for — Sunrise, the middle
of the night — is not printed anywhere on the page now. `muezzin times` and the API still
give every one of them.

Every font, icon, script and the lattice itself are in the one document the daemon
already serves — its source is `page.py`, one string handed over unchanged, so there
is no build step and nothing else to install: nothing the page needs in order to look
like a page is fetched from anywhere.
That is a requirement rather than a taste. The page has to work the night the WAN link
is down, and it has to work on a network with no internet at all; and a control panel on
your LAN should not hand a visitor's browser off to a third-party CDN on its way to
loading a comma. The one picture on it that does come from further away is the map, and
that comes to the daemon rather than to your browser — *Finding out where you are* says
what it asks, and which single line stops it.

## The Hijri date, and why the page says out loud that it is arithmetic

The page shows a **tabular** Hijri date: 354/355-day years, eleven leap years in
a thirty-year cycle, months alternating 30 and 29 days, with an epoch fitted to
published calendars. It is not the moon, and no arithmetic can be. Measured
against published calendars on 26 sampled dates over two years, the pattern is
one-sided: it is **never behind** them and **never more than a day ahead** — 13 of
the 26 land on the same Gregorian day, 13 land one day early, and one printed
calendar day (`30 Sha'ban 1448`) does not exist in this reckoning at all, because
that month is 29 days here. The pytest suite pins those counts, so a future change
to the calendar cannot quietly move the date on your wall.

So the profile has a knob, because your community's calendar — not my integer
arithmetic — is the one you are standing in:

```yaml
hijri_offset: 1     # whole days, -3 to 3; moves the date on the page only
```

It moves nothing else. No prayer time, no event, no playback depends on the Hijri
date; there is a test that asserts exactly that, because a display feature that
quietly shifts Fajr would be the worst kind of feature.

Fixed-date observances ride beside the day they fall on, in the strip above the Events
list — Ashura, Arbaeen, the two
Eids, Eid al-Ghadir, the births, Laylat al-Qadr, and so on — coloured by kind:
grey-blue for mourning days, gold for celebrations, teal for the plain ones. They
are decoration on a calendar, not a ruling about when anything is observed, and
the page says so under its own footer. If your community moves a date by local
sighting, that is what the offset is for.

## Choosing the calculation from the page

The Method section is the same table `muezzin methods` prints, in a dropdown, in two
groups: Sunni (the night ends at sunrise) and Ja'fari (the night ends at Fajr). That
is the difference which moves a midnight, so the grouping comes from
`midnight_from_fajr` in the numbers rather than from a label someone typed — and
neither group is named as the absence of the other. Calling one "Not Ja'fari" would
put a household answering a question about who it is before it had chosen anything,
and would say the other group is the default. Asr is its own control because the
shadow rule is not a school: a Shafi'i household that prays the later Asr is normal,
and a dropdown that conflated the two would be a quiet way of getting it wrong.

Picking a name rewrites the `preset:` line inside `method:` and leaves the rest of
the file where it was, comments and all. It also leaves alone any angle you wrote
by hand, and says so under the button:

```
in use: ISNA (North America) · your own numbers still in force: fajr_angle
```

The alternative — a dropdown that silently deleted somebody's 12.5° because the
name they clicked says 15° — is a surprise that only arrives at Fajr, which is the
worst possible time to learn about a config change you did not make.

Keeping the comments is the hard part of a panel that writes YAML, and it is why
`yamledit.py` exists. It finds a block by line range and replaces one line inside
it; it never parses the profile into an object and re-renders it, because
re-rendering loses every comment, and those comments are the documentation.

The Hijri offset is two buttons, −1 and +1, for the same reason the knob exists at
all: standing in your kitchen with a phone is not the moment to open a text file.

## A recording per prayer, and one for Fridays

The Sound section lists every time the engine produced, with two clip columns:
what plays all week, and what plays on Friday only. Choosing a clip edits the
`events:` entry that matches instead of appending another one, so pressing the
button twice does not mean Fajr plays twice; choosing *(no clip)* removes that
entry. The Friday column writes the weekday filter the engine already had:

```yaml
  - name: dhuhr-friday
    at: dhuhr
    days: [fri]
    media: [khutbah-reminder.mp3]
```

Only the dropdowns you actually changed are sent, and each one goes through the
same validated write path as the YAML box: `POST /api/audio` with
`{"at": "dhuhr", "friday": true, "media": ["khutbah-reminder.mp3"]}`.

Above the table, a file picker puts a new recording into `media_dir`. The bytes
are the request body (`POST /api/media/upload?name=whatever.mp3`), and two things
about that are deliberate:

* the file is judged by its **first bytes**, not by its extension. A PNG renamed
  `.mp3` is refused, because the failure would otherwise surface as a speaker
  connecting and staying silent.
* an existing name is refused rather than overwritten. Every other write in this
  app can be undone by reloading the file or pressing a toggle; overwriting the
  one recording your family listens to is the edit with no undo.

Beside the picker, a name and a **hear it here** button let someone listening to a
library of recitations hear one before assigning it. The browser asks for the bytes
(`GET /api/clip?name=whatever.mp3`) and makes the sound out of its own machine: no
speaker on the network is involved, and the row stays live on a read-only panel,
because listening changes nothing. There is no volume control beside it, for the
reason given throughout this document — the level on a computer belongs to whoever
is sitting at it. (The slider in the Outputs card is a different thing: it asks a
speaker muezzin casts to for *its* level, and is covered below.) Because the file is
handed over rather than played here, three details are load-bearing:

* the `Content-Type` comes from the file's **first bytes**, not its extension, so a
  WAV somebody copied in by hand and called `adhan.mp3` still plays instead of the
  browser going silent. The answer is streamed in 64 KB pieces, so a hundred-
  megabyte recitation does not have to sit in this process all at once.
* only a plain file name inside `media_dir` answers, and a request whose
  `Sec-Fetch-Site` says it came from another page is refused. The page may pick a
  file from the list it was given, not name one further up the tree, and a
  household's recordings are not a public share. `curl`, which says nothing, stays
  allowed; this is a browser guard, not access control.
* a `Range` request is answered inside one recording and nowhere else: the bytes asked
  for come back with the file's length in the header, and a request for bytes that were
  never in the file is refused with that length rather than left open. Seeking is what
  lets the page show a bar you can drag, and a speaker that asks for a piece of a
  recording gets the same answer as the browser does. What is still not on offer is a
  listing, or a file further up the tree.

## Looking at the speakers, including inside a group

**look again** scans with mDNS and shows speakers, groups and boxes, each with a
**use** / **stop using** button. Nothing is cached across a scan, because the
usual reason to ask again is that somebody moved a speaker.

The members column is the interesting one. A Google Home group announces itself
over mDNS with a record that names only the one speaker currently in charge of the
group; there is no member list in the announcement, and the TXT record has no
field for one either. So muezzin asks the *physical speakers* instead — the same
local HTTPS endpoint pychromecast uses for multizone — what groups each of them
considers itself part of, and inverts that. On this LAN the group record names one
speaker while the four speakers name the group, which is where the list comes from:

```
Landing group      192.168.0.21:32002    Landing speaker, Hall speaker
Whole-house group  192.168.0.21:32211    Landing speaker, Study speaker,
                                         Cellar speaker, Hall speaker
```

That inversion is also why the panel distinguishes **unknown** from **empty**. A
speaker that will not answer leaves its groups' membership unknown; printing an
empty list would be a guess, and "nobody is in it" is wrong often enough to be
worth the extra word.

Adding a speaker writes an `outputs:` entry named after a slug of what the device
calls itself; removing one rewrites the `events:` that named it and refuses, naming
the event, if that output was the only place an adhan could reach. Unplugging a
speaker should never be able to silently orphan a Fajr.

The name in that row is a box to type into, and renaming is the same trap arrived at
from the other side: a name is not a caption over a speaker, it is what every event
`targets:` list points at. So one rename writes the output's own `name:` and every
`targets:` list that named it in a single write, and tells the page which events moved.
A name another output already answers to is refused, and so is renaming a speaker nobody
has — inventing an output through a typo in a box is a way to take the schedule down. The
word is slugged the way adding one slugs it, so `Kitchen speaker` lands in the file as
`kitchen-speaker` and the page shows what it settled on.

Discovery is deliberately narrow. A box is listed, and can be used, only if it
advertises muezzin's own protocol (`_muezzin._tcp`), and `POST /api/box/add` adds
one of those and nothing else. The way to get sound out of a second machine is to
run `muezzin box` on it, not to point muezzin at a device that takes orders from
some other program.

## Finding out where you are

`muezzin where` answers three questions, and only one of them involves anybody else.
The plain form is arithmetic against a table of city centres that ships in
`places.py`: offline, instant, and close enough to get a household's first times
roughly right. `--coords 42.1292,-80.0851` skips the name and says what those numbers
are near, which is the quickest way to notice a transposed digit: it prints the
nearest names with their distance and the compass bearing, and when the nearest one
is hundreds of kilometres off the answer says so in a sentence rather than computing
a beautiful timetable for the South Atlantic.

`--online` is the one request in this program that goes to a machine outside the
network: a search at Nominatim, the address lookup the OpenStreetMap project runs. It
is opt-in per invocation, and the page has the same two halves — checking numbers
asks nobody anything, while **find it** names the machine it is about to ask before it
asks. The request carries a User-Agent that identifies this program, because their
usage policy asks an application to say who it is and to stay near one request a
second; nothing of the query is cached, logged, or repeated back if the answer is
bad. No key is involved anywhere, which is the reason both the lookup and the map are
OpenStreetMap rather than an API somebody would have to register a card for. Someone
running their own instance points at it with `MUEZZIN_GEOCODE`, and `MUEZZIN_CONTACT`
adds a URL of theirs to that name, if they would rather the operator of the lookup be
able to reach them.

A search answers only as well as the map's data does, and the way that data is uneven is
worth knowing before a search is taken for something broken. Measured on the public
instance: a house that is really in the map, asked by street and number, answered with
that exact door; the same words with the city people use in that address appended
answered with an empty list, and biasing the ask towards the county changed nothing. The
town is the word at fault, because the map files a street under the place it physically
sits in — often a suburb or a district — rather than under the town name used in a
posting address. The lookup's own structured form shows the same cut from the other
side: the street asked with that town in the town field answered with nothing, while the
same street asked with the postcode answered with the house, nothing else about the ask
having changed. The address being asked here belongs to a household, so it is not printed
in this file; what is printed is what it took to learn the reason.

What was published with the first fix for this blamed house numbers, and that was wrong:
the numbers are in the data. The test for the claim asked four ordinary addresses of the
public lookup whole, and then again with the town cut off. Whole, they answered: "2456
w 12th st erie pa" with five streets called 12th Street in Erie, "1600 pennsylvania ave
nw washington dc" with the White House. Cut, they answered with a 12th Street in Little
Rock and one in Sioux Falls, and with avenues in Miami Beach and Dallas. A line that
already answers is beaten by its own shorter form, so the shorter form is never sent
behind anybody's back.

Which is what the page does when an answer comes back empty: it offers the same words
with the town taken off, prints them so it is obvious what will be sent, and sends them
only if the button carrying them is pressed. The offer appears only where the whole line
came back with nothing, and it is always followed by the caution that a street of the
same name in another town answers just as happily. The note waits for an answered
look-up, so it can never be read as the answer to a question that never left the house.

The box beside the words is a postal code, and it exists because measuring said a code
answers where a town name stops an answer. `2456 w 12th st, 16508` returned one row
carrying house number 2456, in the township that holds the street; `2456 w 12th st erie
pa` returned five stretches of that street inside the city and none of them the door.
Naming the town *and* giving the code was worse than the code alone — three rows, still
no house number — which is why the page gives the code its own box and says out loud that
the town is the word to leave out. A code on its own is coarse and not unique: `16508`
answered with Erie, Pennsylvania and with Yeongtong-gu, Suwon-si, South Korea, so every
answer prints its full label and the clock it came with. `--postcode` on the command line
and a `postcode` field in `/api/geocode` are the same single request: the code joins the
words rather than starting a question of its own.

When the answer is a street rather than a door, the click on the map is the house number.
A street row is a short segment — the two ends of one row measured here were 0.1 km apart
— so accepting the point it returns costs essentially nothing, and the arithmetic is
forgiving about the last few kilometres anyway: holding the method fixed, moving the saved
position by 1 km shifted no prayer time by a whole second, by 5 km about 14 seconds, by
20 km about 1.2 minutes. Choosing a different method for the same address moves that day
by 7 to 22 minutes, which is the far larger error, and is why the method is something to
pick rather than something to leave at a default. What is not forgiving is getting the
right *street*: a same-named street in the next town over answers just as happily and is
a different house, which is what the labels and the borrowed-clock notes are for.

Two asks in a row now take turns. That same policy counts its limit per application and
not per person, so a search followed immediately by a look at one of its own answers
would put two questions inside one second; the door in `geocode.py` keeps at least 1.1
seconds between questions and reads that number when a question is about to leave. The
policy also names autocomplete as a use it does not support from either side of the wire,
which is why the page has two boxes and a button rather than a list that fills in while
somebody is still typing. Whoever runs their own lookup instance is not bound by that
rule, and `MUEZZIN_GEOCODE` already points this program at it.

A place that was found can then be looked at before it is kept. **look there** makes it
the place being looked at — the mark, the view, the dial and the two boxes, which is
what a click on the map does, and the nearby towns come from the daemon's own table —
while **use this** stays the button that writes it into the profile. Before, the list
offered only the second one, so the single action that moved the map was also the single
action that changed a household's timetable, and somebody who pressed find-it expecting
the map to go and look saw a page that appeared to do nothing at all.

Coordinates do not come with a time zone attached, from anybody. `timezone:` is a
separate line and a separate hazard, because a name this machine's tz database does
not have is a profile that will not load, so it is settled in three steps: take the
zone in the lookup's own extra tags if this machine knows that name; otherwise borrow
the zone of the nearest city in the table, within 150 km, and print which city was
borrowed; otherwise say plainly that there is no honest guess and let the person type
the name. The panel will not write a zone `ZoneInfo` cannot open.

The map on the page is on by default, which makes it the one thing here that goes
outside without being told to, so it is said in three places: under the map as a
credit, on the page beside it, and here. `map_tiles: off` in the profile is the whole
way back. The daemon fetches each 256-pixel square, keeps it under
`muezzin-tiles/` beside the profile, checks that the bytes really are a PNG before
serving them from its own origin, and prints "© OpenStreetMap contributors" under the
map. The browser never talks to the tile server, so the page is still only ever a page
from this address — and a grey square costs nothing, because the times come out of the
engine and not out of a map.

A view of that map is nine squares, three across and three down, and a browser sends
all nine at once, while the public layer asks for something nearer one request a
second. So the daemon holds the nine in a queue and lets one out at a time. What
happens when a square does not come depends on how it did not come. A square the
server refused is left alone, because
going back for a refusal is nothing but more traffic at somebody who already said no.
A square that came back as a connection that never finished, or with a 429 or a 5xx on
it, is asked for once more a second later and then left: one moment's grace for a
server that was juggling nine squares, and nowhere near enough to be the reason it is
juggling ten.

There is deliberately no rule about how big a square ought to be, and the measurement
is what settled that. The square of lake west of Erie at zoom 12 is 103 bytes — at
that zoom it is water, and a flat colour compresses to almost nothing — while the
square beside it, with a shoreline in it, is 4,687 bytes. A small picture can be a
perfectly good map, so a rule built on size would have this program asking a stranger
again and again for something it was already handed over.

What a view that did fail shows is dim squares and **try those again** beside the zoom
buttons: that redraws the view, the kept squares come off the disk, and only the
missing ones cost anybody a request.

How those nine are laid out matters as much as how they are fetched, and it was the
actual fault once. The squares used to be floats, which wrap to whatever width the
window happens to give them: in a panel narrower than three squares side by side the
row broke in the middle, the rest stacked up beside it, and a corner of the box stayed
empty. That is what a person looks at and reads as a map with pieces missing — and
nothing was missing, every square had arrived and the page had put them in the wrong
place. So a view now has one number for its shape, three across and three down, and the
grid the browser draws, the mark on it, and the arithmetic that turns a click back into
degrees all read that same number. The squares are cells rather than floats, which also
means the one honest way to tell a failure apart from an empty piece of ground: a square
that did not arrive stays a dim cell where it belongs, and the box around them is exactly
as wide as the squares in it.

Clicking that map is a look, not a write. It moves the mark, refills the latitude and
longitude boxes and redraws the dial of nearby towns from the numbers, and the profile
changes only when **apply** is pressed. Two reasons: a click is easy to make by
accident, and the position a household settles on is the one thing that should be
deliberate, because every time in this program is downstream of it.

## The calculation is data, not an enum

`muezzin methods` prints the built-in starting points, and the table of them — with
the angles each one uses — is in the README's *Which numbers*, because that is where
someone looking for their own authority will be reading. This section is about the
fields underneath.

**Your authority not in that list is the point.** Any single value can be
overridden, and a preset is only a starting point:

```yaml
method:
  preset: qom
  isha_angle: 13.5          # override one number
  asr_shadow: hanafi        # standard (default) or hanafi
```

or no preset at all — the numbers your masjid publishes:

```yaml
method:
  fajr_angle: 16.5
  isha_angle: 14.0
  isha_interval:            # omit the angle and give minutes after maghrib instead
  maghrib_angle_offset: 3.667   # maghrib at a 4.5° depression instead of at sunset
  midnight_from_fajr: true      # Jafari / Kuwaiti night: sunset -> fajr midpoint
  shurf_angle: 17.0             # optional pre-dawn end time
  high_latitude_rule: one_seventh   # none | middle_of_the_night | one_seventh | angle_based
  label: Qom, as our masjid prints it   # what the page and `muezzin next` call it
```

Without `label:` a method built from its own numbers is called `custom`, and that word
is what stands at the left of the page's top line, in the daemon's start-up banner, and
in the header `muezzin next` prints — so a household running its own numbers sees
`custom · 40.71, -74.00 · America/New_York` forever unless it names them. The name
changes nothing about the times; it is only what the program calls them back to you.

Things the engine gets right that a naive implementation does not:

* `midnight` follows whichever convention the method declares, so `at: midnight`
  means the Jafari night on a Qom profile and the solar midnight on a MWLS one.
  `true_night` always carries the sunset→fajr midpoint if you want both.
* Asr solves the shadow rule (1× or 2×), not a fixed offset.
* Times after midnight are *not* folded back into the day: Isha at `24.4` means
  00:24 the next morning, and the scheduler puts it on the right date.
* A day is solved against one civil offset, the one the zone had at its own midday, and
  the numbers carry that offset with them into the scheduler. Twice a year a zone moves
  its own clock, and then that offset and the wall disagree: the instants are worked out
  from the offset and read back through the tz database, so a call falling in the hour
  spring forward deletes still sounds when the sun says it should, and the table prints
  the reading that moment really had instead of a minute no clock showed. A zone that
  moves by half an hour, Lord Howe Island among them, moves by half an hour.
* High latitudes: with `high_latitude_rule: none` a nonexistent Fajr is reported
  as missing rather than invented; the other rules apply the usual fallbacks.
* Observer elevation moves sunrise earlier and maghrib later (dip correction).
* Per-prayer minute adjustments, like any decent timetable app. They can sit
  under `method:` or at the top level of the profile, and both are read:

  ```yaml
  method:
    preset: isna
    adjustments: {isha: 5}   # nudges that belong to the method you chose
  adjustments:
    fajr: -7                 # nudges that belong to this house, not that method
    maghrib: 3
  ```

  One name in both places is refused rather than guessed at — *"isha is adjusted
  twice, once under method: and once at the top level; keep the one you mean"* —
  and so is a name outside the six that can be nudged at all: `fajr`, `sunrise`,
  `dhuhr`, `asr`, `maghrib`, `isha`, and so is a value that is not whole minutes.
  Silently ignoring an adjustment is the failure mode to avoid here: a timetable
  that quietly drops your five minutes looks exactly like a timetable you checked.

## Outputs: which speaker, for which prayer

```yaml
outputs:
  - name: study
    kind: google_cast
    target: Study speaker        # `muezzin devices` prints these names
    volume: 0.4                  # a speaker's level; a computer has none
    lead_seconds: 8              # how early this speaker gets the recording
  - name: house-group
    kind: google_cast
    target: Whole-house group             # Google Home groups work, including one speaker
    volume: 0.5                           # inside them: this is what every room inside is
                                          # asked for while a call plays, and each room
                                          # goes back to its own level afterwards
    members:                              # rooms at levels of their own, one per line:
      Kitchen speaker: 0.6                # the sliders under the group's row write these,
      Study speaker: 0.4                  # each named as `muezzin devices` prints them
  - name: pc
    kind: pc_speakers              # this machine's default output, at its own level
  - name: attic-pi
    kind: lan_box
    host: 192.168.0.25            # an `muezzin box`, also at its own level
  - name: hall-pc
    kind: pc_speakers
    enabled: false                 # parked, not deleted
  - name: paper-trail
    kind: file                     # no speaker at all: keeps a copy of what would have played
    host: out/tray                 # a folder, and only ever inside out_dir

out_dir: out                       # the one folder kind: file may write into

library:
  exclude: [english-translation.mp3]   # never drawn by an event's random: N

events:
  - name: fajr-adhan
    at: fajr                       # fajr|sunrise|dhuhr|asr|maghrib|isha|midnight|true_night|shurf|sunset
    offset_min: -5                 # 5 minutes before Fajr
    media: [fajr.mp3]
    targets: [study, house-group] # per-event: this is the part that is missing elsewhere
    volume: 0.5                  # one level for the cast speakers this event reaches
    members:                     # the same block one level deeper: what THIS call asks
      Kitchen speaker: 0.6       # of one named room; the sliders under a prayer's row
      Study speaker: 0.4         # write these, and a prayer nobody tuned has neither line
                                 # Rooms this prayer never named follow these numbers,
                                 # which is where an event's ask outranks the output's.
  - name: sunrise-tune
    at: sunrise
    media: [dua.mp3]
    targets: [study]
    days: [sat, sun]               # weekday filter
  - name: maghrib-dua
    at: maghrib
    random: 2                      # two recordings drawn from media_dir as it fires
  - name: friday-quran
    at: asr
    media: [surah-al-kahf.mp3]     # named files first, then drawn ones: both at once is fine
    random: 1
    days: [fri]
```

No `targets:` means every enabled output. A config typo (`at: fagr`, a target
that does not exist, an event with nothing to play) is rejected when the file is loaded,
because the worst time to discover it is 5 am.

### Saving a change back, and what it says when the file will not be written

Everything the page writes goes through one door: the whole profile is re-rendered,
written to a scratch copy beside the real file, loaded back and checked, and only then
moved over the original. A line ending the file already uses is kept, and the copy
inherits the original's modes, so a rename is one changed line and not a rewritten
file.

Moving it over the original is the one step an operating system can refuse, and on
Windows it asks for more than write access to the folder: a move over an existing file
needs DELETE on that file. That distinction cost a household its page on 2026-12-01.
The service had been installed with a named account (row C12), the next upgrade carried
that account over, and the profile it was pointed at had been laid down in 2026-11 by an
install running as LocalSystem, which grants everyone but its owner read and execute.
The service could write its scratch copy beside the profile and could not move it over
the profile, so **nothing** on the page could be saved — a speaker, a method, the YAML
editor, the location's **apply** — and the daemon answered all seven asks with the
same 500, "something went wrong on the daemon; its log has the detail". The tester's
words for that were buttons that "do not seem to do anything", which is a fair reading
of a page whose only sentence about the refusal sits four cards below the button that
was pressed.

From **r25** two things are different. The installer grants Modify on that one file to
the Users group — written as the group's SID, because `Users` is not spelled `Users` on
every Windows — before it writes the account into the service definition, and it grants
without touching the rights the file already carries; the grant is on the profile alone,
not on the recordings or the logs beside it. And a save the operating system refuses
comes back as a 400 that names the file, the step that failed and the system's own
words, and the page lays that sentence in the card whose button was pressed:

```
muezzin could not save the profile at C:\ProgramData\muezzin\muezzin.yaml: it could not
replace it with the copy muezzin had just written. The operating system said: Access is
denied (Windows error 5): C:\ProgramData\muezzin\muezzin.yaml. The file is still as it
was. Whoever runs muezzin needs write access to that file, so either give this program
that access or run the service as an account that already has it, and press the button
again.
```

The scratch copy's own name never appears there, for the same reason a refused YAML edit
names your file rather than the parser's: `muezzin.yaml.yg0gojyt.webtmp` is not a name
anybody can act on. The traceback still goes to the daemon's log, because whoever reads
a log wants the whole call stack and whoever stands at the page wants a move to make.

One more thing travels with that move, and it took a day to notice: the file that leaves
is the one somebody laid rules on, and the one that arrives is the scratch copy, carrying
the rights of the folder it was written in. So the grant the installer lays is gone again
after the first save. On the household machine at 12:47 on 2026-12-02
`icacls C:\ProgramData\muezzin\muezzin.yaml` listed `BUILTIN\Users:(M)` above the
inherited rules; by 13:06 it did not, and no log anywhere said so. Nothing had removed
the rule — the first save had, and each save after it removed it again. That machine did
not notice, because the service's own account also holds full control by inheritance; a
machine relying on that one grant would have saved once and then read `muezzin could not
save the profile` forever, on the build that had just promised it could. A save now reads
the profile's rights while the old file is still there and lays them on the file that
arrives, and says in the log if it could not. The owner is the half a service often cannot
hand back — a profile laid down by an install running as LocalSystem is owned by SYSTEM,
and Windows only lets an account set an owner it is or belongs to — so when the whole
descriptor is refused the access rules go back on their own, with one line in the log
saying which half happened. `tests/test_web.py` lays the installer's
rule on a scratch profile, saves through the page, and asks Windows what the profile's
rights are afterwards. **r26** carries this loss; **r27** is the first build that does not,
and on the machine where it went wrong the rule the setup granted is still on the profile
after two saves through the page.

### The media folder is the library, and an event can draw from it

There is no database of recordings and no copy of anything: what is in `media_dir` is
what there is to hear. `random: N` is the event asking that folder for N recordings,
drawn at the moment it fires rather than decided when the profile is read, so the same
Friday asr sounds different next week and adding a file to the folder is the only way
to tell the draw what it contains. Named `media:` files still play first when an event
has both, which is how you keep the same opening and change what follows it.
The panel can write that line too: each row's clip box on the Sound card offers
**(random from the library)**, which names no clip and writes `random: 1`, and the
Recordings card's **Random** switch is the `exclude:` list below. A prayer that wants
several drawings at once keeps its number in the hand-written profile. The profile
stays the file to read and version; these are just two ways of writing the same thing in it.

The drawing is made once per event and every speaker of that event is sent the same
files. Made per speaker, a house with two of them would hear two different sequences
starting at the same minute, which is not one call to prayer. What went out is written
in the log by name, because a household that cannot say what it heard has no way to
like it or change it.

`library: exclude:` keeps a recording out of the drawing without deleting it, which is
the answer to "do not play this by accident" - a different intention from "I do not
have this any more", and only one of those is served by deleting a file. The name is a
file in `media_dir`, not a path: the folder is one level deep, so a name with a slash
in it is a mistake about which file was meant, and a rule that quietly never matched
anything would leave the recording playing. An event that names nothing and draws
nothing is refused at load time, and an event that asks for more than the folder can
offer plays what the folder has and says how short it was, rather than going quiet.

A test can draw from that pool too. Until 2026-12-02 the drawing was audible only at the
minute a prayer fired, and no test button could reach it - which is not a moment you can
stand in front of a speaker for. The picker at the bottom of the Outputs card now offers
**(one at random from the library)** above its recordings, and pressing **test** on a
speaker's row with that choice sends the ask to `WebPanel.test_play` with `draw: 1`, which
goes through the same `Profile.random_picks` the schedule uses: the same folder, the same
`library: exclude:` list, and one recording, because how many drawings a moment wants is
that prayer's own line in the profile while a test is one person by one speaker listening
for one thing. Naming a recording and asking for a draw in the same ask is refused rather
than guessed. What was picked goes back in `played` and up on the page by name, since a
recitation nobody has heard arriving out of a speaker is a question on its own otherwise,
and a folder with nothing to draw - empty, or every recording held out - answers in words
instead of leaving a silent speaker and a log line nobody is reading.

The page has a card for that folder rather than a form for it: **Recordings in the
folder** lists every file `media_dir` holds, and beside each row a **Random** switch and
an **Event** column — a dropdown naming an event, an **add to** that puts the recording on
it, and a delete. Which events name a recording are not listed as words of their own: that
column and its button are where a name gets put onto an event, taking one back off is a line
of YAML you can edit in the card below, and the delete says which event is in the way when one
would be left behind. `POST /api/library/hold`
writes the switch into `library: exclude:` — into the profile, because the drawing reads
the profile, so a hold kept as page state would be forgotten by the next Fajr. When the
last name comes off that list, whether the switch let it go or a delete took it, the list
leaves the file altogether, and `library:` leaves with it if nothing else is written under
it. A list that has run empty says only that nothing is held back, which is what having no
list says, and a row like that is one nobody can undo from the page: pressed on the
household machine on 2026-12-03, putting every recording back into the drawing left
`library:` sitting over `exclude: []` where the file had carried neither line before.
`POST /api/library/insert` appends a recording to the end of one event's playlist, which
is where a dua after the adhan goes, and the answer says the order out loud.
`POST /api/library/delete` refuses while any event still holds the name — `dua.mp3 is
what dhuhr-nudge, friday-tune still plays; give them something else first, or delete the
event` — because deleting is the one write on this page with no undo, and an event
firing at its minute into a file that is no longer there is the failure this program
exists to avoid; the button asks twice as well. A name in `exclude:` whose file has gone
stays in the listing with the absence said, because it is still a line in the profile and
the switch beside it is the only way to let it go.

That delete asks Windows for a right, and on an installed machine the right is not a
given: taking a file out needs DELETE on the file or FILE_DELETE_CHILD on the folder
holding it, and a recording the setup migrated in from an older install grants the
account the service runs as read and execute and nothing else. Measured on row C12 at
16:27:09 on 2026-12-07, on a machine whose service runs as a named local account: the
button went down on `azan_shia_fajr.mp3`, 4,782,751 B of it sitting there since
2026-11-30, and the daemon met `PermissionError: [WinError 5] Access is denied` — and
answered the person who pressed it with the bare 500, which is how a refusal turns into
a button that appears to do nothing. The folder around it grants its users write-data,
append-data, extended attributes and attributes, which is everything an upload needs
and not what a delete needs. The recordings that machine had written itself deleted
without a word, because CREATOR OWNER gives the writing account full control: the files
that break are the ones an older install laid down. So the setup now grants `DE` — the
right to take a file out, not the profile's wider `M`, because a recording is never
replaced through this button, only removed — on the folder the profile itself names as
`media_dir`, inherited onto what is already there and onto whatever arrives later. The
daemon answers such a refusal with the operating system's own words, its error number,
the file and the folder around it rather than a 500; and it takes the file out before it
touches the profile, because the first order of that code wrote the hold list first,
which on a held-back recording would have put a clip the household had silenced back
into the draw while its file sat there unchanged.

That same `icacls`, run over the rest of the folder the next morning, found the shape
twice more in places where no button has ever complained — and the first reading of those
two places claimed a consequence the machine does not support, so what is written here is
the measured version, with the over-claim named rather than quietly rewritten.
`muezzin-tiles\12` was made on 2026-11-23 by an install whose service ran as LocalSystem:
it, and the 18 squares in it from that day, hold `BUILTIN\Users:(I)(RX)`, with the folder
also allowing new things to be created — enough to write a fresh square, not enough to take
an old one out. That has cost nothing here so far, and the proof is in the same folder: 9
more squares in `12`, and two whole zoom folders `13` and `14`, were written on 2026-12-07
at 15:51 and 15:52 by the account the service runs as now; they carry that account's full
control through `CREATOR OWNER`; and the daemon's log from 2026-11-30 to 2026-12-08 has no
`the map square was not kept` line in it at all. A square is fetched once, and every later
look at the map is served from the file. What the shape does reach is the replace half of
keeping one: `os.replace` over a square the account did not make asks Windows for DELETE on
the file or `FILE_DELETE_CHILD` on the folder, and the ordinary way for that path to run is
two screens asking for the same fresh square at once — the loser writes that one line and
the browser still gets its picture, so nobody sees a thing. `muezzin-state.json` and
`muezzin-levels.json`, beside the profile, are the other shape: written over themselves
rather than replaced, so the delete right would not move a word and what is needed is write
access on the file — and both of them are files this account made, so both carry its full
control, and the state book was written at 05:57 on 2026-12-08 with no `cannot write` line
anywhere in that log either. So this half of the sweep is insurance and not the repair of
anything seen on this machine: the files that refuse are the ones an *older* install laid
down, which is the very moment C12 and C20 are about, and `muezzin-tiles\12` is a folder
full of evidence that this household has already had one of those moments. So the setup
grants `M`, inherited and with `/T`, on the tile folder and on a file output's `out`, and
on each of the two books when it is there. Folder by folder, and not as one sweep over
`%ProgramData%\muezzin`: the recordings next door were given the right to take a file out
and nothing wider on purpose, and a sweep would hand anyone who can log in the right to
rewrite them.

`kind: file` is the output you point at no speaker. It copies the recording that
would have played into a folder, which is how you watch what the schedule actually
does before you let it wake the house, and how a machine with no audio device - a
container, for instance - still produces something you can look at. Its `host:` is
resolved against the folder the config file lives in and has to land inside
`out_dir`, which defaults to `out` next to the config; a file output that names a
path outside it is refused at load time. That limit is deliberate: this is a
program that runs unattended on a LAN with no password in front of it, and the web
page can add outputs, so "writes a copy somewhere" is only safe if "somewhere" is
one folder you chose.

### Why the sound starts a little before the time printed anywhere

Every time on the page and in `muezzin times` is the time the sun gives. What
reaches a speaker does not always start on that minute, and that is a decision
rather than a slip. Reaching a Cast speaker means browsing the LAN for its name,
opening a connection to it, and telling it to go and fetch a URL from the daemon -
and a speaker that has been quiet for an hour takes seconds to answer. Starting on
the minute means the first note arrives a handful of seconds late, every time,
because the cost is only ever paid after the moment has gone. So the daemon wakes
early and hands the recording over a few seconds before the moment, which is what
puts the first note at the time instead of behind it.

How early is what that kind of speaker costs: twelve seconds for a Cast speaker -
the hand-off includes asking the rooms inside a group for their levels - one for a
Pi box that is a single request away, nothing for a computer's own
speakers or a file output, which start instantly. The slowest speaker an event
wants sets the lead for that event, so a house with one slow speaker hears
everything a few seconds early rather than hearing that one speaker late. Each
speaker is handed the recording on its own thread, so a Nest still being looked up
cannot hold the wired box in the kitchen behind it; before this, two speakers in
one house heard the same adhan several seconds apart. `lead_seconds:` on an output
overrules the default, `0` means exactly on the minute, and a number over ten
minutes is refused at load time because past that it is a typo.

Longer notice than a few seconds is `offset_min` on the event, which moves the
printed time along with it. The distinction matters: a lead is a technical head
start that leaves the arithmetic alone - the times a household checked against its
local masjid stay exactly where the check put them - while an offset is a change to
the schedule, said out loud everywhere.

One more thing stops in the last half-minute before an event: the housekeeping the
daemon otherwise does while it waits, shutting down players that a reload parked.
Closing one means talking to a speaker, and a sleeping speaker has been measured
answering in tens of seconds, which on its own would be the reason a call arrived
late. Parked players wait for the next quiet stretch instead.

### Google Nest / Chromecast, no Google account

Cast is a local protocol: muezzin finds speakers with mDNS and talks to them
directly on the LAN. No Google account, no cloud API, nothing to enrol.

```bash
muezzin devices --timeout 8
```

```
speaker / group              model                      group  address
Landing group                Google Cast Group          yes    192.168.0.21:32002
                                  members: Landing speaker, Hall speaker
Whole-house group            Google Cast Group          yes    192.168.0.21:32211
                                  members: Landing speaker, Study speaker, Cellar speaker, Hall speaker
Landing speaker              Nest Audio                 -      192.168.0.22:8009
Study speaker                Google Nest Mini           -      192.168.0.23:8009

box                          protocol         player     address
test-box                     muezzin_box      winmm      192.168.0.5:8090
attic-pi                     muezzin_box      mpg123     192.168.0.25:8090
```

The member list is not in the group's own announcement, so it is read back from
the speakers — see *Looking at the speakers* above. A group whose members could
not be asked says so instead of printing nothing. The `player` column is not
something you configure: each box reports what it found on its own machine, which
is how you can tell from the daemon's side that the Pi really does have mpg123.

A Cast speaker plays a **URL it fetches itself**, so the daemon starts a small
HTTP server for `media_dir` — port 8010, which `http_port:` in the profile moves,
and which `MUEZZIN_HTTP_PORT` moves again for one run when that machine is already
running a muezzin and 8010 is spoken for. `0` there means take a free one, and the
URL handed to a speaker names whichever port the server actually got. That means:

* the **firewall on the machine running the daemon must let the speakers reach
  that port** — this is the most common reason a speaker connects and stays
  silent. Run `muezzin -v daemon` and look for `media http: "GET /fajr.mp3 ...
  200"`; a request that never arrives is a firewall or VLAN problem, not muezzin.
  The Windows installer's two rules are named for what they let through — `muezzin panel`
  for the page on 8020, `muezzin media` for the clip a speaker pulls on 8010 — and keyed to
  the installed exe rather than to a port, which is why SECURITY.md reads them back by name
  and not by number. The manual path, `install.ps1`, scopes each of its rules to its port as
  well. Both paths scope to the local subnet (`remoteip=localsubnet`, any profile) rather
  than to the *Private* profile, because a home network is routinely filed as Public by
  Windows — measured on the machine this was first installed on, both adapters were Public —
  and a Private-only rule there strands every speaker with nothing wrong anywhere in the
  setup.
* the **address in that URL is one the speaker has to be able to route to**, which
  on a machine with more than one adapter is not automatic. A box with a mesh VPN
  (Tailscale, ZeroTier) or a WSL virtual switch attached holds several local
  addresses, and the one that owns the default route is usually the VPN's: a
  speaker was measured being handed `http://100.64.100.6:8010/...`, a
  carrier-grade-NAT address no Google Home on the wifi can reach, while the
  Ethernet adapter on the speakers' own network sat idle at `192.168.0.8`. So the
  address is chosen per device, by asking the routing table which of this machine's
  addresses it would answer *that speaker* from, falling back to the general answer
  when there is no route to it at all. A speaker that never reported playing is
  logged with the URL it was handed, which makes the check one line: is that
  address on the speakers' network?
* long recordings never pass through the daemon, so a 20-minute surah is fine.
* mDNS must not be blocked. Windows treats a network as *public* by default and
  blocks it; Nest Minis also answer mDNS inconsistently, which is why muezzin
  rescans for 9 seconds before telling you a speaker is gone.

### Amazon Alexa

Not implemented, and here is the honest reason: pushing audio to an Echo needs
Amazon's *Alexa Web Playback SDK / Devices API* through an **AWS "Alexa Projects"
account, which costs about $20/month**. Nothing local can do it — unlike Cast,
there is no LAN protocol for an Echo. If you want it, budget for that account;
patches are welcome but they will always need it.

## How a machine makes a sound

Everything else in muezzin is written once and runs wherever Python runs. This is
the one part that cannot be, because the operating system is the thing holding the
audio device — and a container has no audio device at all. So the question "how
does this machine make a sound" is answered in one place, once at start-up, and the
answer is printed rather than assumed.

| machine | what plays a recording | what you install |
| --- | --- | --- |
| Windows | winmm, the MCI interface that ships with Windows, called through `ctypes` | nothing |
| macOS | `afplay`, which is part of macOS | nothing |
| Linux | the first of `mpg123`, `ffplay`, `cvlc`, `paplay`, `aplay` that is on PATH | one small package: `sudo apt install mpg123` |
| none of them | a refusal, in words, naming what to install | — |

The same answer serves both places sound can come out of a computer: a
`kind: pc_speakers` output in the daemon, and `muezzin box` on any machine that is
only a speaker. So "the machine's own speakers" means the same thing on a Pi, a
Windows PC and a Mac, and a box is not a Pi-shaped thing — it is whatever the
machine in the cupboard already is.

A box announces its choice: it is printed when the box starts, it is in its mDNS
announcement, and `/status` returns it, which is why the `player:` column in
`muezzin devices` can tell you that the Pi really does have mpg123. A box that
found nothing warns at start-up and refuses a play before it wastes the network's
time fetching a recording.

`--player 'mpg123 -q'` replaces the guess with a command you name; the file to play
is appended as its last argument. That is also how the tests watch a player without
owning a speaker — the "player" is a two-line Python script that writes down what it
was handed.

Three honest limits of this seam:

* it plays through the machine's **default output device**. None of the interfaces
  above can choose a device, so per-room sound means network speakers.
* **a computer's volume is not ours to touch.** The `volume:` knob in a profile
  means one thing: the level of a speaker muezzin is casting to. The machine
  muezzin runs on, and any box on the LAN, play at whatever level that machine is
  already set to, and nothing that arrives over the network changes it. Someone
  chose that level, in that room, and a program that moved it while they were
  asleep would be doing something they never agreed to. There is also no
  portable way to do it: on Windows the MCI level call is one a driver may not
  implement at all - measured here, it answers error 261, "the driver cannot
  recognize the specified command" - and on macOS and Linux there is no
  comparable call. So it is not attempted anywhere. If a profile names a volume
  for an output that is a computer, one line in the log at start-up says so,
  rather than leaving you looking for the knob. The page keeps that rule visible
  rather than merely true: the Outputs card has a level slider only on a row whose
  kind the backend itself says can be asked for a level — the state reports
  `takes_volume` from the backend class instead of the page guessing from a name —
  and asking for one on a row that is a computer is refused before the file is
  opened. Since the level is applied by the same code that plays an adhan, the
  number you set is the number a **test** comes out at, which is the part that used
  to be decided by whoever last touched the speaker.
* **a speaker group has no level of its own, so its level is borrowed from the rooms
  inside it and handed back afterwards.** A group is a name several speakers share, so
  asking that name for a level is asking several levels at once - and that is what the
  ask looks like on the wire. Measured on this LAN against a four-speaker Home group:
  the `SET_VOLUME` reaches the group's receiver, which answers with a multizone message
  naming Tabby at 0.16, Kitchen at 0.41, Alex at 0.25 and Office at 0.46; the ask is
  sent again at 1.0, at 0.35 and at 0.1, and after each one those four numbers are
  exactly where the Google Home app left them. The installed pychromecast has no
  multizone support to reach for either. So a level written for a group is understood
  as a promise about its rooms, not about the group's own number: muezzin finds which
  speakers are inside - the same read-back the devices list uses, each speaker's setup
  endpoint saying which groups it belongs to - connects to each one over a connection
  of its own, remembers the level that room was at, and asks the room for the written
  level. When the call ends, whether it finished, failed half-way or was stopped from
  the page, each room goes back to exactly where its owner had left it. A prayer call
  can put the kitchen at 0.5 and the office at 0.4 while their owners had them at 0.1
  and 0.8, and the house wakes to 0.1 and 0.8, the same numbers the Home app shows -
  which is what makes it honest to set a level at all. A room muezzin moved while the
  call was playing - the Home app, or a person at the speaker - is left where that
  newer ask put it rather than rolled back, and a room that never answered about
  itself is named in the log instead of given an invented level. Rooms at levels of
  their own are written under `members:` in the profile, one speaker name per line, and
  the page writes them: a group's row grows one slider per room it saw, each room named
  by what it answers to on the network rather than by a box to type in. A name that has
  never been out there is refused before it is written; a name that went stale - a
  speaker renamed in the Home app - stays on the row saying it is not out there, because
  a level nobody can account for is worse than an untidy row. `volume:` on the group is
  what every room inside is asked for, and a room with no line of its own is asked for
  exactly that. The same block one level deeper says what a single call asks of a room. A
  house is not the same house at five in the morning and at two in the afternoon, so an
  event can carry `members:` of its own, keyed by the same names the network gives, and the
  page opens it as a drawer under the prayer: the prayer's row carries one line saying what
  that prayer asks - `as usual`, the rooms that were tuned, or how many of them - and
  pressing it grows one slider per room that prayer reaches and no others, which is what
  keeps four rooms times nine prayers from becoming a wall of sliders nobody reads. Only the
  rooms that were moved are written, so the prayer that wants nothing extra has nothing
  written under it and stays a line of text. A room's number for one call is settled in this
  order: the prayer's own line for that room, then the prayer's `volume:` for every room it
  plays through, then the output's line for that room, then the output's `volume:`, then the
  default. Being specific about this prayer comes first, which is a change for a profile
  carrying both an event `volume:` and standing `members:` lines on its output: the event's
  number now covers the rooms that event never named. What happens after the call is not the
  same both ways round, and the page says which way: a room that reached the prayer as a room
  of a group is borrowed over a connection of its own and handed its old level back, while a
  speaker the profile points at directly is asked for the new level the way its output's own
  `volume:` always asked it and keeps that level afterwards. One function,
  `backends.call_level`, makes that decision, so the figure beside a slider on the page is
  the figure the speaker is handed at 5 am and not an estimate of it. What was borrowed lives in one book per process rather than one per
  output, because a profile can reach one speaker twice - a whole-house group and the
  kitchen group that kitchen is also in - and two sets of notes about one room would
  leave it sitting at a level nobody in the house chose: the number to go back to
  belongs to whoever picked the speaker up first, and whoever is last done with it is
  the one that writes that number back. A daemon and a `muezzin play-now` in another
  window keep a separate book, which is why one daemon per machine is the honest way
  to run this. Because finding the
  rooms and borrowing their levels is part of the hand-off, a Cast output now starts
  twelve seconds before the moment instead of eight. The only case where the ask still
  goes to the group's own receiver is a group none of whose speakers answered, which is
  what the log then says, because a browser-tab group is a different thing that does
  answer to it - and even that number is borrowed and handed back, since a figure
  nobody hears has no business staying in the Home app.
* **a speaker group says BUFFERING in the middle of a file, and that is not the end of
  the file.** Measured on this LAN on a night the network was unhappy, watching the asr call
  go to a four-speaker Home group: the group's own player state said PLAYING at 14:34:41,
  then BUFFERING a second later, and again half a second after that. That is what its
  members do when they fall out of step and take the stream again, and the rooms were still
  reciting. What one poll of it used to be read as was the end of the call: muezzin sent the
  quit and wrote nothing in the log, because a buffering state is no error to report. The
  recitation carried on - the quit goes to the group's receiver while its members carry the
  sound, which is why nobody heard anything wrong - but the rooms' borrowed levels went back
  underneath it, so the call finished at the levels the house had chosen rather than the ones
  the profile asked for. So a state that is not playing has to outlast a poll of its own
  before the watch believes it, and a file that comes back to PLAYING gets the rest of its
  minutes. A player left PAUSED across two of those polls is something else again and is
  named in the log as a call that did not finish, rather than counted as one that did. And a
  stream that says BUFFERING and never says PLAYING again - a network that really did drop
  it, rather than a member that dipped - is given two minutes and then given up on, because
  waiting out the ceiling would leave the house at borrowed levels and the rest of the
  evening's calls queued behind a speaker that has been silent for half an hour.
* a command-line player is a separate process, so what comes back from a recording
  it cannot decode is an exit code rather than a diagnosis. `mpg123` and `ffplay`
  cover what a Cast speaker accepts; `paplay` and `aplay` are wav only, which is why
  they sit last in the list.

Nothing here installs anything and nothing here goes online: the players are either
part of the operating system or packages you put there yourself.

## Running on a Raspberry Pi

Two ways, and they are not the same.

**1. The daemon on a Pi** — the Pi is the brain, media lives on it, and it plays
out of any Cast speaker or its own 3.5 mm / USB speakers:

```bash
sudo apt install mpg123          # the only package this needs; on Windows and macOS
                                 # each has its own built-in path, so there is nothing
                                 # to install
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/muezzin daemon -c muezzin.yaml --web   # the page is then on the Pi, so a
                                                # phone on the wifi can drive it
```

**2. `muezzin box` on a Pi** — the box is a dumb, always-on player, and the
machine running the daemon stays the brain:

```bash
muezzin box --name attic-pi --port 8090     # advertises itself with mDNS
```

Two boxes on one machine need a different `--name` each and a different port;
`MUEZZIN_BOX_PORT` gives the second one a port without touching the command line,
which is what a container has. Discovery carries the number either way, because the
box advertises the port it is actually listening on.

Then in the daemon's profile:

```yaml
outputs:
  - name: attic-pi
    kind: lan_box
    host: 192.168.0.25      # or leave it out and let discovery find it
    port: 8090
```

The wire protocol is plain HTTP + JSON so you can test it with curl:

```
GET  /ping    -> Pong
GET  /status  -> {"name": "attic-pi", "player": "mpg123", "last": {...}}
POST /play    -> {"urls": ["http://192.168.0.5:8010/fajr.mp3"],
                  "files": {"small.mp3": "<base64>"}}
POST /stop    -> {"stopped": 1}
```

`/stop` is what the daemon presses when you ask the page to stop a call early: the
box answers how many players it told, and `0` is the answer to the question rather
than a complaint, meaning nothing was playing.

`urls` is the normal path (the box pulls the file). `files` exists for a box that
cannot route back to the daemon. No level crosses this wire: the box plays at the
volume set on the box, and a daemon has no way to change it. The box announces
itself as `_muezzin._tcp.local.`, which is why `muezzin devices` finds it without
an IP.

**Starting a server never waits for name resolution.** The panel, the media
server and a box's own server all listen on `0.0.0.0`, and the standard library's
HTTP server pauses while it binds to ask the operating system this machine's
fully-qualified name. Where nothing resolves that name — a Pi called
`raspberrypi` with no DNS entry, a Mac on a home LAN, a CI runner whose hostname
ends in `.local` — the answer is not "no", it is a timeout. Measured on
2026-11-13 on an arm64 macOS runner, opening a port there took **35.0 seconds**,
and `socket.getfqdn()` on that same machine took 70.0; on Linux and on Windows
the same call took about a second, which is still a second per server started.
So all three servers bind through one class of muezzin's own, `net.LANServer`,
which records the address it actually has. Nothing muezzin sends depends on the
name, and a daemon that says nothing for half a minute before its port opens
looks exactly like a daemon that is broken.

**A box only fetches from a host you named.** `POST /play {"urls": [...]}` is an
instruction to make an HTTP request, and a $25 speaker on everybody's wifi is a
poor place to put that power: pointed at a router's admin page, a cloud metadata
address or your phone, "play this" becomes "read this". So the box refuses any URL
whose host you did not name when you started it:

```bash
muezzin box --name attic-pi --port 8090 --allow-host 192.168.0.5
```

`192.168.0.5` is the machine that serves your media — the daemon's address, which
`muezzin devices` prints. Name it more than once for more than one machine, or
name a leading-dot domain (`.media.home.local`) to cover that name and anything
under it; the dot is what keeps a name from quietly becoming a wildcard. Nothing
else changes about how the box works: it still has no schedule, no settings and no
state beyond the last thing it played. A request is also capped by size and by
count (twenty files per play, a file under 64 MB), a file that arrives
is verified to be a file before a player is asked to open it, and chunked request
bodies are refused rather than reassembled, because a Pi should not be holding an
unbounded body in memory.

Keeping the box alive (systemd on Raspberry Pi OS):

```ini
# /etc/systemd/system/muezzin-box.service
[Unit]
Description=muezzin speaker box
After=network-online.target
[Service]
ExecStart=/home/pi/muezzin/.venv/bin/muezzin box --name attic-pi --allow-host 192.168.0.5
Restart=always
[Install]
WantedBy=multi-user.target
```

**Why this split matters.** A box that computes its own times has to support your
calculation, and a box built from a fixed list of named methods stops at that
list, however you configure the machine next to it. In muezzin the daemon computes
and the box only plays, so a Ja'fari method or a custom masjid's numbers works on
the Pi exactly as well as it works on Windows: the method lives in one file, on one
machine, and the player never needs to know what it is.

The other reason the box is dumb on purpose is safety. A player that also stores
settings tends to expose routes that rewrite those settings, change the
calculation, or reboot and re-image the machine. muezzin speaks to nothing that
offers those routes. The box answers four: `GET /ping` and `GET /status` only
answer questions, `POST /play` plays at the level the box's own machine is set to,
and `POST /stop` silences what is already playing. A box fetches a recording only
from a host you named with its own `--allow-host`, and no route reaches a setting.

## Running in a container

`docker compose up` builds the image and runs the daemon, the page and the media
server as one process. Your profile lives in `./config`, your audio in `./media`,
nothing personal is baked into the image, and the container runs as an ordinary
user rather than root.

```bash
docker run -d --rm --name muezzin --network host \
    -v "$PWD/config:/app/config" -v "$PWD/media:/app/media" \
    ghcr.io/124c41pl/muezzin:0.2.1
docker logs muezzin       # it prints where the page answers, and says so in words
```

An empty `./config` is handled by the image's entrypoint, which runs

    muezzin init -c /app/config/muezzin.yaml --media-dir /app/media

once, says that it did, and then execs whatever you asked the container for. A
profile that already exists is never overwritten — `muezzin init` refuses to, and
the script only asks when the file is not there — so the folder is either empty or
yours, never half-written over. `--media-dir` exists because the starter's
`media_dir: media` is relative to the profile, which inside a container means
inside the config volume, while compose mounts the audio at `/app/media`; naming
the mount is what makes the recordings you copied show up in the page's library.

The page can edit that profile, which is the entire reason the map, the speaker
scan and the upload box are on it: a container you cannot finish setting up is not
one you can pull and use. What that costs is written down in `SECURITY.md` — the
page has no login, so anyone who can reach port 8020 can change the household's
schedule. For a box that should only ever tell people the times, end the arguments
with `--read-only`:

```yaml
services:
  muezzin:
    command: ["daemon", "-c", "/app/config/muezzin.yaml", "--web", "8020", "--read-only"]
```

The checked-in compose file carries that variant, plus the bridge-network reason
for wanting it, commented out at the bottom.

The compose file mounts `./config`, `./media` and a named volume at `/app/out`;
that last one is `out_dir`, the only folder a `kind: file` output may write into,
and the named volume keeps it out of your source tree.

### The whole compose file, so you can copy it

```yaml
services:
  muezzin:
    build: .                        # or the published image, below
    image: muezzin:0.2.1
    network_mode: host              # required for speaker discovery
    volumes:
      - ./config:/app/config        # your muezzin.yaml lives here
      - ./media:/app/media          # your audio lives here
      - muezzin-out:/app/out        # where kind: file outputs land
    environment:
      # Times come from `location.timezone` in the profile, not from TZ; this
      # only makes the log lines read like your day.
      TZ: America/New_York
    security_opt:
      - no-new-privileges:true
    restart: unless-stopped

volumes:
  muezzin-out:
```

Why `network_mode: host` is not decoration: speakers are *found* with mDNS
(`_googlecast._tcp` for Cast devices, `_muezzin._tcp` for other muezzin boxes),
and mDNS announcements do not cross a bridge network. The alternative in the
checked-in file — a commented `muezzin-lookup-only` service with a `ports:`
mapping — is what you want if you only need the timetable, the page and a `file`
output, because then there is nothing to discover.

That variant carries `--allow-host` for a reason that only shows up once a port is
published: the page checks the name in the request against `localhost`, its own
address and the names it was told, and behind Docker's NAT its own address is
`172.17.0.2` while the browser is naming the machine you dialled. Without the flag
that request is a 403 from the rebinding guard, and the mapping looks broken. The
port is stripped before the comparison, so any host port you like works; see
"Ports" under "Other machines" in the README for both shapes.

### Pulling the image instead of building it

`.github/workflows/image.yml` builds `linux/amd64` and `linux/arm64` when you push
a `v*` tag, and signs in to the registry with the workflow's own `GITHUB_TOKEN`, so
no personal token is involved. The image is published under the **version**, not
the git tag, so pushing `v0.2.1` produces the image `:0.2.1`:

```bash
docker pull ghcr.io/124c41pl/muezzin:0.2.1
```

and in the compose file replace `build: .` / `image: muezzin:0.2.1` with:

```yaml
    image: ghcr.io/124c41pl/muezzin:0.2.1
```

`latest` is published too, and the workflow refuses to build if the tag and the
version in `pyproject.toml` disagree. One thing to know if you publish your own:
the **package** has to be public as well as the repository. ghcr keeps a package
private when it was created while the repository was still private, and
`docker pull` then answers `unauthorized` forever, with a green build next to it.

What was actually run here (Docker 29.9.2 on Windows), so this section is a
report rather than a promise: the image builds at about 200 MB, `muezzin methods`
lists the 18 presets inside it, `muezzin times` for Tehran answers
`fajr 05:38 … isha 18:17` for 2027-01-01, the panel is served and reports the
Hijri date with its Arabic month name, `--read-only` refuses a browser write with
403, and `muezzin play-now` through a `file` output really did leave
`test-tone.wav` (88,244 bytes) in the mounted folder on the Windows side. The
`methods` and `times` checks were run again against the image pulled anonymously
from `ghcr.io`, not against a local build.

What did not work here:

| running as | speakers discovered on this LAN |
| --- | --- |
| the host directly | 6 |
| container, bridge network | 0 |
| container, `--network host` | 0 |

Speakers are *found* with mDNS — `_googlecast._tcp`, and `_muezzin._tcp` for
boxes — and mDNS does not cross a network boundary. Docker Desktop on Windows and
macOS runs the container inside a VM, so `network_mode: host` there is host
networking with the VM, not with your LAN: the speakers stay invisible. On a real
Linux box — a home server, or a Pi — `network_mode: host` is what discovery needs,
and the compose file sets it; I could not measure that from this machine, so
treat that row as expected rather than tested.

Four things that follow from running in a container:

* **`kind: pc_speakers` cannot work inside one.** There is no audio device to
  open. Use `google_cast`, `lan_box` or `file`.
* **`media_dir` must be a volume.** A Cast or a Pi box fetches audio over HTTP
  from the daemon, so it needs the files, and it needs the daemon reachable at
  the address it advertises — which inside a bridge network is a `172.17.x.x`
  your speaker has no route to.
* **Port mappings are ignored under `network_mode: host`.** `ports:` in that case
  is decoration; the daemon is already listening on the host's interfaces.
* **Run `muezzin box` natively on the Pi, not in Docker.** That process is the one
  that needs the machine's own audio device — winmm, afplay, mpg123 — and an mDNS
  registration, which is exactly the pair a container is worst at.

If all you want from the container is the timetable, the page and a `file`
output — a server that answers "what is Fajr tomorrow, and what would it have
played" — it works, and it was verified working here.

## How the engine is checked

Three tiers, and `tests/` is where the interesting ones live:

```bash
python tests/crosscheck.py       # needs `pip install -e .[dev]`
pytest -q                        # engine, config, scheduler, box protocol, the
                                 # page, the packaging files, and the editor that
                                 # keeps a file's comments
python -m ruff check             # the rule set under [tool.ruff] in pyproject.toml,
                                 # which the lint job enforces on every push
python -m muezzin methods        # the last two lines and this one are how CI proves
python -m muezzin times -c config/example.yaml --date 2027-01-01
python -m muezzin next -c config/example.yaml --days 1
                                 # the shipped example profile still loads: it is the
                                 # profile a first-time reader copies, and if one of
                                 # them stops parsing the build fails, not the reader
```

No count of the suite is written here on purpose. The suite grows with every
finding this project lands, so a size stated as a standing fact is the first line
in this section to go stale; the readings that were actually taken are recorded,
with the moment they were taken, in the UAT ledger.

CI runs the suite and the oracle on ubuntu, windows and macOS, on Python 3.10 and
3.12. Three operating systems because the one part of this program that is
operating-system-specific has to be tested on the three it claims to run on; the
player tests pass a stub command instead of a speaker, so none of it needs audio
hardware on the runner.

Two readings this matrix earns its keep for, both measured on 2026-12-07, the day
the 0.2.0 work landed. The development machine runs a Python years newer than the
floor `pyproject.toml` promises, so a line of source only a newer interpreter can
parse compiles and passes here and dies at import on 3.10 — the 3.10 job caught
exactly that, five test modules unable to collect, on a line of startup output. The
same day's other half: a test that asserts one operating system's own words for a
refused save goes red on the other two, because off Windows a `PermissionError` has
no `winerror` to quote at all. The floor version and the other two systems exist
nowhere but on the runners, so the matrix is the only place either fact can be
seen — and it fires on a push to master, which is why both were found after the
work landed rather than while it was written. One more reading, for the record: a
`cancelled` macOS job with zero steps and an annotation saying the runner was never
acquired is GitHub's capacity, not a verdict — two of the four runs that day never
got a mac at all.

1. **Independent oracle.** `tests/crosscheck.py` compares against PyPI's `adhan`
   package (Batoulapps.Adhan's Python twin) over four method / asr-shadow / date
   combinations. Worst deviation **2.1 minutes**; that package's own published
   tolerance is a couple of minutes. The oracle runs at western longitudes only,
   because `adhan` 0.1.1 has a known `abs(longitude)` bug in solar noon — which is
   why eastern-hemisphere sites are checked with invariants instead.
2. **Invariants**, checked at Tehran, Qom, Makkah and Reykjavik: Reykjavik in both
   solstices, Tehran at the summer one, Qom and Makkah in November, plus every
   latitude in the pytest suite, including the Arctic: sunrise and sunset symmetric
   about dhuhr, Fajr and Isha symmetric about the method's midnight, monotonic
   ordering, a midnight-sun day honestly reports missing times. Zero failures.
3. **Published timetables** from `api.aladhan.com` (NYC/ISNA, London/Egyptian,
   Qom/Tehran institute). Worst deviation **1.7 minutes** across every row. The
   Tehran row is the interesting one: muezzin reproduces its Fajr 05:10 and Isha
   18:12, and its maghrib 17:24 once you set `maghrib_angle_offset: 3.667`, because
   that source uses a 4.5° depression rather than sunset — a number a fixed list of
   named methods has no field for.

Real-world playback is confirmed end to end on a Google Home group and a single
Nest Mini: with `-v`, the log shows the speaker fetching the file itself
(`media http: "GET /test-chime.wav HTTP/1.1" 200`) and then reporting
`playerState: PLAYING` advancing to `idleReason: FINISHED`, and the chime was
audibly heard from both. Nothing in that path touches Google's cloud.

