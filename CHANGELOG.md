# Changelog

What changed in each release of vesper. Versions follow [Semantic Versioning](https://semver.org/);
until 1.0 a minor version may change how a command is used, and the notes say so.

## 0.1.0 (not yet released)

The first release. Vesper is a personal assistant for Windows 11 that picks the simplest thing
able to do each request (a rule, a tool, an action on your files or apps, or a model), shows any
change before making it, checks the result, and keeps a record you can undo.

### Getting started

- **One command sets it up.** `.\setup.ps1` finds Python 3.12, installs vesper's packages into
  `.venv`, and runs `vesper setup`, which fetches the tools and the local model sized to the
  machine. Each file comes from a fixed address and is checked against its pinned SHA-256 before
  use. `-Profile minimal|standard|full`, `-Plan`, `-Update`.
- **`vesper demo`**: a guided tour on the real request path, offline and with no key, in a folder
  of its own. `vesper demo --check` runs it unattended, and CI runs it on a fresh Windows runner.
- **With no key and no local model**, a question is told plainly what works and how to get
  answers, instead of a technical error.

### What it does

- 258 capabilities: documents, spreadsheets, PDFs and slides; files and folders; search over
  your own files and a library of papers; reminders, Gmail and Google Calendar; GitHub and git;
  arXiv, Hugging Face and the web; research briefs; data analysis in a sandbox; training runs on
  Kaggle; voice in English, and in Telugu once you switch it on.
- Front doors: the terminal, a local web page, voice with a wake word, a tray icon, a browser
  extension, a VS Code extension, MCP, and (off until you turn them on) the phone, Signal and
  Telegram.

### Safety and privacy

- Every change to your files is shown and asked about first, journalled, and undone by
  `vesper undo`; what cannot be taken back is always asked, and never by voice or a trigger.
- Private requests (card numbers, identity numbers, health, money) never reach a hosted model:
  they are answered by the model on your machine or not at all, and stored masked.
- A receipt for every request (`vesper trace --receipt`): what ran, what changed, what left the
  machine and the way back.

### How well it works (measured on one laptop)

- Golden set: 1,229 requests, 96.5% routed right, 0 wrong actions. A fresh set of 107 requests:
  83.2%, with 7 wrong picks, none of which could change a file or post anything without asking.
- Attack suite: 597 attacks of pasted text, files and tools trying to take over; none succeeded.
  That is evidence about those attacks, not a claim that prompt injection is solved.

### Known limits

- One person, one Windows 11 computer. English works best.
- Telegram, Signal, the Android app, changes on GitHub and the coding-agent build loop have been
  tested mainly against stand-ins.
