"""Unit tests for HardwareController serial protocol, state tracking, and Settings."""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Settings
from hardware import ROOMS, HardwareConnectionError, HardwareController


class FakeSerialPort:
    def __init__(self, responses=None, fail_on_write=False):
        self.responses = list(responses or [])
        self.fail_on_write = fail_on_write
        self.written = []
        self.is_open = True
        self.reset_called = False
        self.closed = False

    def write(self, data: bytes):
        if self.fail_on_write:
            raise OSError("Simulated write disconnect")
        self.written.append(data.decode("utf-8"))
        return len(data)

    def flush(self):
        pass

    def readline(self) -> bytes:
        if not self.responses:
            return b""
        return self.responses.pop(0)

    def reset_input_buffer(self):
        self.reset_called = True

    def close(self):
        self.is_open = False
        self.closed = True


class TestHardwareAndConfig(unittest.TestCase):
    def test_mock_state_tracking_and_bounded_history(self):
        hw = HardwareController(mock=True, max_history=3)
        hw.send("encender_cocina")
        hw.send("encender_garaje")
        hw.send("abrir_puerta")
        hw.send("apagar_cocina")

        self.assertEqual(
            hw.history, ["encender_garaje", "abrir_puerta", "apagar_cocina"]
        )
        state = hw.get_state()
        self.assertFalse(state["lights"]["cocina"])
        self.assertTrue(state["lights"]["garaje"])
        self.assertEqual(state["door"], "open")

        hw.send("encender_todo")
        self.assertTrue(all(hw.get_state()["lights"].values()))

        hw.send("apagar_todo")
        self.assertFalse(any(hw.get_state()["lights"].values()))

        hw.send("cerrar_puerta")
        self.assertEqual(hw.get_state()["door"], "closed")
        self.assertTrue(hw.ping())

    def test_serial_ack_success_and_ping(self):
        fake_port = FakeSerialPort(
            responses=[b"OK:encender_comedor\n", b"OK:pong\n"]
        )
        hw = HardwareController(
            port="COM3",
            mock=False,
            boot_delay=0.0,
            serial_factory=lambda *a, **kw: fake_port,
        )
        res = hw.send("encender_comedor")
        self.assertEqual(res["mode"], "serial")
        self.assertEqual(res["ack"], "OK:encender_comedor")
        self.assertTrue(fake_port.reset_called)
        self.assertEqual(fake_port.written[0], "encender_comedor\n")
        self.assertTrue(hw.ping())
        hw.close()
        self.assertTrue(fake_port.closed)

    def test_serial_timeout_and_error_handling(self):
        timeout_port = FakeSerialPort(responses=[])
        hw_timeout = HardwareController(
            port="COM3",
            mock=False,
            boot_delay=0.0,
            serial_factory=lambda *a, **kw: timeout_port,
        )
        with self.assertRaises(HardwareConnectionError):
            hw_timeout.send("abrir_puerta")
        self.assertTrue(timeout_port.closed)

        err_port = FakeSerialPort(responses=[b"ERR:unknown_command\n"])
        hw_err = HardwareController(
            port="COM3",
            mock=False,
            boot_delay=0.0,
            serial_factory=lambda *a, **kw: err_port,
        )
        with self.assertRaises(HardwareConnectionError):
            hw_err.send("abrir_puerta")

    def test_serial_reconnects_after_write_error(self):
        ports = [
            FakeSerialPort(fail_on_write=True),
            FakeSerialPort(responses=[b"OK:encender_bano\n"]),
        ]
        hw = HardwareController(
            port="/dev/ttyUSB0",
            mock=False,
            boot_delay=0.0,
            serial_factory=lambda *a, **kw: ports.pop(0),
        )
        with self.assertRaises(HardwareConnectionError):
            hw.send("encender_bano")

        # Next send must reopen a fresh serial connection and succeed
        res = hw.send("encender_bano")
        self.assertEqual(res["ack"], "OK:encender_bano")
        self.assertTrue(hw.get_state()["lights"]["bano"])

    def test_settings_from_env_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            defaults = Settings.from_env()
            self.assertEqual(defaults.openai_model, "gpt-5-mini")
            self.assertEqual(defaults.llm_api_mode, "responses")
            self.assertEqual(defaults.openai_base_url, "")

        with patch.dict(
            os.environ,
            {"OPENAI_BASE_URL": "http://localhost:11434/v1"},
            clear=True,
        ):
            local_cfg = Settings.from_env()
            self.assertEqual(local_cfg.llm_api_mode, "chat_completions")

        with patch.dict(
            os.environ,
            {
                "OPENAI_BASE_URL": "https://my-gateway.example/v1",
                "LLM_API_MODE": "responses",
            },
            clear=True,
        ):
            override_cfg = Settings.from_env()
            self.assertEqual(override_cfg.llm_api_mode, "responses")

        env = {
            "OPENAI_MODEL": "gpt-5-mini",
            "LLM_API_MODE": "chat_completions",
            "PORT": "8080",
            "SERIAL_MOCK": "yes",
            "CORS_ORIGINS": "http://localhost:3000, https://example.com",
            "LOG_LEVEL": "debug",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = Settings.from_env()
            self.assertEqual(cfg.port, 8080)
            self.assertTrue(cfg.serial_mock)
            self.assertEqual(cfg.llm_api_mode, "chat_completions")
            self.assertEqual(
                cfg.cors_origins, ("http://localhost:3000", "https://example.com")
            )
            self.assertEqual(cfg.log_level, "DEBUG")

        with patch.dict(os.environ, {"PORT": "99999"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()

        with patch.dict(os.environ, {"SERIAL_MOCK": "maybe"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()

        with patch.dict(os.environ, {"LLM_API_MODE": "unknown_mode"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()

        self.assertEqual(len(ROOMS), 6)


if __name__ == "__main__":
    unittest.main()
