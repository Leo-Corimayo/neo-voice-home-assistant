"""Unit and API endpoint tests for the NEO backend (Responses API + Chat Completions)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app import create_app
from config import Settings
from hardware import HardwareConnectionError, HardwareController
from llm import PRESENTATION_TEXT, NeoAssistant, resolve_tool_call


def _make_response(text: str = "", function_calls: list[SimpleNamespace] | None = None):
    output = list(function_calls or [])
    if text:
        output.append(
            SimpleNamespace(
                type="message",
                content=[SimpleNamespace(type="output_text", text=text)],
            )
        )
    return SimpleNamespace(output=output, output_text=text)


def _make_response_call(call_id: str, name: str, arguments: dict | str):
    serialized_args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return SimpleNamespace(
        type="function_call",
        call_id=call_id,
        name=name,
        arguments=serialized_args,
    )


class FakeResponsesEndpoint:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("Unexpected extra call to responses.create")
        return self._responses.pop(0)


class FakeResponsesClient:
    def __init__(self, responses):
        self.responses = FakeResponsesEndpoint(responses)


def _make_completion(content=None, tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _make_chat_tool_call(call_id, name, arguments):
    serialized_args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=serialized_args),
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


class FakeChatClient:
    def __init__(self, responses):
        self.completions = FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


class TestNeoBackend(unittest.TestCase):
    def _build_client_and_hw(self, responses, settings: Settings | None = None):
        hw = HardwareController(mock=True)
        fake_llm = FakeResponsesClient(responses)
        assistant = NeoAssistant(
            hardware=hw,
            client=fake_llm,
            model="gpt-5-mini",
            api_mode="responses",
        )
        app = create_app(assistant=assistant, hardware=hw, settings=settings or Settings())
        return app.test_client(), hw, fake_llm

    def test_health_endpoint(self):
        client, _, _ = self._build_client_and_hw([])
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["version"], "2.0.0")
        self.assertEqual(data["hardware_mode"], "mock")
        self.assertEqual(data["llm_api_mode"], "responses")
        self.assertEqual(data["model"], "gpt-5-mini")

    def test_status_endpoint_returns_initial_device_state(self):
        client, _, _ = self._build_client_and_hw([])
        resp = client.get("/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["hardware_mode"], "mock")
        self.assertEqual(data["devices"]["door"], "closed")
        self.assertFalse(any(data["devices"]["lights"].values()))

    def test_api_rejects_missing_or_empty_text(self):
        client, _, _ = self._build_client_and_hw([])
        self.assertEqual(client.post("/api", json={}).status_code, 400)
        self.assertEqual(client.post("/api", json={"text": "   "}).status_code, 400)
        self.assertEqual(
            client.post("/api", data="not json", content_type="text/plain").status_code,
            400,
        )

    def test_api_rejects_oversized_text_and_invalid_session_id(self):
        cfg = Settings(max_text_length=10)
        client, _, _ = self._build_client_and_hw([], settings=cfg)
        resp = client.post("/api", json={"text": "x" * 11})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("exceeds maximum length", resp.get_json()["error"])

        resp_session = client.post("/api", json={"text": "hola", "session_id": "   "})
        self.assertEqual(resp_session.status_code, 400)

    def test_single_light_tool_call(self):
        fc = _make_response_call("call_1", "control_light", {"room": "cocina", "state": "on"})
        client, hw, fake_llm = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc]),
                _make_response(text="Encendí la luz de la cocina."),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé la luz de la cocina"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["encender_cocina"])
        self.assertEqual(data["response"], "Encendí la luz de la cocina.")
        self.assertTrue(data["devices"]["lights"]["cocina"])
        self.assertEqual(hw.history, ["encender_cocina"])
        self.assertEqual(len(fake_llm.responses.calls), 2)
        follow_up_input = fake_llm.responses.calls[1]["input"]
        self.assertEqual(follow_up_input[-1]["type"], "function_call_output")
        self.assertEqual(follow_up_input[-1]["call_id"], "call_1")
        self.assertFalse(fake_llm.responses.calls[0]["store"])

    def test_multi_tool_call_in_one_utterance(self):
        fc1 = _make_response_call("call_1", "control_light", {"room": "garaje", "state": "on"})
        fc2 = _make_response_call("call_2", "control_door", {"action": "open"})
        client, hw, _ = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc1, fc2]),
                _make_response(text="Encendí la luz del garaje y abrí la puerta."),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé el garaje y abrí la puerta"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["encender_garaje", "abrir_puerta"])
        self.assertEqual(data["devices"]["door"], "open")
        self.assertTrue(data["devices"]["lights"]["garaje"])
        self.assertEqual(hw.history, ["encender_garaje", "abrir_puerta"])

    def test_all_lights_off_tool_call(self):
        fc = _make_response_call("call_1", "control_light", {"room": "todo", "state": "off"})
        client, hw, _ = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc]),
                _make_response(text="Apagué todas las luces."),
            ]
        )
        resp = client.post("/api", json={"text": "Apagá todas las luces"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["actions"], ["apagar_todo"])
        self.assertEqual(hw.history, ["apagar_todo"])

    def test_get_home_status_tool_call(self):
        fc = _make_response_call("call_1", "get_home_status", {})
        client, hw, fake_llm = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc]),
                _make_response(text="La luz del baño está encendida y la puerta está cerrada."),
            ]
        )
        hw.send("encender_bano")
        resp = client.post("/api", json={"text": "¿Qué está prendido?"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], [])
        self.assertEqual(len(fake_llm.responses.calls), 2)
        tool_output = json.loads(fake_llm.responses.calls[1]["input"][-1]["output"])
        self.assertTrue(tool_output["ok"])
        self.assertTrue(tool_output["status"]["lights"]["bano"])

    def test_presentation_tool_call(self):
        fc = _make_response_call("call_1", "run_presentation", {})
        client, hw, fake_llm = self._build_client_and_hw(
            [_make_response(function_calls=[fc])]
        )
        resp = client.post("/api", json={"text": "NEO preséntate"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], ["presentacion"])
        self.assertEqual(data["response"], PRESENTATION_TEXT)
        self.assertEqual(hw.history, ["presentacion"])
        self.assertEqual(len(fake_llm.responses.calls), 1)

    def test_plain_conversation_without_tools(self):
        # Also verify fallback extraction from output message content when output_text is None
        msg_only = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    content=[
                        SimpleNamespace(
                            type="output_text", text="Estoy listo para ayudarte."
                        )
                    ],
                )
            ],
            output_text=None,
        )
        client, hw, fake_llm = self._build_client_and_hw([msg_only])
        resp = client.post("/api", json={"text": "Hola NEO, ¿cómo estás?"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["actions"], [])
        self.assertEqual(data["response"], "Estoy listo para ayudarte.")
        self.assertEqual(hw.history, [])
        self.assertEqual(len(fake_llm.responses.calls), 1)

    def test_session_history_is_forwarded_across_turns(self):
        client, _, fake_llm = self._build_client_and_hw(
            [
                _make_response(text="Encendí la luz del comedor."),
                _make_response(text="Ya la apagué."),
            ]
        )
        r1 = client.post("/api", json={"text": "Prendé el comedor", "session_id": "mobile-1"})
        r2 = client.post("/api", json={"text": "Ahora apagala", "session_id": "mobile-1"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        second_call_input = fake_llm.responses.calls[1]["input"]
        contents = [item["content"] for item in second_call_input]
        self.assertIn("Prendé el comedor", contents)
        self.assertIn("Encendí la luz del comedor.", contents)

    def test_malformed_tool_json_does_not_crash_request(self):
        fc = _make_response_call("call_bad", "control_light", "{not valid json")
        client, hw, _ = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc]),
                _make_response(text="No pude entender ese comando, intenta de nuevo."),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé algo"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(hw.history, [])

    def test_empty_followup_falls_back_to_spanish_summary(self):
        fc = _make_response_call("call_1", "control_light", {"room": "bano", "state": "on"})
        client, _, _ = self._build_client_and_hw(
            [
                _make_response(function_calls=[fc]),
                _make_response(text="   "),
            ]
        )
        resp = client.post("/api", json={"text": "Prendé el baño"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["response"], "La luz del baño ha sido encendida.")

    def test_resolve_tool_call_spanish_grammar(self):
        self.assertEqual(
            resolve_tool_call("control_light", {"room": "garaje", "state": "on"}),
            ("encender_garaje", "La luz del garaje ha sido encendida."),
        )
        self.assertEqual(
            resolve_tool_call("control_light", {"room": "bano", "state": "off"}),
            ("apagar_bano", "La luz del baño ha sido apagada."),
        )
        self.assertEqual(
            resolve_tool_call("control_light", {"room": "habitacion1", "state": "on"}),
            ("encender_habitacion1", "La luz de la habitación 1 ha sido encendida."),
        )
        self.assertEqual(
            resolve_tool_call("control_light", {"room": "todo", "state": "off"}),
            ("apagar_todo", "Todas las luces han sido apagadas."),
        )

    def test_api_key_authentication_and_cors(self):
        cfg = Settings(api_key="secret-token", cors_origins=("http://localhost:3000",))
        client, _, _ = self._build_client_and_hw(
            [
                _make_response(text="Hola."),
                _make_response(text="Hola de nuevo."),
            ],
            settings=cfg,
        )
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/status").status_code, 401)
        self.assertEqual(client.post("/api", json={"text": "Hola"}).status_code, 401)

        resp_key = client.post(
            "/api",
            json={"text": "Hola"},
            headers={"X-API-Key": "secret-token", "Origin": "http://localhost:3000"},
        )
        self.assertEqual(resp_key.status_code, 200)
        self.assertEqual(
            resp_key.headers.get("Access-Control-Allow-Origin"), "http://localhost:3000"
        )

        resp_bearer = client.post(
            "/api",
            json={"text": "Hola"},
            headers={"Authorization": "Bearer secret-token"},
        )
        self.assertEqual(resp_bearer.status_code, 200)

        preflight = client.options(
            "/api", headers={"Origin": "http://localhost:3000"}
        )
        self.assertEqual(preflight.status_code, 204)

    def test_dependency_errors_return_503(self):
        hw = HardwareController(mock=True)
        orig_key = os.environ.pop("OPENAI_API_KEY", None)
        try:
            app = create_app(
                assistant=NeoAssistant(hardware=hw, client=None, model="gpt-5-mini"),
                hardware=hw,
                settings=Settings(),
            )
            resp = app.test_client().post("/api", json={"text": "Hola"})
            self.assertEqual(resp.status_code, 503)
        finally:
            if orig_key is not None:
                os.environ["OPENAI_API_KEY"] = orig_key

        class FailingAssistant:
            model = "gpt-5-mini"
            api_mode = "responses"

            def handle_message(self, text, session_id=None):
                raise HardwareConnectionError("Arduino disconnected")

        app_hw_err = create_app(
            assistant=FailingAssistant(), hardware=hw, settings=Settings()
        )
        resp_hw = app_hw_err.test_client().post("/api", json={"text": "Prendé la cocina"})
        self.assertEqual(resp_hw.status_code, 503)
        self.assertIn("Arduino disconnected", resp_hw.get_json()["error"])

    def test_hardware_rejects_unknown_command(self):
        hw = HardwareController(mock=True)
        with self.assertRaises(ValueError):
            hw.send("invalid_cmd")

    def test_hardware_requires_port_when_not_mock(self):
        hw = HardwareController(port="", mock=False)
        with self.assertRaises(RuntimeError):
            hw.send("abrir_puerta")


class TestChatCompletionsCompatibility(unittest.TestCase):
    def _build_chat_client(self, responses):
        hw = HardwareController(mock=True)
        fake_llm = FakeChatClient(responses)
        assistant = NeoAssistant(
            hardware=hw,
            client=fake_llm,
            model="qwen2.5:7b",
            api_mode="chat_completions",
            base_url="http://localhost:11434/v1",
        )
        app = create_app(assistant=assistant, hardware=hw, settings=Settings())
        return app.test_client(), hw, fake_llm

    def test_health_reports_chat_completions_mode(self):
        client, _, _ = self._build_chat_client([])
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["llm_api_mode"], "chat_completions")
        self.assertEqual(data["model"], "qwen2.5:7b")

    def test_chat_completions_multi_tool_and_session(self):
        tc1 = _make_chat_tool_call("call_1", "control_light", {"room": "cocina", "state": "on"})
        tc2 = _make_chat_tool_call("call_2", "control_door", {"action": "close"})
        client, hw, fake_llm = self._build_chat_client(
            [
                _make_completion(content="", tool_calls=[tc1, tc2]),
                _make_completion(content="Encendí la cocina y cerré la puerta."),
                _make_completion(content="Todo listo."),
            ]
        )
        r1 = client.post(
            "/api",
            json={"text": "Prendé la cocina y cerrá la puerta", "session_id": "ollama-1"},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()["actions"], ["encender_cocina", "cerrar_puerta"])
        self.assertEqual(hw.history, ["encender_cocina", "cerrar_puerta"])

        r2 = client.post("/api", json={"text": "Gracias", "session_id": "ollama-1"})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()["response"], "Todo listo.")
        msgs = fake_llm.completions.calls[2]["messages"]
        self.assertIn("Prendé la cocina y cerrá la puerta", [m["content"] for m in msgs])

    def test_custom_base_url_works_without_openai_api_key(self):
        captured = {}

        class FakeOpenAIModule:
            @staticmethod
            def OpenAI(**kwargs):
                captured.update(kwargs)
                return SimpleNamespace(**kwargs)

        hw = HardwareController(mock=True)
        assistant = NeoAssistant(
            hardware=hw,
            model="qwen2.5:7b",
            api_mode="chat_completions",
            base_url="http://localhost:11434/v1",
        )
        with patch.dict(os.environ, {}, clear=True):
            with patch.dict(sys.modules, {"openai": FakeOpenAIModule}):
                client = assistant._get_client()
                self.assertIsNotNone(client)
                self.assertEqual(captured["base_url"], "http://localhost:11434/v1")
                self.assertEqual(captured["api_key"], "local-no-key")

    def test_invalid_api_mode_raises_value_error(self):
        hw = HardwareController(mock=True)
        with self.assertRaises(ValueError):
            NeoAssistant(hardware=hw, api_mode="legacy_completions")


if __name__ == "__main__":
    unittest.main()
