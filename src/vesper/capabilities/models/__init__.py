"""MODEL capabilities: a prompt, a parser and a verifier; the model path does the rest.

Each handler here is an object with ``messages(params)``, ``parse(text, params)`` and
``max_tokens`` (``core/executor.py``, MODEL). Prompts are versioned with the handler: a prompt
change is a capability version bump and needs its own measurement (model-tiering skill).
"""
