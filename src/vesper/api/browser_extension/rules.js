// vesper's extension rules (2026-11-21; documents/browser-extension.md). Pure functions, no
// browser API: loaded by the background worker (importScripts), the popup, the side panel and the
// shield's page script, and run in tests/extension/rules_harness.html. Nothing here sends or keeps
// anything.
(() => {
  const root = typeof globalThis !== "undefined" ? globalThis : self;

  // ------------------------------------------------------------- addresses
  function urlOf(text) {
    try { return new URL(text); } catch (error) { return null; }
  }

  // A site as vesper keeps it: lower case, no "www.", no port (core/browserprefs.site_of).
  function siteOf(text) {
    const url = urlOf(text);
    let host = url ? url.hostname : String(text || "").toLowerCase().split("/")[0];
    host = host.toLowerCase().replace(/\.$/, "");
    return host.startsWith("www.") ? host.slice(4) : host;
  }

  // Two-label public suffixes common enough to matter; the rest take the last label.
  const TWO_LABEL = new Set(["co.in", "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au",
    "co.jp", "co.nz", "com.br", "com.mx", "co.za", "com.sg", "net.in", "org.in", "gov.in",
    "ac.in", "res.in", "edu.in", "com.cn", "com.tr", "co.kr", "com.hk", "com.tw"]);

  // The name a site is registered under: "accounts.google.com" -> "google.com".
  function registrable(host) {
    const labels = siteOf(host).split(".").filter(Boolean);
    if (labels.length <= 2) return labels.join(".");
    const lastTwo = labels.slice(-2).join(".");
    return TWO_LABEL.has(lastTwo) ? labels.slice(-3).join(".") : lastTwo;
  }

  // ------------------------------------------------------------- what the page is
  const ARXIV = /^(?:www\.)?arxiv\.org$/;
  const ARXIV_PATH = /^\/(?:abs|pdf|html)\/((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?)(?:\.pdf)?\/?$/;
  const HF_RESERVED = new Set(["models", "datasets", "spaces", "docs", "blog", "papers", "learn",
    "pricing", "login", "join", "settings", "organizations", "collections", "tasks", "chat",
    "posts", "enterprise", "inference-endpoints", "search", "new", "notifications"]);
  const GH_RESERVED = new Set(["settings", "orgs", "organizations", "marketplace", "explore",
    "topics", "trending", "features", "pricing", "login", "join", "notifications", "pulls",
    "issues", "new", "sponsors", "about", "enterprise", "collections", "codespaces", "search",
    "apps", "site", "security", "customer-stories", "readme", "team", "events", "copilot"]);
  const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;

  function pageKind(address) {
    const url = urlOf(address);
    if (!url || !/^https?:$/.test(url.protocol)) return { kind: "none" };
    const host = url.hostname.toLowerCase();
    const parts = url.pathname.split("/").filter(Boolean);
    if (ARXIV.test(host)) {
      const found = ARXIV_PATH.exec(url.pathname);
      if (found) return { kind: "arxiv", id: found[1].replace(/v\d+$/, "") };
    }
    if (host === "huggingface.co" && parts.length >= 2) {
      if (parts[0] === "datasets" && parts.length >= 3 && NAME.test(parts[1]) && NAME.test(parts[2])) {
        return { kind: "hf-dataset", repo: `${parts[1]}/${parts[2]}` };
      }
      if (!HF_RESERVED.has(parts[0]) && NAME.test(parts[0]) && NAME.test(parts[1])) {
        return { kind: "hf-model", repo: `${parts[0]}/${parts[1]}` };
      }
    }
    if (host === "github.com" && parts.length >= 2 && !GH_RESERVED.has(parts[0].toLowerCase())
        && NAME.test(parts[0]) && NAME.test(parts[1])) {
      const repo = `${parts[0]}/${parts[1].replace(/\.git$/, "")}`;
      // a pull request's or an issue's own page (2.1.0, documents/github-expert.md)
      if (parts.length >= 4 && /^\d{1,7}$/.test(parts[3])) {
        if (parts[2] === "pull") return { kind: "github-pr", repo, number: parts[3] };
        if (parts[2] === "issues") return { kind: "github-issue", repo, number: parts[3] };
      }
      return { kind: "github", repo };
    }
    if (host === "www.kaggle.com" || host === "kaggle.com") return { kind: "kaggle" };
    return { kind: "web" };
  }

  // The requests a page offers, as the words vesper would be asked in (it reads them by its
  // own rules, as if typed: the gate asks whatever would change anything).
  function shortcuts(address) {
    const found = pageKind(address);
    const out = [];
    const add = (label, words, send = true) => out.push({ label, words, send });
    if (found.kind === "arxiv") {
      add("Study notes from this paper", `make study notes from arXiv ${found.id}`);
      add("Save the paper's PDF", `download arXiv ${found.id} and save it to my downloads`, false);
    } else if (found.kind === "hf-model") {
      add("Will it fit my GPU?", `will ${found.repo} fit on my gpu for inference`);
      add("Its licence", `what is the licence of ${found.repo} on hugging face`);
      add("Download it (safetensors only)", `download ${found.repo} from hugging face`);
    } else if (found.kind === "hf-dataset") {
      add("About this dataset", `dataset info for ${found.repo}`);
    } else if (found.kind === "github") {
      add("Is CI passing?", `is ci passing on ${found.repo}`);
      add("Open pull requests", `list the open pull requests on ${found.repo}`);
      add("Latest release notes", `release notes for ${found.repo}`);
      add("Clone it", `clone github.com/${found.repo}`, false);
    } else if (found.kind === "github-pr") {
      // what changes GitHub is only put in the box (send false): the owner sends it, and the
      // gate always asks before a merge
      add("Summarize this PR", `summarize pr ${found.number} on ${found.repo}`);
      add("Ready to merge?", `is pr ${found.number} on ${found.repo} ready to merge`);
      add("Check it out here", `checkout pr ${found.number} on ${found.repo}`, false);
      add("Merge it", `merge pr ${found.number} on ${found.repo}`, false);
    } else if (found.kind === "github-issue") {
      add("Read this issue", `show issue ${found.number} on ${found.repo}`);
      add("Assign it to me", `assign me to issue ${found.number} on ${found.repo}`, false);
    } else if (found.kind === "kaggle") {
      add("My GPU quota", "how much kaggle gpu quota do I have left");
    }
    if (found.kind !== "none") {
      add("Summarize this page", "summarize the page open in my browser");
      add("Watch this page for changes", `watch ${address} for changes`);
    }
    return out;
  }

  // ------------------------------------------------------------- look-alike sign-in pages
  // Country and generic endings a brand's own site uses; anything else that names the brand
  // on a sign-in page is a look-alike.
  // Generic endings anyone can register (io, ai, app, dev, co, org, net) are not among them: a
  // brand that lives on one is listed by its own name in sites.js (claude.ai, huggingface.co).
  const BRAND_ENDINGS = new Set(["com", "in", "co.in", "co.uk", "uk", "de", "fr", "es", "it",
    "nl", "ca", "com.au", "jp", "co.jp", "com.br", "mx", "com.mx"]);

  // sites: [{brand, domains}] (sites.json, made from vesper's reviewed sites, core/sites.py).
  function lookalike(address, sites) {
    const url = urlOf(address);
    if (!url || !/^https?:$/.test(url.protocol)) return null;
    const host = url.hostname.toLowerCase();
    const domain = registrable(host);
    if (host.split(".").some((label) => label.startsWith("xn--"))) {
      return { brand: "", why: "its address is written with look-alike letters" };
    }
    const labels = host.split(".");
    for (const site of sites || []) {
      const brand = site.brand;
      if (!brand || brand.length < 4) continue;
      if (site.domains.includes(domain)) return null; // the brand's own site
      const own = domain.split(".")[0] === brand
        && BRAND_ENDINGS.has(domain.split(".").slice(1).join("."));
      if (own) return null;
      // The brand as a word of a label ("paypal-secure-login", "accounts-google"), or a word
      // that barely hides it ("paypal1", "mygoogle"); never a long word that merely holds it.
      const named = labels.some((label) => label.split("-").some((word) => word === brand
        || (word.includes(brand) && word.length <= brand.length + 6)));
      if (named) {
        return { brand, why: `it names ${brand} but is not ${brand}'s own site (${site.domains[0]})` };
      }
    }
    return null;
  }

  // ------------------------------------------------------------- what a form would send
  function luhn(digits) {
    let sum = 0;
    for (let i = 0; i < digits.length; i += 1) {
      let d = Number(digits[digits.length - 1 - i]);
      if (i % 2 === 1) { d *= 2; if (d > 9) d -= 9; }
      sum += d;
    }
    return sum % 10 === 0;
  }

  const VD = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],
    [4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],
    [8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]];
  const VP = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
    [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]];
  function verhoeff(digits) {
    let c = 0;
    const reversed = digits.split("").reverse();
    for (let i = 0; i < reversed.length; i += 1) c = VD[c][VP[i % 8][Number(reversed[i])]];
    return c === 0;
  }

  const KEYS = [
    /\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}/, /\bsk-ant-[A-Za-z0-9_-]{20,}/, /\bgh[pousr]_[A-Za-z0-9]{30,}/,
    /\bgithub_pat_[A-Za-z0-9_]{30,}/, /\bAIza[0-9A-Za-z_-]{35}\b/, /\bgsk_[A-Za-z0-9]{30,}/,
    /\bhf_[A-Za-z0-9]{30,}/, /\bxox[baprs]-[A-Za-z0-9-]{10,}/, /\bAKIA[0-9A-Z]{16}\b/,
    /-----BEGIN [A-Z ]*PRIVATE KEY-----/, /\br8_[A-Za-z0-9]{30,}/, /\bya29\.[A-Za-z0-9_-]{20,}/,
  ];

  // The kinds of identifier in one value: card, aadhaar, pan, key. Never the value itself.
  function kindsIn(value) {
    const text = String(value || "");
    const kinds = new Set();
    for (const run of text.match(/\d(?:[ -]?\d){11,18}/g) || []) {
      const digits = run.replace(/\D/g, "");
      if (digits.length >= 13 && digits.length <= 19 && luhn(digits)) kinds.add("card");
      if (digits.length === 12 && /^[2-9]/.test(digits) && verhoeff(digits)) kinds.add("aadhaar");
    }
    if (/\b[A-Z]{3}[PCHABGJLFT][A-Z]\d{4}[A-Z]\b/.test(text)) kinds.add("pan");
    if (KEYS.some((pattern) => pattern.test(text))) kinds.add("key");
    return [...kinds].sort();
  }

  // The forms a value is compared in against the planted canaries' hashes; the same as
  // core/browserprefs.forms (a test holds the two together).
  function forms(value) {
    const trimmed = String(value || "").trim();
    const digits = trimmed.replace(/\D/g, "");
    const found = [trimmed, trimmed.toLowerCase(), trimmed.toUpperCase()];
    if (digits.length >= 6) found.push(digits, digits.slice(-10));
    return [...new Set(found)].filter(Boolean);
  }

  // ------------------------------------------------------------- browsing memory's sites
  // The same rule as core/browserprefs.never_kept: a word of four letters or more anywhere in a
  // label, a shorter one at a label's start or end.
  function neverKept(site, never) {
    const parts = siteOf(site).split(/[.-]/);
    return (never || []).find((word) => parts.some((part) => (word.length >= 4 && part.includes(word))
      || part.startsWith(word) || part.endsWith(word))) || "";
  }

  function memoryAllows(address, settings) {
    const url = urlOf(address);
    if (!settings || !settings.memory || !url || !/^https?:$/.test(url.protocol)) return false;
    const host = siteOf(url.href);
    if (neverKept(host, settings.never)) return false;
    return (settings.memory_sites || []).some((site) => host === site || host.endsWith("." + site));
  }

  // Match patterns for the sites browsing memory may read (chrome.scripting matches).
  function memoryMatches(settings) {
    const out = [];
    for (const site of (settings && settings.memory_sites) || []) {
      out.push(`*://${site}/*`, `*://*.${site}/*`);
    }
    return out;
  }

  root.vesperRules = { siteOf, registrable, pageKind, shortcuts, lookalike, luhn, verhoeff,
    kindsIn, forms, neverKept, memoryAllows, memoryMatches };
})();
