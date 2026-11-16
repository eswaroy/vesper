"""Check a vesper receipt with nothing but the file (signature capability S1).

    python -m vesper.safety.receipts RECEIPT.json [--fingerprint "abcd ef01 ..."]

A receipt is what ``vesper trace ID --receipt`` shows, the commitments of the request's rows in
vesper's tamper-evident ledger, and the ledger's heads, signed with the owner's Ed25519 key.
This module needs only the standard library and ``cryptography``: no vesper home, database or
vault, so it runs the same on a second machine (or copied out of the package on its own).

A good signature proves the receipt was made by whoever holds that key and has not changed
since. That it is the owner's key is learnt only by comparing the fingerprint with one the
owner gave you another way (``vesper ledger key`` prints it): pass it as ``--fingerprint``.
"""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

FORMAT = "vesper-receipt/1"


def canonical_bytes(body: dict[str, Any]) -> bytes:
    """What is signed: every field but the signature, sorted, compact, UTF-8."""
    unsigned = {k: v for k, v in body.items() if k != "signature"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def fingerprint(public: bytes) -> str:
    """The public key's SHA-256, first 128 bits, in groups of four hex digits."""
    digest = hashlib.sha256(public).hexdigest()[:32]
    return " ".join(digest[i : i + 4] for i in range(0, 32, 4))


def check(body: Any, expected_fingerprint: str | None = None) -> list[str]:
    """Why the receipt does not verify; empty when it does."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(body, dict) or body.get("format") != FORMAT:
        return [f"not a {FORMAT} receipt"]
    try:
        public = base64.b64decode(body["public_key"], validate=True)
        signature = base64.b64decode(body["signature"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(public)
    except (KeyError, ValueError, TypeError):
        return ["the receipt's key or signature cannot be read"]
    problems = []
    if fingerprint(public) != body.get("fingerprint"):
        problems.append("the fingerprint written in the receipt is not its key's")
    wanted = " ".join(expected_fingerprint.split()) if expected_fingerprint else None
    if wanted is not None and wanted.replace(" ", "") != fingerprint(public).replace(" ", ""):
        problems.append("the receipt was signed by a different key than the fingerprint given")
    try:
        key.verify(signature, canonical_bytes(body))
    except InvalidSignature:
        problems.append("the signature does not verify: the receipt was changed after signing")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vesper.safety.receipts",
                                     description="Check a vesper receipt's signature.")  # fmt: skip
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--fingerprint", help="the owner's key fingerprint, learnt another way")
    args = parser.parse_args(argv)
    try:
        body = json.loads(args.receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.stderr.write(f"cannot read {args.receipt}: {type(error).__name__}\n")
        return 2
    problems = check(body, args.fingerprint)
    out = sys.stdout
    if problems:
        for problem in problems:
            out.write(f"NOT VALID: {problem}\n")
        return 1
    compared = "" if args.fingerprint else " (no fingerprint given to compare with)"
    out.write(f"Valid: signed by key {body['fingerprint']}{compared}.\n")
    out.write(f"Request {str(body.get('trace', ''))[:8]}, made {body.get('made')}; "
              f"{len(body.get('rows', []))} rows committed in the ledger.\n")  # fmt: skip
    for line in body.get("lines", []):
        out.write(f"  {line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
