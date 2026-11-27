"""The browser extension at its fullest (2026-11-21; documents/browser-extension.md): the switches
and their rules, the side panel's page and its one exception to the page's locks, what vesper ui
does with each thing the extension asks, the commands, and what the extension's own code may do.
The JavaScript rules themselves run in tests/extension/rules_harness.html (headless Chrome)."""

import json
import re
from pathlib import Path

import pytest

from vesper.api import access, browserevents, browserhost, server
from vesper.cli.main import main as cli_main
from vesper.core import browserbridge, browserprefs
from vesper.memory import browsing, inbox, routines
from vesper.safety import canaries

EXTENSION = browserbridge.EXTENSION_DIR
JS = sorted(EXTENSION.glob("*.js"))


class Rows:
    def __init__(self):
        self.rows = []

    def submit(self, record):
        self.rows.append(record)


@pytest.fixture
def stores(monkeypatch, tmp_path):
    """The stores the events keep in: a test's own, never encrypted with the owner's key."""
    monkeypatch.setattr(browsing, "store_key", lambda: None)
    monkeypatch.setattr(inbox, "default_path", lambda: tmp_path / "inbox.sqlite")
    monkeypatch.setattr(inbox, "store_key", lambda: None)
    monkeypatch.setattr(routines, "default_path", lambda: tmp_path / "routines.sqlite")
    monkeypatch.setattr(routines, "store_key", lambda: None)
    monkeypatch.setattr(canaries, "default_dir", lambda: tmp_path / "canaries")
    return tmp_path


# ------------------------------------------------------------------ the switches and their rules
def test_both_switches_are_off_until_typed():
    assert browserprefs.read() == {"shield": False, "memory": False, "memory_sites": []}
    told = browserprefs.told()
    assert told["shield"] is False and told["memory"] is False and told["canaries"] == []


@pytest.mark.parametrize(
    ("site", "kept"),
    [("github.com", True), ("docs.github.com", True), ("arxiv.org", True),
     ("netbanking.hdfcbank.com", False), ("paypal.com", False), ("mail.google.com", False),
     ("accounts.google.com", False), ("apollohealth.in", False), ("web.whatsapp.com", False),
     ("onlinesbi.sbi.bank.in", False), ("incometax.gov.in", False), ("login.example.com", False)],
)  # fmt: skip
def test_some_sites_are_never_kept_whatever_is_allowed(site, kept):
    assert (browserprefs.never_kept(site) == "") is kept


def test_allowing_reads_a_site_and_refuses_one_never_kept():
    assert browserprefs.allow("https://www.GitHub.com/vesper") == "github.com is allowed"
    assert browserprefs.allow("github.com") == "github.com is already allowed"
    with pytest.raises(ValueError, match="never keeps"):
        browserprefs.allow("netbanking.hdfcbank.com")
    with pytest.raises(ValueError, match="not a site"):
        browserprefs.allow("not a site")
    browserprefs.switch("memory", True)
    assert browserprefs.allowed("https://docs.github.com/en/actions")
    assert not browserprefs.allowed("https://gist.githubusercontent.com/x")  # another site
    assert browserprefs.disallow("github.com") == "github.com is no longer allowed"
    assert not browserprefs.allowed("https://github.com/")


def test_a_site_is_allowed_with_its_own_subdomains_never_one_whose_name_ends_the_same():
    browserprefs.switch("memory", True)
    browserprefs.allow("github.com")
    assert browserprefs.allowed("https://github.com/")
    assert not browserprefs.allowed("https://evilgithub.com/login")
    assert not browserprefs.allowed("https://github.com.evil.example/")


def test_a_never_kept_site_written_into_the_settings_by_hand_is_still_never_kept():
    browserprefs.write({"memory": True, "memory_sites": ["hdfcbank.com", "github.com"]})
    assert not browserprefs.allowed("https://netbanking.hdfcbank.com/statement")
    assert browserprefs.allowed("https://github.com/x")


def test_nothing_is_kept_while_the_switch_is_off_even_on_an_allowed_site():
    browserprefs.allow("github.com")
    assert not browserprefs.allowed("https://github.com/x")


def test_the_shield_is_told_canary_hashes_never_the_values(monkeypatch):
    planted = canaries.Planted((canaries.Canary("card", "4111 1111 1111 1111"),), (), "now")
    monkeypatch.setattr(canaries, "planted", lambda directory=None: planted)
    browserprefs.switch("shield", True)
    told = browserprefs.told()
    assert "4111111111111111" not in json.dumps(told) and "4111 1111" not in json.dumps(told)
    assert browserprefs.digest("4111111111111111") in told["canaries"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in told["canaries"])


@pytest.mark.parametrize(
    ("value", "forms"),
    [("4111 1111 1111 1111", ["4111 1111 1111 1111", "4111111111111111", "1111111111"]),
     ("Me@Example.com", ["Me@Example.com", "me@example.com", "ME@EXAMPLE.COM"]),
     ("  +1 (555) 123-4567 ", ["+1 (555) 123-4567", "15551234567", "5551234567"])],
)  # fmt: skip
def test_the_forms_compared_are_the_same_in_the_extension(value, forms):
    """rules.js forms() must give these too: the harness checks the same cases."""
    assert browserprefs.forms(value) == forms
    cases = json.loads(
        (Path(__file__).parent / "extension" / "rules_cases.json").read_text("utf-8")
    )
    assert {"value": value, "forms": forms} in cases["forms"]


# ------------------------------------------------------------------ the shield's sites
def test_the_shield_list_in_the_extension_is_made_from_vespers_sites():
    shipped = (EXTENSION / browserprefs.SITES_FILE).read_text(encoding="utf-8")
    assert shipped == browserprefs.sites_document()  # `python -c ...sites_document()` refreshes it
    found = {s["brand"]: s["domains"] for s in browserprefs.extension_sites()}
    assert "microsoftonline.com" in found["microsoft"]  # the real Microsoft sign-in is its own
    assert "google.com" in found["google"] and "amazon.in" in found["amazon"]
    assert not {"live", "office", "docs", "meet", "slack"} & set(found)  # common words


def test_the_two_label_endings_are_the_same_in_the_extension():
    rules = (EXTENSION / "rules.js").read_text(encoding="utf-8")
    listed = set(
        re.findall(r'"([a-z]+\.[a-z]+)"', rules.split("const TWO_LABEL", 1)[1].split(");", 1)[0])
    )
    assert listed == set(browserprefs.TWO_LABEL)
    assert browserprefs.registrable("accounts.google.co.in") == "google.co.in"
    assert browserprefs.registrable("login.microsoftonline.com") == "microsoftonline.com"


# ------------------------------------------------------------------ the side panel's page
def test_the_panel_page_may_be_framed_by_vespers_extension_alone():
    headers = server.PANEL_HEADERS
    assert f"frame-ancestors {server.EXTENSION_ORIGIN}" in headers["Content-Security-Policy"]
    assert f"chrome-extension://{browserhost.EXTENSION_ID}" == server.EXTENSION_ORIGIN
    assert "X-Frame-Options" not in headers
    assert "frame-ancestors 'none'" in server.SECURITY_HEADERS["Content-Security-Policy"]
    assert server.SECURITY_HEADERS["X-Frame-Options"] == "DENY"
    files = server.load_static()
    assert files["/panel"] == files["/"]


def _headers(**extra):
    base = {"host": "127.0.0.1:47613"}
    return {**base, **{k.replace("_", "-"): v for k, v in extra.items()}}


def test_only_the_panels_page_is_let_in_from_the_extensions_frame():
    keys = access.Keys()
    framed = _headers(sec_fetch_site="cross-site", sec_fetch_dest="iframe")
    assert access.refusal("/panel", framed, keys, 47613) is None
    assert access.refusal("/", framed, keys, 47613)[0] == 403
    assert access.refusal("/api/state", framed, keys, 47613)[0] == 403
    top = _headers(sec_fetch_site="cross-site", sec_fetch_dest="document")
    assert access.refusal("/panel", top, keys, 47613)[0] == 403  # a link from a site: refused
    sent = _headers(
        sec_fetch_site="cross-site", sec_fetch_dest="iframe", origin="https://evil.test"
    )
    assert access.refusal("/panel", sent, keys, 47613)[0] == 403
    # inside the frame the page's own calls are same-origin and still need the token
    inside = _headers(sec_fetch_site="same-origin", origin="http://127.0.0.1:47613")
    assert access.refusal("/api/state", inside, keys, 47613)[0] == 401


def test_the_pages_panel_part_listens_only_to_vespers_extension():
    part = (server.STATIC / "inpanel.js").read_text(encoding="utf-8")
    assert f'const EXTENSION = "chrome-extension://{browserhost.EXTENSION_ID}"' in part
    assert "event.origin !== EXTENSION || event.source !== window.parent" in part
    assert 'location.pathname !== "/panel" || window.parent === window' in part
    app = (server.STATIC / "app.js").read_text(encoding="utf-8")
    assert "if (attached) pasted.push(attached.material);" in app  # material, marked as pasted


# ------------------------------------------------------------------ what vesper ui does when asked
def events(writer=None, keys=None):
    return browserevents.handlers(port=47613, keys=keys or access.Keys(), writer=writer)


def test_status_says_the_page_and_the_switches():
    found = events()["status"]({})
    assert found["ui"] is True and found["page"] == "http://127.0.0.1:47613/"
    assert found["settings"]["shield"] is False and "bank" in found["settings"]["never"]


def test_the_panels_address_carries_a_code_that_works_once():
    keys = access.Keys()
    url = events(keys=keys)["panel"]({})["url"]
    assert url.startswith("http://127.0.0.1:47613/panel#launch=")
    code = url.split("#launch=", 1)[1]
    assert keys.redeem(code) == keys.token and keys.redeem(code) is None


def test_a_watched_routine_is_kept_waiting_for_approval(stores):
    rows = Rows()
    kept = events(rows)["routine"]({"name": "weekly report", "steps": [
        {"kind": "click", "role": "button", "name": "Reports", "url": "https://example.com/"},
        {"kind": "type", "role": "textbox", "name": "Search", "text": "q4",
         "url": "https://example.com/r"},
    ]})  # fmt: skip
    assert kept["name"] == "weekly report" and kept["steps"] >= 1
    with routines.RoutineStore() as store:
        found = store.get(kept["id"])
    assert found.approved is False and found.source == "watched"  # approved only when typed
    assert rows.rows[0].executed == "maintenance.browser_routine"
    with pytest.raises(ValueError, match="no click"):
        events()["routine"]({"steps": []})


PAGE = ("LoRA adapts a large model by learning low-rank updates. " * 20).strip()


def test_a_page_is_kept_only_when_memory_is_on_and_the_site_allowed(stores):
    read = events()["read"]
    url = "https://github.com/someone/lora-notes"
    assert read({"url": url, "title": "LoRA", "text": PAGE})["kept"] is False  # off
    browserprefs.allow("github.com")
    browserprefs.switch("memory", True)
    assert read({"url": "https://example.com/x", "title": "x", "text": PAGE})["kept"] is False
    assert read({"url": url, "title": "LoRA", "text": "short"})["kept"] is False
    rows = Rows()
    kept = events(rows)["read"]({"url": url, "title": "LoRA notes", "text": PAGE})
    assert kept["kept"] is True and kept["new"] is True
    with browsing.BrowsingStore() as store:
        (page,) = store.find(["lora"])
    assert page.url == url and page.site == "github.com" and page.trace_id == rows.rows[0].id
    record = rows.rows[0]
    assert record.executed == "maintenance.browsing_memory"
    assert "LoRA" not in record.raw_text and "lora" not in json.dumps(record.params_json).lower()


def test_a_kept_page_masks_critical_values(stores):
    browserprefs.allow("github.com")
    browserprefs.switch("memory", True)
    text = PAGE + " my card 4111 1111 1111 1111 is here."
    events()["read"]({"url": "https://github.com/a", "title": "t", "text": text})
    with browsing.BrowsingStore() as store:
        body = store.conn.execute("SELECT body, sensitivity FROM pages").fetchone()
    assert "4111 1111 1111 1111" not in body[0] and body[1] == "CRITICAL"


def test_a_shield_warning_is_counted_and_a_canary_is_a_sighting(stores):
    rows = Rows()
    events(rows)["warned"]({"why": "form", "kinds": ["card", "nonsense"], "canary": True,
                            "site": "https://evil.example/"})  # fmt: skip
    record = rows.rows[0]
    assert record.executed == "maintenance.browser_shield"
    assert record.params_json == {"why": "form", "kinds": ["card"], "canary": True}
    sightings = (stores / "canaries" / canaries.SIGHTINGS).read_text("utf-8").splitlines()
    assert json.loads(sightings[0])["destination"] == "evil.example"
    with pytest.raises(ValueError):
        events()["warned"]({"why": "anything"})


def test_sending_a_page_to_the_inbox_keeps_it_and_runs_nothing(stores):
    rows = Rows()
    found = events(rows)["capture"]({"url": "https://arxiv.org/abs/1706.03762",
                                     "title": "Attention", "text": "read section 3"})  # fmt: skip
    with inbox.InboxStore() as store:
        item = store.get(found["id"])
    assert item.kind == "link" and item.state == "new" and item.device == "browser"
    assert item.words == "https://arxiv.org/abs/1706.03762" and item.shared == "read section 3"
    assert item.trace_id == rows.rows[0].id
    with pytest.raises(ValueError, match="web page"):
        events()["capture"]({"url": "file:///C:/secret.txt"})


def test_forget_reaches_a_kept_page_by_its_row(stores):
    from vesper.safety import derived

    browserprefs.allow("github.com")
    browserprefs.switch("memory", True)
    rows = Rows()
    events(rows)["read"]({"url": "https://github.com/a", "title": "t", "text": PAGE})
    store = next(s for s in derived.stores() if s.name == "pages browsing memory kept")
    assert store.by_ids(store.path(), [rows.rows[0].id], None, None) == 1
    with browsing.BrowsingStore() as kept:
        assert kept.find([]) == []


# ------------------------------------------------------------------ the commands
def test_the_shield_and_memory_are_switched_only_by_typing(capsys):
    assert cli_main(["browser", "shield", "on"]) == 0
    assert browserprefs.read()["shield"] is True
    said = capsys.readouterr().out
    assert "Only the kind of value is checked" in said and "next reaches it" in said
    assert cli_main(["browser", "memory", "allow", "netbanking.hdfcbank.com"]) == 1
    assert "never keeps" in capsys.readouterr().err
    assert cli_main(["browser", "memory", "allow", "github.com"]) == 0
    assert cli_main(["browser", "memory", "on"]) == 0
    assert browserprefs.read() == {"shield": True, "memory": True, "memory_sites": ["github.com"]}
    assert cli_main(["browser", "memory"]) == 0
    assert "sites allowed: github.com" in capsys.readouterr().out
    assert cli_main(["browser", "shield", "off"]) == 0 and not browserprefs.read()["shield"]


# ------------------------------------------------------------------ the extension's own code
def manifest():
    return json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))


def test_the_button_opens_the_popup_the_shortcut_the_panel_and_icons_say_the_state():
    found = manifest()
    assert found["version"] == "2.1.0"  # 2.1.0: a pull request's and an issue's page
    assert found["action"]["default_popup"] == "popup.html"
    assert found["side_panel"]["default_path"] == "panel.html"
    assert found["commands"]["open-panel"]["suggested_key"]["default"] == "Alt+Shift+V"
    for size in ("16", "32", "48", "128"):
        for kind in ("on", "off"):
            assert (EXTENSION / "icons" / f"{kind}-{size}.png").is_file()
    for page in ("popup.html", "panel.html"):
        html = (EXTENSION / page).read_text(encoding="utf-8")
        assert "<script>" not in html and "onclick" not in html  # no inline script: MV3's own rule


def test_the_extension_runs_no_string_as_code_and_writes_no_markup():
    for script in JS:
        code = script.read_text(encoding="utf-8")
        for banned in ("eval(", "new Function", "innerHTML", "outerHTML", "document.write",
                       "insertAdjacentHTML", "setTimeout(\"", "importScripts(\"http"):  # fmt: skip
            assert banned not in code, (script.name, banned)


def test_the_page_scripts_go_in_only_by_vespers_request_or_the_owners_switch():
    background = (EXTENSION / "background.js").read_text(encoding="utf-8")
    assert "registerContentScripts" in background
    assert (
        "if (settings.shield)" in background
        and "if (settings.memory && memory.length)" in background
    )
    # pages may send only their four messages; the extension's own pages only theirs
    assert 'FROM_PAGES = new Set(["login", "warned", "read", "stop"])' in background
    assert "sender.id !== chrome.runtime.id" in background
    # a tab where the owner pressed Stop takes no more steps
    assert "if (await stopped(tabId)) throw new Error(STOPPED);" in background


def test_browsing_memory_never_reads_a_page_with_a_password_field():
    memory = (EXTENSION / "memory.js").read_text(encoding="utf-8")
    assert "helpers.hasPasswordField()" in memory and "MIN_CHARS = 500" in memory
    shield = (EXTENSION / "shield.js").read_text(encoding="utf-8")
    assert 'if (type === "password"' in shield  # the shield never reads a password either


# The extension's own words, as rules.js and background.js write them, and the golden entry
# (bex-12..26) that measures where each goes with a real paper, model, dataset or repository.
EXTENSION_WORDS = [
    ("`make study notes from arXiv ${found.id}`", "make study notes from arXiv 2310.06825"),
    ("`download arXiv ${found.id} and save it to my downloads`",
     "download arXiv 1706.03762 and save it to my downloads"),
    ("`will ${found.repo} fit on my gpu for inference`",
     "will Qwen/Qwen2.5-7B-Instruct fit on my gpu for inference"),
    ("`what is the licence of ${found.repo} on hugging face`",
     "what is the licence of Qwen/Qwen2.5-7B-Instruct on hugging face"),
    ("`download ${found.repo} from hugging face`",
     "download Qwen/Qwen2.5-7B-Instruct from hugging face"),
    ("`dataset info for ${found.repo}`", "dataset info for allenai/c4"),
    ("`is ci passing on ${found.repo}`", "is ci passing on psf/requests"),
    ("`list the open pull requests on ${found.repo}`",
     "list the open pull requests on psf/requests"),
    ("`release notes for ${found.repo}`", "release notes for psf/requests"),
    ("`clone github.com/${found.repo}`", "clone github.com/psf/requests"),
    ('"how much kaggle gpu quota do I have left"', "how much kaggle gpu quota do I have left"),
    ('"summarize the page open in my browser"', "summarize the page open in my browser"),
    ("`watch ${address} for changes`", "watch https://www.example.com/pricing for changes"),
    ("`look up ${selection.slice(0, 300)} in trusted sources`",
     "look up photosynthesis in trusted sources"),
    ("`add a task: read ${what}`", "add a task: read https://example.com/post"),
    # 2.1.0 (2026-11-27, documents/github-expert.md): a pull request's and an issue's page
    ("`summarize pr ${found.number} on ${found.repo}`", "summarize pr 6890 on psf/requests"),
    ("`is pr ${found.number} on ${found.repo} ready to merge`",
     "is pr 6890 on psf/requests ready to merge"),
    ("`checkout pr ${found.number} on ${found.repo}`", "checkout pr 6890 on psf/requests"),
    ("`merge pr ${found.number} on ${found.repo}`", "merge pr 6890 on psf/requests"),
    ("`show issue ${found.number} on ${found.repo}`", "show issue 6712 on psf/requests"),
    ("`assign me to issue ${found.number} on ${found.repo}`",
     "assign me to issue 6712 on psf/requests"),
]  # fmt: skip


def test_every_shortcut_and_menu_word_is_measured_by_the_golden_set():
    import yaml

    from vesper.eval import golden

    folder = browserbridge.EXTENSION_DIR
    js = "".join(
        (folder / name).read_text(encoding="utf-8") for name in ("rules.js", "background.js")
    )
    path = Path(golden.__file__).parent / "golden" / "phase-1.yaml"
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))["entries"]
    measured = {e["request"] for e in entries if e.get("provenance") == "browser-extension-words"}
    for template, request in EXTENSION_WORDS:
        assert template in js, template
        assert request in measured, request
    assert len(measured) == len(EXTENSION_WORDS)
