"""The two exceptions a capability handler may raise on purpose.

The executor tells them apart even across a process boundary (the sandbox reports
an exception by class name), and the difference decides what happens next:

- ``PreconditionError`` — the capability **cannot run**: the input file is corrupt,
  a required program is missing. A retry or a stronger tier will not fix it, so it
  is surfaced to the person at once and never repaired or escalated.
- ``CapabilityError`` — the capability **ran and failed**. Verification-style repair
  may apply.

Anything else a handler raises is a bug in the handler, reported as such.

Keep this module dependency-free: it is imported inside every sandboxed handler.
"""


class PreconditionError(Exception):
    """The capability cannot run on this input. Never repaired or escalated."""


class CapabilityError(Exception):
    """The capability ran and failed."""
