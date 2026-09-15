"""Redaction: no secret format we know about may reach disk."""

import pytest

from vesper.safety.redaction import MIN_KNOWN_SECRET_LENGTH, Redactor

# Fake credentials are assembled at runtime so no key-shaped literal sits in this file
# (the pre-commit key blocker would rightly reject it).
FAKE = {
    "google_api_key": "AIza" + "B" * 35,
    "groq_key": "gsk_" + "c" * 40,
    "openai_key": "sk-proj-" + "d" * 40,
    "anthropic_key": "sk-ant-" + "e" * 40,
    "xai_key": "xai-" + "f" * 40,
    "github_token": "ghp_" + "g" * 36,
    "aws_access_key": "AKIA" + "H" * 16,
}


@pytest.mark.parametrize(("name", "secret"), FAKE.items())
def test_known_formats_are_redacted(name, secret):
    text = f"my key is {secret} ok"
    assert Redactor().redact(text) == f"my key is [REDACTED:{name}] ok"


@pytest.mark.parametrize(
    "name", ["google_api_key", "groq_key", "anthropic_key", "github_token", "aws_access_key"]
)
def test_keys_glued_to_other_text_are_still_redacted(name):
    # e.g. a log line "GROQ_API_KEYgsk_..." -- a \b boundary would miss this.
    assert Redactor().redact("ENV_VALUE" + FAKE[name]) == f"ENV_VALUE[REDACTED:{name}]"


def test_generic_prefixes_do_not_redact_ordinary_words():
    text = "task-management-dashboard-application and relaxai-" + "q" * 30
    assert Redactor().redact(text) == text


def test_bearer_token_is_redacted():
    text = "Authorization: Bearer " + "t" * 40
    assert Redactor().redact(text) == "Authorization: [REDACTED:bearer_token]"


def test_private_key_block_is_redacted():
    kind = "RSA PRIVATE KEY"
    block = f"-----BEGIN {kind}-----\nMIIEow\nabc\n-----END {kind}-----"
    assert Redactor().redact(f"key:\n{block}\nend") == "key:\n[REDACTED:private_key]\nend"


def test_connection_string_keeps_user_but_hides_password():
    text = "postgres://vesper:" + "hunter2secret" + "@localhost:5432/db"
    assert (
        Redactor().redact(text)
        == "postgres://vesper:[REDACTED:connection_password]@localhost:5432/db"
    )


def test_known_secret_values_are_redacted_longest_first():
    redactor = Redactor({"short": "abcdefgh", "long": "abcdefgh-and-more"})
    assert (
        redactor.redact("x abcdefgh-and-more y abcdefgh") == "x [REDACTED:long] y [REDACTED:short]"
    )


def test_too_short_known_values_are_ignored():
    value = "a" * (MIN_KNOWN_SECRET_LENGTH - 1)
    assert Redactor({"tiny": value}).redact(f"data {value}") == f"data {value}"


def test_ordinary_text_and_ids_are_untouched():
    text = "convert report.pdf to word, trace 8f3a2b9c0d1e4f5a6b7c8d9e0f1a2b3c"
    assert Redactor().redact(text) == text


def test_redaction_is_idempotent():
    redactor = Redactor()
    once = redactor.redact(FAKE["groq_key"])
    assert redactor.redact(once) == once


def test_redact_value_walks_nested_structures():
    value = {"headers": {"auth": FAKE["groq_key"]}, "args": [FAKE["google_api_key"], 3]}
    assert Redactor().redact_value(value) == {
        "headers": {"auth": "[REDACTED:groq_key]"},
        "args": ["[REDACTED:google_api_key]", 3],
    }
