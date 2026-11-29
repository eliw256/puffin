"""Engineering values: `5.1k`, `4k7`, `100 nF`, `1 µF`, `16V`, `0.063W`, `1%`.

Parsing is exact about prefixes (`m` is milli, `M` is mega) and tolerant about spacing, the unit
symbol, and RKM notation (the prefix as the decimal point: `4k7` = 4.7k, `4R7` = 4.7 Ω).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

PREFIXES: dict[str, Decimal] = {
    "p": Decimal("1e-12"),
    "n": Decimal("1e-9"),
    "u": Decimal("1e-6"),
    "µ": Decimal("1e-6"),  # micro sign U+00B5
    "μ": Decimal("1e-6"),  # Greek mu U+03BC
    "m": Decimal("1e-3"),
    "": Decimal(1),
    "k": Decimal("1e3"),
    "K": Decimal("1e3"),
    "M": Decimal("1e6"),
    "G": Decimal("1e9"),
}

# Accepted spellings of each unit, compared case-sensitively after the prefix is removed.
UNITS: dict[str, tuple[str, ...]] = {
    "ohm": ("Ω", "ohm", "Ohm", "ohms", "R", ""),
    "F": ("F", ""),
    "V": ("V", ""),
    "W": ("W", ""),
    "A": ("A", ""),
    "%": ("%", ""),
}

_PLAIN = re.compile(r"^(?P<num>[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*(?P<rest>\S*)$")
_RKM = re.compile(r"^(?P<int>[0-9]+)(?P<sep>[pnuµμmkKMGR])(?P<frac>[0-9]+)(?P<rest>\S*)$")


def parse_quantity(text: str | float | int, unit: str) -> Decimal:
    """The value in base units, or ValueError naming what was wrong.

    `unit` is a key of UNITS. A bare number is accepted for every unit.
    """
    if unit not in UNITS:
        raise ValueError(f"unknown unit '{unit}'")
    if isinstance(text, bool):
        raise ValueError("expected a value, not true/false")
    if isinstance(text, int | float):
        return Decimal(str(text))
    raw = text.strip().replace(" ", "")
    if not raw:
        raise ValueError("empty value")
    rkm = _RKM.match(raw)
    if rkm:
        sep = rkm["sep"]
        number = Decimal(f"{rkm['int']}.{rkm['frac']}")
        if sep == "R":
            if unit != "ohm":
                raise ValueError(f"'{text}': R as a decimal point is only for resistance")
            sep = ""
        if rkm["rest"] not in UNITS[unit]:
            raise ValueError(f"'{text}': expected a value in {unit}")
        return number * PREFIXES[sep]
    plain = _PLAIN.match(raw)
    if not plain:
        raise ValueError(f"'{text}' is not a number with an optional prefix and unit")
    try:
        number = Decimal(plain["num"])
    except InvalidOperation as exc:  # pragma: no cover - the regex admits only valid numbers
        raise ValueError(f"'{text}' is not a number") from exc
    rest = plain["rest"]
    for prefix in sorted(PREFIXES, key=len, reverse=True):
        if prefix and rest.startswith(prefix) and rest[len(prefix) :] in UNITS[unit]:
            # "m" alone for ohms is milli-ohm; a lone unit letter equal to a prefix (none today)
            return number * PREFIXES[prefix]
    if rest in UNITS[unit]:
        return number
    raise ValueError(f"'{text}': expected a value in {unit} (e.g. 4.7k, 100n, 16V)")


def format_quantity(value: Decimal, unit: str) -> str:
    """A short engineering form, for messages: 5100 ohm -> '5.1k', 1e-7 F -> '100n'."""
    if value == 0:
        return "0"
    for prefix in ("G", "M", "k", "", "m", "u", "n", "p"):
        scaled = value / PREFIXES[prefix]
        if abs(scaled) >= 1:
            text = f"{scaled.normalize():f}"
            return f"{text}{prefix}{'' if unit in ('ohm', '%') else unit}"
    return f"{value.normalize():f}{unit}"
