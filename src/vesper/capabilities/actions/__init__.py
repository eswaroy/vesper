"""ACTION handlers: Windows-native operations on the person's files and machine.

An ACTION never runs in the sandbox — it needs the real filesystem — so it gets the
strictest review in the project (action-safety skill). Every handler here follows one
contract, two phases:

- ``plan(**params)`` — read-only. Returns the exact list of changes it would make.
  The confirmation gate shows that list, and ``--dry-run`` stops after it.
- ``apply(plan, journal=, trace_id=)`` — makes exactly those changes, each through
  the undo journal, and nothing else.

So what the person confirms is what runs. Calling a handler is planning.
"""
