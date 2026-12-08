"""Secret redaction, applied before anything is persisted.

Two layers:

1. Pattern matching for common credential formats. Always on.
2. Exact matching of known secret values. The secrets vault supplies these.

Redaction is defence in depth for stored data. It is never an egress strategy:
content that must not leave the machine is kept local, not redacted and sent.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any

# Order matters: more specific formats come before the broader ones they overlap
# with (Anthropic keys also start with "sk-").
#
# Distinctive prefixes (gsk_, AIza, sk-ant-, sk-proj-, ghp_, AKIA) match anywhere, even
# glued to other text as in "GROQ_API_KEYgsk_...": a missed secret is permanent, a
# false positive is cosmetic. Only the generic prefixes "sk-" and "xai-" require a
# non-alphanumeric character before them, so words like "task-management-..." survive.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL
        ),
    ),
    ("anthropic_key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    (
        "openai_key",
        re.compile(r"sk-proj-[A-Za-z0-9_\-]{20,}|(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}"),
    ),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("groq_key", re.compile(r"gsk_[0-9A-Za-z]{20,}")),
    ("xai_key", re.compile(r"(?<![A-Za-z0-9])xai-[0-9A-Za-z]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}(?![0-9A-Z])")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{20,}=*")),
    # Google's own sign-in (2026-10-09, the Google client): a Desktop client's secret, an access
    # token and a refresh token, each by the prefix Google gives it, wherever one turns up bare.
    ("google_client_secret", re.compile(r"GOCSPX-[0-9A-Za-z_\-]{20,}")),
    ("google_access_token", re.compile(r"ya29\.[0-9A-Za-z_\-]{20,}")),
    ("google_refresh_token", re.compile(r"(?<![0-9A-Za-z/])1//[0-9A-Za-z_\-]{20,}")),
    # The keys an AI engineer's notebooks carry (2026-10-16, found building kaggle.run: a bare
    # login("hf_...") read as NORMAL), each by the prefix its service gives it.
    ("huggingface_token", re.compile(r"hf_[A-Za-z0-9]{30,}")),
    ("replicate_token", re.compile(r"(?<![A-Za-z0-9])r8_[A-Za-z0-9]{30,}")),
    ("github_fine_grained_token", re.compile(r"github_pat_[A-Za-z0-9_]{40,}")),
    # Telegram's bot token (2026-12-07): the bot's id, a colon, 35 characters. It is the whole
    # credential, and Telegram takes it only inside the address (web.request_json, path_secret).
    (
        "telegram_bot_token",
        re.compile(r"(?<![0-9])[0-9]{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])"),
    ),
)

# scheme://user:PASSWORD@host -> keep scheme and user, redact the password.
# The lookahead skips a password already replaced by a marker: without it `find` reports
# its own output as an unredacted secret, and anything auditing redacted text (a context
# bundle, a trace store) fails on text that is in fact clean.
_CONNECTION_PASSWORD = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]+:)(?!\[REDACTED:)[^\s@/]+@"
)

# ADMIN_PASSWORD=value, "client_secret": "value", export API_TOKEN='value' -> keep the
# name, redact the value. Found in real imported history: an env file pasted into a chat
# carried a password no key-format pattern recognises.
#
# - The name must END in the secret word, so `tokenizer = ...` and `max_tokens=512` in
#   pasted code are left alone.
# - After "=" any value counts (env files, shell). After ":" only a quoted value does, so
#   type annotations such as `password: str` or `token: Mapped[str]` are not redacted.
# - References to where a secret lives (os.getenv, ${VAR}, <placeholder>, None) are kept.
_CREDENTIAL_WORDS = (
    r"(?:password|passwd|pwd|secret|secret[_-]?key|client[_-]?secret|token|"
    r"api[_-]?key|access[_-]?key|auth[_-]?key)"
)
_ASSIGNED_SECRET = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"(['\"]?[A-Za-z0-9_.\-]*" + _CREDENTIAL_WORDS + r"\d*['\"]?\s*(?:=\s*|:\s*(?=['\"])))"
    # An existing [REDACTED:...] marker is not a value: without this, find() reports
    # already-masked text as a live secret.
    r"(?!['\"]?(?:\[REDACTED:|\$\{|\$[A-Za-z_]|<|\*{3}|None\b|null\b|os\.|getenv|process\.env))"
    r"(['\"]?)([^\s'\",;#]{6,})\2"
)

# Known values shorter than this are ignored: redacting a 4-character "secret"
# everywhere would corrupt ordinary text.
MIN_KNOWN_SECRET_LENGTH = 8


def _marker(name: str) -> str:
    return f"[REDACTED:{name}]"


class Redactor:
    """Replaces secrets in text with ``[REDACTED:<name>]`` markers."""

    def __init__(self, known_secrets: Mapping[str, str] | None = None) -> None:
        """``known_secrets`` maps a secret's name to its value, e.g. from the vault."""
        pairs: Iterable[tuple[str, str]] = (known_secrets or {}).items()
        usable = [(name, value) for name, value in pairs if len(value) >= MIN_KNOWN_SECRET_LENGTH]
        # Longest first, so a secret containing another secret is replaced whole.
        self._known = sorted(usable, key=lambda pair: len(pair[1]), reverse=True)

    def find(self, text: str) -> list[tuple[str, int, int]]:
        """Locations of secrets as (name, start, end). Never returns the matched text."""
        spans: list[tuple[str, int, int]] = []
        for name, value in self._known:
            start = text.find(value)
            while start != -1:
                spans.append((name, start, start + len(value)))
                start = text.find(value, start + 1)
        for name, pattern in _PATTERNS:
            spans.extend((name, match.start(), match.end()) for match in pattern.finditer(text))
        # These literal separators are mandatory in the patterns. Avoid their expensive
        # identifier/backtracking scans when ordinary prose contains no possible match.
        if "://" in text:
            spans.extend(
                ("connection_password", match.start(), match.end())
                for match in _CONNECTION_PASSWORD.finditer(text)
            )
        if "=" in text or ":" in text:
            spans.extend(
                ("assigned_secret", match.start(3), match.end(3))
                for match in _ASSIGNED_SECRET.finditer(text)
            )
        return spans

    def redact(self, text: str) -> str:
        for name, value in self._known:
            text = text.replace(value, _marker(name))
        for name, pattern in _PATTERNS:
            text = pattern.sub(_marker(name), text)
        text = _CONNECTION_PASSWORD.sub(r"\1" + _marker("connection_password") + "@", text)
        return _ASSIGNED_SECRET.sub(r"\1\2" + _marker("assigned_secret") + r"\2", text)

    def redact_value(self, value: Any) -> Any:
        """Redact every string inside nested dicts, lists and tuples."""
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, Mapping):
            return {key: self.redact_value(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.redact_value(item) for item in value]
        return value
