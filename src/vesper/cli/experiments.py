"""W11 convenience commands: the ordinary traced and verified request path."""

import argparse


def register(subparsers):
    parser = subparsers.add_parser(
        "experiments", help="register, approve, record and compare pinned experiments"
    )
    sub = parser.add_subparsers(dest="experiment_command", required=True)
    for name in ("register", "start", "record", "compare", "recipe", "validate-code"):
        command = sub.add_parser(name)
        if name == "register":
            command.add_argument("path")
        elif name == "compare":
            command.add_argument("first", help="comma-separated experiment ids")
            command.add_argument("second", help="comma-separated experiment ids")
        else:
            command.add_argument("number", type=int)
            if name == "record":
                command.add_argument("path")
            if name == "validate-code":
                command.add_argument("--acceptance", default="")
        command.set_defaults(handler=_run)


def _run(args: argparse.Namespace):
    from vesper.cli.main import main
    from vesper.core.experimentwords import parse

    action = args.experiment_command
    if action == "register":
        words = f'register experiment "{args.path}"'
    elif action == "record":
        words = f'record experiment {args.number} result "{args.path}"'
    elif action == "compare":
        words = f"compare experiments {args.first} against {args.second}"
    elif action == "validate-code":
        words = f"validate agent changes {args.number}"
        if args.acceptance:
            words += f' using "{args.acceptance}"'
    else:
        words = f"{'reproduce' if action == 'recipe' else 'start'} experiment {args.number}"
    if parse(words) is None:
        print("Select one explicit experiment command with positive ids and quoted paths.")
        return 2
    return main(["run", words])
