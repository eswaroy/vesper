"""W06: explicitly maintained contacts, never invented recipients."""

import pytest

from vesper.capabilities.errors import PreconditionError


def test_name_alias_and_address_select_only_explicit_contacts(tmp_path):
    from vesper.memory.contacts import ContactStore

    with ContactStore(tmp_path / "contacts.sqlite") as store:
        first = store.add("Rahul", ["rahul.work@example.com"], aliases=["research lead"])
        store.add("Other", ["other@example.com"])
        assert store.resolve("RESEARCH LEAD") == "rahul.work@example.com"
        assert store.resolve("Rahul") == "rahul.work@example.com"
        assert store.get(first).addresses == ("rahul.work@example.com",)
        assert store.resolve("explicit@example.com") == "explicit@example.com"


def test_duplicate_names_and_multiple_addresses_ask_instead_of_selecting(tmp_path):
    from vesper.memory.contacts import ContactStore

    with ContactStore(tmp_path / "contacts.sqlite") as store:
        store.add("Rahul", ["one@example.com"])
        store.add("Rahul", ["two@example.com"])
        store.add("Sam", ["sam.work@example.com", "sam.home@example.com"])
        with pytest.raises(
            PreconditionError, match="Which address.*one@example.com.*two@example.com"
        ):
            store.resolve("Rahul")
        with pytest.raises(PreconditionError, match="Which address.*sam.work@example.com"):
            store.resolve("Sam")
        with pytest.raises(PreconditionError, match="no exact contact"):
            store.resolve("Rahu")


def test_removal_does_not_reuse_ids_or_leave_an_alias(tmp_path):
    from vesper.memory.contacts import ContactStore

    path = tmp_path / "contacts.sqlite"
    with ContactStore(path) as store:
        original = store.add("First", ["one@example.com"], aliases=["lead"])
        assert store.remove(original)
    with ContactStore(path) as store:
        assert store.add("Second", ["two@example.com"]) > original
        with pytest.raises(PreconditionError, match="no exact contact"):
            store.resolve("lead")


@pytest.mark.parametrize(
    "name,addresses",
    [
        ("Team", []),
        ("Bob", ["not-an-address"]),
        ("Bad\nName", ["bob@example.com"]),
        ("Card 4111 1111 1111 1111", ["bob@example.com"]),
    ],
)
def test_invalid_or_critical_contacts_cannot_be_kept(tmp_path, name, addresses):
    from vesper.memory.contacts import ContactStore

    with ContactStore(tmp_path / "contacts.sqlite") as store:
        with pytest.raises(PreconditionError):
            store.add(name, addresses)
        assert store.all() == []


def test_google_contacts_require_explicit_scope_before_any_request(monkeypatch):
    from vesper.capabilities.tools import contacts, google

    monkeypatch.setattr(google, "read_grant", lambda path=None: None)
    monkeypatch.setattr(contacts, "open_session", lambda: pytest.fail("opened Google session"))
    with pytest.raises(PreconditionError, match="--with contacts"):
        contacts.google_search("Rahul")


def test_google_contacts_search_is_bounded_and_never_saves_or_selects_an_address(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from vesper.capabilities.tools import contacts, google

    monkeypatch.setattr(
        google,
        "read_grant",
        lambda path=None: google.Grant((google.OPTIONAL_SCOPES["contacts"],), 0),
    )
    requests = []

    class Session:
        def call(self, method, url, body=None):
            requests.append((method, parse_qs(urlsplit(url).query, keep_blank_values=True)))
            return {
                "results": [
                    {
                        "person": {
                            "resourceName": "people/c1",
                            "names": [{"displayName": "Rahul"}],
                            "emailAddresses": [
                                {"value": "one@example.com"},
                                {"value": "two@example.com"},
                            ],
                        }
                    }
                ]
            }

    monkeypatch.setattr(contacts, "open_session", Session)
    result = contacts.google_search("Rahul")
    assert [r[1]["query"] for r in requests] == [[""], ["Rahul"]]
    assert all(method == "GET" and query["pageSize"] == ["30"] for method, query in requests)
    assert result["results"][0]["addresses"] == ["one@example.com", "two@example.com"]
    assert not contacts.local_path().exists()
