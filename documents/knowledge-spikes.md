# Knowledge spikes (P0 of the knowledge-memory plan)

Throwaway measurements that settle a design question before the design depends on it. Each row is
a number and a decision. **Measured** means on this laptop, with the power state stated. Spike
scripts are not kept in the repository.

| # | Question | State | Result | Decision |
|---|---|---|---|---|
| S1 | How large can the context be? | done (before P0) | 4,096 / 6,144 fit `Limits`, 8,192 does not (plan section 8) | Default 4,096, deep mode 6,144 |
| S2 | Which reranker fits on the CPU? | needs a download | | P4 |
| S3 | Which parser keeps maths? | needs downloads | | P3 |
| S4 | Which model of at most 2B is most faithful? | needs downloads | | P5 |
| S5 | What decides if a passage supports a sentence? | needs a labelled set and a conversion | | P5 |
| S6 | Do GPU and CPU vectors agree? | not run yet | | P3 |
| S7 | Encrypted store at 150,000 chunks | **done** | below | Encrypted store, RAM matrix: as planned |
| S8 | Which embedder and dimension? | needs the knowledge slice | | P3, P4 |
| S9 | What chunk size? | needs the knowledge slice | | P3 |
| S10 | Can a sealed worker reach only vesper's proxy? | **done** | below | Internal network plus a relay |

## S7. Encrypted store at 150,000 chunks

Measured 2026-11-08, **battery**, synthetic: SQLCipher, 150,000 chunks of about 170 words drawn from
a 30,000-word vocabulary with Zipf weights, 150,000 x 1,024 float32 vectors as BLOBs.

| What | Result | Bar |
|---|---|---|
| Build, one transaction per 2,000 | 43.9 s, 976 MiB on disk | |
| Load the whole matrix into RAM | **3.83 s**, 0.55 GiB of free RAM used | under 10 s: pass |
| Dense search, top 60, in RAM | p50 12.7 ms, p95 15.1 ms (30 queries) | |
| FTS5 BM25, top 60, under SQLCipher | **p50 5.1 ms, p95 25.1 ms**, max 35.4 ms (40 OR queries of 2-5 terms) | p95 under 300 ms: pass |

Free RAM was 4.06 GiB before the load and 3.53 GiB after, so the plan's 1.5 GiB guard has room.
Random text is not a book: real term distributions will differ, so P4 measures on real chunks.

## S10. Can a sealed worker reach only vesper's model proxy?

Measured 2026-11-08 with the `vesper-sandbox` image and stand-ins: a listener on the host's
127.0.0.1 (standing for the proxy that will call `core/providers.stream_chat`), a Docker
`--internal` network, a small TCP relay container on both that network and the default bridge
forwarding to `host.docker.internal`, and a worker on the internal network only, with
`--cap-drop ALL`, `--read-only`, `no-new-privileges` and user 65534.

| From the worker | Result |
|---|---|
| The relay's address | reached the stand-in (`proxy-ok`) |
| `host.docker.internal` directly | refused |
| 1.1.1.1:443 | refused |
| A DNS name on the internet | refused (no resolution) |

Decision: P10's free-model worker gets an internal network and a relay as its one way out. The key
stays on the host, because the worker only ever speaks to the proxy. The real proxy is P10's work,
and it must still check every request as `stream_chat` does.
