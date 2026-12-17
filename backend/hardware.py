"""Serial hardware controller with allowlist validation, state tracking, and mock mode."""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    if __package__:
        from .config import Settings
    else:
        from config import Settings

logger = logging.getLogger(__name__)

ROOMS: tuple[str, ...] = (
    "garaje",
    "cocina",
    "comedor",
    "bano",
    "habitacion1",
    "habitacion2",
)

DIAGNOSTIC_COMMANDS: frozenset[str] = frozenset({"ping", "estado"})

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


class HardwareConnectionError(RuntimeError):
    """Raised when UART communication with the Arduino controller fails."""


class HardwareController:
    """Sends validated control commands to the Arduino controller over UART."""

    def __init__(
        self,
        port: str = "",
        baudrate: int = 9600,
        timeout: float = 1.0,
        mock: bool = False,
        boot_delay: float = 2.0,
        expect_ack: bool = True,
        max_history: int = 100,
        serial_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.port = port.strip()
        self.baudrate = baudrate
        self.timeout = timeout
        self.mock = mock
        self.boot_delay = boot_delay
        self.expect_ack = expect_ack
        self._serial_factory = serial_factory
        self._serial: Any = None
        self._lock = threading.Lock()
        self._history: deque[str] = deque(maxlen=max_history)
        self._lights: dict[str, bool] = {room: False for room in ROOMS}
        self._door_open: bool = False

    @property
    def history(self) -> list[str]:
        """Return a snapshot list of recently dispatched commands."""
        with self._lock:
            return list(self._history)

    @classmethod
    def from_settings(cls, settings: Settings) -> HardwareController:
        """Build a HardwareController instance from a validated Settings object."""
        return cls(
            port=settings.serial_port,
            baudrate=settings.serial_baudrate,
            timeout=settings.serial_timeout,
            mock=settings.serial_mock,
            boot_delay=settings.serial_boot_delay,
        )

    @classmethod
    def from_env(cls) -> HardwareController:
        """Build a HardwareController instance directly from environment variables."""
        port = os.getenv("SERIAL_PORT", "").strip()
        baudrate = int(os.getenv("SERIAL_BAUDRATE", "9600"))
        timeout = float(os.getenv("SERIAL_TIMEOUT", "1.0"))
        boot_delay = float(os.getenv("SERIAL_BOOT_DELAY", "2.0"))
        mock_flag = os.getenv("SERIAL_MOCK", "false").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        return cls(
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            mock=mock_flag,
            boot_delay=boot_delay,
        )

    def _open_serial(self) -> Any:
        if self._serial_factory is not None:
            return self._serial_factory(self.port, self.baudrate, timeout=self.timeout)
        import serial

        return serial.Serial(self.port, self.baudrate, timeout=self.timeout)

    def _ensure_connection_locked(self) -> Any:
        if self._serial is not None and getattr(self._serial, "is_open", True):
            return self._serial
        if not self.port:
            raise HardwareConnectionError(
                "SERIAL_PORT is not configured. Set SERIAL_PORT or enable SERIAL_MOCK=true."
            )
        try:
            conn = self._open_serial()
        except Exception as exc:
            raise HardwareConnectionError(
                f"Unable to open serial port {self.port!r}: {exc}"
            ) from exc

        if self.boot_delay > 0:
            time.sleep(self.boot_delay)
        if hasattr(conn, "reset_input_buffer"):
            try:
                conn.reset_input_buffer()
            except Exception:
                pass
        self._serial = conn
        logger.info("Connected to Arduino on %s @ %d baud", self.port, self.baudrate)
        return self._serial

    def _close_locked(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            finally:
                self._serial = None

    def _update_state_locked(self, command: str) -> None:
        if command == "encender_todo":
            for room in ROOMS:
                self._lights[room] = True
        elif command == "apagar_todo" or command == "presentacion":
            for room in ROOMS:
                self._lights[room] = False
        elif command.startswith("encender_"):
            room = command.removeprefix("encender_")
            if room in self._lights:
                self._lights[room] = True
        elif command.startswith("apagar_"):
            room = command.removeprefix("apagar_")
            if room in self._lights:
                self._lights[room] = False
        elif command == "abrir_puerta":
            self._door_open = True
        elif command == "cerrar_puerta":
            self._door_open = False

    def _send_serial_locked(self, command: str) -> str | None:
        conn = self._ensure_connection_locked()
        try:
            conn.write((command + "\n").encode("utf-8"))
            if hasattr(conn, "flush"):
                conn.flush()
            if not self.expect_ack:
                return None
            raw_ack = conn.readline()
        except Exception as exc:
            self._close_locked()
            raise HardwareConnectionError(
                f"Serial I/O failure sending {command!r}: {exc}"
            ) from exc

        ack = (
            raw_ack.decode("utf-8", errors="replace").strip()
            if isinstance(raw_ack, (bytes, bytearray))
            else str(raw_ack).strip()
        )
        if not ack:
            self._close_locked()
            raise HardwareConnectionError(
                f"Timed out waiting for Arduino acknowledgement for {command!r}."
            )
        if ack.startswith("ERR:"):
            raise HardwareConnectionError(
                f"Arduino rejected command {command!r}: {ack}"
            )
        return ack

    def send(self, command: str) -> dict[str, Any]:
        """Validate and transmit a single newline-terminated command."""
        if command not in VALID_COMMANDS:
            raise ValueError(f"Unsupported hardware command: {command!r}")

        with self._lock:
            if self.mock:
                self._history.append(command)
                self._update_state_locked(command)
                logger.debug("Mock hardware command executed: %s", command)
                return {"command": command, "sent": True, "mode": "mock"}

            ack = self._send_serial_locked(command)
            self._history.append(command)
            self._update_state_locked(command)
            logger.info("Serial command executed: %s (ack=%s)", command, ack)
            result: dict[str, Any] = {"command": command, "sent": True, "mode": "serial"}
            if ack is not None:
                result["ack"] = ack
            return result

    def ping(self) -> bool:
        """Check hardware responsiveness (always True in mock mode)."""
        with self._lock:
            if self.mock:
                return True
            ack = self._send_serial_locked("ping")
            return ack == "OK:pong"

    def get_state(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of mirrored device states."""
        with self._lock:
            return {
                "lights": dict(self._lights),
                "door": "open" if self._door_open else "closed",
            }

    def close(self) -> None:
        """Close the serial port if open."""
        with self._lock:
            self._close_locked()

    def __enter__(self) -> HardwareController:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
