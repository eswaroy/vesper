"""W06: local exact lookup, or an explicitly requested read-only Google Contacts search."""

from typing import Any
from urllib.parse import urlencode

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gmail, google
from vesper.memory import contacts as address_book
from vesper.memory.contacts import ContactStore, address, checked_text

HOST = "people.googleapis.com"


def local_path():
    return address_book.default_path()


def open_session():
    return gmail.open_session()


def lookup(query: str) -> dict[str, Any]:
    query = checked_text(query)
    found = []
    if address_book.default_path().is_file():
        with ContactStore(key=address_book.store_key()) as store:
            found = store.matches(query)
    listing = "\n".join(f"{c.id}. {c.name}: {', '.join(c.addresses)}" for c in found)
    return {
        "done": f"{len(found)} exact local contact matches. Choose an exact address when "
        f"more than one is listed; none has been selected or sent to.\n{listing}",
        "results": [{"id": c.id, "name": c.name, "addresses": list(c.addresses)} for c in found],
        "count": len(found),
        "communication_sources": [c.source_trace_id for c in found if c.source_trace_id],
        "_sensitivity": "HIGH",
    }


def search_egress(query: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the contact search '{query}' (names and email addresses only)", HOST)]


def google_search(query: str) -> dict[str, Any]:
    query = checked_text(query)
    grant = google.read_grant()
    if grant is None or google.OPTIONAL_SCOPES["contacts"] not in grant.scopes:
        raise google.NotGranted(
            "Google Contacts is optional: run `vesper google auth --with "
            "contacts` yourself at a terminal to grant read-only access"
        )
    session = open_session()

    def search(words: str):
        params = urlencode(
            {"query": words, "pageSize": 30, "readMask": "names,emailAddresses,nicknames"}
        )
        return session.call("GET", f"https://{HOST}/v1/people:searchContacts?{params}")

    try:
        search("")  # Google's documented warm-up: refreshes its contact-search cache.
        answer = search(query)
    except Exception as error:  # noqa: BLE001 - reuse optional-scope diagnosis, never service prose
        refused = google.refused(error, "contacts")
        if isinstance(refused, google.NotGranted):
            raise refused from None
        raise PreconditionError(
            "Google Contacts could not be read; no address was selected"
        ) from None
    results = []
    for entry in (answer.get("results") or [])[:30]:
        person = entry.get("person") or {}
        names = person.get("names") or []
        try:
            name = checked_text(str(names[0].get("displayName") or "")) if names else "Unnamed"
            people = list(
                dict.fromkeys(
                    address(str(a.get("value") or "")) for a in person.get("emailAddresses") or []
                )
            )
        except PreconditionError:
            continue  # never show an address or name containing CRITICAL content
        results.append({"name": name, "addresses": people})
    listing = "\n".join(f"{r['name']}: {', '.join(r['addresses'])}" for r in results)
    return {
        "done": "Google Contacts matches, not selected recipients. Use an exact address "
        f"in the draft, or add a selected address with `vesper contacts add`.\n{listing}",
        "results": results,
        "count": len(results),
        "_sensitivity": "HIGH",
    }
