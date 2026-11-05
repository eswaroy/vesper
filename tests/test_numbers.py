"""W09 deterministic numbers (core/numbers.py): reference results computed independently
(Fraction, the standard's own definitions), stated rounding, units refused across dimensions,
currency refused, ambiguous text numbers a question, no eval."""

from decimal import Decimal
from fractions import Fraction

import pytest

from vesper.core.numbers import (
    NumberError,
    column_locale,
    convert,
    evaluate,
    parse_number,
    round_to,
    shown,
)


@pytest.mark.parametrize(
    ("expression", "reference"),
    [
        ("0.1 + 0.2", Fraction(3, 10)),  # exact, never 0.30000000000000004
        ("(3 + 4) * 2", Fraction(14)),
        ("1234.5 * 0.175", Fraction(12345, 10) * Fraction(175, 1000)),
        ("2 ** 10", Fraction(1024)),
        ("2 ^ 10", Fraction(1024)),
        ("7 // 2", Fraction(3)),
        ("-7 // 2", Fraction(-4)),
        ("-7 % 3", Fraction(2)),
        ("abs(-2.5) + max(1, 3, 2)", Fraction(11, 2)),
        ("1000 * (1 + 0.05) ** 3", Fraction(1000) * Fraction(105, 100) ** 3),
    ],
)
def test_known_calculations_match_their_reference(expression, reference):
    assert Fraction(evaluate(expression)) == reference


def test_a_non_terminating_division_is_shown_to_fifteen_digits_never_as_its_float():
    assert shown(evaluate("1 / 3")) == "0.333333333333333"
    assert shown(evaluate("10 / 4")) == "2.5"
    assert shown(evaluate("2 ** 70")) == "1180591620717411303424"


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os')",
        "open('x')",
        "x + 1",
        "1 if 2 else 3",
        "[1, 2]",
        "1/0",
        "2 ** 0.5",
        "2 ** 5000",
        "sqrt(-1)",
        "0 ** -1",
        "round(1, places=2)",
        "lambda: 1",
    ],
)
def test_anything_but_arithmetic_is_refused_with_a_reason(expression):
    with pytest.raises(NumberError):
        evaluate(expression)


@pytest.mark.parametrize(
    ("value", "places", "mode", "result"),
    [
        ("2.675", 2, "half_even", "2.68"),  # Decimal is exact: 2.675 is 2.675, so half-even -> 2.68
        ("2.665", 2, "half_even", "2.66"),
        ("2.665", 2, "half_up", "2.67"),
        ("-2.5", 0, "half_even", "-2"),
        ("-2.5", 0, "half_up", "-3"),
        ("1234.5", -2, "half_even", "1.2E+3"),
    ],
)
def test_rounding_is_the_stated_rule(value, places, mode, result):
    assert str(round_to(Decimal(value), places, mode)) == result


@pytest.mark.parametrize(
    ("value", "source", "target", "reference"),
    [
        ("5", "miles", "km", Fraction(5 * 1609344, 1000000)),
        ("1", "inch", "cm", Fraction(254, 100)),
        ("100", "c", "f", Fraction(212)),
        ("32", "fahrenheit", "celsius", Fraction(0)),
        ("0", "k", "c", Fraction(-27315, 100)),
        ("1", "gib", "mb", Fraction(1073741824, 1000000)),
        ("3.5", "hours", "minutes", Fraction(210)),
        ("1", "acre", "m2", Fraction(40468564224, 10000000)),
    ],
)
def test_unit_conversions_match_their_definitions(value, source, target, reference):
    assert Fraction(convert(Decimal(value), source, target)) == reference


def test_units_of_different_kinds_and_currencies_are_refused():
    with pytest.raises(NumberError, match="do not convert"):
        convert(Decimal(1), "kg", "km")
    with pytest.raises(NumberError, match="exchange rate"):
        convert(Decimal(1), "usd", "eur")
    with pytest.raises(NumberError, match="not a unit"):
        convert(Decimal(1), "parsec", "km")


@pytest.mark.parametrize(
    ("text", "value", "currency"),
    [
        ("1,234.56", "1234.56", ""),
        ("1.234,56", "1234.56", ""),
        ("1 234,56", "1234.56", ""),
        ("$1,200.50", "1200.50", "USD"),
        ("€12,50", "12.50", "EUR"),
        ("(1,234.00)", "-1234.00", ""),
        ("-7", "-7", ""),
        ("12.5%", "0.125", ""),
        ("₹ 1,00,000", None, ""),
    ],
)
def test_numbers_written_as_text_are_read_by_their_own_marks(text, value, currency):
    reading = parse_number(text)
    if value is None:
        assert reading.value is None and reading.problem  # an Indian grouping is not guessed
    else:
        assert reading.value == Decimal(value) and reading.currency == currency


def test_a_number_its_own_marks_cannot_settle_is_a_question_unless_the_column_settles_it():
    alone = parse_number("1,234")
    assert alone.value is None and "thousands separator or a decimal mark" in alone.problem
    mark, problem = column_locale(["1,234", "2.345,50", "17"])
    assert mark == "," and problem == ""
    assert parse_number("1,234", mark=mark).value == Decimal("1.234")
    mark, problem = column_locale(["1,234.50", "2.345,50"])
    assert mark == "" and "both" in problem


def test_a_result_too_large_is_refused_never_a_crash():
    with pytest.raises(NumberError, match="too large"):
        evaluate("((2**1000)**1000)**1000")


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("9**1000", "1.74787125172265e+954"),  # never zeros posing as digits
        ("12345678901234567890.123 + 1", "1.23456789012346e+19"),
        ("-0.0000000001 * 2", "-0.0000000002"),  # short: shown whole
        ("1e400", "1e+400"),  # read as written, never through a float's infinity
    ],
)
def test_a_result_shows_only_the_digits_it_knows(expression, expected):
    assert shown(evaluate(expression)) == expected


def test_a_long_literal_keeps_its_written_digits():
    assert evaluate("12345678901234567890.1 - 12345678901234567890") == Decimal("0.1")
