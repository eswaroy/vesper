"""Child-process entry point for sandboxed calls. Never import this from vesper code.

Protocol: ``python -I <path to this file> <request.json>``. The request names the
entrypoint, its keyword arguments and where to write the result. The result goes to a
file, not stdout, so anything the code prints cannot corrupt it.

Keep this file standard-library only: it runs as a plain script so that starting a
sandboxed call does not import vesper's packages (measured: ~30 ms saved per call).
"""

import importlib
import json
import sys
import traceback
from pathlib import Path

EXIT_OK = 0
EXIT_RAISED = 3


def main(request_path: str) -> int:
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    result_path = Path(request["result_path"])
    for entry in reversed(request.get("sys_path", [])):
        sys.path.insert(0, entry)
    try:
        module_name, function_name = request["entrypoint"].split(":", 1)
        function = getattr(importlib.import_module(module_name), function_name)
        value = function(**request["params"])
        try:
            payload = {"ok": True, "value": value}
            encoded = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"return value is not JSON-serialisable: {exc}") from None
    except BaseException as exc:  # the parent needs every failure, including SystemExit
        encoded = json.dumps(
            {
                "ok": False,
                "error_type": type(exc).__name__,
                "error_message": str(exc)[:2000],
                "traceback": traceback.format_exc()[-4000:],
            },
            ensure_ascii=False,
        )
        result_path.write_text(encoded, encoding="utf-8")
        return EXIT_RAISED
    result_path.write_text(encoded, encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
