"""``vesper envelopes``: sealed envelopes for requests holding a private identifier (S7).

vesper envelopes        on or off, and what it does
vesper envelopes test   the leak test: no planted identifier recoverable from what would leave
vesper envelopes on     run the leak test, and switch on only if nothing leaks
vesper envelopes off    back to today: such requests answered on this machine only

Off until you type it: the owner's answer (Z3) was yes, after the leak test.
"""

import argparse


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "envelopes", help="send private identifiers sealed to a stronger model (S7), off until on"
    )
    parser.add_argument("state", nargs="?", choices=["on", "off", "test"])
    parser.set_defaults(handler=_run)


def _leak_test() -> dict:
    from vesper.eval import envelopes

    return envelopes.leak_test()


def _said(report: dict) -> str:
    return (f"Leak test: {report['cases']} requests with made-up identifiers of every kind; "
            f"{report['leaks']} recoverable from what would leave.")  # fmt: skip


def _run(args: argparse.Namespace) -> int:
    from vesper.safety import envelope

    if args.state is None:
        state = "on" if envelope.is_on() else "off"
        print(f"Sealed envelopes are {state}. When on, a request holding a card number, an ID, "
              "a phone number, an email address or a key has each one replaced by a stand-in "
              "by rule; only if the gate then rates every word normal does the stand-in "
              "version go to the hosted model, and the real values are put back here. A "
              "private subject (health, money, legal, family) still stays on this "
              "machine.")  # fmt: skip
        print("`vesper envelopes test` runs the leak test; `vesper envelopes on|off`.")
        return 0
    if args.state == "off":
        envelope.set_on(False)
        print("Sealed envelopes are off: such requests are answered on this machine only.")
        return 0
    report = _leak_test()
    envelope.record_leak_test(report)
    print(_said(report))
    if report["leaks"]:
        kinds = sorted({row["kind"] for row in report.get("leaked", [])})
        print(f"Something leaked ({', '.join(kinds)}): envelopes stay off.")
        return 3
    if args.state == "on":
        envelope.set_on(True)
        print("Sealed envelopes are on.")
    return 0
