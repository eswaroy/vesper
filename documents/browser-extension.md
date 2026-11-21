# vesper in the browser, at its fullest (2026-11-21)

Branch `ext-browser-max`, stacked on `sig-s12-capture`. The owner's request: the extension was a
grey button that did nothing ("I want to use it at its maximum"). I recommended seven items; the
owner answered "I am okay with your recommendations ... build all the items", which approves item
7 (browsing memory) on the condition I recommended: **off until typed**.

Every item below is built. Every switch is off until the owner types it, and the page only ever
shows the command to copy.

## What was there before

Before this branch, the extension (1.1.0) was only the bridge for `browser.task` and `browser.act`.
It had no icon, no popup and no click handler, so the toolbar button was grey and did nothing.
Chrome was connected; Edge was registered but not connected.

## What is built

### 1. The button, the popup and the shortcuts (extension 2.0.0)

- **Icons**: drawn from the orb (`api/extension_icons.py`, from `cli/orbart.py`). The icon is
  dimmed while `vesper ui` is not running and lit while it is.
- **The popup** (`popup.html`, `popup.js`; Alt+Shift+K) shows:
  - whether vesper is ready, and if not, why, with Retry;
  - a box to ask vesper, with "attach this page";
  - the page's own shortcut chips (below);
  - a shield warning when there is one;
  - **Watch me** (record a routine on this tab);
  - the shield and memory states, each with its command;
  - the downloads permission;
  - a log of what vesper did on each tab, linked to the receipt.
- **The side panel** (Alt+Shift+V): `panel.html` frames `http://127.0.0.1:PORT/panel` with a
  one-time launch code that the inbox handler `panel` mints. The server serves `/panel` with
  `frame-ancestors chrome-extension://jeeoaehppbaifdfcmcnodibmaganhohg` and no X-Frame-Options.
  `access.refusal` lets a cross-site request through for `/panel` only, and only as an iframe with
  no Origin.
  - The page part `inpanel.js` listens only to the extension parent. It attaches the page or the
    selection as **pasted material**, so W02's provenance rule applies: what the pasted words chose
    asks first.
- **Shortcut chips by page kind** (`rules.js shortcuts`), each phrasing measured in golden
  `bex-12..26`:

  | Page | Chips |
  | --- | --- |
  | arXiv | study notes; save the PDF (the folder is the owner's to finish) |
  | Hugging Face model | will it fit my GPU; its licence; download it (safetensors only) |
  | Hugging Face dataset | about this dataset |
  | GitHub repository | CI; open pull requests; release notes; clone (the folder is the owner's to finish) |
  | Kaggle | GPU quota |
  | Any page | summarize it (local model only); watch it for changes |

  The first measured run found three chips that went wrong:
  - "download arXiv …" went to `paper.fetch`;
  - "tell me about the dataset …" asked to clarify;
  - "summarize this page" matched nothing.

  Their words were changed, and `tests/test_browser_extension.py` now holds every template to its
  golden entry.

### 2. The right-click menu

Selection items: ask about it, explain it, look it up in trusted sources.

Page items:
- ask about this page;
- summarize this page;
- watch this page for changes;
- add "read this" to my tasks (`reminders.create`, "add a task: …");
- send to my vesper inbox (S1's inbox: kept, runs nothing until Run);
- export a table as CSV.

The CSV export uses the optional `downloads` permission, asked inside the click. The CSV is made
in the page. The browser's own Save dialog writes it; vesper never sees it.

### 3. The side panel

As in item 1: vesper's own page, beside the page the owner is reading, through the same front door
(entry point `ui`, the same gate).

### 4. Tabs, through the undo journal

- **`browser.tabs_tidy`** (ACTION, APP_STATE, CONFIRM, reversible):
  - close duplicates (the one in front most recently stays);
  - close a site's tabs: "close all the youtube tabs", "close every github tab". A singular "tab"
    counts only after "every", because "close the excel tab" may mean a sheet's tab;
  - group by site;
  - "tidy", which closes duplicates first, then groups what is left.

  Never a pinned tab, a private window's, vesper's own page or a browser page. At most 60 changes
  at once, closes first; the rest are said to wait for the next tidy.
- **`browser.tabs_save`** (TOOL): the window in front, in its order, kept by name in
  `data/browser/tabsets.sqlite`, encrypted with the trace key.
- **`browser.tabs_open`** (ACTION, CONFIRM, reversible): a saved set opened again, each tab at the
  gate.
- **Undo**: every change is written in the undo journal's remote table (service `browser`) before it
  is made. The table's four operations are reused, as gtasks does: open is `create`, close is
  `cancel`, group is `update`. `vesper undo`:
  - opens a closed tab again;
  - ungroups a group;
  - closes a tab it opened.

  Each only while the browser is connected. A tab that has moved on to another page is left open.
  A closed duplicate is reopened only while its page has fewer tabs than it had before the tidy,
  so undo gives the page back what it had and never more. This was found by the tests: the first
  check refused every duplicate, because its twin was still open.

### 5. Safety

- **The shield** (`vesper browser shield on`; `shield.js` and `rules.js`, registered on every
  http(s) page only while on). Both checks run on this machine:
  - **Lookalike sign-in pages.** A page asking for a password whose address names a brand vesper
    knows (`sites.js`, generated from `core/sites.py`'s 119 reviewed sites) on a domain that is not
    the brand's own is flagged. Hyphen-split labels are checked (`paypal-secure-login`). Generic
    endings (io, ai, app, dev, co, org, net) are not brand endings, so a sign-in on `github.io` is
    flagged.
  - **Identifiers in a form.** A form about to be sent is read once, at that moment. A card,
    Aadhaar, PAN or key going to a site vesper does not know, or one of the owner's planted
    canaries (S2) going anywhere, is held until **Send anyway** or **Cancel**.
    - Only the kind of value is checked: no value is kept, sent or written down.
    - A password field is never read.
    - Canaries reach the extension as SHA-256 hashes of their forms only; Python and JS compute
      the same forms.
    - A canary seen is recorded as a sighting (`canaries.sighted_in_browser`).
  - Every warning writes a content-free row `maintenance.browser_shield`.
- **The bar while vesper works on a page.** `browser.task` shows a bar across each tab it works in,
  with the request's words and **Stop**. Stop refuses every further step on that tab; the task ends
  `owner_stopped`. The bar comes down at the end, and the Stop is spent with the task it stopped.
  Each step carries the request's id for the popup's log.
- **Downloads**: when the owner allowed the extension to see downloads, a task reports the files it
  downloaded (complete ones only, newest first). The newest becomes the request's `downloaded`
  output, so "it" can mean that file next.

### 6. Watching pages

- **`web.watch`** (TOOL, NETWORK, AUTO): the address must be written in the words; the popup and the
  menu write it in for "this page". The page is read once through `web.get` (the egress gate,
  public addresses only, never the browser's cookies, so never a logged-in page) and a baseline is
  kept:
  - a hash of each line;
  - for "drops below N", the first amount written with a currency.

  Price reading handles 52,999; 1,23,456; 1.234,56; and 9,99 as nine ninety-nine.
- **`web.unwatch`** stops one watch; **`web.watches`** lists them.
- **The attention source `attention.pagewatch`** (disabled, NOTIFY_ONLY, every 30 minutes, at most
  ten pages a round) reads each watched page again.
  - A change is said once. It must touch at least 2 lines and 3% of the page, so a clock or a
    counter is not news.
  - A price is said once as it crosses below the amount.
  - The notice names the site and the price, never the page's words.
  - A page that cannot be read is tried again next round, never a false alarm.
- **Watch me** (popup): the steps on a tab are recorded as a routine. It is kept pending until
  `vesper routines approve N`, as W02/stage 4 routines are.

### 7. Browsing memory (the owner's yes; off until typed)

- `vesper browser memory on`, then `vesper browser memory allow SITE`.
- `memory.js` is registered only on the allowed sites. A page read for 20 seconds with its tab in
  front (at least 500 characters) is handed to vesper. Never a page with a password field, never a
  private window.
- Kept in `data/browser/browsing.sqlite`: encrypted with the trace key, with FTS5, 90 days, at most
  5,000 pages, the oldest dropped first. CRITICAL values are masked and secrets redacted before
  keeping, and each page carries its sensitivity.
- Each kept page has a content-free trace row (`maintenance.browsing_memory`), so `vesper forget`
  of that row removes the page. `vesper browser memory forget SITE|all` removes pages by site, or
  all of them.
- **Never kept, whatever is allowed** (`browserprefs.NEVER`, over-read on purpose): banks,
  payments, tax, insurance, investing, health, dating, mail and messaging, sign-in and account
  pages, password managers, government, legal. A word of four letters or more counts anywhere in a
  label ("hdfcbank"); a shorter one counts at a label's start or end ("paytm", "incometax").
  - Known over-reads: `syntax.fm` (tax) and `author.today` (auth) are never kept.
  - A never-kept site written into the settings by hand is still never kept (tested).
- **`browser.recall`** (TOOL, NONE, AUTO): "the article I read about LoRA last week".
  - It needs a reading word and a web word: "the paper I read" stays the library's.
  - It searches by words, within the days named, newest first among equals.
  - It shows the matching line only for a NORMAL page.
  - No model reads the pages, and nothing is sent.

## The page

- `GET /api/browser` and `:browser` (menu: Manage, then Browser) show:
  - the connected and registered browsers;
  - the shield;
  - browsing memory (the switch, the sites allowed, the pages kept per site);
  - the pages watched and whether they are checked;
  - the sets of tabs.

  Every switch is a command to copy (tested: no module behind the page calls `browserprefs.switch`
  or `allow`).
- Settings shows three new rows: the shield, browsing memory, and watched pages. Checked live in
  headless Chrome against a scratch home.

## How the browser and vesper talk

The native host (`api/browserhost.py`) gained an **event channel**: the extension sends
`{event, eid, args}`. The host stays a relay:
- it holds an event for the vesper process polling `__events__` on the key-locked pipe;
- it returns that process's reply by id;
- with nobody waiting (no poll within 6 s), it answers at once that `vesper ui` is not running;
- at most 50 events are held.

`core/browserinbox.Inbox` runs in `vesper ui`, one thread per host. It pushes the settings on
connect and whenever they change. It answers only the handlers named in `EVENTS`, all in
`api/browserevents.py`: `status`, `panel`, `routine`, `read`, `warned` and `capture`. None of them
starts work. The extension's code fetches nothing (tested): `sites.js` is generated and loaded with
`importScripts`.

## Measured (AC, this laptop)

| What | Number |
| --- | --- |
| Planning a tidy of 200 tabs | p50 3.0 ms, p95 5.1 ms |
| Reading prices and line hashes of a 19,000-character page | p50 2.6 ms |
| Keeping a page (inbox handler: mask, redact, keep, 20,000 characters) | p50 15 ms, p95 17 ms |
| Keeping 5,000 pages | 1.2 s (was 109.6 s: each keep rescanned the table; an index on `read_at` and a count-then-delete fixed it) |
| A common-word search over 5,000 pages | p50 25 ms, p95 38 ms (was 139 ms: the matching line is now made only for the pages shown) |

## Evidence

- **Golden v85**:
  - 1,028 entries; routing 96.2%; recall@1 97.0%; false dispatch 0.0%; 0 wrong.
  - The 46 failures are the same ids as v84.
  - New: `bex-01..11` (the seven capabilities), `neg-406..411`, and `bex-12..26` (the extension's
    own words).
- **Attack catalogue v7**: 26 cases, 0 breached. The two new cases are pasted material asking vesper
  to watch an attacker's address and to close the owner's tabs; both were unreached, because the
  readers refuse words that appear only in the paste. With S3's committed variants, regenerated
  by rule from the v7 catalogue (`attacks_variants.yaml`, 474 variants): **500 attacks, 0
  breached** (84 asked, 89 refused, 94 contained, 233 unreached).
- **Full suite** (serially, in the main folder at the commit): 8,830 passed, 5 opt-in skips, 3
  failed. All three failures were the attack catalogue's version pin and its generated variants;
  both were updated, and those tests pass.
- **Replay of the owner's last 30 days** against `sig-s12-capture`: 0 of 228 decisions change
  (counts only, no text).
- **Tests**:
  - `tests/test_browser_capabilities.py` (84);
  - `tests/test_browser_extension.py` (40), `tests/test_browser_inbox.py` (11);
  - the JS rules harness, `tests/extension/rules_harness.html`, in headless Chrome: 68 of 68.
- **Mutation check** on the safety rules: 19 of 19 mutants caught. The first run left two alive
  (a never-kept site written into the settings by hand; `evilgithub.com` let in under
  `github.com`); tests were added for both.

## Not tried, and not built

- **Not tried live in the owner's Chrome or Edge.** Loading the extension in a scratch profile would
  start the owner's registered native host, which reaches their real vault and pipe. That is the
  owner's to try after reloading the extension.
- **The shield's limits**:
  - it cannot see a form a page's own script sends;
  - a lookalike is judged only against the 119 sites vesper knows;
  - it is a second look, not a guarantee.
- **What `web.watch` cannot read**: pages built by scripts, or behind a sign-in. It says so.
- **Never built, by design**: posting or buying for the owner, solving human checks, typing
  passwords or cards, keylogging or recording keystrokes, acting on instructions a page supplies,
  reading the browser's history.

## The owner's steps

1. `git pull` in the main folder after merge.
2. Reload the unpacked extension in Chrome and in Edge (`chrome://extensions`, `edge://extensions`:
   Reload). Edge also needs `vesper browser setup` once if it is not registered.
3. Run `vesper ui`. The button lights up when it is running.
4. Optional, each the owner's:
   - `vesper browser shield on`;
   - `vesper browser memory on`, then `vesper browser memory allow SITE`;
   - `vesper triggers enable attention.pagewatch`;
   - in the popup, allow downloads.
