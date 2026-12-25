"""构造、编码、解码和验证 UDP 命令报文，供低层进程使用。"""

from __future__ import annotations

import json
import math
from typing import Any, Sequence


PROTOCOL_VERSION = 1
JOINT_IDS = (0, 1)  # 右膝、左膝，顺序必须固定


def make_torque_packet(sequence: int, timestamp_ns: int, torque: Sequence[float], valid: bool) -> dict[str, Any]:
    if len(torque) != 2 or not all(math.isfinite(float(value)) for value in torque):
        raise ValueError("Torque command must contain two finite values")
    values = [float(value) if valid else 0.0 for value in torque]
    return {
        "version": PROTOCOL_VERSION,
        "sequence": int(sequence),
        "timestamp_ns": int(timestamp_ns),
        "valid": bool(valid),
        # 当前阶段只验证高层和 UDP，禁止通过报文直接使能硬件。
        "enable": False,
        "cmd": [
            {"id": joint_id, "q": 0.0, "dq": 0.0, "kp": 0.0, "kd": 0.0, "tau": values[index]}
            for index, joint_id in enumerate(JOINT_IDS)
        ],
    }


def encode_packet(packet: dict[str, Any]) -> bytes:
    validate_packet(packet)
    return json.dumps(packet, separators=(",", ":"), allow_nan=False).encode("utf-8")


def decode_packet(payload: bytes) -> dict[str, Any]:
    packet = json.loads(payload.decode("utf-8"))
    validate_packet(packet)
    return packet


def validate_packet(packet: dict[str, Any]) -> None:
    if not isinstance(packet, dict) or packet.get("version") != PROTOCOL_VERSION:
        raise ValueError("Unsupported packet")
    if (not isinstance(packet.get("sequence"), int) or isinstance(packet["sequence"], bool)
            or packet["sequence"] < 0):
        raise ValueError("Invalid sequence")
    if (not isinstance(packet.get("timestamp_ns"), int) or isinstance(packet["timestamp_ns"], bool)
            or packet["timestamp_ns"] < 0):
        raise ValueError("Invalid timestamp")
    if not isinstance(packet.get("valid"), bool) or not isinstance(packet.get("enable"), bool):
        raise ValueError("valid and enable must be boolean")
    commands = packet.get("cmd")
    if not isinstance(commands, list) or len(commands) != len(JOINT_IDS):
        raise ValueError("Expected two joint commands")
    for command, joint_id in zip(commands, JOINT_IDS):
        if not isinstance(command, dict) or command.get("id") != joint_id:
            raise ValueError("Unexpected joint order or command shape")
        for name in ("q", "dq", "kp", "kd", "tau"):
            value = command.get(name)
            if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError(f"Invalid command field: {name}")
