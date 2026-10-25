# Every app on this machine, and apps versus the web

*Branch `apps-and-web`, stacked on `task-runner` (PR #51), 2026-10-25. The owner's second round of
tries, and their request: "vesper need to access (like opening, doing operations) on all the
applications that present in this machine and also (if any new applications comes in) it should
automatically need to access it also (without again add them). also vesper need to clearly
differentiate the applications on machine and web search, web apps and web related things."
Every design decision was delegated to the session; each is recorded here.*

## 1. What failed, and why (found first)

| The owner said | What happened | Why |
|---|---|---|
| "open camera" | `app.open`: "camera is not installed on this machine" | vesper's catalogue read App Paths and the Start Menu's `.lnk` shortcuts only. Camera is a Store app, in neither. Start's own list (`shell:AppsFolder`) held 228 entries; 95 of their names were missing from vesper's 167 (Camera, Calculator, Settings, Photos, the Store, Clock, Paint, File Explorer, Control Panel). And even a known app was decided by meaning only: "open camera" 0.676, "open calculator" 0.716, "open whatsapp" 0.723 (under the 0.76 floor: a model's reading), "open file explorer" 0.792 and "open microsoft store" 0.778 (a question). |
| "open arxiv and search for paper called attention is all you need" | `browser.task`, then "BridgeError: The extensions gallery cannot be scripted." | Two causes. `browser.search` refused any request naming arXiv or Hugging Face (an anti-trigger that keeps "search arxiv for X" for vesper's own `arxiv.search`), and the open-then-search reader set aside any site with its own tool, so the one-step site search was never offered (the resolver said `multi_step`). Then the task loop first read the page the owner was on, the Chrome Web Store, which Chrome lets no extension script, and that refusal ended the task before its first step. |
| "search on arxiv for paper called attention is all you need" (three times, typed and spoken) | `arxiv.search`: "export.arxiv.org answered 429 Too Many Requests" | Each search's first request got 429, and nothing else in vesper had asked arXiv that day (counted from the traces, no words read). One probe 14 minutes later: 429 after 16 s, no `Retry-After`, from arXiv's Google front end. arXiv was refusing this network, not vesper's pace; about 30 minutes later it answered again. The query also read "paper called attention is all you need": "called" was searched for. |
| "open arxiv" | opened | It worked: the site, in the browser. |

## 2. The decisions (delegated)

1. **Every app Start lists is an app vesper opens.** Start → All apps (`shell:AppsFolder`) is a
   third source, beside App Paths and the Start Menu's shortcuts. A Store app has no executable
   vesper could run alone, so it starts the way Start starts it: the shell's own "open" of
   `shell:AppsFolder\<its id>`. (Checked read-only: Camera's address resolves to a shell item.)
   Never `PATH`, never an id the words made up: only one Start listed. Where a shortcut or App
   Paths also knows an app, its executable wins, so a file can still be opened with it.
2. **A new app is found at once, with nothing to add.** The catalogue keeps the marks it was made
   with: App Paths' and the Store package list's last-write times, and the Start Menu folders'
   times. When they differ, the catalogue is behind and is refreshed now, not five minutes later.
   A name not found while it is behind waits for that refresh, up to 8 s ("open zoom" a minute
   after installing Zoom). The five-minute refresh stays as the backstop.
3. **An installed app opens by rule, never by a model's reading.** `app.open` has a trigger that
   fires when the whole request opens one app installed here, named exactly (`when:
   app_opened_in_request`, a new kind of trigger gate). The regex is only the shape; the reader
   checks the catalogue. The trigger never fires for:
   - a browser's web app ("open youtube" is the site);
   - Windows' Settings (`settings.open` owns it, with its pages);
   - words that only contain an app's name ("open the camera roll folder");
   - a figurative start ("launch an investigation into …").

   The registry's collision check reads a gate with no installed app at all (`apps.curated_only`),
   so whether the registry loads never depends on the machine.
4. **Apps versus the web, one set of rules:**

   | The words | Go to |
   |---|---|
   | an app installed here, named whole ("open camera", "launch whatsapp") | the app (`app.open`), by rule |
   | a site by name or address ("open arxiv", "go to github") | the browser (`browser.open_url`) |
   | a browser's web app ("open youtube", YouTube installed from Chrome) | the site, in the browser |
   | a Store app with a site's name ("open whatsapp", WhatsApp from the Store) | the app |
   | the words say a site or the browser ("open the spotify website", "in chrome") | the site, whatever is installed |
   | "open X and search for Y", X a site | X's own search page in the browser (`browser.search`), also for a site vesper searches itself (arXiv, GitHub, Hugging Face) |
   | "search X for Y", X a site vesper searches itself | vesper's own search, listed in vesper (`arxiv.search`, `gh.search_repos`, `hf.search`) |
   | "search spotify for Y", "open the store and search for Y" | the app's own search (`app.search`) |
   | "search for Y" | Google's results, in the browser |
   | "search the web for Y", "google Y" | `web.search`, listed in vesper |

5. **Inside a Store app.** A Store app's window is a frame owned by `ApplicationFrameHost.exe`.
   vesper now reads the app's own process through the frame (Calculator is `CalculatorApp.exe`;
   checked live, read-only: Settings is `SystemSettings.exe`). It also finds an app's window by its
   exact title ("Calculator", "Untitled - Paint", never "camera - Word", which is a document). So a
   step inside Calculator finds Calculator, and the never-auto-send rule sees the real app.
6. **A page no extension may read never ends a task before it starts.** The task opens the site it
   names in a tab of its own, and the person's page is left as it was. A page reached mid-task that
   cannot be read stops the task and says where. `browser.act` says such a page plainly. The
   extension now knows the extension galleries too (the Chrome Web Store, Edge Add-ons); reload it
   once in `chrome://extensions` to pick that up. Nothing depends on the reload.
7. **When arXiv refuses (429 or 503), its papers are found through OpenAlex.**
   - OpenAlex is already a trusted source, and arXiv is source S4306400194 there.
   - Only arXiv's papers are listed, each at its arXiv address: its page, or arXiv's own DOI for a
     recent paper.
   - The result says where its papers came from.
   - Ranked by relevance, or newest first through OpenAlex's title-and-abstract filter. Sorted by
     date, the plain search matched too loosely: the newest works for the owner's words held none
     of them.
   - arXiv is never asked twice. When OpenAlex fails too, the reason given is arXiv's.
   - "A paper called X" searches for X, in `arxiv.search` and in a site's own search.

## 3. What was built

| Where | What |
|---|---|
| `capabilities/actions/apps.py` | Start's list (`_scan_start_apps`, `_start_apps_from`), `InstalledApp.app_id`/`kind`, catalogue version 3 (a version-2 catalogue is served while it is brought up to date), the change marks (`_marks`), `Catalog.behind`/`settle`, `resolve_application_name` waiting only when behind, `start_address`, `application_start_address`, `listed_in_start`, `curated_only`, a Store app is never handed a file |
| `capabilities/actions/filesystem.py`, `verify/checks/actions.py` | "start Camera" at the gate; the check finds a Start app in Start, not on disk |
| `capabilities/spec.py`, `capabilities/index.py`, `core/parameters.py` | `Trigger.when` and `TRIGGER_GATES`; the collision check reads with no installed app; `app_opened_in_request` (`_app_opened`, `found_by`); "called/named/titled" in the query reader |
| `capabilities/actions/desktop.py` | a Store app's own process through its frame; a window found by its exact title |
| `core/browserwords.py` | `_installed` knows Store apps and web apps by kind; opening a site then searching it is its own search even when vesper searches it too; "a paper called X" searches for X |
| `core/taskloop.py`, `core/browserbridge.py`, `capabilities/actions/pages.py`, `api/browser_extension/background.js` | `unreadable` and `refusal`; the loop starts in a tab of its own; the galleries |
| `capabilities/tools/lookup.py` | the OpenAlex fallback, its egress declared |
| specs | `app.open` 1.4.0 (the gated trigger), `browser.search` 1.3.0 (the anti-trigger spares a site opened first), `arxiv.search` 1.3.0, `browser.task` 1.0.1, `browser.act` 1.0.1, `ui.click` and `ui.type_text` 1.1.1, `ui.act` 1.0.1 |
| golden v62 | `btk-13..15`, `neg-321..322` |

## 4. Measured (2026-10-25)

- **Start's list:** 228 entries in about 2.5 s, all of it the shell building its list (the names
  and ids take about 2 ms). That leaves 195 apps once links, documents and uninstallers are out:
  55 Store, 128 desktop, 12 web apps. Merged with the other two records, the catalogue holds
  233 apps: 172 desktop, 50 Store, 11 web apps.
- **The change marks:** three registry reads and two folder times, at most once a second. Every
  Start Menu subfolder as well would be 52 marks, p50 1.34 ms and p95 2.29 ms on battery, so only
  the top folders are kept.
- **The trigger gate** (AC): "open camera" p50 1.43 ms, p95 1.59 ms; "open arxiv" 0.71 ms; a
  request that is not "open …" 0.21 ms. The stage budget is 10 ms.
- **The owner's words, through the real resolver and this machine's catalogue:**

  | Words | Now |
  |---|---|
  | "open camera", "open calculator", "open file explorer", "open control panel", "open microsoft store", "open whatsapp" | `app.open` by trigger |
  | "open settings" | `settings.open`, unchanged |
  | "open arxiv and search for paper called attention is all you need" | `browser.search` (was `multi_step`) |
  | "search on arxiv for paper called attention is all you need" | `arxiv.search`, for "attention is all you need" |
  | "launch an investigation into the delay" | no capability |
  | "open the camera roll folder" | a question |

- **Golden v62:** 727 entries, routing 95.19% (95.15% before), recall@1 95.78%, false dispatch
  0.0%, route accuracy 94.36%, 0 wrong decisions, no entry newly failing.
- **Replay of the owner's last 30 days:** the same 633 requests, the branch's base code against
  this branch, with the catalogue cached in a scratch file both times. 10 decisions change:
  - 9 move to `app.open`: 8 had found no capability and 1 was a question. Both of today's
    "open camera" are among them.
  - 1 moves from `browser.task` to `browser.search`: the owner's "open arxiv and search …".

  `app.open` always asks before it opens anything.
- **arXiv:** live through its own search, 0.8 s, once it answered again. The OpenAlex path, live:
  relevance 1.6-2.4 s, newest first 2.2 s, with this week's papers named by their DOIs.
- **Full suite:** 5,728 passed, 5 skipped, 0 failed, in 9 min 12 s on AC. The gate's timing test,
  which failed on battery that morning, passed.

## 5. Not done, and why

- **A Store app is never handed a file.** Windows opens a file in a Store app through its file
  associations: open the file itself.
- **No session launched a Store app live.** Launching Camera turns the webcam on. The Start address
  was checked read-only instead, so the owner's own "open camera" is the live test.
- **The golden set names no Store app.** It must route the same on any machine. Store apps are
  covered by hermetic tests, and by the replay of the owner's own requests.
- **A step after "open X" acts on the app in front.** "open calculator and type 12 times 7" is
  split into two steps (voice, the tray, the phone), and nothing yet carries the app the first
  step opened into the second. Each spoken step waits for its "Go ahead", by which time X is
  normally in front: that is how "open excel and select a blank workbook" worked live.
- **"open up the github website and look for vesper" is still a question.** The open-then-search
  shape does not read "open up … website". It is a rare phrasing.
- **`paper.fetch` and `paper.download` still read export.arxiv.org.** When arXiv refuses, they fail
  and say so.
- **Found, not fixed:** `gh.repo_info` failed four times through `vesper mcp serve` (2026-10-24 and
  25, entry point `mcp`; the checks `output_matches_schema` and `record_is_the_one_asked`). These
  were another agent's calls, outside this request.

## 6. For the owner

Restart `vesper ui` (or the tray, or `vesper voice`) to load the new code. Then try "open camera",
"open calculator", "open the microsoft store and search for vlc", "open arxiv and search for a
paper called attention is all you need" and "search arxiv for attention is all you need".
Reloading the extension in `chrome://extensions` is optional: the extension's own words then name
the galleries.
