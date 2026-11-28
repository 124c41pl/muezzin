# UAT checklist

Three halves, because on Docker Desktop on Windows the container, a native run
and the installed service cover different things. The measured reason is in
`docs/HOW-IT-WORKS.md`
("Running in a container"): with Docker Desktop on this machine the speaker scan
found 6 devices natively and 0 from a container, bridge network **and**
`--network host` alike, because the container sits in a VM and mDNS never leaves
it. So do not mark a speaker row "failed" in Part A — it is not testable there.
Mark it "n/a, see Part B".

Version discipline: **pin the tag** (`ghcr.io/124c41pl/muezzin:0.1.6`), never
`latest`, so a UAT report means something after the next release. Record the tag,
the Docker version and the OS for every run.

## Part A — the container (image UAT)

Setup, from an empty folder:

```powershell
mkdir uat; cd uat; mkdir config; mkdir media
# copy or record at least one clip into .\media before the first start
docker pull ghcr.io/124c41pl/muezzin:0.1.6
docker run -d --name muezzin-uat -p 127.0.0.1:8080:8020 `
  -v "${PWD}\config:/app/config" -v "${PWD}\media:/app/media" `
  ghcr.io/124c41pl/muezzin:0.1.6 `
  daemon -c /app/config/muezzin.yaml --web 8020 --allow-host 127.0.0.1
```

(On a Linux box swap `-p` for `--network host` and the `--allow-host` flag away;
that is the shape production uses, and it is the one this checklist's Part A
rows were written for. The published-port shape above is what a Windows tester
actually has, and it is exactly the bridge variant the compose file documents —
including why `--allow-host` is not decoration.)

| # | Check | Expected | Pass |
|---|---|---|---|
| A1 | First run on an empty `config` | Log says it wrote a starter; `config/muezzin.yaml` exists on the Windows side; container stays up | |
| A2 | Restart with the profile present | The starter is **not** rewritten: a hand-edited comment or a `#` line survives `docker restart` | |
| A3 | Page loads | `http://127.0.0.1:8080` answers from the same machine; header, Events card, gold band naming the placeholder location | |
| A4 | Location | "find it" with a postal code answers; **write it** lands lat/lon/timezone in `muezzin.yaml` | |
| A5 | Method | Dropdown changes `method:`; one manual override (e.g. `isha_angle`) survives a save | |
| A6 | Times agree | `docker exec muezzin-uat muezzin times -c /app/config/muezzin.yaml` matches what the page shows | |
| A7 | `next` | `docker exec ... muezzin next` shows events, weekday filter, and the outputs each resolves to | |
| A8 | Upload | A clip ≤64 MB from the page lands in the mounted `media` folder; an existing name is never overwritten; over-64 MB is refused with words | |
| A9 | Library | The folder listing shows the clip; the Random switch writes/erases `library: exclude:`; Event column appends to an event's list | |
| A10 | YAML editor | A valid edit saves and the daemon picks it up **without a restart**; an invalid edit is refused and the file on disk is unchanged | |
| A11 | Hijri | Date shows with the Arabic month name; `hijri_offset` moves it | |
| A12 | Map tiles | Squares arrive, are credited, and are kept in `muezzin-tiles/` beside the profile; `map_tiles: off` draws from numbers alone | |
| A13 | `--read-only` | Start a second container with `--read-only`: every save is a 403, the page still shows times | |
| A14 | Ports from the environment | `-e MUEZZIN_WEB_PORT=8021` moves the page without touching the command; a command-line number still wins | |
| A15 | `kind: file` output | `play-now` leaves the file under `/app/out` (compose) or the mounted out folder | |
| A16 | Stop behaviour | `docker stop` ends the container in seconds, not after the 10s kill timeout (the entrypoint `exec`s the daemon) | |
| A17 | Non-root | `docker exec muezzin-uat id` says uid 10001 | |

Not applicable in Part A — expected, not failures:

| Item | Why |
|---|---|
| Speaker scan / Cast / `lan_box` discovery | mDNS cannot cross the Docker Desktop VM. 0 devices is the measured, correct answer there |
| `pc_speakers` | A container has no audio device by design |
| Media URL routable to a speaker | The advertised address is `172.17.x.x`, which a speaker has no route to |

## Part B — native Windows run (audio-delivery UAT)

Same image does not apply here: this half runs the checkout, because it is the
half that touches sound, in a console in your own session. The same rows against
the installed service are Part C.

| # | Check | Expected | Pass |
|---|---|---|---|
| B1 | `muezzin devices` | The LAN's Cast devices/groups/boxes appear | |
| B2 | Page "look again" / "use" | A discovered speaker becomes an output row with a name you chose | |
| B3 | `test` button | Reports what the **speaker** said, including its own errors, not what muezzin hoped | |
| B4 | `play-now` through each kind | Sound actually comes out, and the lead-time note in `next` is consistent with what you heard | |
| B5 | Group levels | Asking a group moves rooms for the length of the call and hands each back its owner's level afterwards | |
| B6 | Volume honesty | The PC's own volume never moves; `volume:` only touches speakers muezzin casts to | |
| B7 | Reboot | With whatever keep-alive you use, the daemon is back and the next event fires unattended | |
| B8 | Same profile as Part A | The YAML written in the container loads natively with no edits | |

B8 is the one that proves the deployment story: the container, the console run,
and the service in Part C are the same program over the same folders.

## Part C — the installed service (installer UAT)

Built per `packaging/windows-service/README.md`; the file under test is
`dist\muezzin-<version>-setup.exe`, and every row starts at a double-click. No
PowerShell, no `pip`, no Python on the machine. **Stop any console daemon first**
— the service wants :8020 and :8010 for itself, and a daemon already holding
them makes the service look broken when nothing is broken.

| # | Check | Expected | Pass |
|---|---|---|---|
| C1 | Double-click | Licence, folder, and at most one UAC prompt; the wizard never asks for a terminal | yes — 2026-11-28, watched by the tester through a real double-click of `muezzin-0.1.6-r14-setup.exe` on the household machine: a licence screen for the MIT licence appeared, the folder page appeared, one UAC prompt and it came at the beginning, and nothing in the wizard opened a terminal or asked anyone to. The run left its own log at `%TEMP%\Setup Log 2026-11-28 #001.txt`, and its three `muezzin:` lines are the install doing its work without help - the folder sweep finding nothing in the way, `a profile is already there; init left it alone`, and `the service will run as the Windows default (LocalSystem)` |
| C2 | Layout | `%ProgramFiles%\muezzin\` holds exe, wrapper and service definition; `%ProgramData%\muezzin\` holds `media\` and `out\`; a service named `muezzin`, Automatic, registered | yes — 2026-11-28, read off the install a double-click made on the household machine, with both commands written `sc.exe` for the reason given at the end. What was read: the service is registered under the name `muezzin`, answers `4 RUNNING`, and runs out of `C:\Program Files\muezzin` (the uninstall's own log names that folder as where "the service had been writing" its `.err.log`, `.out.log` and `.wrapper.log`, and its sweep looks for "nothing named muezzin was holding C:\Program Files\muezzin"); that folder also held the exe and the wrapper and the uninstaller; and `%ProgramData%\muezzin` held `media\` and `out\` beside the profile, with the recording and the tile cache keeping their place in them across install and uninstall. `sc.exe qc muezzin` answered `START_TYPE : 2 AUTO_START`, `BINARY_PATH_NAME : "C:\Program Files\muezzin\muezzin-service.exe"`, `DISPLAY_NAME : muezzin (adhan daemon)` and `SERVICE_START_NAME : LocalSystem`, and the folder listing of that path named `muezzin.exe`, `muezzin-service.exe`, `muezzin-service.xml`, the three service logs and `unins000.exe`. So the **Automatic** clause is read off the machine now rather than inferred from the definition. The read that produced it nearly did not happen: typed as `sc qc muezzin` with no `.exe`, PowerShell resolves `sc` to its `Set-Content` alias, writes a 9-byte file named `qc` containing the word `muezzin` into whatever folder the prompt is sitting in, and prints nothing at all. That is what a row reading "nothing happened" looks like when the command never ran, and it is why every `sc` in this file now carries its `.exe`. |
| C3 | A household from nothing | Install with no profile anywhere: the setup writes a starter to `%ProgramData%\muezzin\muezzin.yaml` (the same first act as the container's entrypoint), the service **stays running**, and the page's "write it" lands in that file. Without that starter the daemon exits on a missing profile and the service just restarts forever | yes — 2026-11-28, walked through on this machine. `%ProgramData%\muezzin\muezzin.yaml` was moved aside under a name the setup does not look for, and none of C5's three places held a `muezzin.yaml`, so the machine really had no profile anywhere. The `r14` setup's own log then said `muezzin: wrote a starter profile at C:\ProgramData\muezzin\muezzin.yaml - the page finishes it, and no later install rewrites it`, and the file it wrote was 3,077 B of placeholder - `latitude: 40.7128`, `preset: isna`. `sc.exe query muezzin` read `4 RUNNING` and read the same 25 s later, so nothing restart-looped on a starter profile, and `http://127.0.0.1:8020/api/state` answered `0.1.6-r14`. What the starter is missing was said out loud rather than left silent: `location is still the starter's placeholder`, `no speakers configured`, `nothing is assigned to play yet` - and then `muezzin 0.1.6-r14 daemon: ... / ISNA (North America) / asr=standard` with `next: maghrib-adhan at 2026-11-28 16:30 EST (32 min)`, so the schedule computed off the placeholder and went on appointment-keeping. Then the uninstall removed everything again and the household profile went back byte for byte: 2,824 B, hash `CA1C95AD669A…`, its old timestamp still on it. Not watched in this pass: the last clause, the page's own "write it" landing in that starter file - the console equivalent, `muezzin where <city> --write`, is covered over in Part B |
| C4 | Page from another device | `http://<this machine>:8020` answers across the LAN — the one thing Part A could not show | |
| C5 | Migration | A `muezzin.yaml` **beside the setup file you ran**, or in `Documents\azan-speaker-app`, or in `Documents\muezzin`, is offered on a page that names the path it found; ticking it **copies** the profile into `%ProgramData%\muezzin\` — the original stays where it was — and copies the `media` folder beside it too. When `%ProgramData%\muezzin\muezzin.yaml` already exists the page is not shown at all, and on a machine that has been installed once before that absence is the pass condition, not a miss | yes — 2026-11-28: installed several times on the household machine, with upgrades run over installed ones, and the profile that was there before each run is still the one in use afterwards. Measured on this machine too: two install/uninstall cycles left `%ProgramData%\muezzin\muezzin.yaml` at 2,824 bytes and hash `CA1C95AD669A`, untouched |
| C6 | Never overwrite | Re-running the setup leaves the existing profile byte-identical (hash it before and after) | yes — 2026-11-28, hashed rather than eyeballed. `%ProgramData%\muezzin\muezzin.yaml` sat at 2,824 B and `CA1C95AD669A…` through install and uninstall cycles, through the from-nothing run recorded under C3, and through the restore that followed it, and its modification timestamp never moved either - it was never rewritten, only read. The setup's log says which half of the row it took on each run: `muezzin: a profile is already there; init left it alone` on a machine that has one, and `muezzin: wrote a starter profile at … - the page finishes it, and no later install rewrites it` on a machine that does not. On the household machine the same shape, from the tester: install after install and upgrade after upgrade, and the profile in use afterwards was the one that was there before |
| C7 | `devices` as a service | Needs a **running** install: after an uninstall there is no `muezzin` service to look for, and that is C11's business, not this row's. Compare the two halves in the same minute on the same machine — the console half is `muezzin devices` typed by you (B1), the service half is the panel's speaker scan while the service owns the daemon, and what it saw or failed with lands in `muezzin-service.err.log` beside the exe. If the console finds speakers and the service finds none, that is the LocalSystem question: retry with the service-account page filled in and record which of the two worked | |
| C8 | Firewall | `netsh advfirewall firewall show rule name="muezzin panel"` and `...media` exist, pointing at the installed exe, `Profile=Any` and `RemoteAddress=LocalSubnet`. Not `Profile=Private`: measured on a household machine, both real adapters were filed **Public**, and a Private-only rule left the speakers stranded while a browser on the same machine still reached :8020 over loopback | yes — 2026-11-28, both rules printed off the machine a double-click had just installed onto. `netsh advfirewall firewall show rule name="muezzin panel"` and `name="muezzin media"` each came back with **one** rule, `Enabled: Yes`, `Direction: In`, `Profiles: Domain,Private,Public` - which is what `profile=any` looks like once printed, and is the answer to the `Profile=Private` trap this row exists for - and `RemoteIP: LocalSubnet`. The target is the installed exe, and only the `verbose` form prints it: `netsh advfirewall firewall show rule name="muezzin panel" verbose` gives `Program: C:\Program Files\muezzin\muezzin.exe`. Worth knowing for the next person reading this row: `show rule name=` on its own never prints the `Program:` line, so the path half of the row looks unverifiable unless you add `verbose` |
| C9 | Reboot | The machine comes back, the service comes up by itself, the next event fires unattended, and the daemon's own log in the install folder shows it — `muezzin-service.err.log`, and **not** `muezzin-service.out.log`, which was measured holding nought bytes on a frozen build however long the service ran. Read the lines rather than the size: measured on 2026-11-28, a running service's `err.log` listed as 0 B in a folder listing while reading that same path returned six lines, so a size of nought bytes settles nothing on its own | |
| C10 | Upgrade | Run a newer setup over an installed one: old service stopped and unregistered, files replaced, service registered and started, no "file in use" fight, `%ProgramData%` untouched. The setup's log has all three lines — `muezzin: asked the existing service to stop`, `muezzin: unregistered the existing service`, and `muezzin: upgrade: nothing named muezzin was holding C:\Program Files\muezzin` (or `ended N process(es) …`, which means the sweep had to end something the stop did not). `Get-Process muezzin* -ErrorAction SilentlyContinue` afterwards is empty. And `netsh advfirewall firewall show rule name="muezzin panel"` prints **one** rule, not two — the setup deletes both names before adding them | not a pass yet, part of it on your account. Upgrades were run over installed ones on the household machine, several times, and each time the program came out the other side running and `%ProgramData%` came out unchanged - which is the outcome the row is about. What has not been read is the trail that proves it happened the way the row asks: the three setup-log lines naming the stop, the unregistration and the sweep, `Get-Process muezzin*` empty afterwards, and `netsh advfirewall firewall show rule name="muezzin panel"` printing one rule rather than two. Those need one upgrade run whose log is kept |
| C11 | Uninstall | Service gone and both firewall rules gone; `%ProgramData%\muezzin` still there — **every folder in it**, `out` and `media` included, which they were not: an empty `out` used to be taken back along with the program — and with the message saying so. The uninstall also has to come back clean rather than part-way: `unins000.exe /VERYSILENT /LOG="<file>"` exits 0 and its log names no internal error (on 2026-11-28 the built uninstaller stopped at 56% with `internal error: cannot call WizardSilent function during uninstall`, because the closing message was asking the uninstall wizard a question a wizard cannot answer on the way out). And `%ProgramFiles%\muezzin` is **gone**, not half-emptied: `Test-Path "$env:ProgramFiles\muezzin"` is `False`, and `Get-Process muezzin*` names nobody. The setup's log ends its uninstall section with `muezzin: uninstall: nothing named muezzin was holding …` or `ended N process(es) …`, and after that a line about the service's own logs — `muezzin: uninstall: deleted N log file(s) the service had been writing in C:\Program Files\muezzin, needing M wait(s) of 750 ms`. Those logs and not the service are what kept the folder alive the first time this was uninstalled on a real machine: the exes went, and `muezzin-service.err.log`, `.out.log` and `.wrapper.log` stayed behind still open by the wrapper on its way out. If the line instead reads `1 of 4 log file(s) … would not delete in 9 tries`, something had a log open when the uninstall ran; the closing message says the same thing, and a restart plus deleting that folder by hand finishes it — file the log either way. A third closing message is worth knowing about because it is the one that means nothing went wrong: `muezzin is removed, but C:\Program Files\muezzin is still there because it is not empty: <up to three names>. None of that is muezzin, and none of it is your profile …` — that is the installer keeping a folder that holds something you put there, and naming it rather than leaving you to wonder. One more thing to look for rather than fix: uninstall from a script (`unins000.exe /VERYSILENT`) and the closing words appear **in the log only**, which is deliberate — a message box nobody is looking at never gets answered, and the uninstaller then never exits | yes — measured twice on 2026-11-28, on a real household machine: `%ProgramData%\muezzin` there holds the profile, the recording and the tile cache the house actually uses. Both passes: `unins000.exe /VERYSILENT /LOG="<file>"` exited 0 and its log named no internal error - the `internal error: cannot call WizardSilent function during uninstall` stop at 56% is gone. `Test-Path "$env:ProgramFiles\muezzin"` was `False`, not half-emptied; `sc.exe query muezzin` answered 1060; `Get-Process muezzin*` named nobody; the Installed apps entry was gone; both firewall rules were gone. And `%ProgramData%\muezzin` came through with **every folder in it** - `media`, `out` and `muezzin-tiles` - which is the thing that used to fail: an empty `out` was taken back with the program until the `[Dirs]` entries carried `uninsneveruninstall`. The log named its own work in order: `muezzin: uninstall: ended 3 process(es) named muezzin that were holding C:\Program Files\muezzin`, then `muezzin: uninstall: deleted 3 log file(s) the service had been writing in C:\Program Files\muezzin, needing 0 wait(s) of 750 ms`, then the closing line `muezzin: muezzin is removed. Your profile, recordings and logs are still in C:\ProgramData\muezzin - deleting them is yours to decide.` Not seen on any machine yet: the `1 of 4 log file(s) … would not delete in 9 tries` branch, and the "kept because you put something in it" branch of that closing message - both were tested against sliced throwaway setups rather than a real install, and both are the right shape when they appear |
| C12 | Service account | Install with a name typed on the account page: `sc.exe qc muezzin` shows that account as the LogOn and the service starts. Then run a newer setup over it with both fields empty: `sc.exe qc muezzin` **still** shows that account — the `<serviceaccount>` block is carried across the upgrade rather than falling back to LocalSystem | not a pass. The only half measured so far is the half that means nobody typed anything: with the account page left alone the setup's log said `muezzin: the service will run as the Windows default (LocalSystem)` and the service started and ran. No install has yet been made with a name typed on that page, so `sc.exe qc muezzin` has never shown a chosen account as the LogOn, and the carry-across-the-upgrade behaviour - the other half of the row, and the whole reason the carry-over code exists - has never been exercised on any machine. The log lines that would show it working are there to be found on such a run: `the service in this folder runs as a named account; carrying it over`, or `the service keeps the account the previous install chose` |
| C13 | Restart on crash | With the service running, `taskkill /F` the `muezzin.exe` process: the service comes back by itself within about ten seconds (`sc.exe query muezzin` twice, a minute apart). This is what the `<onfailure>` lines in the service definition are for | |
| C14 | A speaker a person actually set up | From the page only: location, **look again**, **use** a Cast speaker, upload a recording, give one prayer that recording or **random**, then press **test** on that speaker's row. Sound comes out of the speaker. If it does not, the daemon's log now says which URL it was handed — that address has to be on the speakers' network, and :8010 has to be open to them (row C8) | |
| C15 | A machine attached to something else too | On a machine with a mesh VPN (Tailscale, ZeroTier) or a WSL / vEthernet adapter: with a speaker playing, the log line for a silent speaker names an address on the speakers' own network and not the VPN's (`100.64.x`). This is the failure the row exists for — discovery fine, levels fine, app launched, house silent, because the adapter that owns the default route was asked which address to publish | |

| C16 | A daemon nobody can ask politely | The failure this row exists for. With the service running, `sc.exe stop muezzin`, then `Get-Process muezzin*`: if a daemon is still there after the service said it stopped — seventeen minutes later on the first machine this shipped to — run the uninstaller straight away. It ends the orphan (`muezzin: uninstall: ended 1 process(es) named muezzin that were holding C:\Program Files\muezzin`), deletes the whole folder, and closes with the plain message. If the stop does release the process on your machine, stage it by hand: `taskkill /F /IM muezzin-service.exe` leaves the daemon running with nothing left that can stop it, which is the state a half-finished uninstall leaves behind. Either way, `%ProgramFiles%\muezzin` is gone afterwards and running the setup again copies without a "file in use" complaint — on that first machine the leftovers were two exes with no service, no uninstaller and no way to remove them, and the new setup could not start | not a pass, though the sweep inside it is measured. On two uninstalls on 2026-11-28 that part ran and said so - `muezzin: uninstall: ended 3 process(es) named muezzin that were holding C:\Program Files\muezzin` - and `%ProgramFiles%\muezzin` was gone afterwards both times. What has not been seen on this build is the failure itself: nobody has run `sc.exe stop muezzin` and then found a daemon still alive, nor staged one by killing `muezzin-service.exe` by hand, so whether the forced-kill stop line (`taskkill /PID {PID} /T /F`) now releases the daemon at all is still untested. That is the same untested mechanism C13 asks about from the other side |

| C17 | A stop button that stays put | Press **test** on a speaker's row and, while the recording is still coming out, move that group's level slider or press **same as the group** under it: the row's **stop** button is still on that row afterwards, and still there after a reload of the page. Forty seconds in, press it — the speaker goes quiet and the page says `asked <name> to stop`. The other half of this row is the half that was unreliable rather than missing: press **stop** about a second after **test**, before any sound has started, and the page still says `asked <name> to stop`, and nothing begins playing a moment later. That ask used to be thrown away while the connection to the speaker was still being made, which is why the button seemed to work only once a file had already begun | |
| C18 | The page says which build it is | Look at the foot of the panel: on a candidate build it names the try as well as the release — `muezzin 0.1.6-r8 · MIT ·`, not `muezzin 0.1.6 · MIT ·`. `muezzin --version` says the same number, and so does the line in `muezzin-service.err.log` beside the exe that opens `muezzin 0.1.6-r14 daemon: Location(...) / <preset> / asr=standard` — a few lines in, after the media server and the page say where they are. Read it there and not in `muezzin-service.out.log`: measured, the `out` file stays at nought bytes however long a frozen build runs. And that number is the one in the name of the setup file that was run. This row exists because it is the one question a report about a machine nobody can walk over to is able to answer: before it, the bottom line said `0.1.6` about the fourth try and the seventh try alike, and the only thing that told them apart was the name of a setup file that machine may not still be holding. | yes — 2026-11-28, `r14`. On a real install: the service's `err.log` opened `muezzin 0.1.6-r14 daemon: ...`, `/api/state` answered `0.1.6-r14`, and Installed apps read `muezzin version 0.1.6-r14`. From that build's own exe, `muezzin --version` answered `muezzin 0.1.6-r14`, and the page's bottom line is built from the version `/api/state` reports (`muezzin ${st.version} · MIT ·`), so the foot, the command and the log agree. The file that was run was `muezzin-0.1.6-r14-setup.exe`, so the number in the name matches too. `muezzin-service.out.log` beside the exe stayed at nought bytes, which the row no longer points at |

If the page never answers, two files say why: the setup's own log — written by
itself into `%TEMP%\Setup Log*.txt`, since the installer asks for it; pass
`/LOG=setup.log` if you want it somewhere you chose — where
every line the wizard wrote begins `muezzin:`, and
`%ProgramFiles%\muezzin\muezzin-service.wrapper.log` from the wrapper.
`muezzin-service.exe status` and `sc.exe query muezzin` are the two commands
worth typing, and the setup's log names both.

Write that second command **with the `.exe`**. In PowerShell `sc` on its own is
an alias for `Set-Content`, so `sc qc muezzin` asks nothing about the service:
it writes a file called `qc` containing the word `muezzin` into whatever folder
the prompt was sitting in, and prints nothing — which reads exactly like the
service is missing when the command never ran. Measured on 2026-11-28: that
typing left a 9-byte `qc` in the home folder while the service named by it was
running. `sc.exe qc`, `sc.exe query`, `sc.exe stop` are the forms that work, or
`Get-Service muezzin | Format-List Name,Status,StartType` if you would rather
stay inside PowerShell's own verbs.

C7 and C10 are the two rows this branch cannot answer on its own: one is a fact
about your LAN, the other is a fact about upgrading something you already
trust. C3 is the row that a fresh install either passes or wastes your evening
on. C14 and C15 are the two that only a real speaker on a real network can
answer, and they are the rows that failed first, on the author's own machine,
with the whole install otherwise green. C16 is the row that a leftover file
answers for you: if `muezzin.exe` is sitting in `%ProgramFiles%\muezzin` after an
uninstall, that row has failed, and its log line is the thing to paste into a bug
report. C17 is the one row with no log line to read at all: it is about the page and
the speaker at once, and what it failed at was leaving a house with sound coming out
of it and nothing on the page to ask for quiet.

## Filing results

For each failure: the image tag or commit, the row number, what the row said,
what you saw, and the log lines (`docker logs muezzin-uat`, or the daemon's
stdout). One issue per row unless rows share a cause.
