---
name: privacy-egress
description: The vesper privacy boundary — sensitivity/PII classification and the egress gate, the secrets vault and trace redaction, retention classes with encryption for CRITICAL/HIGH data, local_only corpus enforcement, and the purge/forget/export commands. Load before writing anything under safety/sensitivity.py, safety/secrets.py or safety/retention.py, before any code that sends data off-machine, before adding a capability with requires_secrets or requires_network, and when handling data classification, encryption, deletion or GDPR-style erasure.
---

# Privacy, secrets and egress

Two independent failure modes live here:

1. **Egress** — sensitive content leaving the machine. Permanent and unrecoverable.
2. **At-rest** — a plaintext trace store that accumulates everything forever.

Your privacy story is incomplete if you gate egress carefully and then store everything in plaintext forever. Both must hold.

---

## 1. The sensitivity gate

**Composition:** NER (`presidio` or spaCy) + regex for structured PII (emails, phones, IDs, card numbers, API keys) + a calibrated topical classifier (health, finance, legal, personal).

Non-negotiable properties:

- **Recall on CRITICAL must approach 1.0. Precision is secondary.** A false negative is permanent and unrecoverable; a false positive costs you one local execution. Threshold accordingly and re-check the threshold whenever the classifier is retrained.
- **The gate lives in the egress path itself, not in the router.** Any provider client call passes through it. This way no routing bug, no planner mistake, and no new entry point can bypass it. A gate that only the router calls is a gate with a hole in it.
- **Per-session sensitivity accumulation.** Individually innocuous turns can become identifying together. Track the session's accumulated level; it only ratchets up.
- The gate's output is a **maximum egress tier**, which the cascade may never exceed (see `model-tiering`).

### The gate as built (Phase 0 step 4, extended in Phase 2 step 6) — a floor, not the full gate

`src/vesper/safety/sensitivity.py`, rules only (~0.1 ms):

| Level | Detected |
|---|---|
| CRITICAL | credentials (redaction patterns + vault values), payment cards (Luhn, first digit 2-6/8), Aadhaar (Verhoeff), PAN, US SSN |
| HIGH | email addresses, phone numbers (Indian mobile, +country code, US format) |

- Called inside `core/providers.stream_chat` before any network I/O, and up front in the orchestrator. Both providers are NORMAL-only, so CRITICAL and HIGH requests are refused — **no override**, because Google's unpaid terms say "Do not submit sensitive, confidential, or personal information".
- CRITICAL spans are masked as `[PII:<kind>]` before `raw_text` is stored, and `text_hash` is computed on the masked text (a hash of text containing a card number could be brute-forced). HIGH content is stored unmasked on local disk.
- **Phase 2 step 6 added free-text personal matters** (`safety/personal.py`: health, money, legal, relationships, identity → HIGH), rules not a model, each binding a category word to the first person. Held-out recall of record **3/6** — a floor, not a guarantee: say so, and never imply the gate is complete. Names of people are not detected (no NER). Numbers and method: `documents/sensitivity-gate.md`.
- **Web addresses** go through `check_address` (whole address, decoded, credential-named query parameters) on every redirect hop; a networked spec must declare `egress: module:function`, shown as `sends` by the confirmation gate.
- **Labelling the history for sensitivity**: raw labels only in `data/sensitivity/`; commit counts, never a paraphrase of a sensitive item (a paraphrase of a health question is still a health question about the owner). Tests use synthetic examples only.
- `Finding`, `SensitivityResult` and `EgressBlockedError` hold kinds and positions only, never matched text.

### Redaction is not a substitute for local execution

Placeholder substitution leaks structure and is frequently reversible from surrounding context. Redaction is defence in depth for logs, **not** an egress strategy. CRITICAL content runs locally or does not run.

| Sensitivity | Max egress tier |
|---|---|
| CRITICAL | local only — never leaves the machine |
| HIGH | hosted small (if the provider has an acceptable retention policy) or local |
| NORMAL | any tier |

**The local tier exists (2026-10-03, `core/local_llm.py`, ceiling CRITICAL):** a HIGH or CRITICAL request that needs a model is answered on this machine; the gate refuses it to every hosted rung before anything is sent. When the local model cannot run safely right now, refuse with a clear message naming the reason. Never relax the ceiling because no local model is available.

### Provider terms set the ceiling too

Current providers (decided 2026-09-15): **Google AI Studio / Gemini API primary, Groq fallback**, both on free tiers.

- **A provider whose terms allow training on submitted content or human review is a NORMAL-only destination.** Google's unpaid Gemini API terms allow this. Do not send HIGH content to it.
- **The fallback inherits the ceiling.** If the primary fails, fall back to Groq only when Groq is also permitted for that sensitivity level. Otherwise surface the failure.
- **Re-check provider terms before raising a ceiling**, and record the decision. A move to paid tiers can change this — it is never assumed.
- **Chat-history exports (`exported_data/`) are bootstrap input and never sent to any API.** Bootstrap embedding and clustering run locally.

---

## 2. Secrets vault

Capabilities need credentials. **Never in spec files, never in traces, never in git.**

- **Storage:** Windows Credential Manager via `keyring`
- **Reference in specs:** `requires_secrets: [openai_api_key]` — names only
- **Injection at handler invocation**, never at spec load, never into the workspace, never into `params_json`
- **Redaction filter on every trace write**, matching known secret values and common patterns (API key formats, bearer tokens, private key headers, connection strings)
- `vesper secrets set / list / rm`; `list` shows **names only**

The redaction filter must run against `raw_text`, `params_json`, `output_preview`, `error`, and `verifier_detail`. **`error` is the one people forget** — stack traces carry arguments, and arguments carry keys.

Never log a secret to stdout, never put one in an exception message, never write one into a manifest or a job row.

### Implementation (built in Phase 0, Step 3)

| Need | Use |
|---|---|
| A handler's credentials | `SecretsVault().require(spec.requires_secrets)` → `dict[str, SecretValue]`; raises `MissingSecretsError` naming every missing secret and the command to fix it |
| The raw string | `secret.reveal()` — **only** at the boundary that sends it (HTTP header, SDK client constructor) |
| Redaction with stored values | `TraceWriter(redactor=SecretsVault().redactor())` — a snapshot; rebuild after secrets change in long-running processes |
| User-facing commands | `vesper secrets set <name>` (hidden input, or `--stdin`), `vesper secrets list` (names only), `vesper secrets rm <name>` (confirms, or `--yes`) |

Enforced by code and tests (`src/vesper/safety/secrets.py`, `src/vesper/cli/secrets.py`):

- `SecretValue` masks itself in `str`, `repr`, f-strings, logging, exception text and `json.dumps(default=str)`; it refuses pickling and hashing. Never unwrap it early "for convenience".
- **No command accepts a value as an argument** (shell history, process list) and **no command prints one** — there is deliberately no `get`.
- Backend errors are re-raised as `VaultError` with the error *type* only; the backend's message is dropped because it can echo the value.
- Plaintext or dummy `keyring` backends (`keyrings.alt`, `fail`, `null`) raise `InsecureBackendError`.
- Values are stripped; empty, multi-line and >1000-character values are rejected before anything is stored.
- Unit tests use `tests/fakes.py:InMemoryBackend` and must never touch the real store. The only real-store test is opt-in (`VESPER_TEST_CREDENTIAL_MANAGER=1`) and uses a throwaway service name.
- `keyring` is imported lazily (~100 ms); `test_cli_startup_does_not_import_keyring` guards CLI latency.
- `getpass` needs a real console: run `vesper secrets set` in PowerShell or the VS Code terminal, not Git Bash/mintty.

---

## 3. Data lifecycle

| Sensitivity | Retention | Storage | Drive sync |
|---|---|---|---|
| CRITICAL | 30 days | Encrypted (SQLCipher, key in Credential Manager) | **Never** |
| HIGH | 180 days | Encrypted | **Never** |
| NORMAL | Indefinite | Plaintext | Yes |
| Artifacts | 90 days, then prune large files | As above | Selective |

- `retention_class` is written on every trace at stage 4, alongside `sensitivity`.
- The nightly retention job runs from the trigger layer (daily 23:00), together with the budget rollup.
- **Backups from the undo journal inherit the sensitivity of their source.** A backup copy of a CRITICAL document in `data/backups/` under a 30-day plaintext policy is a hole.
- `data/` is gitignored. Drive sync excludes CRITICAL and HIGH by class, not by folder convention — folder conventions drift.

### As built (Phase 2 step 7)

`vesper store status|snapshot|encrypt`, `vesper store key new|export|import`, `vesper purge [--before DATE] [--dry-run]`, `vesper forget --trace ID` — see `documents/data-lifecycle.md`. Whole-store SQLCipher encryption (not per-class files: one store, no second reader to forget), encrypt refused until the key is exported, every deletion applied to snapshots too. `--topic` and the nightly job are not built.

### Commands (the plan)

| Command | Behaviour |
|---|---|
| `vesper purge --before <date>` | Time-based deletion |
| `vesper purge --topic <query>` | Semantic match, then delete |
| `vesper export --format jsonl` | Full export, for portability |
| `vesper forget --trace <id>` | Removes the trace, **its embedding, cache entries, and derived training rows** |

**`vesper forget` must be transitive.** Deleting the trace row while leaving its embedding in `trace_vec`, its answer in the cache, and its example in a distillation set is not forgetting. Every derived store needs a documented back-reference so erasure can reach it. Design this in when you add a derived store, not afterwards.

---

## 4. Corpus access control

Directories can be marked `never_index` or `local_only`.

- `never_index` — never read, never chunked, never embedded
- `local_only` — chunks may be retrieved and used locally, but **never included in a prompt sent off-machine**

**Enforced in context assembly, not by convention.** The assembler checks the `local_only` flag on every chunk it is about to include and drops it — with a visible note in the response — when the target tier is off-machine. The `corpus_chunks` table carries `sensitivity` and `local_only` columns precisely so this check is a column read, not a path-prefix guess.

See `retrieval-corpus` for the indexing side.

---

## 5. Encryption notes

- SQLCipher for the CRITICAL/HIGH store; key in Windows Credential Manager, never on disk, never in an env var committed anywhere.
- Consider a separate database file per retention class rather than row-level encryption. Simpler, and it makes "never sync this file" a filesystem-level guarantee.
- Encryption at rest does nothing while the process is running. It protects against a stolen laptop and a synced backup, which are the actual threats here.

---

## 6. Guardrails

- Recall on CRITICAL approaching 1.0; precision secondary
- The gate sits in the egress path, not the router
- CRITICAL never leaves the machine, regardless of cascade exhaustion or budget state
- Redaction is never treated as an egress strategy
- Secrets: vault only — never in specs, traces, git, logs, exceptions, manifests or job rows
- Redaction runs on every trace write, including `error`
- Retention classes enforced by a nightly job, with undo backups inheriting source sensitivity
- `vesper forget` reaches every derived store
- `local_only` enforced in context assembly by column read
- Session sensitivity ratchets up, never down
- **When in doubt, classify higher.** The asymmetry is total: over-classification costs a local execution, under-classification is permanent

## Phase 4: the one written exception to credential parameters on a redirect

**Owner's decision, 2026-09-27.** Hugging Face serves model weights by redirecting to its own CDN with a signed address (`?Expires=...&Signature=...`). That signature is the server's token, not anything of the owner's, so `web.download` may set aside **exactly one rule** (a credential-named query parameter) on a hop that is (1) a redirect **issued by `huggingface.co`** (2) **to** `*.hf.co` or `cdn-lfs.huggingface.co`, and (3) only when the caller passes `signed_redirects` (`downloads.SIGNED_REDIRECTS`: `hf.download`, `vesper voice setup` fetching the speech model the owner approved, pinned by hash in `core/speech.py`, and, since 2026-10-16, `vesper voice speaker NAME` fetching the speaking voice the owner chooses, pinned by hash in `core/voices.py`, and `vesper voice enroll` fetching the speaker model, pinned in `core/speaker_id.py`: the same scope, a command the owner types for files whose hashes are fixed in code; `documents/jarvis-features.md` 1.4 and 3.2). Every other rule still refuses that hop (an email in it, a key format, a non-public host), and every other fetch in vesper still refuses any credential-named parameter. A second exception needs the owner's decision too: never widen this one by convention.

## Phase 4: publishing is the most public egress

`social.post_bluesky` (the owner's one platform): the post's words pass `EgressGate.classify` at
the **NORMAL** ceiling in the read-only plan, before the gate asks; anything above is refused with
the kinds found, with no override. What leaves is declared by `egress:` (the post and the sign-in,
to bsky.social) and shown as `sends`. Sending goes through **`web.post_json`**: the address through
the gate and the public-host check, **no redirect followed on a send**, a capped JSON answer. Its
body is not gate-checked there because it may carry the service's own credentials; the caller
checks its content first. The app password (`bluesky_app_password`) is revealed only as that
sign-in body and never returned, printed or traced; the session token is dropped with the client.

## 2026-10-18: the page on the owner's phone is not egress to a third party

`vesper remote on` (off by default, typed only; `api/remote.py`, decision 12 of
`documents/ui-frontend-decision.md`) lets the owner's own paired phone open the page through their
own `tailscale serve`. Whatever the page shows (any sensitivity: it is the owner's own screen)
then travels between the owner's own devices inside Tailscale's WireGuard tunnel and HTTPS;
Tailscale's coordination servers see which devices talk, never the content. That is why it is
allowed at every level, and why it is the owner's devices only: the owner's own
`Tailscale-User-Login`, never Funnel (the public internet), another tailnet user or a tagged
device. **A relay through someone else's servers (a Telegram or Slack bot, a push service) is
egress**, and would carry nothing above NORMAL: not built, the owner's decision on a new service.
No audio crosses: voice through the page stays on the laptop.
