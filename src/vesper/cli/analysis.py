"""``vesper analysis``: the safe code interpreter's image (top-tier D2, ``data.analyze``).

    vesper analysis           whether the pinned wheels are here and the image is built
    vesper analysis setup     fetch the owner's approved wheels (2026-12-03, documents/
                              d2-download-batch.md), check each, and build the image offline
                              when Docker Desktop is running and the pinned base is here

Only the files in the approved list can be fetched: each pinned by size and SHA-256, through
``web.download``; a file that does not match is removed. The image is built with the network off
(``--network none``) from those files alone; the base comes from ``vesper factory setup``, which
asks first.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "analysis",
        help="the safe code interpreter's sealed image (D2)",
        description="Fetch the approved analysis packages and build the sealed image that "
        "data.analyze runs a model's code in.",
    )
    commands = parser.add_subparsers(dest="analysis_command", metavar="<command>")
    commands.add_parser("setup", help="fetch the pinned wheels and build the image offline")
    parser.set_defaults(handler=_run)


def _backend() -> Any:
    from vesper.safety.sandbox import analysis
    from vesper.safety.sandbox.docker import DockerBackend

    return DockerBackend(image=analysis.image_tag())


def _docker_state(backend: Any) -> str | None:
    """Why no image can be built or run now, in words; None when Docker answers."""
    if backend.docker is None:
        return "Docker Desktop is not installed"
    version = backend.ask(["version", "--format", "{{.Server.Version}}"])
    if version is None or version.returncode != 0:
        return "Docker Desktop is not running: start it (docker desktop start)"
    return None


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety.sandbox import analysis

    setup = getattr(args, "analysis_command", None) == "setup"
    if setup:
        try:
            fetched = analysis.fetch()
        except analysis.AnalysisImageError as error:
            print(f"Not done: {error}", file=sys.stderr)
            return EXIT_FAILED
        print(f"Packages: {len(analysis.WHEELS)} pinned wheels here "
              f"({len(fetched)} fetched now); every file matches its pin.")  # fmt: skip
    else:
        found = analysis.problems()
        print("Packages: " + ("every pinned wheel is here" if not found
                              else "not set up: " + "; ".join(found)))  # fmt: skip
    backend = _backend()
    why = _docker_state(backend)
    if why is not None:
        print(f"Image {analysis.image_tag()}: cannot tell or build ({why}).")
        return EXIT_FAILED if setup else 0
    if analysis.built(backend):
        print(f"Image {analysis.image_tag()}: built.")
        return 0
    if not setup:
        print(f"Image {analysis.image_tag()}: not built (vesper analysis setup).")
        return 0
    print("Building the analysis image offline from the pinned wheels...")
    try:
        tag = analysis.build(backend)
    except analysis.AnalysisImageError as error:
        print(f"Not done: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Image {tag}: built.")
    return 0
