"""Talks to vesper's LibreOffice listener. Runs under LibreOffice's bundled Python.

Never import this from vesper code: it needs the ``uno`` module, which exists only in
``tools/libreoffice/program/python.exe``. vesper starts it as a program:

    python.exe office_client.py ping    <pipe>
    python.exe office_client.py convert <pipe> <source> <destination> <filter> [<options>]
    python.exe office_client.py stop    <pipe>

Exit codes: 0 done · 2 no listener on that pipe · 3 the conversion failed. Errors go to
stderr as one line. Standard library and ``uno`` only.

Measured 2026-09-17: converting a small DOCX to PDF through a running listener takes
~340 ms end to end, against ~3,900 ms for ``soffice --convert-to``, which pays for
starting LibreOffice on every call.
"""

import contextlib
import sys

EXIT_OK = 0
EXIT_NO_LISTENER = 2
EXIT_FAILED = 3


def _property(name, value):
    from com.sun.star.beans import PropertyValue  # type: ignore[import-not-found]

    prop = PropertyValue()
    prop.Name = name
    prop.Value = value
    return prop


def _desktop(pipe):
    import uno  # type: ignore[import-not-found]

    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local
    )
    context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
    return context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)


def main(argv):
    command, pipe = argv[1], argv[2]
    try:
        desktop = _desktop(pipe)
    except Exception as error:  # noqa: BLE001  any failure to connect means "no listener"
        sys.stderr.write(f"no LibreOffice listener on pipe {pipe}: {type(error).__name__}\n")
        return EXIT_NO_LISTENER

    if command == "ping":
        return EXIT_OK
    if command == "stop":
        # The bridge drops as the office exits, so an error here is the expected outcome.
        with contextlib.suppress(Exception):
            desktop.terminate()
        return EXIT_OK

    import uno  # type: ignore[import-not-found]

    source, destination, filter_name = argv[3], argv[4], argv[5]
    options = argv[6] if len(argv) > 6 else ""
    document = None
    try:
        document = desktop.loadComponentFromURL(
            uno.systemPathToFileUrl(source), "_blank", 0, (_property("Hidden", True),)
        )
        if document is None:
            sys.stderr.write("LibreOffice could not open the source file\n")
            return EXIT_FAILED
        store = [_property("FilterName", filter_name)]
        if options:
            store.append(_property("FilterOptions", options))
        document.storeToURL(uno.systemPathToFileUrl(destination), tuple(store))
    except Exception as error:  # noqa: BLE001  reported as one line; the caller decides
        sys.stderr.write(f"conversion failed: {type(error).__name__}: {error}\n")
        return EXIT_FAILED
    finally:
        if document is not None:
            with contextlib.suppress(Exception):  # a half-loaded document may refuse to close
                document.close(True)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
