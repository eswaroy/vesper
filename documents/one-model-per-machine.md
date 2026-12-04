# One local model per machine (top-tier B3)

Branch `tt-b3-gpu`, 2026-12-04. The owner chose "share one model" over the plan's other
reading of B3 (more of the card for the one model): every vesper process reuses one
`llama-server` instead of starting its own.

## What was wrong

Every vesper process (the page, the tray, `vesper voice`, `vesper core`, a job worker started
on its own) built its own `core/local_llm.LocalModel`. Each one started its own `llama-server`
when a request needed the local model. Each server had its own job object and its own watchdog,
and none knew the others existed. The card is 2 GB. One Qwen3.5-2B Q4 server needs about
1,459 MiB, and the watchdog stops a server above 92% of the card (1,884 MiB).

Measured before the change (`vesper eval --model-sharing`, AC power, three runs, two processes
asking one short NORMAL question at the same moment):

| Run | Servers | Server memory | Answered on | First words | Card | What happened |
|---|---|---|---|---|---|---|
| 1 | 1 | 1,900 MB | GPU, one refused | 13.7 s | 1,455 MiB | one request: `LocalModelUnavailable` |
| 2 | 2 | 4,228 MB | GPU + GPU | 11.4 / 12.8 s | 1,893 MiB | past the 92% stop line |
| 3 | 0 | 0 | none | none | 0 | both `ProviderError`: each watchdog stopped its own server |

Two vesper windows asking the local model together could get one answer, both answers on an
over-full card, or no answer.

## What was built

- **`core/llmlease.py`.** One SQLite file, `data/llm/lease.sqlite`, holding pids, ports, model
  ids, devices and times. It never holds a request, a prompt or an answer (tested).
  - The process that starts a family's server **publishes** it.
  - Any other vesper process **borrows** that server instead of starting a copy.
  - A row whose process has gone is dropped by the next reader.
  - A borrower's requests are counted as **use** (`in_use`, `last_used`), so the owner never
    idles out a model another process is using.
  - Only one process starts a family at a time (`starting`). The lock is an empty SQLite file
    held in an exclusive transaction, which the operating system releases if the process dies.
    A second process waits for the start, then borrows. After the wait it is refused and says
    why (`Busy`, then `LocalModelUnavailable`).
- **`LocalModel(lease=)`** (`local_llm.shared()` passes one):
  - **Borrowing needs three checks.** The lease's process must be alive. The port's listener
    must be the pinned `llama-server` program: Windows' TCP table gives the owning pid, its
    image path must equal `KNOWN_BINARIES`' `llama_server` or `llama_server_cpu`. And
    `/v1/models` must give the model id the lease names. Any other program on that port, or a
    port that has been reused, is never sent a prompt.
  - **The server stays its owner's.** The job object, the watchdog, the safety limits and the
    step-down ladder are unchanged. The server ends when its owner exits.
  - **A borrower's `stop()` only lets go.** `status()` says `borrowed_from`, and the tray's menu
    says "shared from another vesper window" and offers no unload, since letting go frees
    nothing.
  - **A different family in another process is left alone.** It starts its own server, as
    before (one family at a time per process).
- **`vesper eval --model-sharing`** (`eval/sharing_bench.py`). The measurement above, run twice:
  each process alone, then with one lease in a temporary folder. Numbers only; nothing leaves
  the machine.

## Measured after (same bench, same three runs)

| Run | Servers | Server memory | Answered on | Borrowed | First words | Card |
|---|---|---|---|---|---|---|
| 1 | 1 | 1,001 MB | GPU + GPU | 1 | 6.6 / 7.5 s | 1,455 MiB |
| 2 | 1 | 987 MB | GPU + GPU | 1 | 6.5 / 7.4 s | 1,455 MiB |
| 3 | 1 | 997 MB | GPU + GPU | 1 | 6.4 / 7.3 s | 1,455 MiB |

Both requests were answered on the GPU every time, by one server, with the card at the level
one server needs. The first-word times include loading the model from cold. They are
faster because one load is no longer competing with another for the card and the disk. The
borrower's answer comes about 0.9 s after the owner's, because one server answers one request
at a time.

## Limits (said, not hidden)

- **If the owner exits while a borrower's request is under way, that request fails.** The next
  request starts its own server.
- **Two processes share one server's prompt cache** (B5's `cache_ram_mib`), so their prompts
  can evict each other. B5's measured gain is for one process.
- **Requests queue at one server.** One slot answers one request at a time; the second waits.
- **Live only on AC with nothing else using the card.** Not measured on battery, and not
  measured with the owner's real windows open together. That is the owner's to try.
- The listener check is Windows' own (`GetExtendedTcpTable`, `QueryFullProcessImageNameW`). It
  was checked live: a Python socket's owner read as python.exe and was refused, and a free port
  read as no listener.

## Nothing else changed

Routing, the gate, egress and the cascade are unchanged: the local rung is reached exactly as
before, and only which process's server answers differs. No golden line is needed. The local
model's readings still never dispatch.
