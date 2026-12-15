# -*- coding: utf-8 -*-
"""Serial hardware controller with allowlist validation and mock mode."""
from __future__ import annotations

import os
from typing import Any


ROOMS: tuple[str, ...] = (
    "garaje",
    "cocina",
    "comedor",
    "bano",
    "habitacion1",
    "habitacion2",
)

VALID_COMMANDS: frozenset[str] = frozenset(
    {
        "encender_todo",
        "apagar_todo",
        "abrir_puerta",
        "cerrar_puerta",
        "presentacion",
    }
    | {f"encender_{room}" for room in ROOMS}
    | {f"apagar_{room}" for room in ROOMS}
)


class HardwareController:
    """Sends validated control commands to the Arduino controller over UART."""

    def __init__(
        self,
        port: str = "",
        baudrate: int = 9600,
        timeout: float = 0.2,
        mock: bool = False,
    ) -> None:
        self.port = port.strip()
        self.baudrate = baudrate
        self.timeout = timeout
        self.mock = mock
        self._serial: Any = None
        self.history: list[str] = []

    @classmethod
    def from_env(cls) -> "HardwareController":
        """Build a HardwareController instance from environment variables."""
        port = os.getenv("SERIAL_PORT", "").strip()
        baudrate = int(os.getenv("SERIAL_BAUDRATE", "9600"))
        mock_flag = os.getenv("SERIAL_MOCK", "false").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        return cls(port=port, baudrate=baudrate, mock=mock_flag)

    def _ensure_connection(self) -> Any:
        if self._serial is not None and getattr(self._serial, "is_open", True):
            return self._serial
        if not self.port:
            raise RuntimeError(
                "SERIAL_PORT is not configured. Set SERIAL_PORT or enable SERIAL_MOCK=true."
            )
        import serial

        self._serial = serial.Serial(self.port, self.baudrate, timeout=self.timeout)
        return self._serial

    def send(self, command: str) -> dict[str, Any]:
        """Validate and transmit a single newline-terminated command."""
        if command not in VALID_COMMANDS:
            raise ValueError(f"Unsupported hardware command: {command!r}")

        self.history.append(command)
        if self.mock:
            return {"command": command, "sent": True, "mode": "mock"}

        conn = self._ensure_connection()
        conn.write((command + "\n").encode("utf-8"))
        return {"command": command, "sent": True, "mode": "serial"}

    def close(self) -> None:
        """Close the serial port if open."""
        if self._serial is not None:
            try:
                self._serial.close()
            finally:
                self._serial = None
