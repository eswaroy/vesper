"""The extension's switches, kept by vesper and told to every connected browser (2026-11-21;
documents/browser-extension.md).

Two switches, both **off until the owner types them**, each a command, never a button:

- ``vesper browser shield on``: the shield. A sign-in page on a site that only looks like a
  brand vesper knows is flagged (a rule over the address, nothing sent), and a form about to send
  a card, Aadhaar, PAN, key or planted canary to a site that is not a known one is held until the
  owner says so. Only the *kind* of value is ever checked; nothing typed is kept or sent.
- ``vesper browser memory on``: browsing memory. A page read for a while on a site the owner has
  allowed (``vesper browser memory allow github.com``) is kept on this machine, encrypted, so
  "the article about LoRA I read last week" can be found again. Some sites are never kept,
  whatever is allowed (``NEVER``): banking, payments, health, mail, messages, sign-in pages.

``data/browser/settings.json`` holds them; ``told`` is what the extension is sent: the switches,
the allowed sites, the words that make a site never kept, and SHA-256 hashes of the planted
canaries' values (``safety/canaries.py``), so the shield matches them without knowing them.
"""

import contextlib
import hashlib
import json
import re
from pathlib import Path
from typing import Any

# A site whose name holds one of these is never kept by browsing memory, even when allowed: what
# is read there is the kind of thing nobody wants remembered (the owner's own rule for S12-like
# capture: memory only of what is safe to remember).
NEVER = (
    "bank", "banking", "pay", "paypal", "paytm", "phonepe", "upi", "wallet", "card", "loan",
    "credit", "insur", "tax", "irs", "incometax", "invest", "broker", "trading", "crypto",
    "health", "medic", "clinic", "hospital", "pharm", "doctor", "therapy", "mental", "patient",
    "dating", "tinder", "bumble", "hinge", "mail", "outlook", "proton", "messages", "whatsapp",
    "telegram", "signal", "messenger", "login", "signin", "account", "accounts", "auth", "sso",
    "password", "vault", "1password", "bitwarden", "lastpass", "gov", "passport", "aadhaar",
    "uidai", "court", "legal", "lawyer",
)  # fmt: skip
_SITE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
MAX_SITES = 200


def path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "browser" / "settings.json"


def read() -> dict[str, Any]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    sites = data.get("memory_sites") if isinstance(data, dict) else None
    return {
        "shield": bool(data.get("shield")) if isinstance(data, dict) else False,
        "memory": bool(data.get("memory")) if isinstance(data, dict) else False,
        "memory_sites": sorted({str(s) for s in sites if _SITE.match(str(s))})
        if isinstance(sites, list) else [],
    }  # fmt: skip


def write(settings: dict[str, Any]) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(settings, indent=1), encoding="utf-8")
    temporary.replace(target)


def site_of(text: str) -> str:
    """A site's name as kept: lower case, without a scheme, a path or a leading "www."."""
    host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text.strip().lower()).split("/", 1)[0]
    host = host.split("@")[-1].split(":", 1)[0]
    return host[4:] if host.startswith("www.") else host


def never_kept(site: str) -> str:
    """Why browsing memory never keeps ``site`` ("" when it may): a word in ``NEVER`` inside one
    of its labels ("hdfcbank"), or, for a short word, at a label's start or end ("paytm",
    "incometax"), so "syntax.fm" is not taken for a tax site. Over-read on purpose."""
    parts = re.split(r"[.-]", site_of(site))
    for word in NEVER:
        for part in parts:
            if (len(word) >= 4 and word in part) or part.startswith(word) or part.endswith(word):
                return f"'{site}' looks like a {word} site, which browsing memory never keeps"
    return ""


def allowed(site: str, settings: dict[str, Any] | None = None) -> bool:
    """Whether browsing memory may keep a page of ``site``: switched on, allowed (the site or a
    site it is part of: docs.github.com under github.com) and not ``never_kept``."""
    settings = settings if settings is not None else read()
    host = site_of(site)
    if not settings.get("memory") or never_kept(host):
        return False
    return any(host == s or host.endswith("." + s) for s in settings.get("memory_sites") or ())


def allow(site: str) -> str:
    """Add a site to browsing memory's list; the words say what happened."""
    host = site_of(site)
    if not _SITE.match(host):
        raise ValueError(f"'{site}' is not a site's name: say it like github.com")
    why = never_kept(host)
    if why:
        raise ValueError(why)
    settings = read()
    if host in settings["memory_sites"]:
        return f"{host} is already allowed"
    if len(settings["memory_sites"]) >= MAX_SITES:
        raise ValueError(f"browsing memory keeps at most {MAX_SITES} sites")
    settings["memory_sites"] = sorted({*settings["memory_sites"], host})
    write(settings)
    return f"{host} is allowed"


def disallow(site: str) -> str:
    host = site_of(site)
    settings = read()
    if host not in settings["memory_sites"]:
        return f"{host} was not allowed"
    settings["memory_sites"] = [s for s in settings["memory_sites"] if s != host]
    write(settings)
    return f"{host} is no longer allowed"


def switch(name: str, on: bool) -> None:
    if name not in ("shield", "memory"):
        raise ValueError(name)
    settings = read()
    settings[name] = bool(on)
    write(settings)


# ------------------------------------------------------------------ what the extension is told
def canary_hashes() -> list[str]:
    """SHA-256 of each planted canary's value in every form the shield compares (``forms``)."""
    from vesper.safety import canaries

    found = canaries.planted()
    if found is None:
        return []
    return sorted({digest(form) for canary in found.canaries for form in forms(canary.value)})


def forms(value: str) -> list[str]:
    """The forms a value is compared in, the same in the shield's own code (rules.js forms):
    trimmed, lower case, upper case, digits only, and the last ten digits."""
    trimmed = value.strip()
    digits = "".join(c for c in trimmed if c.isdigit())
    found = [trimmed, trimmed.lower(), trimmed.upper()]
    if len(digits) >= 6:
        found += [digits, digits[-10:]]
    return [f for f in dict.fromkeys(found) if f]


def digest(form: str) -> str:
    return hashlib.sha256(form.encode("utf-8")).hexdigest()


def told(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the extension is sent: switches, sites, the never-kept words and canary hashes."""
    settings = settings if settings is not None else read()
    return {"shield": settings["shield"], "memory": settings["memory"],
            "memory_sites": list(settings["memory_sites"]), "never": list(NEVER),
            "canaries": canary_hashes() if settings["shield"] else []}  # fmt: skip


def tell_browsers() -> list[str]:
    """Tell every connected browser now (a typed switch takes effect at once); the browsers
    told. A browser not connected is told when vesper ui next reaches it."""
    from multiprocessing.connection import Client

    from vesper.api import browserhost
    from vesper.core import browserbridge

    key = browserhost.bridge_key()
    if key is None:
        return []
    now = told()
    reached = []
    for host in browserbridge.hosts():
        # A browser that went away hears it when vesper ui next reaches it.
        with (contextlib.suppress(Exception),
              browserbridge.Bridge(Client(host.pipe, family="AF_PIPE", authkey=key),
                                   host) as bridge):  # fmt: skip
            bridge.ask("settings", timeout=5.0, **now)
            reached.append(host.browser)
    return reached


# ------------------------------------------------------------------ the shield's own sites
# The same two-label endings as the extension's rules.js (a test holds them together).
TWO_LABEL = frozenset({
    "co.in", "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.jp", "co.nz", "com.br",
    "com.mx", "co.za", "com.sg", "net.in", "org.in", "gov.in", "ac.in", "res.in", "edu.in",
    "com.cn", "com.tr", "co.kr", "com.hk", "com.tw",
})  # fmt: skip
# A brand that is also a common word would flag innocent sites that happen to hold it.
COMMON_WORDS = frozenset({"live", "office", "booking", "medium", "notion", "slack", "python",
                          "docs", "forms", "meet", "sheets", "slides"})  # fmt: skip
SITES_FILE = "sites.js"
# Other names a brand's own sign-in and content live under (each checked by hand): without them
# the real Microsoft sign-in, login.microsoftonline.com, would be flagged as a look-alike.
OWN_TOO = {
    "microsoft": (
        "microsoftonline.com",
        "live.com",
        "office.com",
        "microsoft365.com",
        "azure.com",
        "windows.net",
        "msauth.net",
        "bing.com",
    ),
    "google": (
        "googleusercontent.com",
        "gstatic.com",
        "googleapis.com",
        "withgoogle.com",
        "youtube.com",
        "google.co.in",
        "google.co.uk",
    ),
    "amazon": ("amazonaws.com", "amazon.co.uk", "amazon.de", "primevideo.com", "a2z.com"),
    "github": ("githubusercontent.com", "githubassets.com"),
    "paypal": ("paypal.me", "paypalobjects.com"),
    "facebook": ("fb.com", "facebook.net", "messenger.com", "meta.com"),
    "instagram": ("cdninstagram.com", "meta.com"),
    "openai": ("chatgpt.com", "oaistatic.com", "oaiusercontent.com"),
    "anthropic": ("claude.ai", "claude.com"),
    "claude": ("anthropic.com", "claude.com"),
    "chatgpt": ("openai.com",),
    "huggingface": ("hf.co",),
    "zerodha": ("kite.trade",),
    "netflix": ("nflxext.com", "nflximg.net"),
    "linkedin": ("licdn.com",),
    "dropbox": ("dropboxusercontent.com",),
    "azure": ("microsoft.com", "microsoftonline.com", "windows.net"),
}


def registrable(host: str) -> str:
    """The name a site is registered under: "accounts.google.com" -> "google.com"."""
    labels = [label for label in site_of(host).split(".") if label]
    if len(labels) <= 2:
        return ".".join(labels)
    last_two = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if last_two in TWO_LABEL else last_two


def extension_sites() -> list[dict[str, Any]]:
    """The brands the shield knows and their own registered names, from vesper's reviewed
    sites (core/sites.CATALOGUE): what ``browser_extension/sites.json`` holds."""
    from vesper.core import sites

    brands: dict[str, set[str]] = {}
    for site in sites.CATALOGUE:
        domain = registrable(site.home)
        brand = domain.split(".")[0]
        if len(brand) < 4 or brand in COMMON_WORDS or not brand.isalnum():
            continue
        brands.setdefault(brand, set()).add(domain)
    for brand, extra in OWN_TOO.items():
        if brand in brands:
            brands[brand].update(extra)
    return [
        {"brand": brand, "domains": sorted(domains)} for brand, domains in sorted(brands.items())
    ]


def sites_document() -> str:
    """``browser_extension/sites.js``: the list as a script the worker loads (``importScripts``),
    so the extension never fetches anything, not even its own files."""
    header = "// Made by vesper.core.browserprefs.sites_document from core/sites.py: do not edit."
    return f"{header}\nglobalThis.vesperSites = {json.dumps(extension_sites(), indent=1)};\n"
