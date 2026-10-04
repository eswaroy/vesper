"""The local web front end (``vesper ui``; plan section 37's ``api/``, 2026-10-04).

One more front door, served to this machine only: a page on 127.0.0.1 that hands typed and
spoken requests to the same ``run_request`` as every other surface, and shows what comes back.
Why it exists ahead of Phase 10, and what it does not do: documents/ui-frontend-decision.md.

- ``access``: who may use the page (127.0.0.1, a one-time launch code, a per-run token).
- ``events``: the stream of what happens, and the questions put to the page.
- ``present``: an outcome as data the page renders, one component per output ``display``.
- ``runner``: the one session thread every request runs on, and the page's way of asking.
- ``server``: the HTTP server itself (standard library only).
"""
