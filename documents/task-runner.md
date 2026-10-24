# The task runner: doing what is asked, without being told every step

*Branch `task-runner`, from `sources-and-fixes` (PR #49), 2026-10-24. The owner's request: "if I
want to search for claude ai I need to say every single step (type claude ai and search, click
first link) ... as the best AI personal assistant, how should vesper behave? Build all the
layers, completely." Every design decision was delegated to the session; each is recorded here.
This file is both the record and the running handover.*

## 0. The idea, in one line

**Find the destination first; drive the interface only when there is no direct way.** Most
"do X in the browser or an app" requests have a destination that can be reached directly (an
address, a settings page, an app's own link, one Windows API). Clicking is the last resort, done
by reading the screen's structure (never pixels: tier 4 stays banned), one checked step at a
time, and anything that sends, posts, pays, deletes or installs always asks first.

Four layers, built in order:

1. **Direct routes** (stage 1, built): sites by name, a site's own search, the first result
   opened directly, Windows settings pages, an app's own search, and the system's switches.
2. **The browser bridge** (stage 2): a vesper extension for Chrome, Edge and Comet that gives
   vesper the page's structure (links, buttons, fields by name) and acts on an element by its
   number, through Chrome's native messaging (no debugging port, no screenshots).
3. **The task loop** (stage 3): look, decide one step, act, check; budgets, risk gates,
   hand-overs, progress, traces; the browser through the bridge, desktop apps through UI
   Automation.
4. **Routines** (stage 4): a successful task kept as a routine that replays without a model,
   checked step by step, falling back to the loop when a screen changed; "watch me" recording in
   the browser; the owner approves every routine.

## 1. The owner's three decisions (delegated, 2026-10-24)

1. **"search for X" opens the results in the default browser** (Google). A question ("what is
   X") is still answered by a model, from the trusted sources. "search the web for X" and
   "google X" stay `web.search` (results listed in vesper), unchanged.
2. **Bookmarks are read**, on this machine only: the names and addresses in Chrome's, Edge's,
   Comet's and Brave's `Bookmarks` files, every profile; never the history; never sent anywhere;
   the address is shown by the gate before anything opens. `vesper sites bookmarks off` stops it
   (settings in `data/sites/settings.json`).
3. **The browser extension is built and its native host registered** for Chrome, Edge and Comet
   (stage 2). Loading an unpacked extension is a click Chrome reserves for the owner.

## 2. Stage 1: direct routes (built)

| You say | What happens | Capability |
|---|---|---|
| "go to github", "visit amazon", "open the claude website" | the site's official address opens | `browser.open_url` 1.1.0 |
| "open my github notifications", "youtube watch later" | a named page of the site | `browser.open_url` 1.1.0 |
| "open notion" (not installed), "open youtube" (a web-app shortcut) | the site | `browser.open_url` 1.1.0 |
| "open spotify", "open discord" (installed) | the application | `app.open` (unchanged) |
| "search for claude ai" | Google's results in the browser | `browser.search` 1.1.0 |
| "search amazon for a kettle", "look up asyncio on stack overflow" | the site's own search | `browser.search` 1.1.0 |
| "search claude ai and open the first link" | the web search's first result, opened directly | `browser.open_result` |
| "open bluetooth settings", "take me to windows update" | the Settings page | `settings.open` |
| "search spotify for lofi", "play lofi on spotify" | Spotify's own search | `app.search` |
| "turn on bluetooth", "set the volume to 30%", "dim the screen", "next song", "switch to dark mode" | Windows' own switch, read before and after | `system.control` |

**Where an address comes from** (`core/sites.py`): the words; a catalogue of 119 official sites
reviewed by hand, with their own search addresses and named pages; or the owner's bookmarks. A
name must be the whole object, matched exactly after folding case and punctuation; two
addresses for one name are a question. An installed application by that name is `app.open`'s
unless the words say a site or a browser ("open spotify" vs "open the spotify website"); "go
to", "visit", "take me to" only ever mean a site; a browser's web-app shortcut ("Chrome Apps",
`chrome_proxy.exe`) is the site itself.

**`vesper sites`** lists the catalogue (each site's address, named pages, and whether vesper
opens its own search); `vesper sites find WORDS` says where "go to WORDS" leads and from where
(the list or a bookmark), or that two addresses share the name; `vesper sites bookmarks on|off`
is the owner's switch.

**Searches that stay where they were**: GitHub (`gh.search_repos`), Hugging Face (`hf.search`),
arXiv (`arxiv.search`), Wikipedia (`reference.lookup`), Gmail (`gmail.search`), the owner's
files, and "search the web" (`web.search`) keep their own capabilities unless the words name a
browser.

**The system's switches** (`capabilities/actions/system.py`), each one Windows API: Bluetooth
and Wi-Fi through `Windows.Devices.Radios` (a fixed PowerShell script, the choice in an
environment variable), the volume through Core Audio (`comtypes`, `coreaudio.py`), brightness
through WMI, media keys, dark/light mode through the theme's registry values (announced with
`WM_SETTINGCHANGE`). The plan reads the current state ("turn Bluetooth on (off now)"; one
already so is said, not done); the state is read back once applied (`setting_took_effect`).
APP_STATE, CONFIRM, not journalled: the gate's line says how to put it back (operation `set`,
added to `confirm.IN_APP_OPERATIONS`).

**Measured (AC, 2026-10-24)**:
- reading the real state: Bluetooth 634 ms, Wi-Fi 419 ms, volume 103 ms, brightness 506 ms,
  theme under 1 ms;
- each write path exercised with its own current value (nothing changed): volume 59 ms,
  brightness 715 ms, theme 1,306 ms (Windows' announcement), Bluetooth 387 ms;
- name resolution 0.01-0.24 ms; bookmarks (5 files, 72 names) 101 ms the first time in a
  process, about 1 ms after;
- the handlers themselves, planned and applied as the executor does (battery, n=40; the
  window's opening and the browser's launch stubbed so nothing appeared on the owner's screen,
  the web search a recorded listing): `settings.open` p50 0.02 / p95 0.02 ms, `app.search`
  0.50 / 0.69 ms (one registry read), `browser.open_result` 0.46 / 0.75 ms on top of the web
  search itself (`web.search` measured live: p50 2,143 ms, slowest of 10 3,409 ms);
- golden v57 (recorded in `golden.jsonl`): 688 entries, routing 94.9%, recall@1 95.5%, false
  dispatch 0.0%, 0 wrong (tsk-01..15,
  neg-310..313; `neg-253` "switch to dark mode" flipped to `system.control`, its project
  boundary kept by `neg-310`);
- replay of the owner's last 30 days with and without stage 1: 9 of 617 decisions change, all
  from nothing to something (6 to `browser.search`, 2 to `browser.open_url`, 3 to a question).

**Found on the way**: a test wrote the owner's `data/sites/settings.json` (the conftest guard
`never_the_owners_sites_or_bookmarks` now keeps every test off the owner's switch and real
bookmarks; the file, written by the test minutes earlier, was sent to the Recycle Bin).
Known gaps: "open outlook" with Outlook installed reaches the wish list (`app.open` scores 0.732
for an arbitrary installed app's name, under its threshold; unchanged by this work).

## 3. Stage 2: the browser bridge

*(being built)*

## 4. Stage 3: the task loop

*(to build)*

## 5. Stage 4: routines

*(to build)*
