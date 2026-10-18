"""Tools vesper's capability factory wrote and the owner approved (2026-10-18; ``factory/``).

Empty until the owner types ``vesper factory approve``: nothing here is written any other way.
Each module came from a proposal that passed its own tests, the mutation gate and its logged
requests in the Docker sandbox, then the golden set; its spec is in ``specs/made/``, its tests
in ``tests/made/`` and its provenance in ``manifests/capabilities/``. Every run of one is in the
sandbox under its guard (``core/executor.MADE_PACKAGE``): its run folder only, no network, no
programs. ``vesper factory rollback ID`` takes one out.
"""
