"""Dual-mode LLM orchestrator (OpenAI Responses API + OpenAI-compatible Chat Completions)."""
from __future__ import annotations

import json
import logging
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if __package__:
    from .config import VALID_LLM_API_MODES
    from .hardware import ROOMS, HardwareController
else:
    from config import VALID_LLM_API_MODES
    from hardware import ROOMS, HardwareController

if TYPE_CHECKING:
    if __package__:
        from .config import Settings
    else:
        from config import Settings

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-5-mini"
VALID_API_MODES = VALID_LLM_API_MODES

SYSTEM_PROMPT = (
    "Eres NEO, un asistente virtual inteligente de control domótico diseñado para "
    "brindar accesibilidad y comodidad en el hogar. Responde siempre en español claro, "
    "cálido y conciso (ideal para lectura por voz TTS). Cuando el usuario pida controlar "
    "luces, puertas, consultar el estado de los dispositivos o solicitar una presentación, "
    "utiliza las herramientas disponibles."
)

PRESENTATION_TEXT = (
    "Hola, soy NEO, tu asistente de voz inteligente. Fui diseñado para hacer tu vida "
    "más fácil y cómoda, ayudándote a controlar las luces y accesos de tu hogar con "
    "el sonido de tu voz, especialmente pensado como apoyo para personas con movilidad "
    "reducida. No necesitas recordar comandos exactos: simplemente habla conmigo."
)

ROOM_LABELS: dict[str, str] = {
    "garaje": "del garaje",
    "cocina": "de la cocina",
    "comedor": "del comedor",
    "bano": "del baño",
    "habitacion1": "de la habitación 1",
    "habitacion2": "de la habitación 2",
}


class AssistantConfigError(RuntimeError):
    """Raised when required LLM configuration (such as OPENAI_API_KEY) is missing."""


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "control_light",
        "description": "Enciende o apaga una luz específica del hogar o todas las luces.",
        "parameters": {
            "type": "object",
            "properties": {
                "room": {
                    "type": "string",
                    "enum": [*ROOMS, "todo"],
                    "description": "Ambiente a controlar o 'todo' para todas las luces.",
                },
                "state": {
                    "type": "string",
                    "enum": ["on", "off"],
                    "description": (
                        "Estado deseado de la luz ('on' para encender, 'off' para apagar)."
                    ),
                },
            },
            "required": ["room", "state"],
            "additionalProperties": False,
        },
    },
    {
        "name": "control_door",
        "description": "Abre o cierra la puerta principal controlada por el motor.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["open", "close"],
                    "description": "Acción sobre la puerta ('open' o 'close').",
                }
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_presentation",
        "description": (
            "Ejecuta la secuencia de presentación de NEO (luces + saludo) "
            "cuando el usuario dice 'NEO preséntate' o solicita una presentación."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_home_status",
        "description": (
            "Consulta el estado actual de todas las luces y de la puerta del hogar."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
]

RESPONSES_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": spec["name"],
        "description": spec["description"],
        "parameters": spec["parameters"],
        "strict": True,
    }
    for spec in TOOL_SPECS
]

CHAT_COMPLETIONS_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": spec["name"],
            "description": spec["description"],
            "strict": True,
            "parameters": spec["parameters"],
        },
    }
    for spec in TOOL_SPECS
]

# Alias preserved for callers importing TOOLS directly
TOOLS: list[dict[str, Any]] = CHAT_COMPLETIONS_TOOLS


@dataclass(frozen=True)
class ToolCallRequest:
    """Provider-agnostic representation of a model tool invocation."""

    call_id: str
    name: str
    arguments: Any


@dataclass(frozen=True)
class ModelTurn:
    """Normalized first-turn output from either OpenAI API mode."""

    text: str
    tool_calls: tuple[ToolCallRequest, ...]
    raw_state: Any


class LLMProviderAdapter(Protocol):
    """Protocol for adapting an OpenAI wire endpoint to NeoAssistant."""

    def first_turn(
        self,
        client: Any,
        model: str,
        history: list[dict[str, str]],
        user_text: str,
    ) -> ModelTurn:
        ...

    def follow_up_turn(
        self,
        client: Any,
        model: str,
        turn: ModelTurn,
        tool_results: list[dict[str, str]],
    ) -> str:
        ...


class ResponsesAPIAdapter:
    """Adapter for OpenAI's modern Responses API (client.responses.create)."""

    @staticmethod
    def _extract_text(response: Any, output_items: list[Any]) -> str:
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()

        chunks: list[str] = []
        for item in output_items:
            item_type = (
                item.get("type") if isinstance(item, dict) else getattr(item, "type", None)
            )
            if item_type != "message":
                continue
            content = (
                item.get("content")
                if isinstance(item, dict)
                else getattr(item, "content", None)
            )
            if isinstance(content, str) and content.strip():
                chunks.append(content.strip())
                continue
            if isinstance(content, list):
                for part in content:
                    part_type = (
                        part.get("type")
                        if isinstance(part, dict)
                        else getattr(part, "type", None)
                    )
                    part_text = (
                        part.get("text")
                        if isinstance(part, dict)
                        else getattr(part, "text", None)
                    )
                    if part_type in (None, "output_text", "text") and isinstance(
                        part_text, str
                    ):
                        if part_text.strip():
                            chunks.append(part_text.strip())
        return "\n".join(chunks).strip()

    @staticmethod
    def _serialize_output_item(item: Any) -> dict[str, Any]:
        if isinstance(item, dict):
            return dict(item)
        if hasattr(item, "model_dump"):
            return item.model_dump(exclude_none=True)
        if hasattr(item, "__dict__"):
            return {k: v for k, v in vars(item).items() if v is not None}
        raise ValueError(f"Unsupported response output item: {type(item)!r}")

    def first_turn(
        self,
        client: Any,
        model: str,
        history: list[dict[str, str]],
        user_text: str,
    ) -> ModelTurn:
        input_items: list[dict[str, Any]] = [
            *history,
            {"role": "user", "content": user_text},
        ]
        response = client.responses.create(
            model=model,
            instructions=SYSTEM_PROMPT,
            input=input_items,
            tools=RESPONSES_TOOLS,
            store=False,
        )
        output_items = list(getattr(response, "output", None) or [])
        tool_calls = tuple(
            ToolCallRequest(
                call_id=item.call_id,
                name=item.name,
                arguments=getattr(item, "arguments", "{}"),
            )
            for item in output_items
            if getattr(item, "type", None) == "function_call"
        )
        text = self._extract_text(response, output_items)
        return ModelTurn(
            text=text,
            tool_calls=tool_calls,
            raw_state={"input_items": input_items, "output_items": output_items},
        )

    def follow_up_turn(
        self,
        client: Any,
        model: str,
        turn: ModelTurn,
        tool_results: list[dict[str, str]],
    ) -> str:
        follow_up_input: list[dict[str, Any]] = list(turn.raw_state["input_items"])
        for item in turn.raw_state["output_items"]:
            follow_up_input.append(self._serialize_output_item(item))
        for res in tool_results:
            follow_up_input.append(
                {
                    "type": "function_call_output",
                    "call_id": res["call_id"],
                    "output": res["output"],
                }
            )

        follow_up = client.responses.create(
            model=model,
            instructions=SYSTEM_PROMPT,
            input=follow_up_input,
            store=False,
        )
        output_items = list(getattr(follow_up, "output", None) or [])
        return self._extract_text(follow_up, output_items)


class ChatCompletionsAdapter:
    """Adapter for OpenAI-compatible Chat Completions endpoints (Ollama, Groq, OpenRouter)."""

    @staticmethod
    def _serialize_tool_calls(tool_calls: list[Any]) -> list[dict[str, Any]]:
        serialized = []
        for tc in tool_calls:
            serialized.append(
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    },
                }
            )
        return serialized

    def first_turn(
        self,
        client: Any,
        model: str,
        history: list[dict[str, str]],
        user_text: str,
    ) -> ModelTurn:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": user_text},
        ]
        first = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=CHAT_COMPLETIONS_TOOLS,
            tool_choice="auto",
        )
        if not getattr(first, "choices", None):
            raise RuntimeError("LLM returned no choices.")

        msg = first.choices[0].message
        raw_tool_calls = list(getattr(msg, "tool_calls", None) or [])
        tool_calls = tuple(
            ToolCallRequest(
                call_id=tc.id,
                name=tc.function.name,
                arguments=getattr(tc.function, "arguments", "{}"),
            )
            for tc in raw_tool_calls
        )
        return ModelTurn(
            text=(msg.content or "").strip(),
            tool_calls=tool_calls,
            raw_state={
                "messages": messages,
                "assistant_content": msg.content or "",
                "tool_calls": raw_tool_calls,
            },
        )

    def follow_up_turn(
        self,
        client: Any,
        model: str,
        turn: ModelTurn,
        tool_results: list[dict[str, str]],
    ) -> str:
        messages: list[dict[str, Any]] = list(turn.raw_state["messages"])
        messages.append(
            {
                "role": "assistant",
                "content": turn.raw_state["assistant_content"],
                "tool_calls": self._serialize_tool_calls(turn.raw_state["tool_calls"]),
            }
        )
        for res in tool_results:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": res["call_id"],
                    "content": res["output"],
                }
            )

        follow_up = client.chat.completions.create(
            model=model,
            messages=messages,
        )
        if not getattr(follow_up, "choices", None):
            return ""
        return (follow_up.choices[0].message.content or "").strip()


def resolve_tool_call(name: str, arguments: dict[str, Any]) -> tuple[str, str]:
    """Map an LLM tool call to an Arduino serial command and Spanish status summary."""
    if name == "control_light":
        room = str(arguments.get("room", "")).strip().lower()
        state = str(arguments.get("state", "")).strip().lower()
        if room not in (*ROOMS, "todo"):
            raise ValueError(f"Invalid room: {room!r}")
        if state not in ("on", "off"):
            raise ValueError(f"Invalid light state: {state!r}")

        prefix = "encender" if state == "on" else "apagar"
        if room == "todo":
            status = (
                "Todas las luces han sido encendidas."
                if state == "on"
                else "Todas las luces han sido apagadas."
            )
            return f"{prefix}_todo", status

        room_label = ROOM_LABELS[room]
        verb = "encendida" if state == "on" else "apagada"
        return f"{prefix}_{room}", f"La luz {room_label} ha sido {verb}."

    if name == "control_door":
        action = str(arguments.get("action", "")).strip().lower()
        if action not in ("open", "close"):
            raise ValueError(f"Invalid door action: {action!r}")
        command = "abrir_puerta" if action == "open" else "cerrar_puerta"
        status = "La puerta fue abierta." if action == "open" else "La puerta fue cerrada."
        return command, status

    if name == "run_presentation":
        return "presentacion", "Secuencia de presentación ejecutada."

    raise ValueError(f"Unknown tool: {name!r}")


class NeoAssistant:
    """Coordinates LLM tool calling and Arduino hardware execution."""

    def __init__(
        self,
        hardware: HardwareController,
        client: Any = None,
        model: str | None = None,
        api_mode: str = "responses",
        base_url: str = "",
        api_key: str | None = None,
        timeout: float = 20.0,
        max_sessions: int = 50,
        max_history_turns: int = 6,
    ) -> None:
        normalized_mode = api_mode.strip().lower()
        if normalized_mode not in VALID_API_MODES:
            raise ValueError(
                f"Unsupported LLM API mode: {api_mode!r}. "
                f"Expected one of {VALID_API_MODES}."
            )

        self.hardware = hardware
        self._client = client
        self.model = (model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL
        self.api_mode = normalized_mode
        self.base_url = base_url.strip()
        self._api_key = api_key
        self.timeout = timeout
        self.max_sessions = max_sessions
        self.max_history_turns = max_history_turns
        self._adapter: LLMProviderAdapter = (
            ResponsesAPIAdapter()
            if self.api_mode == "responses"
            else ChatCompletionsAdapter()
        )
        self._sessions: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
        self._sessions_lock = threading.Lock()

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        hardware: HardwareController,
    ) -> NeoAssistant:
        """Build a NeoAssistant instance from validated Settings."""
        return cls(
            hardware=hardware,
            model=settings.openai_model,
            api_mode=settings.llm_api_mode,
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key or None,
            timeout=settings.openai_timeout,
        )

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        api_key = (
            self._api_key
            if self._api_key is not None
            else os.getenv("OPENAI_API_KEY", "")
        ).strip()
        base_url = (self.base_url or os.getenv("OPENAI_BASE_URL", "")).strip()

        if not api_key:
            if base_url:
                api_key = "local-no-key"
            else:
                raise AssistantConfigError("OPENAI_API_KEY is not configured.")

        from openai import OpenAI

        kwargs: dict[str, Any] = {
            "api_key": api_key,
            "timeout": self.timeout,
            "max_retries": 2,
        }
        if base_url:
            kwargs["base_url"] = base_url

        self._client = OpenAI(**kwargs)
        return self._client

    def _get_session_history(self, session_id: str | None) -> list[dict[str, str]]:
        if not session_id:
            return []
        with self._sessions_lock:
            history = self._sessions.get(session_id)
            if history is None:
                return []
            self._sessions.move_to_end(session_id)
            return list(history)

    def _append_session_turn(
        self, session_id: str | None, user_text: str, assistant_text: str
    ) -> None:
        if not session_id:
            return
        with self._sessions_lock:
            history = self._sessions.get(session_id, [])
            history.append({"role": "user", "content": user_text})
            history.append({"role": "assistant", "content": assistant_text})
            max_messages = self.max_history_turns * 2
            if len(history) > max_messages:
                history = history[-max_messages:]
            self._sessions[session_id] = history
            self._sessions.move_to_end(session_id)
            while len(self._sessions) > self.max_sessions:
                self._sessions.popitem(last=False)

    @staticmethod
    def _parse_arguments(raw_args: Any) -> dict[str, Any]:
        if isinstance(raw_args, dict):
            return dict(raw_args)
        if not isinstance(raw_args, str):
            raise ValueError("Tool arguments must be a JSON object.")
        parsed = json.loads(raw_args or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("Tool arguments JSON must decode to an object.")
        return parsed

    def handle_message(self, text: str, session_id: str | None = None) -> dict[str, Any]:
        """Process a user voice/text instruction and execute any requested tools."""
        client = self._get_client()
        history = self._get_session_history(session_id)
        turn = self._adapter.first_turn(client, self.model, history, text)

        if not turn.tool_calls:
            self._append_session_turn(session_id, text, turn.text)
            return {"response": turn.text, "actions": []}

        executed_actions: list[str] = []
        status_summaries: list[str] = []
        tool_results: list[dict[str, str]] = []
        only_presentation = (
            len(turn.tool_calls) == 1 and turn.tool_calls[0].name == "run_presentation"
        )

        for tc in turn.tool_calls:
            try:
                args = self._parse_arguments(tc.arguments)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning("Malformed tool arguments for %s: %s", tc.name, exc)
                tool_results.append(
                    {
                        "call_id": tc.call_id,
                        "output": json.dumps(
                            {"ok": False, "error": str(exc)}, ensure_ascii=False
                        ),
                    }
                )
                continue

            if tc.name == "get_home_status":
                state = self.hardware.get_state()
                tool_results.append(
                    {
                        "call_id": tc.call_id,
                        "output": json.dumps(
                            {"ok": True, "status": state}, ensure_ascii=False
                        ),
                    }
                )
                continue

            try:
                cmd, status = resolve_tool_call(tc.name, args)
            except ValueError as exc:
                logger.warning("Rejected tool call %s(%s): %s", tc.name, args, exc)
                tool_results.append(
                    {
                        "call_id": tc.call_id,
                        "output": json.dumps(
                            {"ok": False, "error": str(exc)}, ensure_ascii=False
                        ),
                    }
                )
                continue

            self.hardware.send(cmd)
            executed_actions.append(cmd)
            status_summaries.append(status)
            tool_results.append(
                {
                    "call_id": tc.call_id,
                    "output": json.dumps(
                        {"ok": True, "command": cmd, "status": status},
                        ensure_ascii=False,
                    ),
                }
            )

        if only_presentation and executed_actions == ["presentacion"]:
            self._append_session_turn(session_id, text, PRESENTATION_TEXT)
            return {"response": PRESENTATION_TEXT, "actions": executed_actions}

        final_text = self._adapter.follow_up_turn(client, self.model, turn, tool_results)
        if not final_text:
            final_text = " ".join(status_summaries).strip()

        self._append_session_turn(session_id, text, final_text)
        return {"response": final_text, "actions": executed_actions}
