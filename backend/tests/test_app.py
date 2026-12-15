# -*- coding: utf-8 -*-
"""Unit and API endpoint tests for the NEO backend (mocked OpenAI + mock serial)."""
import json
import os
import sys
import unittest
from types import SimpleNamespace

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app import create_app
from hardware import HardwareController
from llm import PRESENTATION_TEXT, NeoAssistant


def _make_completion(content=None, tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _make_tool_call(call_id, name, arguments):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("Unexpected extra call to chat.completions.create")
        return self._responses.pop(0)


class FakeOpenAIClient:
    def __init__(self, responses):
        self.completions = FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


class TestNeoBackend(unittest.TestCase):
    def _build_client_and_hw(self, responses):
        hw = HardwareController(mock=True)
        fake_llm = FakeOpenAIClient(responses)
        assistant = NeoAssistant(hardware=hw, client=fake_llm, model="gpt-4o-mini")
        app = create_app(assistant=assistant, hardware=hw)
        return app.test_client(), hw, fake_llm

    def test_health_endpoint(self):
        client, _, _ = self._build_client_and_hw([])
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["hardware_mode"], "mock")
        self.assertEqual(data["model"], "gpt-4o-mini")

    def test_api_rejects_missing_or_empty_text(self):
        client, _, _ = self._build_client_and_hw([])
        self.assertEqual(client.post("/api", json={}).status_code, 400)
        self.assertEqual(client.post("/api", json={"text": "   "}).status_code, 400)

    def test_single_light_tool_call(self):
        tc = _make_tool_call("call_1", "control_light", {"room": "cocina", "state": "on"})
        client, hw, fake_llm = self._build_client_and_hw(
            [
                _make_completion(content="", tool_calls=[tc]),
                _make_completion(content="Encendí la luz de la cocina."),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé la luz de la cocina"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["encender_cocina"])
        self.assertEqual(data["response"], "Encendí la luz de la cocina.")
        self.assertEqual(hw.history, ["encender_cocina"])
        self.assertEqual(len(fake_llm.completions.calls), 2)

    def test_multi_tool_call_in_one_utterance(self):
        tc1 = _make_tool_call("call_1", "control_light", {"room": "garaje", "state": "on"})
        tc2 = _make_tool_call("call_2", "control_door", {"action": "open"})
        client, hw, _ = self._build_client_and_hw(
            [
                _make_completion(content="", tool_calls=[tc1, tc2]),
                _make_completion(content="Encendí la luz del garaje y abrí la puerta."),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé el garaje y abrí la puerta"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["encender_garaje", "abrir_puerta"])
        self.assertEqual(hw.history, ["encender_garaje", "abrir_puerta"])

    def test_all_lights_off_tool_call(self):
        tc = _make_tool_call("call_1", "control_light", {"room": "todo", "state": "off"})
        client, hw, _ = self._build_client_and_hw(
            [
                _make_completion(content="", tool_calls=[tc]),
                _make_completion(content="Apagué todas las luces."),
            ]
        )
        resp = client.post("/api", json={"text": "Apagá todas las luces"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["actions"], ["apagar_todo"])
        self.assertEqual(hw.history, ["apagar_todo"])

    def test_presentation_tool_call(self):
        tc = _make_tool_call("call_1", "run_presentation", {})
        client, hw, fake_llm = self._build_client_and_hw(
            [_make_completion(content="", tool_calls=[tc])]
        )
        resp = client.post("/api", json={"text": "NEO preséntate"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["presentacion"])
        self.assertEqual(data["response"], PRESENTATION_TEXT)
        self.assertEqual(hw.history, ["presentacion"])
        self.assertEqual(len(fake_llm.completions.calls), 1)

    def test_plain_conversation_without_tools(self):
        client, hw, fake_llm = self._build_client_and_hw(
            [_make_completion(content="Estoy listo para ayudarte.")]
        )
        resp = client.post("/api", json={"text": "Hola NEO, ¿cómo estás?"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], [])
        self.assertEqual(data["response"], "Estoy listo para ayudarte.")
        self.assertEqual(hw.history, [])
        self.assertEqual(len(fake_llm.completions.calls), 1)

    def test_hardware_rejects_unknown_command(self):
        hw = HardwareController(mock=True)
        with self.assertRaises(ValueError):
            hw.send("invalid_cmd")

    def test_hardware_requires_port_when_not_mock(self):
        hw = HardwareController(port="", mock=False)
        with self.assertRaises(RuntimeError):
            hw.send("abrir_puerta")


if __name__ == "__main__":
    unittest.main()
