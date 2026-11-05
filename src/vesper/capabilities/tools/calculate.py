"""``calc.evaluate``: arithmetic, shares, unit conversions and rounding, computed exactly by
rules (W09, documents/document-workflows.md). Never a model's number: what ``core/numbers``
cannot compute is refused with the reason, never answered approximately.

Pure: no file, no network, nothing kept. Run in process (a written reason, as the reminders'
store is: the arithmetic has nothing to protect a sandbox from, and a fresh process would cost
half a second for a sum). Its check recomputes the answer by a second, independent path
(``verify/checks/numbers.py``: exact fractions).
"""

from decimal import Decimal, InvalidOperation
from typing import Any

from vesper.capabilities.errors import PreconditionError

OPERATIONS = ("expression", "percent_of", "convert", "round")


def evaluate(
    operation: str,
    expression: str = "",
    value: str = "",
    source: str = "",
    target: str = "",
    places: int = 0,
    mode: str = "half_even",
) -> dict[str, Any]:
    from vesper.core import numbers

    if operation not in OPERATIONS:
        raise PreconditionError(f"{operation!r} is not a calculation vesper makes")
    try:
        if operation in ("expression", "percent_of"):
            result = numbers.evaluate(expression)
            if operation == "percent_of":
                base = expression.split("*")[-1].strip()
                said = f"{value}% of {base} is {numbers.shown(result)}."
            else:
                said = f"{expression} = {numbers.shown(result)}"
        elif operation == "convert":
            amount = Decimal(value)
            result = numbers.convert(amount, source, target)
            said = f"{value} {source} is {numbers.shown(result)} {target}."
        else:
            amount = Decimal(value)
            result = numbers.round_to(amount, int(places), mode)
            rule = "half up" if mode == "half_up" else "half to even"
            said = f"{value} rounded to {places} decimal places ({rule}) is {result:f}."
    except numbers.NumberError as error:
        raise PreconditionError(str(error)) from None
    except InvalidOperation:
        raise PreconditionError(f"{value!r} is not a number") from None
    exact = numbers.shown(result) == format(result.normalize(), "f") or operation == "round"
    return {
        "said": said if exact else said + " (shown to 15 significant digits)",
        "result": format(result, "f") if operation == "round" else numbers.shown(result),
        "operation": operation,
        "exact": exact,
    }
