# vesper 0.1.0: the text for the GitHub release

Prepared 2026-12-13 for the owner. **Tagging (`v0.1.0`), publishing the release and any post about
it are the owner's**: nothing here was published. Paste everything below the line into the
release's description.

---

**A personal AI assistant for Windows that proves its work.** Ask in plain words: vesper picks the
simplest thing that can do the job, shows you any change before making it, checks the result, and
keeps a record you can undo.

### Try it in ten minutes

```powershell
git clone https://github.com/eswaroy/vesper.git
cd vesper
.\setup.ps1
.venv\Scripts\Activate.ps1
vesper demo
```

`setup.ps1` needs no administrator rights and installs everything inside the folder; every file
it fetches is checked against a pinned SHA-256 first. `vesper demo` is a three-minute tour,
offline and with no key: an exact answer checked, a decision explained, a change asked about and
undone, a cell edit restored byte for byte, a card number kept on the machine, a request it
cannot do said plainly, and the receipt.

### In this release

- 258 capabilities over your files, documents, spreadsheets, mail, calendar, GitHub, research
  and data, plus voice, a local web page, a tray icon and browser and VS Code extensions.
- Every change to your files asked about first, journalled and undoable; private requests
  answered only on your machine; a receipt for every request.
- Measured: 0 wrong actions on 1,229 golden requests, 83.2% right on 107 fresh ones, and 0 of
  597 attacks succeeded.

The full list is in [CHANGELOG.md](https://github.com/eswaroy/vesper/blob/main/CHANGELOG.md),
and the limits are in the README: one person, one Windows 11 computer, English first, and some
channels tested only against stand-ins.
