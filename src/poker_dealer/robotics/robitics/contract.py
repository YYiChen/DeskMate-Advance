"""State-machine-facing semantic contract for the Robitics control service."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Mapping, Protocol


class RobiticsDirection(StrEnum):
    LEFT = "LEFT"
    RIGHT = "RIGHT"


class RobiticsAction(StrEnum):
    FOLLOW_LINE_TO_END = "follow_line_to_end"
    FACE_TURN_START = "face_turn_start"
    FACE_TURN_HEARTBEAT = "face_turn_heartbeat"
    FACE_TURN_STOP = "face_turn_stop"
    LINE_RECENTER_START = "line_recenter_start"
    LINE_RECENTER_STOP = "line_recenter_stop"
    PRESET_TURN = "preset_turn"
    DISPENSE_ONE = "dispense_one"
    STOP = "stop"


@dataclass(frozen=True, slots=True)
class RobiticsActionResult:
    request_id: str
    action: RobiticsAction
    accepted: bool
    detail: Mapping[str, object]
    completion_evidence: str | None = None
    physical_card_exit_verified: bool | None = None

    def __post_init__(self) -> None:
        if not self.request_id.strip():
            raise ValueError("request_id must not be blank")
        if self.action is RobiticsAction.DISPENSE_ONE:
            if self.completion_evidence != "arduino_command_ack_only":
                raise ValueError("dispense result must declare its evidence boundary")
            if self.physical_card_exit_verified is not False:
                raise ValueError("current Robitics dispense cannot verify physical exit")


class RobiticsControlPort(Protocol):
    """Semantic API used below the deterministic game layer.

    Every mutating method requires a caller-generated request ID.  A retry uses
    the same ID.  Successive face heartbeats are distinct events and therefore
    use monotonically distinct IDs.
    """

    def capabilities(self) -> Mapping[str, object]: ...

    def status(self) -> Mapping[str, object]: ...

    def get_config(self) -> Mapping[str, object]: ...

    def update_config(
        self, payload: Mapping[str, object]
    ) -> Mapping[str, object]: ...

    def get_action_result(self, request_id: str) -> RobiticsActionResult: ...

    def set_motor_enabled(self, enabled: bool) -> Mapping[str, object]: ...

    def follow_line_to_end(self, request_id: str) -> RobiticsActionResult: ...

    def start_face_turn(
        self, request_id: str, direction: RobiticsDirection
    ) -> RobiticsActionResult: ...

    def heartbeat_face_turn(self, request_id: str) -> RobiticsActionResult: ...

    def stop_face_turn(self, request_id: str) -> RobiticsActionResult: ...

    def start_line_recenter(
        self, request_id: str, direction: RobiticsDirection
    ) -> RobiticsActionResult: ...

    def stop_line_recenter(self, request_id: str) -> RobiticsActionResult: ...

    def preset_turn(
        self,
        request_id: str,
        direction: RobiticsDirection,
        degrees: int,
    ) -> RobiticsActionResult: ...

    def dispense_one(self, request_id: str) -> RobiticsActionResult: ...

    def stop(self, request_id: str) -> RobiticsActionResult: ...


__all__ = [
    "RobiticsAction",
    "RobiticsActionResult",
    "RobiticsControlPort",
    "RobiticsDirection",
]
