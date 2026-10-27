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
2. **The browser bridge** (stage 2, built): a vesper extension for Chrome, Edge and Comet that gives
   vesper the page's structure (links, buttons, fields by name) and acts on an element by its
   number, through Chrome's native messaging (no debugging port, no screenshots).
3. **The task loop** (stage 3, built): look, decide one step, act, check; budgets, risk gates,
   hand-overs, progress, traces; the browser through the bridge, desktop apps through UI
   Automation.
4. **Routines** (stage 4, built): a successful task kept as a routine that replays without a model,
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

**Why an extension, not a debugging port or screenshots**: an extension reads the page's own
structure (roles and names, as the screen route reads UI Automation), runs only where it is
loaded, and needs no browser started with `--remote-debugging-port` (which would expose every
tab to any local process). Pixels stay banned (tier 4).

**The extension** (`api/browser_extension/`, Manifest V3, id `jeeoaehppbaifdfcmcnodibmaganhohg`,
fixed by the public key in its manifest): permissions `nativeMessaging`, `tabs`, `scripting`,
`storage`; no content script until vesper asks, no network request, no
`externally_connectable` (no web page can message it).

- `background.js` keeps one native port to `com.vesper.bridge` and answers vesper's commands:
  `tabs`, `active`, `snapshot`, `act`, `open` (http(s) only), `back`, `activate`, `record`.
  Pages browsers keep from extensions (`chrome://`, the store) are said to be so.
- `content.js` (version 3) is put into a tab only for a command:
  - `snapshot`: the interactive elements and headings by role and name, numbered, what is on
    screen first; a list's choice and options; a field's `secret` kind (password, one-time
    code, card) and never its value; `challenge` (a "prove you are human" page); the main
    text, up to 4,000 characters; a results page's results, with their real destinations;
  - `act`: click, type (optionally sending the form), select, check, focus, scroll. It never
    types into a password, one-time-code or card field;
  - `record` ("watch me", stage 4): steps as roles and names, never a secret field.

**The native host** (`api/browserhost.py`): the browser starts it for vesper's extension only
(the manifest's `allowed_origins`, and the origin argument checked again). It speaks Chrome's
framing on stdin and stdout and serves vesper's own processes on a named pipe
(`\\.\pipe\vesper-browser-<pid>-<random>`) that opens only for a client holding the bridge key
(`multiprocessing.connection`'s HMAC challenge; 256 bits, in the vault as
`browser_bridge_key`). It lists itself in `data/browser/hosts/<pid>.json` while it runs, and
logs and keeps nothing. **The client** (`core/browserbridge.py`) finds a live host (the browser
whose window is in front first), asks one command, and says what is missing.

**`vesper browser setup | status | remove`**: the key, the launcher
(`data/browser/vesper-browser-host.bat`: `python -I -m vesper.api.browserhost`), the host's
manifest, and per-user registry values for Chrome, Edge, Comet, Brave and Chromium
(`HKCU\Software\<vendor>\NativeMessagingHosts\com.vesper.bridge`; no administrator). `status`
never shows the key; `remove` takes it all back. Loading the unpacked extension is the owner's
one click (`setup` prints the steps).

**Checked live** (headless Chrome through Playwright, 2026-10-24):

- the page script on a fixture page served on 127.0.0.1: every element kind, typing that sends
  the form through its own handler, the password, code and card refusals, a list chosen by its
  words, `check` twice staying checked, and the recorder with real keys and clicks. **Four bugs
  were found and fixed before any commit**: a checkbox inside its label was unnamed and left
  out; a list was named by all its options; `check on` aimed at a label toggled the box off
  again; a checkbox's change was recorded twice (and Enter in a form without a button was not
  recorded at all);
- Bing's live results page: 10 results with their real destinations, decoded from Bing's own
  redirect (`/ck/a`, "a1" + base64url: all six checked against the address Bing shows), not
  read as a challenge; a snapshot of 53 elements took 2 ms (median of 5; slowest 5.7 ms);
- Google and DuckDuckGo answered headless Chrome with their human checks (Google's "unusual
  traffic" page, HTTP 429; DuckDuckGo's duck squares). Both are read as `challenge`, and the
  challenge phrases were checked on 5 real and 3 look-alike texts (0 wrong). **Their result
  readers are not verified live**: the owner's own browser normally gets results.

Tests (`tests/test_browser_bridge.py`, 18): the framing, the relay, the host end to end over a
real named pipe with the key's challenge, a process without the key refused, the client,
setup/status/remove, the extension's id from its key, and its permissions pinned. Two safety
lines were mutated by hand to see the tests fail (the origin check, the allowed origin).

### One step on the page: `browser.act`

| You say | What happens |
|---|---|
| "open the second result", "open result 4 in a new tab" | that result of the search page in front, by its real address (the engine's tracking redirect skipped) |
| "switch to the gmail tab", "the inbox tab in chrome" | that tab, found by its title or its site |
| "click the pricing link", "click accept all on this site", "press subscribe on youtube" | that element, by its name on the page |
| "type usb hub into the search box on amazon (and search)" | those words into that field, sent when said |
| "scroll to the bottom of the page", "go back a page" | the page in its own tab |

- **The words, by rules** (`core/pagewords.py`, the `page_step_in_request` needs source): a
  step is read only when the words put it on a web page. A result by its place needs nothing
  more; a tab must name a site vesper knows or say the browser ("go to the insert tab" is
  Word's ribbon); clicks, typing, scrolling and going back need "on the page/site", a browser,
  a site vesper knows, or "the X link". A bare "click sign in" or "scroll down" stays the app in
  front's: the words cannot say which application is meant, and vesper never guesses the
  browser.
- **The page the person was on**: the most recently used web tab (`lastAccessed`), never
  vesper's own page, where the request may be typed.
- **The plan** reads the page through the bridge and names the exact element, address or tab
  at the gate ("open the 2nd result, 'Sign in - Claude' (https://claude.ai/), from 'claude ai -
  Search' in Chrome"). Two different elements that fit are a question; the same one twice (a
  header's and a footer's "Pricing") is one. It refuses a password, one-time-code or card field
  ("that is yours to fill in"), a "prove you are human" page, and a result pointing at this
  computer or the local network. Typed words pass the egress gate at NORMAL: a page's scripts
  can send them as they are typed.
- **Apply** acts only when the same element is still there with the same name ("the page
  changed since you said yes, so nothing was pressed"); a result opens only from the same
  results page. The tab is read back (`page_step_took_effect`).
- **Never auto-post**: a Post/Send/Buy/Subscribe-like button, or Enter in a field that is not a
  search, is IRREVERSIBLE through the same rule as `ui.act` (`ui.publishing`): always asked,
  never by voice, never by `--yes`.
- **`ui.click` and `ui.type_text` 1.1.0** step aside for a step said to be on a web page (their
  needs readers and pressing/typing triggers), so the page is acted on through its own structure
  rather than UI Automation. Their look-alikes stay theirs ("click save on the dialog", "type
  hello into the box on the left": golden pga-12/13).
- **Found by the tests**: `Bridge.ask`'s own parameter was called `command`, which is also the
  `act` command's argument, so every click and every typing through the real bridge would have
  raised a TypeError (now positional only; a regression test). The page's address is read from
  the page itself once read, not from the tab list.
- **Measured** (the eval line recorded on AC): golden v58: 705 entries, routing 95.0%, recall@1 95.6%, false dispatch
  0.0%, 0 wrong (pga-01..13, neg-314..317). Replay of the owner's last 30 days against stage 1:
  2 of 617 decisions change. One request read as a result by its place moves from `ui.click`
  to `browser.act` (intended). One request, an 11-word two-step instruction joined by "and",
  moves from a question to the person to the wish list: its similarity to `ui.click` came from
  the example "tap the search box in chrome", which now belongs to `browser.act`. Neither
  capability does a two-step task, which is stage 3's. Not measured end to end: it needs the
  extension loaded in the owner's browser. The page script reads a live results page in 2 ms.

## 4. Stage 3: the task loop (`browser.task`)

"go to amazon, search for wireless earbuds and open the top rated one", "on reddit, search for
mechanical keyboards and sort by top", "open youtube and search for lofi beats then play the
first video": several steps, said once.

- **The words, by rules** (`core/webtaskwords.py`, the `browser_task_in_request` needs source):
  a site vesper knows by name, or the browser, and at least two steps (an action verb, then a
  connector and another); never a question, a reminder or an email; never what a one-step
  capability already reads (a site opened, a site's search, the first result, a step on the
  page). A site that is also an application installed here ("open spotify and play lofi" with
  Spotify installed) is the app's, as for one step. `browser.open_url` 1.2.0 and `browser.search`
  step aside for a task of several steps, so it is never cut to its first step.
- **A browser opened first is not a step** (`parameters.courteous`, before every reader and
  trigger): "open chrome and search for X" is "search for X in chrome", "open the browser and
  go to github" is "go to github". Before, none of the readers took these (golden btk-07/08).
- **The voice keeps it whole**: `core/multitask.split` (the voice, tray and page conversations)
  no longer splits a browser task into separate requests, which lost the site ("search for a usb
  hub" without "on amazon").
- **Confirmed once** at the gate: the task, the browser, the limits, and what it will never do.
- **The loop** (`core/taskloop.py`, prompt `task-1`): read the page (the most recently used web
  tab, never vesper's own page; with no page open, the first step opens a site in a new tab),
  ask a model for **one** step, take it, read the page again. The vocabulary: click an element by
  its number, type the person's own words into a field (copied exactly: the extractor's
  grounding rule), choose a shown option, open a result by its number, open a site the task names
  or an address it writes, scroll, go back, done, ask the person. Anything else, a number not on
  the page, or words the person did not say is sent back to the model once (a verified call).
  Budgets: 15 steps, 90 seconds.
- **Never what cannot be taken back**: a Post/Send/Buy/Subscribe-like control, or Enter in a field
  that is not a search (`ui.publishing`), a password, code or card field, and a "prove you are
  human" page each stop the task and hand that step to the person, who does it themselves or
  asks for it alone (`browser.act`: the gate always asks).
- **Privacy**: what the model reads (the page's address, title, elements, results and 600
  characters of text) passes the egress gate at NORMAL inside every call: a page showing
  personal information is not sent, and the task stops and says so. A step planned by the local
  model is never taken.
- **Traced like any model capability**: the executor gives an ACTION that declares
  `uses_models` the session's model runtime (governor, gate, breaker); its planning calls come
  back as one record, so the request's row carries their tokens and cost and each provider
  attempt is a child row, beside the action's own attempt row.
- **Measured**: golden v59 (recorded on AC): 714 entries, routing 95.1%, recall@1 95.7%, false
  dispatch 0.0%, 0 wrong (btk-01..08, neg-318). Replay of the owner's last 30 days against stage
  2: 0 of 617 decisions change. Tests (`tests/test_task_loop.py`, 43): the words, every step of
  the vocabulary and every refusal, the loop with a stand-in browser and planner (done, a hand-
  over, a human check, a question, both budgets, no usable step), the handler, the voice
  splitter. The never-press rule and the own-words rule were mutated by hand: the tests caught
  both. **Not run live**: it needs the extension in the owner's browser and spends free-tier
  calls on the owner's own pages.
- **Known gaps**: the steps are shown when the task ends, not one by one as they happen; a task
  in a desktop application still goes through the screen route, which plans all its steps from
  one look.

### W02 continuation: browser proposal guard

`browser.task` / `routine.run` 1.2.0 revalidate model-loop proposals at the execution boundary,
protect observed page/history objects from planner modification, refuse expired steps, and
record content-free `authority` decisions. An address to open must be one the person wrote,
read as `parameters._urls_in` reads every written address (the sentence's punctuation is not
the address's; `www.` gains https; only a site root's slash is folded), and identifiers and
`enter` must be real integers and booleans: substring and truthiness admission are gone.
Routine repair retains the loop's decisions. The detailed implementation and verification are
recorded in [task-authority.md](task-authority.md). The prompt remains `task-1`; W01 goal
checks remain.

**Live element binding (2026-10-27, W02).** Every step on an element now carries what vesper saw
of it: its role, its name and a link's address (`browserbridge.expectation`). The page script
(`content.js` version 4, extension 1.1.0) refuses an element that changed since, in the same
moment as it would act. `browser.act` is 1.1.0, and `browser.task` and `routine.run` are 1.3.0.
**After pulling, the owner reloads the unpacked extension once** (chrome://extensions, then the
reload button on vesper's card); until then the old page script ignores the expectation.

## 5. Stage 4: routines (`routine.run`, `vesper routines`)

A task done once, done again without a model: "run my usb hub search routine".

- **Where a routine comes from**:
  - a finished `browser.task` of two steps or more is kept as one, **pending**, and the result
    says so (`routine_id`, the command that approves it);
  - or "watch me": `vesper routines record NAME`, then the owner does the steps in the browser
    and `vesper routines stop`. The extension notes clicks, typing, choices and a form sent with
    Enter as roles and names, never a password, code or card field.
- **What is kept** (`memory/routines.py`, `data/routines/routines.sqlite`, encrypted with the
  trace store's key when that store is): the name, the task's own words, and each step as it can
  be replayed (an element by its role and name, the words typed, a result's place, an address
  opened). Nothing else from the page. `vesper forget` and `purge` of the request that made one
  remove it (`safety/derived.py`). At most 100 routines and 30 steps each.
- **Only the owner approves one, typed** (`vesper routines approve N`); a pending routine never
  runs. `vesper routines`, `show N` and `remove N` list, show and forget them.
- **The replay** (`capabilities/actions/routines.py`, `routine.run`, APP_STATE, CONFIRM every
  run): each step is found on the page as it is now by its role and name, never by its number
  from another day; a result by its place on today's results page. A step that cannot be taken
  back, or a "prove you are human" page, stops it, as in the task loop.
- **A page that changed** stops the replay at that step, unless the routine came from a task
  and a model may carry on. The task loop then works out the rest from the routine's own words,
  and the result says the page had changed at step N.
- **The words, by rules** (`core/routinewords.py`): a verb that runs, "my" or "the", the name,
  and "routine", as the whole request. "help me plan a morning routine" and "what is a good
  evening routine" run nothing (golden neg-319/320).
- **Not built**: a routine never runs unasked. There is no schedule, no trigger and no
  promotion to AUTO: a routine is an ACTION on the owner's own browser, and promoting one is
  the owner's decision, as for every capability.
- **Measured**: golden v60 (recorded on battery): 718 entries, routing 95.1%, recall@1 95.7%, false
  dispatch 0.0%, 0 wrong (rtn-01/02, neg-319/320). Replay of the owner's last 30 days against
  stage 3: 0 of 617 decisions change. Tests (`tests/test_routines.py`, 17): the store, forget's
  reach, the words, "watch me", the replay (as kept, on today's result, a pending or unknown
  routine refused, a changed page stopped or carried on by the loop, a Post button never
  pressed), and the command.

## 6. The whole runner, for the owner

One step is the owner's: load the extension once in each browser (chrome://extensions, then
Developer mode, then Load unpacked, choosing `src\vesper\api\browser_extension`). `vesper browser
status` then shows the browser as connected.

Not yet tried end to end on the owner's own browser (it needs the extension loaded): the
bridge's commands through Chrome's native messaging, `browser.act`, `browser.task` and
`routine.run`. Each is covered by tests with stand-ins, and the page script was checked live in
headless Chrome.

## 7. The owner's first try (2026-10-25)

"open amazon and search for iq phone" was routed to `browser.task` and confirmed, then refused:
"browser.task plans its steps with a model, and no model runtime is open". Two findings:

- **The bug**: the session's executor holds no model runtime; the request path handed one to a
  MODEL or a COMPOSITE, never to an ACTION, and `browser.task` and `routine.run` are the first
  ACTIONs that plan with a model. The stand-in tests called the handler directly and never took
  that path. Now `run_request` hands an ACTION the request's own runtime (`_model_runtime`: a
  constructor only, no network, no secret read; None without a model, and the refusal stands).
  A test drives the whole request path with only the browser and the providers stood in: it
  fails without the fix with the owner's exact words and passes with it. Fixed by the session
  vesper-6a, verified and committed here.
- **The words**: opening a site, then searching it, with nothing after, is one step, the site's
  own search: "open amazon and search for iq phone" now opens `amazon.in/s?k=iq+phone` at once,
  with no model and no extension (`browserwords.opened_then_searched`, `browser.search` 1.2.0).
  The same for Spotify and the Microsoft Store through their own links (`app.search` 1.1.0). A
  step after the search ("... and open the cheapest one", "... then sort by price") stays
  `browser.task`'s, with a new trigger for `search <site> for X and <step>`.
- **Measured**: golden v61 (recorded on battery): 722 entries, routing 95.2%, false dispatch
  0.0%, 0 wrong (btk-09..12). Replay of the owner's last 30 days: 3 of 620 decisions change
  against stage 4, all from `browser.task` to `browser.search`: the owner's own tries. Full
  suite: 5,679 passed, 1 failed: `test_classification_fits_the_stage_4_budget` (the gate's
  median 15.1 ms against 10 ms), a timing test that `main`'s own code fails the same way on this
  machine on battery (14.3-17.7 ms against the branch's 14.2-20.0 ms, timed alternately), and
  that passed in the earlier full run; the gate's code is unchanged here, and the test was not
  loosened.
