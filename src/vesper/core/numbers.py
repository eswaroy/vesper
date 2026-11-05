"""Deterministic numbers (W09, documents/document-workflows.md): exact arithmetic, stated
rounding, unit conversion and locale-aware reading. Never a model, never ``eval``.

- **Arithmetic** is ``Decimal`` at 50 significant digits, from a parsed expression tree that
  allows only numbers, ``+ - * / // % **`` (a whole exponent up to 1,000), parentheses, unary
  minus and ``round``, ``abs``, ``min``, ``max``, ``sqrt``. Anything else is refused, said.
- **Rounding** is stated: half-even (the banker's rule, Python's and Excel's ``ROUND`` differ:
  Excel rounds half away from zero) or half-up, to a number of decimal places.
- **Units** come from one reviewed table (length, mass, time, data, volume, area, speed,
  temperature). Two units of different dimensions are refused; currency is refused, because a
  conversion needs a rate this file does not have.
- **Reading a number written as text** decides the decimal mark from the text itself, or from
  the column it stands in: "1.234,56" is 1234.56; "1,234" alone could be 1234 or 1.234, so it is
  a question unless the column settles which (``column_locale``).
"""

import ast
import re
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

PRECISION = 50
MAX_EXPONENT = 1000
MAX_EXPRESSION = 400
EXACT_DIGITS = 20  # a result this short is shown whole
SHOWN_DIGITS = 15  # significant digits a non-terminating result is shown with


class NumberError(ValueError):
    """The words ask for something vesper will not compute or guess: the message says why."""


# ------------------------------------------------------------------ reading a number
_CURRENCY = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "¥": "JPY",
    "rs": "INR",
    "rs.": "INR",
    "usd": "USD",
    "eur": "EUR",
    "gbp": "GBP",
    "inr": "INR",
}
_NUMBER_TEXT = re.compile(
    r"^\s*(?P<open>\()?\s*(?P<sign>[-+−])?\s*(?P<cur>[$€£₹¥]|rs\.?|usd|eur|gbp|inr)?\s*"
    r"(?P<digits>\d[\d.,'   ]*)\s*(?P<pct>%)?\s*(?P<cur2>[$€£₹¥]|usd|eur|gbp|inr)?"
    r"\s*(?P<close>\))?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Reading:
    value: Decimal | None
    problem: str = ""  # why it was not read: ambiguous, not a number
    currency: str = ""  # the currency the text named, if any
    percent: bool = False
    mark: str = ""  # the decimal mark the text itself settles: "." or "," (or "" if neither)


def _marks(digits: str) -> tuple[str, str]:
    """(decimal mark, thousands mark) the digits settle by themselves, or ("?", ...)."""
    body = digits.replace(" ", " ").replace(" ", " ").replace("'", " ").strip()
    dots, commas = body.count("."), body.count(",")
    if dots and commas:  # the last one is the decimal mark: "1,234.56", "1.234,56"
        return (".", ",") if body.rfind(".") > body.rfind(",") else (",", ".")
    for mark, other in ((".", ","), (",", ".")):
        count = body.count(mark)
        if not count:
            continue
        groups = body.split(mark)
        grouped = all(len(g) == 3 and g.isdigit() for g in groups[1:]) and 1 <= len(groups[0]) <= 3
        if count > 1:
            return (other, mark) if grouped else ("!", "")
        if grouped:  # "1,234" or "1.234": thousands, or a decimal with three places
            return ("?", mark)
        return (mark, other)
    return ("", "")


def parse_number(text: str, *, mark: str = "") -> Reading:
    """A number written as text; ``mark`` is the decimal mark the column settled ("." or ",")
    when the text alone cannot ("1,234")."""
    if not isinstance(text, str):
        raise TypeError("parse_number reads text")
    match = _NUMBER_TEXT.match(text)
    if match is None:
        return Reading(None, f"{text.strip()!r} is not a number")
    digits = match["digits"].strip()
    decimal_mark, thousands = _marks(digits)
    if decimal_mark == "!":
        return Reading(None, f"{text.strip()!r} has its separators in impossible places")
    settled = decimal_mark if decimal_mark in {".", ","} else ""
    if decimal_mark == "?":
        if not mark:
            return Reading(
                None,
                f"{text.strip()!r} could be a thousands separator or a decimal "
                "mark; the column does not say which",
                mark="",
            )
        decimal_mark, thousands = mark, ("," if mark == "." else ".")
    body = digits
    for space in (" ", " ", " ", "'"):
        body = body.replace(space, "")
    if thousands:
        body = body.replace(thousands, "")
    if decimal_mark == ",":
        body = body.replace(",", ".")
    try:
        value = Decimal(body)
    except InvalidOperation:
        return Reading(None, f"{text.strip()!r} is not a number")
    negative = bool(match["sign"] and match["sign"] in "-−") or bool(
        match["open"] and match["close"]
    )
    if bool(match["open"]) != bool(match["close"]):
        return Reading(None, f"{text.strip()!r} has an unmatched bracket")
    currency = _CURRENCY.get((match["cur"] or match["cur2"] or "").lower(), "")
    value = -value if negative else value
    if match["pct"]:
        value = value / 100
    return Reading(value, currency=currency, percent=bool(match["pct"]), mark=settled)


def column_locale(texts: list[str]) -> tuple[str, str]:
    """The decimal mark a column's text numbers settle together: ("." or ",", "") when they
    agree, ("", why) when they disagree or none settles it."""
    pairs = [(t, parse_number(t)) for t in texts if isinstance(t, str)]
    seen = {r.mark for _, r in pairs} - {""}
    if len(seen) == 1:
        return seen.pop(), ""
    if len(seen) > 1:
        return "", "the column writes numbers both as 1,234.56 and as 1.234,56"
    unclear = [t for t, r in pairs if r.value is None and r.problem]
    if unclear:
        return "", (
            f"its numbers (such as {unclear[0]!r}) could use the mark as a thousands separator "
            "or as a decimal mark, and none of them settles which"
        )
    return "", ""


# ------------------------------------------------------------------ rounding
def round_to(value: Decimal, places: int, mode: str = "half_even") -> Decimal:
    if not -12 <= places <= 30:
        raise NumberError("round to between -12 and 30 decimal places")
    rounding = {"half_even": ROUND_HALF_EVEN, "half_up": ROUND_HALF_UP}.get(mode)
    if rounding is None:
        raise NumberError("rounding is half_even or half_up")
    return value.quantize(Decimal(1).scaleb(-places), rounding=rounding)


def shown(value: Decimal) -> str:
    """A result as text: exact when it is short (an integer below 10**30, or at most
    ``EXACT_DIGITS`` significant digits), else to ``SHOWN_DIGITS`` significant digits, in
    exponent form whenever plain digits would pad with zeros that are not known."""
    if value == value.to_integral_value() and abs(value) < Decimal(10) ** 30:
        return f"{value.quantize(Decimal(1)):f}"
    digits = value.normalize().as_tuple()
    if len(digits.digits) <= EXACT_DIGITS and -EXACT_DIGITS <= int(digits.exponent) <= 0:
        return f"{value.normalize():f}"
    with localcontext() as ctx:
        ctx.prec = SHOWN_DIGITS
        rounded = +value
    ordinary = Decimal("1e-9") <= abs(rounded) < Decimal(10) ** SHOWN_DIGITS
    text = f"{rounded:f}" if ordinary else f"{rounded:e}"
    return text.rstrip("0").rstrip(".") if "." in text and "e" not in text else text


# ------------------------------------------------------------------ units
# dimension, factor to the base unit (or None for temperature, which is affine)
_U = {
    # length (base m)
    "m": ("length", "1"), "meter": ("length", "1"), "metre": ("length", "1"),
    "km": ("length", "1000"), "kilometer": ("length", "1000"), "kilometre": ("length", "1000"),
    "cm": ("length", "0.01"), "centimeter": ("length", "0.01"), "mm": ("length", "0.001"),
    "millimeter": ("length", "0.001"), "mi": ("length", "1609.344"), "mile": ("length", "1609.344"),
    "ft": ("length", "0.3048"), "foot": ("length", "0.3048"), "feet": ("length", "0.3048"),
    "in": ("length", "0.0254"), "inch": ("length", "0.0254"), "inches": ("length", "0.0254"),
    "yd": ("length", "0.9144"), "yard": ("length", "0.9144"),
    # mass (base kg)
    "kg": ("mass", "1"), "kilogram": ("mass", "1"), "g": ("mass", "0.001"),
    "gram": ("mass", "0.001"), "mg": ("mass", "0.000001"), "milligram": ("mass", "0.000001"),
    "lb": ("mass", "0.45359237"), "lbs": ("mass", "0.45359237"), "pound": ("mass", "0.45359237"),
    "oz": ("mass", "0.028349523125"), "ounce": ("mass", "0.028349523125"),
    "t": ("mass", "1000"), "tonne": ("mass", "1000"),
    # time (base s)
    "s": ("time", "1"), "sec": ("time", "1"), "second": ("time", "1"), "ms": ("time", "0.001"),
    "millisecond": ("time", "0.001"), "min": ("time", "60"), "minute": ("time", "60"),
    "h": ("time", "3600"), "hr": ("time", "3600"), "hour": ("time", "3600"),
    "day": ("time", "86400"), "week": ("time", "604800"),
    # data (base byte; SI and binary prefixes both, as written)
    "b": ("data", "1"), "byte": ("data", "1"), "kb": ("data", "1000"), "mb": ("data", "1000000"),
    "gb": ("data", "1000000000"), "tb": ("data", "1000000000000"), "kib": ("data", "1024"),
    "mib": ("data", "1048576"), "gib": ("data", "1073741824"), "tib": ("data", "1099511627776"),
    # volume (base litre)
    "l": ("volume", "1"), "litre": ("volume", "1"), "liter": ("volume", "1"),
    "ml": ("volume", "0.001"), "millilitre": ("volume", "0.001"), "milliliter": ("volume", "0.001"),
    "gal": ("volume", "3.785411784"), "gallon": ("volume", "3.785411784"),
    # area (base m2)
    "m2": ("area", "1"), "km2": ("area", "1000000"), "ft2": ("area", "0.09290304"),
    "ha": ("area", "10000"), "hectare": ("area", "10000"), "acre": ("area", "4046.8564224"),
    # speed (base m/s)
    "m/s": ("speed", "1"), "km/h": ("speed", "0.27777777777777777777777777777777777777777777778"),
    "kmh": ("speed", "0.27777777777777777777777777777777777777777777778"),
    "kph": ("speed", "0.27777777777777777777777777777777777777777777778"),
    "mph": ("speed", "0.44704"),
    # temperature (affine: handled apart)
    "c": ("temperature", None), "celsius": ("temperature", None),
    "f": ("temperature", None), "fahrenheit": ("temperature", None),
    "k": ("temperature", None), "kelvin": ("temperature", None),
}  # fmt: skip
CURRENCIES = frozenset(
    {
        "usd",
        "eur",
        "gbp",
        "inr",
        "jpy",
        "dollar",
        "dollars",
        "euro",
        "euros",
        "pound sterling",
        "rupee",
        "rupees",
        "yen",
        "$",
        "€",
        "£",
        "₹",
        "¥",
    }
)


def unit(name: str) -> tuple[str, Decimal | None, str]:
    """(dimension, factor to its base, the canonical name) for a unit as written."""
    key = " ".join(name.lower().replace("²", "2").split()).rstrip(".")
    if key in CURRENCIES:
        raise NumberError(
            "a currency conversion needs an exchange rate, which vesper does not "
            "have; give the rate and it will multiply"
        )
    for candidate in (
        key,
        key[:-1] if key.endswith("s") and len(key) > 2 else key,
        key[:-2] if key.endswith("es") else key,
    ):
        if candidate in _U:
            dimension, factor = _U[candidate]
            return dimension, (Decimal(factor) if factor else None), candidate
    raise NumberError(f"{name!r} is not a unit vesper converts")


def _kelvin(value: Decimal, name: str) -> Decimal:
    if name in {"c", "celsius"}:
        return value + Decimal("273.15")
    if name in {"f", "fahrenheit"}:
        return (value - 32) * 5 / 9 + Decimal("273.15")
    return value


def _from_kelvin(value: Decimal, name: str) -> Decimal:
    if name in {"c", "celsius"}:
        return value - Decimal("273.15")
    if name in {"f", "fahrenheit"}:
        return (value - Decimal("273.15")) * 9 / 5 + 32
    return value


def convert(value: Decimal, source: str, target: str) -> Decimal:
    """``value`` in ``source`` units, in ``target`` units; different dimensions are refused."""
    from_dim, from_factor, from_name = unit(source)
    to_dim, to_factor, to_name = unit(target)
    if from_dim != to_dim:
        raise NumberError(f"{source} is a {from_dim} and {target} a {to_dim}: they do not convert")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if from_dim == "temperature":
            return _from_kelvin(_kelvin(value, from_name), to_name)
        return value * from_factor / to_factor


# ------------------------------------------------------------------ expressions
_FUNCTIONS = {"round", "abs", "min", "max", "sqrt"}


def evaluate(expression: str) -> Decimal:
    """The value of an arithmetic expression, exactly where Decimal is exact."""
    text = expression.strip()
    if not text or len(text) > MAX_EXPRESSION:
        raise NumberError("say an expression of at most 400 characters")
    text = text.replace("×", "*").replace("÷", "/").replace("^", "**").replace("−", "-")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        raise NumberError(f"{expression.strip()!r} is not an expression vesper reads") from None
    token = _SOURCE.set(text)
    try:
        with localcontext() as ctx:
            ctx.prec = PRECISION
            result = _value(tree.body)
    except ArithmeticError:  # decimal's Overflow, InvalidOperation: never a crash
        raise NumberError("the result is too large to compute exactly") from None
    finally:
        _SOURCE.reset(token)
    if not result.is_finite():
        raise NumberError("the result is too large to compute exactly")
    return result


_SOURCE: ContextVar[str] = ContextVar("expression_source", default="")


def _value(node: ast.AST) -> Decimal:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    ):
        written = ast.get_source_segment(_SOURCE.get(), node) or str(node.value)
        try:  # the digits as written: a float would round "12345678901234567890.1"
            value = Decimal(written.replace("_", ""))
        except ArithmeticError:
            value = Decimal(str(node.value))
        if not value.is_finite():
            raise NumberError(f"{written} is not a number vesper computes with")
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        inner = _value(node.operand)
        return -inner if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp):
        left, right = _value(node.left), _value(node.right)
        op = node.op
        try:
            if isinstance(op, ast.Add):
                return left + right
            if isinstance(op, ast.Sub):
                return left - right
            if isinstance(op, ast.Mult):
                return left * right
            if isinstance(op, ast.Div | ast.FloorDiv | ast.Mod) and right == 0:
                raise NumberError("division by zero has no value")
            if isinstance(op, ast.Div):
                return left / right
            if isinstance(op, ast.FloorDiv):
                return (left / right).to_integral_value(rounding="ROUND_FLOOR")
            if isinstance(op, ast.Mod):
                return left - right * (left / right).to_integral_value(rounding="ROUND_FLOOR")
            if isinstance(op, ast.Pow):
                if right != right.to_integral_value() or abs(right) > MAX_EXPONENT:
                    raise NumberError(f"a power here is a whole number up to {MAX_EXPONENT}")
                if left == 0 and right < 0:
                    raise NumberError("zero to a negative power has no value")
                return left ** int(right)
        except InvalidOperation:
            raise NumberError("that calculation has no finite value") from None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCTIONS
    ):
        if node.keywords:
            raise NumberError("functions here take plain arguments only")
        args = [_value(a) for a in node.args]
        name = node.func.id
        if name == "abs" and len(args) == 1:
            return abs(args[0])
        if name in {"min", "max"} and args:
            return min(args) if name == "min" else max(args)
        if name == "sqrt" and len(args) == 1:
            if args[0] < 0:
                raise NumberError("a negative number has no real square root")
            return args[0].sqrt()
        if name == "round" and len(args) in {1, 2}:
            places = int(args[1]) if len(args) == 2 else 0
            return round_to(args[0], places, "half_even")
        raise NumberError(f"{name} does not take {len(args)} arguments here")
    raise NumberError(
        "only numbers, + - * / // % ** ^, brackets and round, abs, min, max and "
        "sqrt are calculated here"
    )
