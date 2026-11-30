"""Typed input schema for `propose_edit.ops`: one model per `Project.batch` operation.

The tool's JSON schema is a `oneOf` discriminated by `op`, so a model sees every operation and
its arguments. Each model dumps to exactly the dict `Project.batch` accepts.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def to_op(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class AddComponent(_Op):
    """Add a component on a board. Generic parts (generic/resistor, ...) take `value`,
    `params`, `footprint` and `dnp` (do not populate). From an AI, an addition that comes from
    no template needs `rationale` (why) and `cites` (Library IDs, e.g. SRC-..., or doc section
    ids); it is flagged unverified-addition in review."""

    op: Literal["add_component"]
    ref: str
    part: str
    board: str
    variant: str | None = None
    value: str | float | None = None
    params: dict[str, str | float] | None = None
    footprint: str | None = None
    dnp: bool = False
    rationale: str | None = None
    cites: list[str] | None = None


class SetComponent(_Op):
    """Create a component, or set all its fields in place (an omitted optional field is removed)."""

    op: Literal["set_component"]
    ref: str
    part: str
    board: str
    variant: str | None = None
    value: str | float | None = None
    params: dict[str, str | float] | None = None
    footprint: str | None = None
    dnp: bool = False


class RemoveComponent(_Op):
    """Remove a component; rejected while anything still references it."""

    op: Literal["remove_component"]
    ref: str


class Connect(_Op):
    """Add pins (COMPONENT.PIN) to a net, creating it if needed."""

    op: Literal["connect"]
    net: str
    endpoints: list[str] = Field(min_length=1)


class Disconnect(_Op):
    """Remove pins from a net; an emptied net is deleted."""

    op: Literal["disconnect"]
    net: str
    endpoints: list[str] = Field(min_length=1)


class SetNet(_Op):
    """Create a net or replace its pins."""

    op: Literal["set_net"]
    name: str
    endpoints: list[str] = Field(min_length=1)


class RenameNet(_Op):
    """Rename a net; constraints and an intent entry follow the new name."""

    op: Literal["rename_net"]
    old: str
    new: str


class RemoveNet(_Op):
    """Delete a net."""

    op: Literal["remove_net"]
    name: str


class AssignPin(_Op):
    """Assign a peripheral signal (e.g. spi2 cs.imu) to an MCU pin."""

    op: Literal["assign_pin"]
    component: str
    peripheral: str
    signal: str
    pin: str


class UnassignPin(_Op):
    """Remove a signal assignment."""

    op: Literal["unassign_pin"]
    component: str
    peripheral: str
    signal: str


class SetAssignmentPin(_Op):
    """Point an existing assignment at another pin; nets are left alone."""

    op: Literal["set_assignment_pin"]
    component: str
    peripheral: str
    signal: str
    pin: str


class MovePin(_Op):
    """Move a pin's net connections and assignments to another pin, together."""

    op: Literal["move_pin"]
    component: str
    from_pin: str
    to_pin: str


class AddOverride(_Op):
    """Record an intentional use of a flagged pin; the note says why."""

    op: Literal["add_override"]
    pin: str
    allow: str
    note: str = Field(min_length=1)


class RemoveOverride(_Op):
    """Remove an override."""

    op: Literal["remove_override"]
    pin: str
    allow: str


class SetRail(_Op):
    """Declare a supply rail's voltages (nominal and max); `nets` lists nets on the rail that
    no power pin marks. Voltage ratings are checked against max_v."""

    op: Literal["set_rail"]
    name: str
    nominal_v: float
    max_v: float
    nets: list[str] | None = None


class RemoveRail(_Op):
    """Remove a rail declaration."""

    op: Literal["remove_rail"]
    name: str


class AddInstance(_Op):
    """Record a placed template. Normally produced by propose_template, together with the
    components, nets and assignments it places; not something to write by hand."""

    op: Literal["add_instance"]
    name: str
    template: str
    version: int
    content_sha256: str
    review: str = "unverified"
    params: dict[str, str | float | bool] | None = None
    bindings: dict[str, str] | None = None
    components: dict[str, str] | None = None


class RemoveInstance(_Op):
    """Remove a template instance record (its components stay until removed)."""

    op: Literal["remove_instance"]
    name: str


class Place(_Op):
    """Move a part Puffin added (with its own wiring), or a whole template instance, by
    (dx, dy) mm in its schematic, while that write-back is still pending (not yet confirmed).
    Multiples of 1.27 mm. Existing hand-placed items never move. Always a schematic write."""

    op: Literal["place"]
    ref: str | None = None
    instance: str | None = None
    dx: float
    dy: float


EditOp = Annotated[
    AddComponent
    | SetComponent
    | RemoveComponent
    | Connect
    | Disconnect
    | SetNet
    | RenameNet
    | RemoveNet
    | AssignPin
    | UnassignPin
    | SetAssignmentPin
    | MovePin
    | AddOverride
    | RemoveOverride
    | SetRail
    | RemoveRail
    | AddInstance
    | RemoveInstance
    | Place,
    Field(discriminator="op"),
]

MODELS: tuple[type[_Op], ...] = (
    AddComponent, SetComponent, RemoveComponent, Connect, Disconnect, SetNet, RenameNet,
    RemoveNet, AssignPin, UnassignPin, SetAssignmentPin, MovePin, AddOverride, RemoveOverride,
    SetRail, RemoveRail, AddInstance, RemoveInstance,
)  # fmt: skip
# ops that change the schematic only, not the graph (not core OPERATIONS)
SCHEMATIC_MODELS: tuple[type[_Op], ...] = (Place,)
AGENT_FIELDS = ("rationale", "cites")  # stripped before the core sees an op
