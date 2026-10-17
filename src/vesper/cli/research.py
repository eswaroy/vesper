"""``vesper research`` — the research radar: what is followed, following and stopping, and the
digest (2026-10-17, feature 2 of the engineer features).

    vesper research                     what is followed, and when the last digest was (no network)
    vesper research follow TOPIC        follow papers on a topic ("speculative decoding")
    vesper research follow OWNER/NAME   watch a GitHub repository's releases
    vesper research unfollow TOPIC      stop following a topic or a repository
    vesper research digest              what is new: arXiv, Hugging Face's daily papers, GitHub

The same in words: "follow papers on speculative decoding", "watch releases of
vllm-project/vllm", "what's new on my research topics". Each command runs the capability's own
handler (``capabilities/tools/research.py``).
"""

import argparse
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "research", help="the research radar: topics followed, repositories watched, what's new",
        description="List what the research radar follows, follow or stop following a topic or "
        "a repository's releases, or give the digest of what is new.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="research_command", metavar="<action>")
    listed = sub.add_parser("topics", help="what is followed (no network)")
    listed.set_defaults(handler=_topics)
    follow = sub.add_parser("follow", help="follow a topic's papers, or owner/name's releases")
    follow.add_argument("what", nargs="+", help='a topic ("speculative decoding") or owner/name')
    follow.set_defaults(handler=_follow)
    unfollow = sub.add_parser("unfollow", help="stop following a topic or a repository")
    unfollow.add_argument("what", nargs="+", help="the topic or owner/name, as followed")
    unfollow.set_defaults(handler=_unfollow)
    digest = sub.add_parser("digest", help="what is new on what is followed (network)")
    digest.set_defaults(handler=_digest)
    parser.set_defaults(handler=_topics)


def _refused(error: Exception) -> int:
    print(f"Not done: {error}")
    return 1


def _topics(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools import research

    found = research.topics()
    print(found["said"])
    if found["following"]:
        print(f"Last digest: {found['last_digest']}.")
    return 0


def _follow(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import research

    try:
        found = research.follow(" ".join(args.what))
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["said"])
    if found.get("note"):
        print(found["note"])
    return 0


def _unfollow(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import research

    try:
        found = research.unfollow(" ".join(args.what))
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["said"])
    return 0


def _digest(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.capabilities.tools import research

    try:
        found = research.digest()
    except (CapabilityError, PreconditionError) as error:
        return _refused(error)
    print(found["note"])
    for heading, rows in (("Papers", found["papers"]), ("Releases", found["releases"])):
        if not rows:
            continue
        print(f"\n{heading}")
        for number, row in enumerate(rows, start=1):
            print(f"{number:>3}. {row['title']}")
            print(f"     {row['detail']}")
            print(f"     {row['url']}")
    if found.get("more"):
        print(f"\n{found['more']} more are new: ask again for the next ones.")
    return 0
