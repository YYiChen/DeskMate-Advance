from __future__ import annotations

import json
from pathlib import Path

import pytest

from poker_dealer.robotics.robitics import (
    RobiticsAction,
    RobiticsControlConfig,
    RobiticsControlError,
    RobiticsDirection,
    RobiticsHttpClient,
)
from poker_dealer.robotics import RobiticsHttpClient as PublicRobiticsHttpClient


ROOT = Path(__file__).resolve().parents[2]


class FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object, float]] = []
        self.responses: list[dict] = []

    def request(self, method, url, payload, timeout_seconds):
        self.calls.append((method, url, payload, timeout_seconds))
        if not self.responses:
            raise AssertionError("missing fake response")
        return self.responses.pop(0)


def test_config_parses_example_and_rejects_credentials(tmp_path: Path) -> None:
    assert PublicRobiticsHttpClient is RobiticsHttpClient
    config = RobiticsControlConfig.from_json(
        ROOT / "configs/runtime/robitics_control.example.json"
    )
    assert config.base_url == "http://100.80.46.54:5000"
    assert config.feed_pwm == -255

    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "base_url": "http://user:secret@robot.local:5000",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="credential-free"):
        RobiticsControlConfig.from_json(path)


def test_client_uses_explicit_gate_and_semantic_motion_actions() -> None:
    transport = FakeTransport()
    client = RobiticsHttpClient(
        RobiticsControlConfig("http://robot.local:5000"), transport=transport
    )
    transport.responses.extend(
        [
            {"ok": True, "gate": {"api_version": "1.0", "enabled": True}},
            {
                "ok": True,
                "result": {
                    "api_version": "1.0",
                    "request_id": "face-1",
                    "action": "face_turn_start",
                    "accepted": True,
                    "detail": {"state": "FACE_CENTER_TURN"},
                },
            },
            {
                "ok": True,
                "result": {
                    "api_version": "1.0",
                    "request_id": "line-1",
                    "action": "line_recenter_start",
                    "accepted": True,
                    "detail": {"state": "LINE_CENTER_TURN"},
                },
            },
        ]
    )

    assert client.set_motor_enabled(True)["enabled"] is True
    face = client.start_face_turn("face-1", RobiticsDirection.LEFT)
    line = client.start_line_recenter("line-1", RobiticsDirection.RIGHT)

    assert face.action is RobiticsAction.FACE_TURN_START
    assert line.action is RobiticsAction.LINE_RECENTER_START
    assert transport.calls[0][2] == {"enabled": True}
    assert transport.calls[1][2]["direction"] == "LEFT"
    assert transport.calls[2][2]["direction"] == "RIGHT"


def test_dispense_keeps_command_ack_separate_from_physical_exit_evidence() -> None:
    transport = FakeTransport()
    client = RobiticsHttpClient(
        RobiticsControlConfig("http://robot.local:5000"), transport=transport
    )
    transport.responses.append(
        {
            "ok": True,
            "result": {
                "api_version": "1.0",
                "request_id": "deal-1",
                "action": "dispense_one",
                "accepted": True,
                "detail": {"state": "completed"},
                "completion_evidence": "arduino_command_ack_only",
                "physical_card_exit_verified": False,
            },
        }
    )

    result = client.dispense_one("deal-1")
    assert result.physical_card_exit_verified is False
    assert result.completion_evidence == "arduino_command_ack_only"
    payload = transport.calls[0][2]
    assert payload["feed_pwm"] == -255
    assert payload["deal_pwm"] == 255


def test_client_fails_closed_on_rejected_or_malformed_response() -> None:
    transport = FakeTransport()
    client = RobiticsHttpClient(
        RobiticsControlConfig("http://robot.local:5000"), transport=transport
    )
    transport.responses.append({"ok": False, "error": "motor gate is disabled"})
    with pytest.raises(RobiticsControlError, match="motor gate"):
        client.follow_line_to_end("follow-1")

    transport.responses.append(
        {
            "ok": True,
            "result": {
                "api_version": "2.0",
                "request_id": "follow-2",
                "action": "follow_line_to_end",
                "accepted": True,
                "detail": {},
            },
        }
    )
    with pytest.raises(RobiticsControlError, match="unsupported API version"):
        client.follow_line_to_end("follow-2")


def test_client_can_resolve_a_lost_response_without_reposting() -> None:
    transport = FakeTransport()
    client = RobiticsHttpClient(
        RobiticsControlConfig("http://robot.local:5000"), transport=transport
    )
    transport.responses.append(
        {
            "ok": True,
            "result": {
                "api_version": "1.0",
                "request_id": "face-lost.1",
                "action": "face_turn_start",
                "accepted": True,
                "detail": {"state": "FACE_CENTER_TURN"},
            },
        }
    )

    result = client.get_action_result("face-lost.1")
    assert result.action is RobiticsAction.FACE_TURN_START
    assert transport.calls[0][0] == "GET"
    assert transport.calls[0][1].endswith("/requests/face-lost.1")
    with pytest.raises(ValueError, match="URL-safe"):
        client.get_action_result("face lost/1")


def test_preset_turn_uses_the_same_semantic_action_contract() -> None:
    transport = FakeTransport()
    client = RobiticsHttpClient(
        RobiticsControlConfig("http://robot.local:5000"), transport=transport
    )
    transport.responses.append(
        {
            "ok": True,
            "result": {
                "api_version": "1.0",
                "request_id": "preset-1",
                "action": "preset_turn",
                "accepted": True,
                "detail": {"state": "MANUAL_STEP"},
            },
        }
    )

    result = client.preset_turn("preset-1", RobiticsDirection.RIGHT, 90)
    assert result.action is RobiticsAction.PRESET_TURN
    assert transport.calls[0][2]["direction"] == "RIGHT"
    assert transport.calls[0][2]["degrees"] == 90
    with pytest.raises(ValueError, match="90 or 180"):
        client.preset_turn("preset-invalid", RobiticsDirection.LEFT, 45)
