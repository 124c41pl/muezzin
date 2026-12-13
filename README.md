# muezzin

Play the adhan on the speakers you already own, using the calculation your family
actually follows.

One small daemon, one YAML profile, and a control page that runs on your own
network. The profile says where you are, which numbers you use, which recording
plays, and which speaker it comes out of — per prayer, per day of the week, per
volume.

Two decisions do most of the work:

* **The calculation is data, not a dropdown.** A preset is a starting point, and
  any one of the numbers underneath it can be replaced with the ones your own
  authority publishes. A list of named methods is not the same thing as a
  calculation, and it is not the thing you are supposed to live inside.
* **Playback is per prayer, per speaker.** Fajr softly in the study and through
  the landing group, a different recording on Fridays, nothing after Isha —
  expressible, because an output is a row in a file and not one global setting.

* **Language / shape:** Python daemon plus one small LAN web page, configured by a
  single YAML profile. Runs on Windows, Linux, macOS, a Raspberry Pi, or in a
  container.
* **License:** MIT. The calculation engine is written here from scratch;
  `THIRD-PARTY.md` lists what it stands on and what each licence asks of you.
* **Status:** working, used against real hardware, and young. See *Limits*.

```
   muezzin.yaml  ──>  muezzin daemon  ──>  pc_speakers   (this machine)
   location             scheduler          google_cast   (Nest / Chromecast / groups)
   method               media server       lan_box       (muezzin box, any machine)
   events                                  file          (copy somewhere)
                         |
                    http://this-host:8020   your browser: the map, the times,
                                            the speakers, and the YAML itself
```

## Start here: four steps

Get the location right, choose the calculation, find the speakers, give each
prayer a recording. In that order, because each step is measured by the one
before it. All four are things you click on the page — check or click out a
position, pick from a list, look for speakers and press use, pick a file — and for
most households that is the whole setup. The command is printed first at each step
because it is the quickest way to see, in plain text, what a step actually wrote.

### 1. Where you are

```bash
muezzin init                            # starter profile: five prayers, no speakers yet
muezzin where orlando                   # prints the coordinates behind a city name
muezzin where --write orlando           # ...and puts them in the profile
muezzin where --online "SW1A 1AA"       # ask OpenStreetMap for something the table lacks
muezzin where --online "2456 w 12th st" --postcode 16508  # a code, not a town: finds the door
muezzin where --coords 42.1292,-80.0851 # what those numbers are near, nobody asked
muezzin times                           # does this look like your local timetable?
```

Location comes first because everything else is computed from it. A time zone only
decides how the clock is *labelled*: Orlando, Florida and Erie, Pennsylvania share
`America/New_York`, and their Fajr and Maghrib land at different clock times
because the sun sits at a different angle over each of them. Latitude, longitude
and — if you want it — elevation are what move the numbers; the zone just names
them.

Height is the one worth adding, because nothing asks you for it. It goes under
`location:` as `elevation_m`, in metres above the sea, and the page has no box for it,
so it is a line to write yourself. Higher ground sees the horizon further down, which
brings sunrise earlier and Maghrib later: about forty seconds at 10 m, about six
minutes at 1,150 m. Somewhere flat by the water can leave the line out. Somewhere up
that high cannot, which is why the sample profile shows it commented out instead of
not mentioning it at all.

`muezzin where` knows 79 city centres and works with the network off. A
city centre is a starting point, not your street: a couple of kilometres is a few
seconds, and if you want the times for your address rather than for the middle of
town, type your own numbers into the profile. Until you do, the starter's placeholder
location is announced out loud: `muezzin times` and `muezzin daemon` print a note, and
the page shows a gold band under the header. A location nobody chose produces no error
at all, just wrong times.

`--online` is the one place in muezzin where words you typed leave your network, and
it is a flag you type rather than a default. It asks Nominatim — the address search
the OpenStreetMap project runs — once. The request carries this program's name
instead of an account, and it keeps nothing: no cache, no log, and a bad answer is
not quoted back. No lookup anywhere in here needs an API key, because a search you can
only run after registering a card with somebody is a search most households will not
run.

What comes back usually carries a time zone. When it does not, muezzin borrows the
zone of the nearest city it knows within 150 km and prints which city it borrowed, or
says there is no honest guess and leaves that line to you.

When a search answers with nothing, the terminal prints the same words with the town
taken off, as a line for you to run rather than one it runs itself. The map files a
street under the place it sits in, not under the town name people put in a posting
address, so the town in a whole address is usually the word at fault. A postal code
does that work in one try: `--online "2456 w 12th st" --postcode 16508` answered with
the door itself, where `--online "2456 w 12th st erie pa"` answered with five
stretches of that street and none of them the door. The code travels with the words,
in place of the town: a question containing both is the one that goes back to
stretches of road. A code on its own answers for a whole code area, and the same code
exists in more than one country, so read the label that comes back.

When it answers with more than one place, the answers come back numbered rather than
one of them chosen for you, because picking between two places is not the lookup's
call to make. `--choose 3` takes the third of the list it just printed, and the line
printed after the list is that same ask with `--choose N` in it, waiting for the
number. A number past the end of the list comes back saying how many answers there
were.

Every ask goes through one door that waits at least a second between questions,
because the search asks applications for one request a second; that is also why
nothing here searches while you are still typing. The times themselves never depend on
either service being up.

### 2. Which numbers

```bash
muezzin methods                         # every starting point and the angles it uses
```

Pick one and change nothing, or pick one and change one number, or name no preset
at all. The 18 presets below are starting points, not a menu you are stuck with:

| preset | Fajr | Isha | notes |
|---|---|---|---|
| `mwls` | 18° | 17° | Muslim World League |
| `isna` | 15° | 15° | ISNA, North America |
| `egyptian` | 19.5° | 17.5° | Egyptian General Authority |
| `karachi` | 18° | 18° | Univ. of Sciences, Karachi |
| `umm_al_qura`, `makkah_interval`, `qatar` | 18.5° / 18° | maghrib + 90 min | interval methods |
| `kuwait` | 18° | 17.5° | |
| `dubai` | 18.2° | 18.2° | |
| `singapore` | 20° | 18° | MUIS |
| `turkey` | 18° | 17.5° | Diyanet |
| `france` | 12° | 12° | Muslim Council of France |
| `moonsighting` | 18° | 17° | |
| **`tehran`** | **17.7°** | **14°** | Institute of Geophysics, Tehran — Jafari midnight |
| **`qom`** | **19°** | **14°** | Qom (Khamenei / Khoei variant) — Jafari midnight |
| **`qom_khamenei_12`** | **12°** | **15°** | Qom, 12/15 variant — Jafari midnight |
| **`shia_ithna_ashari`** | **16°** | **14°** | Jafari — Jafari midnight |
| `othman_local` | 19.5° | maghrib + 75 min | *example* of a local masjid's own numbers |

```yaml
method:
  preset: qom
  isha_angle: 13.5          # override one number
  asr_shadow: hanafi        # standard (default) or hanafi
```

The page has the same choice as a dropdown, in two groups by where the night ends —
the Sunni methods at sunrise, the Ja'fari methods at Fajr — with the Asr rule beside
it, and the calendar on the page follows whatever you pick.
What the other fields mean — midnight conventions, maghrib by angle instead of by
sunset, high-latitude fallbacks, elevation, per-prayer minute nudges — is in
`docs/HOW-IT-WORKS.md`.

### 3. Which speakers

```bash
muezzin devices                         # speakers, groups and boxes found on the LAN
```

The starter names no speaker on purpose: an output pointed at a device you do not
own is an error at every prayer time. `muezzin devices` only reports, and a scan
never writes anything to your profile, so the list is only ever what you chose.

The usual way in is the page: **look again**, then **use** beside a device. Groups
are spelled out with their members, so a whole-house group and the two speakers
inside it are three different things you can point Fajr at. The name in that row is a
box you type in — `kitchen`, `landing-group`, whatever this house calls it — and the
events that used the old name follow it in the same write, because a name is what an
event points at rather than a caption over it. If you would rather edit the file, the
starter leaves the entries commented out under `outputs:`.

```yaml
outputs:
  - name: landing
    kind: google_cast
    target: Landing speaker           # spelled exactly as `muezzin devices` prints it
    volume: 0.5                  # that speaker's level; the machine's own stays yours
```

An event with no `targets:` reaches every enabled output, which is why adding a
speaker to a working household needs no edit to the events.

### 4. Which recording

```bash
cp ~/Downloads/fajr.mp3 media/         # your own audio; any file, any qari
```

A profile from `muezzin init` names no recording at all, and that is deliberate:
`init` makes an empty `media/`, so a starter written as `media: [fajr.mp3]` would be
five appointments firing on time into silence on a machine where everything else was
set up correctly. The schedule is there from the first minute; what it plays is empty
until you choose it. Until then the page says so at the top, `muezzin times` and
`muezzin init` say it on the command line, and the daemon logs it at the minute an
event would have played, naming the folder it looked in.

The page gives every prayer its own clip, plus a second column for Fridays, and a
file picker that puts a new recording into `media_dir`. A new file is judged by its first
bytes, and it never overwrites a file that is already there. When a name is refused,
for being in the folder already or for bytes that disagree with the suffix it wears,
the reason is the line directly under the picker rather than the status line at the
foot of the page, which sits three cards below the button you just pressed.

Before you assign anything, press **play** beside the list: it plays the clip out of
the computer you are looking at, at whatever level that computer is already at, and
nothing on the network hears it, so you can compare recitations with the speakers
silent. The
level on your computer is yours to set and muezzin never touches it; a level in the
profile means a speaker muezzin casts to. The two files in `media/` are short test
tones generated for this repo: `muezzin play-now media/test-chime.wav` makes a
noise, so you find out now rather than at 5 am whether the wiring is right.

That folder is the library: what is in it is what there is to hear, and there is no
second list of anything to keep in step with it. An event can name its recordings, or
ask that folder for some of them at the moment it fires: `random: 2` in the YAML, or the
**(random from the library)** choice in each row of the **Sound** card. The two that
go out are two of whatever is in there that day. The draw is made once for
the event, so a house with three speakers hears one sequence rather than three, and the
log says which ones went out. `library: exclude:` keeps a recording out of the drawing
without deleting it, which is the answer to the recitation you own but would not want
heard by accident.

The **Recordings** card is that folder on the page: every file and how big it is, then
three columns you work with.

* The **Random** switch keeps a recording out of the drawing and writes the name under
  `library: exclude:`.
* The **Event** column names an event and puts the recording at the *end* of its list,
  which is where a dua after the adhan goes. Taking it back off an event is a line in
  the profile, which the card below edits.
* **delete** refuses while an event still names it, because that is the one thing on
  the page you cannot undo, and the answer says which event was in the way. It stands
  in a column of its own so the buttons line up down the page instead of falling
  wherever the longest name left them.

### Then run it

```bash
muezzin next                           # what will fire, when, and to which output
muezzin daemon --web                   # leave it running, with the page on :8020
```

`muezzin next` is the one to trust: it shows the schedule as the daemon sees it —
wall clock, weekday filter, and which output each event resolves to. A speaker
muezzin has to find on the network gets the recording a few seconds before that
time, so the first note is already in the air when the time arrives; `next` says so
in brackets, and the times themselves do not move.

That window is two days, which is the span the question usually needs; `--days 7` widens it to
the week. `times` takes the same flag from the other end: one day by default, and `--days 3`
prints that day and the two that follow it, which is how a trip gets checked before it is
booked.

## Install

Python 3.10 or newer, and CI runs the suite on 3.10 and 3.12, on Windows, Linux or
macOS - whichever machine the house already has. Those three differ in exactly
one place: what plays a recording through a machine's own speakers. Windows and
macOS need nothing installed; a Linux box wants one small player package, and
`muezzin box` tells you which one it found.

```bash
git clone <your fork> muezzin
cd muezzin
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .                   # -e .[dev] also installs pytest and the oracle
muezzin init                       # writes muezzin.yaml and a media/ directory
```

On Windows, if `python -m venv .venv` appears to do nothing, you are hitting the
`WindowsApps` stub on PATH; use the real interpreter, e.g.
`C:\Python315\python.exe -m venv .venv`.

## The page

`muezzin daemon --web` serves one page on port 8020 (`--web 8080` for another
port). Open `http://<the machine's LAN address>:8020` from a phone on the same
wifi — which is how you stand in the kitchen and find out whether the speaker you
just added is actually reachable.

On it, card by card:

* The **Events** card is the timetable, one day at a time and opening on today, because
  the page used to write the same minutes out twice in two cards. The strip above the
  list says which day is showing and carries that day's occasions. The arrows beside it
  walk to the day before and the day after, and so do the left and right keys of a
  keyboard, and one press gives the whole list back. Each row also says which output
  that call resolves to.
* **Outputs**: one row per output, with a name you can type in, an on/off switch, and a
  level slider for the speakers muezzin is allowed to ask a level of. Where the network
  called the target a speaker group, that number is what every room inside is asked for
  while a call plays, and each room goes back to its own level when it ends. Under that
  row is one slider per room, which is what writes the `members:` lines a person used to
  have to type by hand. The row carries a **test** button.
* **Method**: the dropdown that picks which calculation the day's numbers come from.
* **Sound**: a clip per prayer and a Friday column, and a `levels:` line under each
  prayer that opens on request into one slider per room that prayer plays through.
* **Recordings**: what is in your folder, each row with a **Random** switch for the
  drawing and an **Event** column that puts it on an event.
* **Speakers on the network**: what the LAN answers to right now, with **use** and
  **stop using**.
* **Where**, with a map on it.
* **Profile**: the YAML itself, with a save button.

A band above all of it says out loud whatever is still missing: a location nobody chose, no
speakers, every speaker switched off, nothing assigned to play, or a folder that refuses writes.

The **test** button on an output's row, and the **stop** that appears beside it while
something is playing, are the pair to watch. The stop is there because the daemon says
which row it is holding. That same word keeps the row's **test** button out of reach
until the rooms have really let go, and a stop press adds a five-second breath on top
of that, so the next press cannot turn into a fresh recitation over the house. A
receiver takes a few seconds longer than the ask to fall silent, so the page looks
again twice inside that stretch instead of waiting for its minute refresh to notice.

Every card answers about itself, on a line of its own under its controls: a refused
test, a recording whose name was already in the folder, a rename that was not allowed,
a profile that did not take. The status line at the foot of the page repeats the same
words. But the page is long enough that its foot sits off the screen in a desk window
as often as on a phone, and on one machine a refusal was lived with for two days and
never once seen, so a card that answers only down there says nothing where the hand
already is. A card also forgets its last answer the moment it is asked again, so what
is standing under a table is the answer to the last thing that table was asked.

None of that needs a config file. Type numbers and press **check** to be told the
nearest names and what clock they would keep, with nobody being asked anything. Type
words and press **find it**, which asks OpenStreetMap once; the box beside the words
takes a postal code. Why a code answers better than the name of a town is spelled out
under **1. Where you are**, and it is the same lookup behind this button, so the page
adds one box and prints each answer's full label rather than repeating the argument.
The page does one thing of its own: when nothing comes back, it offers the same words
with the town taken off and sends them only if you press it, because a shorter ask is a
second ask and it is yours to decide.

When the answer is a street rather than a door, press **look there** and then click the
door you live at: that row is a point somewhere along the road, and a mark a kilometre
off moves a prayer time by under a second, so it is the street that has to be right
rather than the dot. Clicking the map from scratch does the same thing, refills the two
boxes above it and redraws the dial of nearby towns. And still nothing changes on disk
until **apply**, because a click is a look. Speakers work the same way: **look again**,
**use**, and a name you type into the row. The YAML is still the only thing that
persists, and every write is validated before it lands, but it is a window rather than
a prerequisite.

The map is on from the first run, and that is the one honest exception to "this asks
nobody anything": its squares come from `tile.openstreetmap.org`, fetched by the
daemon with this program's name on the request, one per square and never two at the
same instant, kept on disk, and credited under the map as "© OpenStreetMap
contributors". Your browser still only ever talks to the daemon's own address.
`map_tiles: off` in the profile puts even that away; the position is then drawn from
the numbers and the nearby towns, which is the same arithmetic and needs no network at
all.

Saving re-validates before writing, and a bad edit is never written to disk: the
error you see is the one the CLI would print. A good one is picked up without a
restart. The **test** button reports what the speaker said rather than what
muezzin hoped, so a speaker that cannot fetch or decode the clip answers with an
error of its own.

Toggles are for the running daemon; the YAML is what persists. There is no hidden
database, so nothing can drift between what the page believes and what
`muezzin times` computes. There is no login: the page binds the LAN interface and
belongs on a network you trust, and `--read-only` serves it with saving, uploads and
test playback disabled. `muezzin web -c muezzin.yaml` runs the page by itself, which is
handy for editing a profile on a laptop while the real daemon keeps playing
somewhere else.

## Other machines

**Raspberry Pi.** Either run the whole daemon on the Pi, or run `muezzin box`
there as a dumb always-on player and keep the brain on the machine you already
use. A Pi is a real Linux machine, so the container path works there too, host
networking and all. The systemd unit, the player packages and what mDNS does and
does not see on a Pi are in `docs/HOW-IT-WORKS.md`.

**Container.** Pull what CI publishes, or `docker compose up` to build the same
thing from this repo:

```bash
docker pull ghcr.io/124c41pl/muezzin:0.2.0
mkdir -p config media
docker run -d --name muezzin --network host \
  -v "$PWD/config:/app/config" -v "$PWD/media:/app/media" \
  ghcr.io/124c41pl/muezzin:0.2.0
docker logs muezzin        # it prints where the page answers
```

On a Linux machine with `--network host` that address is the machine's own: from a
phone, `http://<the machine's address on your network>:8020`. The log says the same
thing, and says it in those words when the address it found is a loopback one —
which is what a bridge-network container sees, and the first thing everybody trips
over.

That is the install. An empty `./config` gets a starter profile on the first
start, and that profile's media folder is the `./media` you just mounted. The page can
edit the profile, so where you are, which calculation, which speakers and which
recording are all set from the browser, with no YAML opened at all. Your
profile and your audio stay in those two folders; nothing personal is baked into
the image, and the container runs as an ordinary user. Speaker discovery needs
`network_mode: host`, which Docker Desktop on Windows or macOS cannot really
provide. The measured numbers, and the two things a container is bad at here, are
in `docs/HOW-IT-WORKS.md`. On a real Linux machine, host networking is one line
and works. If you would rather the page only show things, add `--read-only` to the
arguments; the bottom of `docker-compose.yml` has that shape ready to uncomment.

**Ports.** There are two, and they are set in two different places. The page's port
is an argument: `--web 8080` on the daemon, `--port 8080` on the bare `web` command.
The media port — the one a speaker pulls the recording from — is a profile field,
`http_port: 8010`, and the page never changes it, so you edit it in
`./config/muezzin.yaml`. Both listen on `0.0.0.0`. Either number can come from the
environment instead, and for the machine already running a muezzin that is the only
practical way to say it; both ways are below.

With `network_mode: host` there is nothing to map: a `ports:` line is ignored, and
the port on the machine is simply the port the program was told to use. So moving
the page off 8020 means changing the arguments, not adding a mapping:

```yaml
services:
  muezzin:
    network_mode: host
    command: ["daemon", "-c", "/app/config/muezzin.yaml", "--web", "8080"]
```

Neither number has to be written into the arguments at all. `MUEZZIN_WEB_PORT` is the
page's port, `MUEZZIN_HTTP_PORT` the media port — it stands in for `http_port:` in the
profile — and `MUEZZIN_BOX_PORT` is the port `muezzin box` answers on. They are there
for the machine that already runs a muezzin: a container arrives with its command line
already written, and setting a variable next to the image name is a smaller ask than
rewriting it. Two rules keep the two ways of saying a port from quarrelling:

* a number written on the command line wins over the variable, because that was said
  out loud for this run;
* the variable never *starts* the page. `--web` decides whether there is a page at all,
  the variable decides which port, and the published image runs a bare `--web` so the
  variable has something to fill in.

And when a number really is taken, the daemon says which of its two servers could not
listen and names both places to say another one, rather than ending on the operating
system's `Address already in use` line — which does not know this program has two ports.

So two daemons on one machine — two households, or a study and a hall — are the same
service twice, each with its own folders and its own pair of ports:

```yaml
services:
  study:
    image: ghcr.io/124c41pl/muezzin:0.2.0
    network_mode: host
    volumes:
      - ./study/config:/app/config
      - ./study/media:/app/media
    environment:
      TZ: America/New_York
      MUEZZIN_WEB_PORT: "8020"
      MUEZZIN_HTTP_PORT: "8010"
    command: ["daemon", "-c", "/app/config/muezzin.yaml", "--web"]
  hall:
    image: ghcr.io/124c41pl/muezzin:0.2.0
    network_mode: host
    volumes:
      - ./hall/config:/app/config
      - ./hall/media:/app/media
    environment:
      TZ: America/New_York
      MUEZZIN_WEB_PORT: "8021"      # the page; 8020 if the study is not running
      MUEZZIN_HTTP_PORT: "8011"     # the media port; 0 means take a free one
    command: ["daemon", "-c", "/app/config/muezzin.yaml", "--web"]
```

In host networking both numbers are the machine's, so both have to differ; a speaker is
handed whichever port the media server actually got, which is why `MUEZZIN_HTTP_PORT: 0`
costs nothing on the speaker side. The two daemons want their own `config` and media
folders as well, since that is where each one keeps its schedule and its recordings. The
same idea covers a second box: `MUEZZIN_BOX_PORT`, and a different `--name`, which is the
name the page lists it under.

To pick a host port that has nothing to do with the one inside the container —
because 8020 is taken on that machine, or because you are on Docker Desktop, where
host networking does not reach the LAN anyway — drop `network_mode: host` and
publish it instead:

```yaml
services:
  muezzin:
    image: ghcr.io/124c41pl/muezzin:0.2.0
    ports:
      - "8080:8020"                  # the port you dial here -> the page's port there
      - "127.0.0.1:8011:8010"        # only for something on this same machine
    volumes:
      - ./config:/app/config
      - ./media:/app/media
    command: ["daemon", "-c", "/app/config/muezzin.yaml", "--web", "8020",
              "--allow-host", "192.168.0.5"]
```

Two things follow from publishing rather than using host networking, and both of
them bite on the first try.

The page answers to *names*, not to ports: `localhost`, its own address, and any
name you named with `--allow-host` (repeat it per address, or use a name like
`azan.local` if you serve the page under one). Behind Docker's NAT the container's
own address is `172.17.x.x`, so a browser dialling `http://192.168.0.5:8080` is
asking for a name that container does not recognise, and the answer is 403. That is
the DNS-rebinding guard described in `SECURITY.md` working as intended, not a broken
mapping: `localhost:8080` on that machine needs no flag at all, and from anywhere
else, the address you actually type is the one to put in `--allow-host`. The port
number itself is not part of that check, so remapping it is free.

Speakers stop working, and publishing `8011:8010` cannot fix it, because the URL
handed to a speaker is built from the container's own address —
`http://172.17.x.x:8010/fajr.mp3` — and your speaker has no route there. A published
media port only ever helps something on that same machine. So this shape is the
timetable, the page and a `kind: file` output; driving a speaker is the
host-networking shape above.

One last thing worth the eight characters: the page has no login, so a bare
`"8080:8020"` hands port 8080 on that machine's LAN address to everyone on the LAN,
while `"127.0.0.1:8080:8020"` answers only on that machine.

**Any other machine** can be a speaker too: a second PC, an old laptop, a Mac in
the hall cupboard. Run `muezzin box --name attic-box` on it and it shows up in
the device list, along with the player it picked for itself.

## Limits, honestly

* Sound from the machine muezzin runs on goes to that machine's **default output
  device**, on all three systems: winmm on Windows, afplay on macOS, whichever
  small player a Linux box has. None of them route per device, so per-room sound
  means network speakers. And muezzin never changes a computer's volume: the
  `volume:` knob is for the speakers it casts to, while the machine it runs on —
  and any box on the LAN — plays at whatever level you set on that machine.
* A **speaker group** has no level of its own to be asked for. It is a name several
  speakers share. Measuring it here: a level asked of the whole-house group reaches
  its receiver, which answers by naming the four speakers inside it and the level each
  of them is at. Not one of those four numbers moves, whatever it is asked at. So
  muezzin does not ask the group: it asks every room inside it, over a connection of
  that room's own, for the length of one call, and hands each room back to the level its
  owner had left it at the moment the call ends. A Fajr call can bring the kitchen up to
  60% and the study to 40% while their owners had them at 10% and 80%, and when it is
  over the Home app still reads 10% and 80% — the adhan had its levels, the rooms kept
  theirs.
  * What to ask: `volume:` on the output is what every room inside is asked for. Rooms at
    levels of their own get a line under `members:`, one speaker name per line. The page
    writes those lines too: a group's row grows one slider per room it saw, each room
    named by the speaker itself rather than typed in, and a room with no level of its own
    is asked for the group's number.
  * One prayer can want numbers of its own, and that line lives under the prayer rather
    than under the group. Each prayer's row carries a `levels:` line: `as usual`, or
    `kitchen 60% tabby 35%` once some have been moved, or `4 rooms tuned` when there are
    too many to spell out. Pressing it opens one slider per room that prayer plays
    through, which writes a `members:` block under that event.
  * Only the rooms that were moved get a line, so a prayer nobody tuned has nothing
    written under it at all, and the rooms a prayer never named go on following what the
    Outputs card asks of them. The one thing that changed for a file written before this:
    a prayer's own `volume:` now covers the rooms it never named, ahead of the standing
    `members:` lines on the output, because the number about this prayer is the more
    specific one.
  * A prayer pointed at a folder, or at the computer's own speakers, says there is
    nothing to ask instead of offering a box. A name written under a prayer that no
    speaker answers to any more is listed there with the same words and taken out from
    the same place.
  * What happens when the call ends is two things at once, and the line on the page says
    which. A room of a group is handed back the level its owner had it at, while a
    speaker the profile points at directly keeps the level it was asked for, the way that
    output's own number always has. Each line puts what the room will be asked at that
    call beside what it would have been asked anyway, because the figure next to a slider
    is the figure the speaker is handed at 5 am and not a suggestion about one. A room
    that is off, or that was moved by hand mid-call, is left alone and named in the log
    rather than guessed at. So is a name in `members:` that no speaker out there answers
    to any more, which the row says out loud instead of quietly dropping it.
  * What was borrowed is kept in one book per process rather than one per output, because
    a profile can reach one speaker twice: a whole-house group, and the kitchen group
    that same kitchen is also in. Two sets of notes about one room would leave it at a
    level nobody in the house chose. The number to go back to therefore belongs to
    whoever picked the speaker up first, and whoever is last done with it writes that
    number back. One daemon per machine is the honest setup, then; a daemon and a
    `muezzin play-now` in another window keep separate books.
* On macOS the firewall asks whether Python may receive incoming connections the
  first time you run a daemon or a box. Say allow, or the page will not answer and
  discovery will not work.
* The daemon is a foreground process. There is no tray icon, and no published
  installer yet; a Task Scheduler entry or `systemd` unit is what people use
  today. The Windows shape is being finished in `packaging/windows-service/` —
  frozen exe plus WinSW behind a double-click installer, over the same folders,
  not shipped yet. It is not a way to make this machine's own speakers play on
  a schedule, and that is a decision: a service has no desktop session to make
  sound in, and the outputs it exists to reach are network ones.
* No Alexa, and no Bluetooth-target backend.
* The page has no login and binds the LAN interface, so it belongs on a network
  you trust; `--read-only` removes its ability to write or make noise. It can
  change anything the YAML can express, and nothing else. `SECURITY.md` states that
  model in full, including what it does not defend against and how to tell me about
  one privately instead of in a public issue.
* The page answers to the address it is served on and to any name given with
  `--allow-host`, and to nothing else; a box likewise fetches a recording only from
  a host named with its own `--allow-host`. Neither is a substitute for
  authentication: they stop a stranger's *website* reaching a LAN port, which is a
  different problem from a stranger on the LAN.
* If a prayer time does not exist at your latitude, the event is skipped rather
  than moved.
* Prayer times are the *computed* times for your coordinates. A masjid down the
  road that rounds to the minute, adds a few minutes of precaution, or follows a
  printed table will differ, and neither one of us is wrong about the sky.
  Adjustments exist for exactly this.
* Group membership is measured, not read from a directory: it is what the speakers
  say when asked. A speaker that will not answer leaves the members *unknown*, and
  a group you rearranged in the phone app shows the truth on the next **look
  again**, not before it.
* An upload is one request per recording: 64 MB, no resume, no transcoding. The
  page's box takes several recordings at once and sends them one after another, so
  a recording the daemon refuses names itself and the rest still land. The
  recording has to be something the speaker can decode by itself.
* The media server that hands files to a Cast speaker is deliberately boring: it
  serves the one recording a speaker was told the name of, lists no folders, and
  answers a `Range` request only inside that one file. A device asking for bytes that
  were never in the file is told its length rather than left asking, which is what a
  speaker with a stale idea of a recording needs in order to stop. The preview in the
  page is served the same way, which is why the bar beside it can be dragged: the
  piece that was asked for is the piece that comes back.
* The address in the URL a Cast speaker is handed is chosen per speaker out of this
  machine's own adapters, rather than taken from whichever one owns the default route. On
  a machine with a mesh VPN (Tailscale, ZeroTier) or a WSL virtual switch attached, the
  default-route address belongs to the VPN, and nothing on the wifi can route back to it.
  When a speaker never reported playing, the log line carries the URL it was handed, so
  the check on a silent house is one line: is that address on the speakers' network?
* The other half of that check is the debug log: `muezzin -v daemon`, the flag typed
  before the subcommand because it belongs to the program rather than to the command. The
  log prints each request the media folder answers with the address that asked for it, so
  a speaker that fetched the recording and stayed silent and a speaker that never fetched
  it are two different lines.
* A Windows install opens both ports to the local subnet on any firewall profile for the
  same kind of reason: a home network is routinely filed as *Public* by Windows, and a
  Private-only rule there leaves every speaker unreachable with nothing wrong anywhere
  else. The two rules are named for what they let through: `muezzin panel` for the page on
  8020, and `muezzin media` for the recordings on 8010. So what the installer actually did
  is one line to read back: `netsh advfirewall firewall show rule name="muezzin panel"`.
* One adhan at a time per box; overlapping events queue.
* Network speakers are handed the recording a few seconds before the time, because
  finding a speaker and getting it to start takes seconds and can only be measured
  after the fact. The number is a per-kind estimate, not a measurement of your
  particular speaker: on a crowded LAN a Nest can still answer slower than eight
  seconds. `lead_seconds:` on an output sets it by hand, `0` starts on the minute,
  and a lead never changes a printed time — longer notice is `offset_min`.
* `lan_box` discovery by name instead of a required `host:` is not wired in yet;
  giving the host explicitly always works.
* The Hijri date is tabular arithmetic, not a sighting, and `hijri_offset` is there
  because the moon decides, not an integer. It is display only: no prayer time
  reads it.
* The map is the one thing here that asks somebody something without being told to, so
  the promise is stated with the exception in it. With `map_tiles: off` this daemon asks
  nobody anything. With the default it asks for nine squares per view, three across and
  three down, a second apart, one fetch each and kept forever. A square the tile server
  was too busy to answer gets exactly one more ask, never a third. Those squares sit in
  `muezzin-tiles/` beside the profile and nothing prunes that folder: it is a few hundred
  kilobytes per zoom level a household looks at, and deleting it is safe, since the
  squares just come back. A public tile layer can still be stretched, and then a square or two of a
  view stays dim; the page marks which ones, and **try those again** asks for exactly
  those and nobody else. A dim square is one that never arrived, which is not the
  same thing as one that arrived with almost nothing in it: measured, the square of
  lake west of Erie is 103 bytes at zoom 12 and the one beside it, with a shoreline
  in it, is 4,687. The nine are laid out as a grid, not a flow, so the box is full
  whichever shape the window is, which is what makes a gap in it mean one thing: a
  square that did not arrive.
* Clicking the map points at something; it does not survey it. What comes back is
  the square the cursor was over, so how close that is depends on the zoom: about a
  tenth of a degree at zoom 12, a few metres at zoom 17. It is fine for choosing
  where the house is, and the numbers can be typed in over it at any time.
* In a container, mDNS discovery and local audio are the weak points: the image
  has no audio device, and on Docker Desktop (Windows or macOS) host networking is
  not really available either. As the brain that drives network speakers, a
  container is fine.

## Who wrote this

Written by Alexander Ortiz, with an AI assistant. That is who to argue with when
the Fajr time is wrong for your street.

If you fork it, put your own name in the profile and the page will say it:

```yaml
attribution: "your name or handle"
```

The author field names a person on purpose. A person can be asked why Fajr is
computed that way, can be told the time is wrong for their street, can be asked to
add a method and can say no to one. Whoever runs this project is the one who owes
you an answer, so the credit is yours to put there.

## Licensing

MIT — see `LICENSE`. Use it, fork it, ship it on your own hardware.

* The astronomy is implemented here from the definitions. No code from any
  proprietary prayer-time product is in this repository, and nothing proprietary is
  shipped in the image.
* `adhan` (PyPI) is LGPLv3 and is used **only** as a development-time oracle in
  `tests/crosscheck.py`. It is a dev extra, never imported by muezzin itself, and
  not one line of it was copied.
* `zeroconf`, which finds your speakers, is **LGPL 2.1 or later**. That is not a
  problem for a normal `pip install` or a container image, but it is the one
  dependency worth knowing the name of before you redistribute a bundled build.
* `pychromecast` and PyYAML are MIT; `tzdata`, which Windows needs because it
  carries no zone database of its own, is Apache-2.0.

Nothing is fetched from the internet at runtime: the page is one file served by the
daemon, with no CDN, no web fonts and no analytics. The only URLs the program ever
fetches are the ones in your own profile.

## Development

```bash
pip install -e .[dev]
pytest -q                    # engine, config, scheduler, box protocol, web page,
                             # and the editor that keeps a file's comments
python tests/crosscheck.py   # oracle + invariants + published timetables
python -m ruff check         # the rule set lives under [tool.ruff] in
                             # pyproject.toml, and the lint job fails a push on it
                             # before the suite is even started
```

Layout:

* `calc.py`: astronomy and the method table
* `places.py`: the city table `muezzin where` reads
* `config.py`: the YAML is the interface
* `scheduler.py`: times → wall-clock events
* `backends.py`: one class per kind of speaker, plus what is found on the LAN
* `localplay.py`: the one platform-specific seam, which player this machine has and how
  it gets asked for sound
* `media.py`: the HTTP server speakers fetch from
* `box.py`: the player agent
* `web.py`: the LAN page and its JSON API
* `page.py`: what that page looks like, the HTML, CSS and script the daemon hands over,
  one string, no build step and nothing fetched from outside
* `yamledit.py`: writing one line of the profile without disturbing the rest of it
* `cli.py`: the commands you type

More detail — what the page will and will not answer, every field in the profile,
the box protocol, running on a Pi or in a container, and how the engine is checked
against published timetables: **`docs/HOW-IT-WORKS.md`**. The profile's own
comments are in `config/README.md`; `SECURITY.md` is the threat model;
`THIRD-PARTY.md` is the licence picture.
