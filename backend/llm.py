# -*- coding: utf-8 -*-
"""OpenAI tool-calling orchestrator for the NEO smart home assistant."""
from __future__ import annotations

import json
import os
from typing import Any

from hardware import ROOMS, HardwareController

DEFAULT_MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = (
    "Eres NEO, un asistente virtual inteligente de control domótico diseñado para "
    "brindar accesibilidad y comodidad en el hogar. Responde siempre en español claro, "
    "cálido y conciso (ideal para lectura por voz TTS). Cuando el usuario pida controlar "
    "luces, puertas o una presentación, utiliza las herramientas disponibles."
)

PRESENTATION_TEXT = (
    "Hola, soy NEO, tu asistente de voz inteligente. Fui diseñado para hacer tu vida "
    "más fácil y cómoda, ayudándote a controlar las luces y accesos de tu hogar con "
    "el sonido de tu voz, especialmente pensado como apoyo para personas con movilidad "
    "reducida. No necesitas recordar comandos exactos: simplemente habla conmigo."
)

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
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
                        "description": "Estado deseado de la luz ('on' para encender, 'off' para apagar).",
                    },
                },
                "required": ["room", "state"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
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
    },
    {
        "type": "function",
        "function": {
            "name": "run_presentation",
            "description": (
                "Ejecuta la secuencia de presentación de NEO (luces + saludo) "
                "cuando el usuario dice 'NEO preséntate' o solicita una presentación."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
]


def resolve_tool_call(name: str, arguments: dict[str, Any]) -> tuple[str, str]:
    """Map an OpenAI tool call to an Arduino serial command and status summary."""
    if name == "control_light":
        room = str(arguments.get("room", "")).strip().lower()
        state = str(arguments.get("state", "")).strip().lower()
        if room not in (*ROOMS, "todo"):
            raise ValueError(f"Invalid room: {room!r}")
        if state not in ("on", "off"):
            raise ValueError(f"Invalid light state: {state!r}")

        prefix = "encender" if state == "on" else "apagar"
        command = f"{prefix}_todo" if room == "todo" else f"{prefix}_{room}"
        label = "todas las luces" if room == "todo" else f"la luz de {room}"
        verb = "encendida" if state == "on" else "apagada"
        return command, f"{label} ha sido {verb}."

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
    """Coordinates OpenAI tool calling and Arduino hardware execution."""

    def __init__(
        self,
        hardware: HardwareController,
        client: Any = None,
        model: str | None = None,
    ) -> None:
        self.hardware = hardware
        self._client = client
        self.model = (model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured.")
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key)
        return self._client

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

    def handle_message(self, text: str) -> dict[str, Any]:
        """Process a user voice/text instruction and execute any requested tools."""
        client = self._get_client()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ]

        first = client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )
        msg = first.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            return {"response": (msg.content or "").strip(), "actions": []}

        executed_actions: list[str] = []
        tool_messages: list[dict[str, Any]] = []
        only_presentation = len(tool_calls) == 1 and tool_calls[0].function.name == "run_presentation"

        for tc in tool_calls:
            raw_args = tc.function.arguments or "{}"
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            cmd, status = resolve_tool_call(tc.function.name, args)
            self.hardware.send(cmd)
            executed_actions.append(cmd)
            tool_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps({"command": cmd, "status": status}, ensure_ascii=False),
                }
            )

        if only_presentation:
            return {"response": PRESENTATION_TEXT, "actions": executed_actions}

        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": self._serialize_tool_calls(tool_calls),
            }
        )
        messages.extend(tool_messages)

        follow_up = client.chat.completions.create(
            model=self.model,
            messages=messages,
        )
        final_text = (follow_up.choices[0].message.content or "").strip()
        return {"response": final_text, "actions": executed_actions}
