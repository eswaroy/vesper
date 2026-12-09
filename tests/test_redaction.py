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
    "google_client_secret": "GOCSPX-" + "i" * 28,
    "google_access_token": "ya29." + "j" * 60,
    "google_refresh_token": "1//" + "k" * 60,
    "huggingface_token": "hf_" + "m" * 34,
    "replicate_token": "r8_" + "n" * 37,
    "github_fine_grained_token": "github_pat_" + "p" * 82,
    "telegram_bot_token": "123456789" + ":" + "AA" + "q" * 33,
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


# ------------------------------------------------------------------ secret-named assignments
# Found in real imported history: an env file pasted into a chat carried an admin password
# that no key-format pattern recognised. Values are assembled at runtime so no
# credential-shaped literal sits in this file.
FAKE_PASSWORD = "Hunter" + "2secret" + "@123"


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        (f"APP_DB_PASSWORD={FAKE_PASSWORD} # comment", "APP_DB_PASSWORD="),
        (f"export API_TOKEN='{FAKE_PASSWORD}'", "export API_TOKEN='"),
        (f'"client_secret": "{FAKE_PASSWORD}"', '"client_secret": "'),
        (f"db_password: '{FAKE_PASSWORD}'", "db_password: '"),
        (f"SECRET_KEY = {FAKE_PASSWORD}", "SECRET_KEY = "),
        (f"aws_access_key={FAKE_PASSWORD}", "aws_access_key="),
    ],
)
def test_secret_named_assignments_keep_the_name_and_lose_the_value(line, kept):
    redacted = Redactor().redact(line)
    assert FAKE_PASSWORD not in redacted
    assert kept in redacted
    assert "[REDACTED:assigned_secret]" in redacted


@pytest.mark.parametrize(
    "code",
    [
        "tokenizer = AutoTokenizer.from_pretrained('bert-base-uncased')",
        "outputs = model.generate(max_new_tokens=512)",
        "password: str = Field(min_length=12)",
        "token: Mapped[str] = mapped_column(String(64))",
        'password = os.getenv("ADMIN_PASSWORD")',
        "API_KEY=${GEMINI_API_KEY}",
        "token = None",
        "PASSWORD=<your-password-here>",
        "pwd=abc",  # too short to be worth a false positive
    ],
)
def test_code_that_merely_mentions_a_secret_is_left_alone(code):
    assert Redactor().redact(code) == code


def test_assigned_secrets_are_found_without_returning_the_value():
    text = f"ADMIN_PASSWORD={FAKE_PASSWORD}"
    ((name, start, end),) = Redactor().find(text)
    assert name == "assigned_secret"
    assert text[start:end] == FAKE_PASSWORD  # the span covers the value, not the name


def test_an_already_masked_assignment_is_not_reported_as_a_secret():
    # Found while verifying a cleanup: the mask itself looked like a 26-character value.
    redactor = Redactor()
    once = redactor.redact(f"APP_DB_PASSWORD={FAKE_PASSWORD}")
    assert redactor.find(once) == []
    assert redactor.redact(once) == once


@pytest.mark.parametrize(
    "text",
    [
        "DATABASE_URL = postgres://user:s3cret-value@localhost:5432/app",
        "mongodb+srv://admin:another-one@cluster0.example.net/db",
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345",
        'ADMIN_PASSWORD="hunter2-not-real"',
        '"client_secret": "abc123def456ghi789"',
        "token " + "ya29." + "j" * 60 + " refresh " + "1//" + "k" * 60,
        "secret " + "GOCSPX-" + "i" * 28,
    ],
)
def test_redaction_is_idempotent_for_every_pattern(text):
    """Redacting twice changes nothing, and find() never reports its own markers.

    Found by code.context_bundle: the connection-string pattern matched the marker it
    had just written, so a bundle that was in fact clean failed its no-secrets check.
    Anything that audits already-redacted text depends on this.
    """
    redactor = Redactor()
    once = redactor.redact(text)
    assert once != text  # the sample really does carry a secret
    assert redactor.find(once) == []
    assert redactor.redact(once) == once
