"""Dependency-light HTTP client for the Pi `/api/robotics/v1` facade."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Mapping, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from .contract import RobiticsAction, RobiticsActionResult, RobiticsDirection


ROBITICS_API_VERSION = "1.0"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")


class RobiticsControlError(RuntimeError):
    """Raised when transport or the Pi semantic API rejects a request."""


@dataclass(frozen=True, slots=True)
class RobiticsControlConfig:
    base_url: str
    request_timeout_ms: int = 1200
    poll_interval_ms: int = 100
    action_timeout_ms: int = 25_000
    feed_pwm: int = -255
    feed_duration_ms: int = 5000
    deal_pwm: int = 255
    deal_duration_ms: int = 1000

    def __post_init__(self) -> None:
        parsed = urlsplit(self.base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("base_url must be an absolute credential-free HTTP(S) URL")
        if parsed.path not in {"", "/"}:
            raise ValueError("base_url must not contain an API path")
        if not 100 <= self.request_timeout_ms <= 60_000:
            raise ValueError("request_timeout_ms must be between 100 and 60000")
        if not 20 <= self.poll_interval_ms <= 10_000:
            raise ValueError("poll_interval_ms must be between 20 and 10000")
        if not 1000 <= self.action_timeout_ms <= 300_000:
            raise ValueError("action_timeout_ms must be between 1000 and 300000")
        for name, value in (
            ("feed_pwm", self.feed_pwm),
            ("deal_pwm", self.deal_pwm),
        ):
            if value == 0 or not -255 <= value <= 255:
                raise ValueError(f"{name} must be a non-zero signed PWM in [-255, 255]")
        for name, value in (
            ("feed_duration_ms", self.feed_duration_ms),
            ("deal_duration_ms", self.deal_duration_ms),
        ):
            if not 100 <= value <= 60_000:
                raise ValueError(f"{name} must be between 100 and 60000")

    @classmethod
    def from_json(cls, path: Path) -> RobiticsControlConfig:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, Mapping):
            raise ValueError("Robitics control config root must be an object")
        unknown = set(value) - {
            "schema_version",
            "base_url",
            "request_timeout_ms",
            "poll_interval_ms",
            "action_timeout_ms",
            "dispense",
        }
        if unknown:
            raise ValueError(f"unknown Robitics control config fields: {sorted(unknown)}")
        if value.get("schema_version") != "1.0":
            raise ValueError("unsupported Robitics control config schema version")
        dispense = value.get("dispense", {})
        if not isinstance(dispense, Mapping):
            raise ValueError("dispense must be an object")
        unknown_dispense = set(dispense) - {
            "feed_pwm",
            "feed_duration_ms",
            "deal_pwm",
            "deal_duration_ms",
        }
        if unknown_dispense:
            raise ValueError(f"unknown dispense config fields: {sorted(unknown_dispense)}")
        return cls(
            base_url=str(value.get("base_url", "")),
            request_timeout_ms=_integer(value, "request_timeout_ms", 1200),
            poll_interval_ms=_integer(value, "poll_interval_ms", 100),
            action_timeout_ms=_integer(value, "action_timeout_ms", 25_000),
            feed_pwm=_integer(dispense, "feed_pwm", -255),
            feed_duration_ms=_integer(dispense, "feed_duration_ms", 5000),
            deal_pwm=_integer(dispense, "deal_pwm", 255),
            deal_duration_ms=_integer(dispense, "deal_duration_ms", 1000),
        )


class JsonTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        payload: Mapping[str, object] | None,
        timeout_seconds: float,
    ) -> Mapping[str, object]: ...


class UrlLibJsonTransport:
    def request(
        self,
        method: str,
        url: str,
        payload: Mapping[str, object] | None,
        timeout_seconds: float,
    ) -> Mapping[str, object]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method=method,
        )
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                raw = response.read()
        except HTTPError as exc:
            raw = exc.read()
            message = _error_message(raw) or f"HTTP {exc.code}"
            raise RobiticsControlError(message) from exc
        except (TimeoutError, URLError, OSError) as exc:
            raise RobiticsControlError(f"Robitics transport failed: {exc}") from exc
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RobiticsControlError("Robitics response was not valid JSON") from exc
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise RobiticsControlError(
                    "Robitics response contained invalid nested JSON"
                ) from exc
        if not isinstance(value, Mapping):
            raise RobiticsControlError("Robitics response must be a JSON object")
        return value


class RobiticsHttpClient:
    """Explicit semantic client; construction and reads never enable motors.

    Retrying one HTTP event uses the same request ID.  Each subsequent face
    heartbeat must use a new ID so the Pi dead-man timer is actually refreshed.
    """

    physical_motion = True

    def __init__(
        self,
        config: RobiticsControlConfig,
        *,
        transport: JsonTransport | None = None,
    ) -> None:
        self.config = config
        self.transport = transport or UrlLibJsonTransport()

    def capabilities(self) -> Mapping[str, object]:
        return self._get("/api/robotics/v1/capabilities", "capabilities")

    def status(self) -> Mapping[str, object]:
        return self._get("/api/robotics/v1/status", "status")

    def get_config(self) -> Mapping[str, object]:
        return self._get("/api/robotics/v1/config", "config")

    def update_config(
        self, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        return self._post("/api/robotics/v1/config", payload, "config")

    def set_motor_enabled(self, enabled: bool) -> Mapping[str, object]:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        return self._post("/api/robotics/v1/gate", {"enabled": enabled}, "gate")

    def get_action_result(self, request_id: str) -> RobiticsActionResult:
        normalized = _request_id(request_id)
        value = self._get(
            f"/api/robotics/v1/requests/{quote(normalized, safe='')}",
            "result",
        )
        return _parse_action_result(value, normalized)

    def follow_line_to_end(self, request_id: str) -> RobiticsActionResult:
        return self._action(request_id, RobiticsAction.FOLLOW_LINE_TO_END)

    def start_face_turn(
        self, request_id: str, direction: RobiticsDirection
    ) -> RobiticsActionResult:
        return self._action(
            request_id, RobiticsAction.FACE_TURN_START, direction=direction
        )

    def heartbeat_face_turn(self, request_id: str) -> RobiticsActionResult:
        return self._action(request_id, RobiticsAction.FACE_TURN_HEARTBEAT)

    def stop_face_turn(self, request_id: str) -> RobiticsActionResult:
        return self._action(request_id, RobiticsAction.FACE_TURN_STOP)

    def start_line_recenter(
        self, request_id: str, direction: RobiticsDirection
    ) -> RobiticsActionResult:
        return self._action(
            request_id, RobiticsAction.LINE_RECENTER_START, direction=direction
        )

    def stop_line_recenter(self, request_id: str) -> RobiticsActionResult:
        return self._action(request_id, RobiticsAction.LINE_RECENTER_STOP)

    def preset_turn(
        self,
        request_id: str,
        direction: RobiticsDirection,
        degrees: int,
    ) -> RobiticsActionResult:
        if isinstance(degrees, bool) or degrees not in {90, 180}:
            raise ValueError("degrees must be 90 or 180")
        return self._action(
            request_id,
            RobiticsAction.PRESET_TURN,
            direction=direction,
            extra={"degrees": degrees},
        )

    def dispense_one(self, request_id: str) -> RobiticsActionResult:
        return self._action(
            request_id,
            RobiticsAction.DISPENSE_ONE,
            extra={
                "feed_pwm": self.config.feed_pwm,
                "feed_duration_ms": self.config.feed_duration_ms,
                "deal_pwm": self.config.deal_pwm,
                "deal_duration_ms": self.config.deal_duration_ms,
            },
        )

    def stop(self, request_id: str) -> RobiticsActionResult:
        return self._action(request_id, RobiticsAction.STOP)

    def _action(
        self,
        request_id: str,
        action: RobiticsAction,
        *,
        direction: RobiticsDirection | None = None,
        extra: Mapping[str, object] | None = None,
    ) -> RobiticsActionResult:
        request_id = _request_id(request_id)
        payload: dict[str, object] = {
            "request_id": request_id,
            "action": action.value,
        }
        if direction is not None:
            if not isinstance(direction, RobiticsDirection):
                raise ValueError("direction must be a RobiticsDirection")
            payload["direction"] = direction.value
        if extra:
            payload.update(extra)
        value = self._post("/api/robotics/v1/actions", payload, "result")
        return _parse_action_result(value, request_id, expected_action=action)

    def _get(self, path: str, key: str) -> Mapping[str, object]:
        response = self.transport.request(
            "GET", self._url(path), None, self.config.request_timeout_ms / 1000
        )
        return _unwrap(response, key)

    def _post(
        self, path: str, payload: Mapping[str, object], key: str
    ) -> Mapping[str, object]:
        response = self.transport.request(
            "POST",
            self._url(path),
            payload,
            self.config.request_timeout_ms / 1000,
        )
        return _unwrap(response, key)

    def _url(self, path: str) -> str:
        return f"{self.config.base_url.rstrip('/')}{path}"


def _integer(value: Mapping[str, object], key: str, default: int) -> int:
    raw = value.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"{key} must be an integer")
    return raw


def _request_id(value: object) -> str:
    normalized = str(value or "").strip()
    if not REQUEST_ID_PATTERN.fullmatch(normalized):
        raise ValueError(
            "request_id must be 1 to 160 URL-safe characters "
            "(letters, digits, dot, underscore, colon or hyphen)"
        )
    return normalized


def _parse_action_result(
    value: Mapping[str, object],
    request_id: str,
    *,
    expected_action: RobiticsAction | None = None,
) -> RobiticsActionResult:
    detail = value.get("detail")
    if not isinstance(detail, Mapping):
        raise RobiticsControlError("action result detail must be an object")
    try:
        actual_action = RobiticsAction(str(value.get("action", "")))
    except ValueError as exc:
        raise RobiticsControlError("action result contains an unknown action") from exc
    if str(value.get("request_id", "")) != request_id:
        raise RobiticsControlError("action result request_id does not match request")
    if expected_action is not None and actual_action is not expected_action:
        raise RobiticsControlError("action result does not match request")
    return RobiticsActionResult(
        request_id=request_id,
        action=actual_action,
        accepted=value.get("accepted") is True,
        detail=detail,
        completion_evidence=(
            str(value["completion_evidence"])
            if value.get("completion_evidence") is not None
            else None
        ),
        physical_card_exit_verified=(
            value.get("physical_card_exit_verified")
            if isinstance(value.get("physical_card_exit_verified"), bool)
            else None
        ),
    )


def _unwrap(response: Mapping[str, object], key: str) -> Mapping[str, object]:
    if response.get("ok") is not True:
        raise RobiticsControlError(str(response.get("error", "Robitics request failed")))
    value = response.get(key)
    if not isinstance(value, Mapping):
        raise RobiticsControlError(f"Robitics response is missing object field {key}")
    if value.get("api_version") != ROBITICS_API_VERSION:
        raise RobiticsControlError("Robitics response uses an unsupported API version")
    return value


def _error_message(raw: bytes) -> str | None:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return str(value.get("error")) if isinstance(value, Mapping) and value.get("error") else None


__all__ = [
    "JsonTransport",
    "REQUEST_ID_PATTERN",
    "ROBITICS_API_VERSION",
    "RobiticsControlConfig",
    "RobiticsControlError",
    "RobiticsHttpClient",
    "UrlLibJsonTransport",
]
