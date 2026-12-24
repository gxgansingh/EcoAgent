"""Bounded arithmetic for compact answers. No model text is executed."""

import re
from fractions import Fraction

NUMBER = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
TOKEN = re.compile(r"\d{1,16}(?:\.\d{1,12})?|[()+*/-]")


def decimal_text(value):
    """Render only exact finite decimals. Never round a nearby answer to an integer."""
    sign = "-" if value < 0 else ""
    units, remainder = divmod(abs(value.numerator), value.denominator)
    digits = ""
    while remainder and len(digits) < 16:
        digit, remainder = divmod(10 * remainder, value.denominator)
        digits += str(digit)
    if remainder:
        return None
    return sign + str(units) + ("." + digits if digits else "")


def calculate(text):
    """Parse a single four-operation expression with conventional precedence."""
    if not 0 < len(text) <= 192:
        return None
    tokens = TOKEN.findall(text)
    if not tokens or len(tokens) > 96 or "".join(tokens) != text:
        return None
    pos = 0

    def accept(op):
        nonlocal pos
        if pos < len(tokens) and tokens[pos] == op:
            pos += 1
            return True
        return False

    def factor(depth):
        nonlocal pos
        if depth > 12:
            raise ValueError
        sign = -1 if accept("-") else 1
        if accept("("):
            value = expression(depth + 1)
            if not accept(")"):
                raise ValueError
        elif pos < len(tokens) and tokens[pos][0].isdigit():
            value = Fraction(tokens[pos])
            pos += 1
        else:
            raise ValueError
        return sign * value

    def product(depth):
        value = factor(depth)
        while True:
            if accept("*"):
                value *= factor(depth)
            elif accept("/"):
                value /= factor(depth)
            else:
                return value

    def expression(depth):
        value = product(depth)
        while True:
            if accept("+"):
                value += product(depth)
            elif accept("-"):
                value -= product(depth)
            else:
                return value

    try:
        value = expression(0)
    except (ValueError, ZeroDivisionError):
        return None
    if pos != len(tokens) or abs(value) >= 10**18:
        return None
    return decimal_text(value)


def literal_result(query):
    """Independent check for an unambiguous question with one explicit operation."""
    match = re.fullmatch(
        r"(?:calculate |compute |what is )?(-?\d+(?:\.\d+)?)\s*"
        r"([+*/×÷-]|times|plus|minus|divided by)\s*(-?\d+(?:\.\d+)?)[?.]?",
        query.strip().lower(),
    )
    if not match:
        return None
    left, op, right = match.groups()
    symbols = {"times": "*", "plus": "+", "minus": "-", "divided by": "/", "×": "*", "÷": "/"}
    return calculate(left + symbols.get(op, op) + right)


def final_number(text):
    """Accept an explicit final line only. Never mine intermediate steps for numbers."""
    line = text.strip().split("\n")[-1].strip()
    line = re.sub(r"^(?:final answer|answer)\s*:\s*", "", line, flags=re.IGNORECASE)
    boxed = re.fullmatch(r"\$?\\boxed\{([^{}]+)\}\$?", line)
    if boxed:
        line = boxed[1]
    if len(line) <= 64 and NUMBER.fullmatch(line):
        return decimal_text(Fraction(line.replace(",", "")))
    return None
