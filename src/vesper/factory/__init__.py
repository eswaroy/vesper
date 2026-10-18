"""The capability factory: vesper writes its own tools, and nothing exists until the owner
approves it (the plan's Phases 7 and 8, Flywheel A; built 2026-10-18 as feature 10 of the
engineer features, documents/engineer-features.md section 10).

The flow, each step its own module:

1. ``gaps``: the wish list (instructions nothing could do, live rows only) grouped by meaning
   on this machine (HDBSCAN over the resolver's own stored vectors, far members pruned); a
   group is actionable at three separate conversations, and only when it asks for a TOOL.
2. ``generate``: one hosted model writes a tool, its tests and the words it answers, from the
   group's requests (NORMAL ones only leave the machine) and vesper's own catalogue; vesper
   builds the spec itself (its class, side effects, handler and checks are never the model's).
3. ``scan``: the code is read before anything runs it: the standard library only (a fixed
   list), no network, no programs, no deleting, no eval, nothing at import time.
4. ``validate``: in the Docker sandbox only (``safety/sandbox/docker.py``): its own tests, the
   same tests against small mutations of the code (they must catch most), and the logged
   requests themselves, routed and run as the owner asked them.
5. ``approve``: typed by the owner at their terminal, never from words, a page or a voice; the
   golden set run with and without it (a new wrong decision refuses it); then, and only then,
   the files are written into vesper's tree (``capabilities/made/``, its spec, its tests and a
   manifest), where the registry finds them at the next start.

Two boundaries are permanent. **Invariant 9**: the factory writes capabilities, never core
logic; nothing it writes lands outside ``capabilities/made``, ``capabilities/specs/made``,
``tests/made`` and ``manifests/capabilities``. **Invariant 7**: what it writes is untrusted
until sandboxed, tested and approved; quarantined code lives in ``data/factory/`` (never on
vesper's import path, never loaded by the registry) and runs only in a container; approved,
it still runs under the sandbox's guard (its run folder only, no network, no programs).
"""
