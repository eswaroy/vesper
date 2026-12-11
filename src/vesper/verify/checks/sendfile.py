"""The check for ``telegram.send_file``: what went is the file asked for, as it is on the disk.
Telegram took it when the handler returned (its answer named the message)."""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("file_sent_as_asked")
def file_sent_as_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    path = Path(str(params.get("path") or "")).resolve()
    if result.get("name") != path.name:
        return CheckResult.failed("another file was sent")
    try:
        same = hashlib.sha256(path.read_bytes()).hexdigest() == result.get("sha256")
    except OSError:
        return CheckResult.failed("the file could not be read again")
    if not same:
        return CheckResult.failed("the file changed as it was sent")
    return CheckResult.ok("the file sent is the one asked for")
