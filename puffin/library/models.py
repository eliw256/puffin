"""Pydantic models for part definitions (`parts/<vendor>/<part>.yaml`)."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _PartModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Supply(_PartModel):
    nominal_v: float
    min_v: float | None = None
    max_v: float | None = None


_RAIL = re.compile(r"^[a-z0-9][a-z0-9_.+-]*$")


class PartPin(_PartModel):
    """One pin. `rail` names the supply a power pin (`type: P`) belongs to.

    Rails are short lowercase names compared as plain strings: `gnd` for ground, and the
    nominal voltage for a supply (`"3v3"`, `"1v8"`, `"5v"`). Two power pins with different
    rails on one net is a `supply-conflict` error; power pins without a rail are not checked.
    """

    numbers: list[int | str] = Field(default_factory=list)  # pads; strings for A6-style numbers
    datasheet_name: str | None = None
    description: str | None = None  # verbatim from the datasheet; see pin_description_cite
    description_note: str | None = None  # a table note appended to the description, e.g. "note b"
    type: str | None = None
    rail: str | None = None
    functions: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rail_on_power_pins_only(self) -> PartPin:
        if self.rail is not None:
            if self.type != "P":
                raise ValueError("rail is only allowed on power pins (type: P)")
            if not _RAIL.match(self.rail):
                raise ValueError(f"rail '{self.rail}' must be lowercase, e.g. gnd or 3v3")
        return self

    @property
    def is_power(self) -> bool:
        return self.type == "P"


Direction = Literal["out", "in", "bidir"]


class Peripheral(_PartModel):
    """A peripheral's signals and how they reach pins.

    `signals` maps each signal to its direction as seen from this part: `out` (drives),
    `in` (receives), `bidir`, or null when unknown. A plain list means every direction is
    unknown, so `[tx, rx]` and `{tx: null, rx: null}` are equivalent.
    """

    signals: dict[str, Direction | None]
    routable: Literal["gpio_matrix", "fixed"] = "fixed"

    @field_validator("signals", mode="before")
    @classmethod
    def _accept_list_form(cls, value: Any) -> Any:
        return dict.fromkeys(value) if isinstance(value, list) else value

    def direction(self, signal: str) -> Direction | None:
        """Direction of a signal; a sub-name such as `cs.imu` uses its base `cs`."""
        return self.signals.get(signal.split(".", 1)[0])


class Variant(_PartModel):
    description: str | None = None
    extra_flags: dict[str, list[str]] = Field(default_factory=dict)


class FlagPolicy(_PartModel):
    description: str | None = None
    exempt_peripherals: list[str] = Field(default_factory=list)


UNIT_NAMES = ("ohm", "F", "V", "W", "A", "%")


class PartParameter(_PartModel):
    """A value a component of this part must or may carry (generic parts: resistor, ...).

    `unit` makes the value a quantity parsed with SI prefixes; `allowed` restricts it to a list
    of choices instead. `rating: true` marks a voltage rating checked against the highest
    declared `max_v` of the rails on the component's nets (rule `rating`).
    """

    unit: str | None = None
    required: bool = False
    allowed: list[str] = Field(default_factory=list)
    rating: bool = False
    description: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> PartParameter:
        if self.unit is not None and self.unit not in UNIT_NAMES:
            raise ValueError(f"unit '{self.unit}' must be one of {', '.join(UNIT_NAMES)}")
        if self.unit is not None and self.allowed:
            raise ValueError("a parameter has either a unit or allowed choices, not both")
        if self.rating and self.unit != "V":
            raise ValueError("rating: true is only for voltage parameters (unit: V)")
        return self


class PinRating(_PartModel):
    """Voltage limits of a protection pin, from the datasheet (`cite`).

    `standoff_v` is the highest voltage the pin is specified to sit at without conducting
    (a TVS's VRWM, or the voltage a leakage figure is specified at). `breakdown_min_v` is the
    minimum breakdown voltage. Rule `rating` compares both with the rail's declared max_v.
    """

    standoff_v: float | None = None
    breakdown_min_v: float | None = None
    cite: str
    # Further datasheet characteristics, recorded for the engineer; rule `rating` does not use
    # them. Each one given needs its own datasheet location in `cites` (field -> "table, page").
    clamp_v: float | None = None  # clamping voltage at clamp_ipp_a
    clamp_ipp_a: float | None = None  # the surge current clamp_v is given at
    clamp_waveform: str | None = None  # e.g. "8/20 us"
    ipp_a: float | None = None  # peak pulse current
    ppp_w: float | None = None  # peak pulse power
    iec_contact_kv: float | None = None  # IEC 61000-4-2 contact discharge
    iec_air_kv: float | None = None  # IEC 61000-4-2 air-gap discharge
    capacitance_pf: float | None = None  # line capacitance, typical
    leakage_max_na: float | None = None  # maximum leakage at leakage_at_v
    leakage_at_v: float | None = None
    cites: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _something(self) -> PinRating:
        if self.standoff_v is None and self.breakdown_min_v is None:
            raise ValueError("a pin rating gives standoff_v, breakdown_min_v, or both")
        given = {k for k in CHARACTERISTICS if getattr(self, k) is not None}
        missing = sorted(given - set(self.cites))
        if missing:
            raise ValueError(f"cites needs a datasheet location for: {', '.join(missing)}")
        unknown = sorted(set(self.cites) - set(CHARACTERISTICS) - {"standoff_v", "breakdown_min_v"})
        if unknown:
            raise ValueError(f"cites names unknown fields: {', '.join(unknown)}")
        return self

    def characteristics(self) -> dict[str, float | str]:
        """The characteristics given, by field name."""
        return {k: v for k in CHARACTERISTICS if (v := getattr(self, k)) is not None}


CHARACTERISTICS = (
    "clamp_v",
    "clamp_ipp_a",
    "clamp_waveform",
    "ipp_a",
    "ppp_w",
    "iec_contact_kv",
    "iec_air_kv",
    "capacitance_pf",
    "leakage_max_na",
    "leakage_at_v",
)


class SymbolChoice(_PartModel):
    """Which symbol to place, chosen by one parameter's value (others use `symbol`)."""

    param: str
    symbols: dict[str, str]


class PartDocs(_PartModel):
    datasheet: str | None = None
    source_url: str | None = None


class DescriptionCite(BaseModel):
    """The source of a part's pin descriptions: a short document name with its version
    (e.g. "ESP32-S3-WROOM-1 DS v1.8") and the table they were copied from ("Table 3-1")."""

    model_config = ConfigDict(extra="forbid")

    document: str
    table: str


class PartDefinition(_PartModel):
    id: str
    kind: str
    supply: Supply | None = None
    pins: dict[str, PartPin]
    peripherals: dict[str, Peripheral] = Field(default_factory=dict)
    variants: dict[str, Variant] = Field(default_factory=dict)
    flag_policy: dict[str, FlagPolicy] = Field(default_factory=dict)
    docs: PartDocs = Field(default_factory=PartDocs)
    sources: list[str] = Field(default_factory=list)
    pin_description_cite: DescriptionCite | None = None  # where pin descriptions were copied from
    timing: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, PartParameter] = Field(default_factory=dict)  # generic parts
    prefix: str | None = None  # reference designator prefix for new components: R, C, D, J, U
    symbol: str | None = None  # KiCad lib_id Puffin uses when it places this part
    # a different symbol for some values of one parameter: {param: kind, symbols: {zener: ...}}
    symbol_by: SymbolChoice | None = None
    adopt: list[str] = Field(default_factory=list)  # KiCad lib_ids imported as this part
    pin_ratings: dict[str, PinRating] = Field(default_factory=dict)  # protection pins

    @model_validator(mode="after")
    def _descriptions_are_cited(self) -> PartDefinition:
        if any(pin.description for pin in self.pins.values()) and not self.pin_description_cite:
            raise ValueError("pin descriptions need pin_description_cite citing the datasheet")
        if self.symbol_by is not None and self.symbol_by.param not in self.parameters:
            raise ValueError(f"symbol_by names unknown parameter {self.symbol_by.param}")
        unknown = sorted(set(self.pin_ratings) - set(self.pins))
        if unknown:
            raise ValueError(f"pin_ratings name unknown pins: {', '.join(unknown)}")
        noted = [
            name for name, pin in self.pins.items() if pin.description_note and not pin.description
        ]
        if noted:
            raise ValueError(f"description_note without a description on {', '.join(noted)}")
        return self

    def description_cite(self, pin: str) -> dict[str, str] | None:
        """Where this pin's description comes from: the document, and the table row by pin
        number and datasheet name (plus any appended note), e.g. "Table 3-1, pin 3 (EN)"."""
        definition = self.pins.get(pin)
        if not definition or not definition.description or not self.pin_description_cite:
            return None
        numbers = ", ".join(str(n) for n in definition.numbers)
        label = "pins" if len(definition.numbers) > 1 else "pin"
        row = f"{label} {numbers} ({definition.datasheet_name or pin})"
        location = f"{self.pin_description_cite.table}, {row}"
        if definition.description_note:
            location += f", {definition.description_note}"
        return {"document": self.pin_description_cite.document, "location": location}

    def symbol_for(self, params: dict[str, Any]) -> str | None:
        """The KiCad lib_id to place for a component with these parameters."""
        if self.symbol_by is not None:
            chosen = self.symbol_by.symbols.get(str(params.get(self.symbol_by.param)))
            if chosen is not None:
                return chosen
        return self.symbol

    def effective_flags(self, pin: str, variant: str | None) -> frozenset[str]:
        """Flags on `pin`. With no variant, assume every variant's restrictions."""
        definition = self.pins.get(pin)
        flags = set(definition.flags) if definition else set()
        if variant is None:
            for candidate in self.variants.values():
                flags.update(candidate.extra_flags.get(pin, []))
        elif variant in self.variants:
            flags.update(self.variants[variant].extra_flags.get(pin, []))
        return frozenset(flags)

    def legal_pins(self, peripheral: str, signal: str) -> list[str]:
        """Pins that can carry `peripheral.signal`, in part-file order."""
        block = self.peripherals.get(peripheral)
        if block is None:
            return []
        token = f"{peripheral}.{signal}"
        return [
            name
            for name, pin in self.pins.items()
            if token in pin.functions
            or (block.routable == "gpio_matrix" and "gpio" in pin.functions)
        ]
