# Week 0 — Environment Spike Results

**Date:** 2026-09-15 · **Machine:** ASUS Zenbook Duo UX482, Windows 11, 16 GB RAM
**Rule followed:** all dependencies project-local — Python packages in `.venv/`, standalone programs in `tools/` (gitignored, not registered in Windows).

## Installed

| Dependency | Version | Location | How |
|---|---|---|---|
| Python | 3.12.9 | `.venv/` | `py -3.12 -m venv .venv` |
| SQLite | 3.45.3 | Python stdlib | FTS5 ✅ · extension loading ✅ (needed for sqlite-vec) |
| FFmpeg | 7.1 (gyan.dev essentials) | `.venv/` | `pip install imageio-ffmpeg` — binary via `imageio_ffmpeg.get_ffmpeg_exe()` |
| pandoc | 3.9 | `.venv/` | `pip install pypandoc_binary` — binary via `pypandoc.get_pandoc_path()` |
| pdf2docx | latest | `.venv/` | `pip install pdf2docx` (pulls PyMuPDF) |
| LibreOffice | 26.2.6 (mature branch) | `tools/libreoffice/` (1.5 GB) | Official MSI, SHA-256 verified, administrative extract (`msiexec /a`). Not registered in Windows |

**Deferred by decision:** OCR → RapidOCR in `.venv/`, installed in Phase 4 (replaces Tesseract).
**Not installed:** Docker backend work waits for Phase 7 (Docker Desktop is already present on the machine).

## Measured results

Median of 3 warm runs.

| Conversion | Tool | p50 | Correct? |
|---|---|---|---|
| Markdown with table → DOCX | pandoc | **69 ms** | ✅ table preserved |
| 3 s MP4 → WebM (VP9) | FFmpeg | **1,059 ms** | ✅ |
| DOCX (4 pages, table) → PDF | LibreOffice, new process per call | **6,514 ms** (max 7,389) | ✅ |
| PDF → DOCX | LibreOffice (`writer_pdf_import`) | **6,597 ms** | ❌ **table lost** — imported as positioned text boxes |
| PDF → DOCX | pdf2docx | **2,036 ms** | ✅ table preserved |
| One-line TXT → PDF | LibreOffice, new process per call | **4,858 ms** | ✅ — this is almost entirely process startup |

## Findings that change Phase 1

1. **Do not use LibreOffice for PDF → DOCX.** It produces non-editable text boxes, which defeats the purpose ("make report.pdf editable"). Use **pdf2docx** for PDF → DOCX. LibreOffice remains the right tool for office ↔ office and anything → PDF. Plan §10 and §33 updated.
2. **LibreOffice must run as one persistent process, not one process per conversion.** ~4.9 s of the ~6.5 s is startup. Spawning per call breaks the latency budget and would make `doc.convert` feel slower than doing it by hand. Phase 1 design: start LibreOffice once in headless listener mode and reuse it (e.g. the `unoserver` package, installable in `.venv/`), with a restart-on-failure guard. Re-measure after.
3. **Plan's example `cost_model` for `pdf.to_docx` (p50 2,200 ms, precondition `soffice`) was a guess.** First measured value: p50 ≈ 2,000 ms via pdf2docx, precondition is the Python package, not `soffice`.
4. **Isolated LibreOffice profile:** every call passes `-env:UserInstallation=file:///C:/Users/dell/Desktop/vesper/tools/libreoffice-profile`, so Vesper never touches or conflicts with a normal LibreOffice user profile.
5. **ripgrep is not installed.** The `rg` seen in the shell is a Claude Code shim, not a program Vesper can call. `fs.search` (starter #5) starts with `pathlib` + Python content search; add a ripgrep binary only if measured search latency requires it.
6. **License note for the Phase 10 open-source release:** pdf2docx depends on PyMuPDF, which is AGPL-licensed. Fine for personal use; the release license must be AGPL-compatible or PDF → DOCX needs a different backend by then.

## AI providers (decided 2026-09-15)

| Role | Provider | Notes |
|---|---|---|
| Primary | **Google AI Studio (Gemini API)** | Free tier to start |
| Fallback | **Groq** | Used when the primary errors, times out, or hits a rate limit |

Both are off-machine. Model IDs are pinned in Phase 0 Step 4 by listing the models each key can access, not from memory.

**Privacy consequence — applies until paid tiers are used:** Google's terms for the *unpaid* Gemini API allow submitted content to be used to improve Google's products, including human review. Under the plan's egress rules that makes the free tier unacceptable for anything above NORMAL sensitivity:
- **CRITICAL** — never leaves the machine (unchanged)
- **HIGH** — must not go to a free-tier provider whose terms allow training or human review
- **NORMAL** — may go to either provider

Check Groq's current data-retention terms before sending it anything above NORMAL. And keep the Phase 0 bootstrap analysis **fully local** (bge-small embeddings + clustering on CPU): your exported chat history must not be sent to either API.

## Week 0 exit criterion

- [x] Five open questions answered in writing
- [x] AI providers chosen
- [x] Every starter binary has converted a real file (LibreOffice, pandoc, FFmpeg; pdf2docx added)
- [x] Chat export present (`exported_data/claude/`, gitignored). ChatGPT export: requested, expected in a few days. **Decision:** Phase 0 bootstrap proceeds with the Claude export only; the importer handles each source separately, and clustering is re-run when the ChatGPT export arrives

**Week 0: complete.** Next: Phase 0, Step 1 — project skeleton.
