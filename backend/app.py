# -*- coding: utf-8 -*-
"""Flask HTTP API for the NEO voice-controlled smart home assistant."""
from __future__ import annotations

import os
import sys

_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from flask import Flask, jsonify, request

from hardware import HardwareController
from llm import NeoAssistant


def create_app(
    assistant: NeoAssistant | None = None,
    hardware: HardwareController | None = None,
) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    hw = hardware if hardware is not None else HardwareController.from_env()
    neo = assistant if assistant is not None else NeoAssistant(hardware=hw)

    @app.get("/health")
    def health():
        return (
            jsonify(
                {
                    "status": "ok",
                    "model": neo.model,
                    "hardware_mode": "mock" if hw.mock else "serial",
                }
            ),
            200,
        )

    @app.post("/api")
    def handle_api():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON payload."}), 400

        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            return jsonify({"error": "Field 'text' is required."}), 400

        try:
            result = neo.handle_message(text.strip())
            return jsonify(result), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 500
        except Exception:
            return jsonify({"error": "Failed to process assistant request."}), 500

    return app


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").strip().lower() in ("1", "true", "yes")
    create_app().run(host=host, port=port, debug=debug)
