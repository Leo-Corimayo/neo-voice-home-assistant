"""Flask HTTP API for the NEO voice-controlled smart home assistant."""
from __future__ import annotations

import atexit
import hmac
import logging
import os
import sys

_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if not __package__ and _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

if __package__:
    from .config import Settings
    from .hardware import HardwareConnectionError, HardwareController
    from .llm import AssistantConfigError, NeoAssistant
else:
    from config import Settings
    from hardware import HardwareConnectionError, HardwareController
    from llm import AssistantConfigError, NeoAssistant

logger = logging.getLogger(__name__)
API_VERSION = "2.0.0"
MAX_SESSION_ID_LENGTH = 64


def _extract_api_key() -> str:
    header_key = request.headers.get("X-API-Key", "").strip()
    if header_key:
        return header_key
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


def create_app(
    assistant: NeoAssistant | None = None,
    hardware: HardwareController | None = None,
    settings: Settings | None = None,
) -> Flask:
    """Create and configure the Flask application."""
    cfg = settings if settings is not None else Settings.from_env()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

    owns_hardware = hardware is None
    hw = hardware if hardware is not None else HardwareController.from_settings(cfg)
    neo = (
        assistant
        if assistant is not None
        else NeoAssistant.from_settings(cfg, hw)
    )

    if owns_hardware:
        atexit.register(hw.close)

    def _is_authorized() -> bool:
        if not cfg.api_key:
            return True
        provided = _extract_api_key()
        return bool(provided) and hmac.compare_digest(provided, cfg.api_key)

    def _cors_origin_for_request() -> str | None:
        if not cfg.cors_origins:
            return None
        if "*" in cfg.cors_origins:
            return "*"
        origin = request.headers.get("Origin", "").strip()
        if origin and origin in cfg.cors_origins:
            return origin
        return None

    @app.before_request
    def handle_preflight():
        if request.method == "OPTIONS" and cfg.cors_origins:
            return Response(status=204)
        return None

    @app.after_request
    def attach_cors_headers(response: Response) -> Response:
        allowed_origin = _cors_origin_for_request()
        if allowed_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_origin
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, X-API-Key, Authorization"
            )
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            if allowed_origin != "*":
                response.headers.add("Vary", "Origin")
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def handle_payload_too_large(_exc: RequestEntityTooLarge):
        return jsonify({"error": "Request payload is too large."}), 413

    @app.get("/health")
    def health():
        return (
            jsonify(
                {
                    "status": "ok",
                    "version": API_VERSION,
                    "model": neo.model,
                    "llm_api_mode": neo.api_mode,
                    "hardware_mode": "mock" if hw.mock else "serial",
                }
            ),
            200,
        )

    @app.get("/status")
    def status():
        if not _is_authorized():
            return jsonify({"error": "Unauthorized."}), 401
        return (
            jsonify(
                {
                    "hardware_mode": "mock" if hw.mock else "serial",
                    "devices": hw.get_state(),
                }
            ),
            200,
        )

    @app.post("/api")
    def handle_api():
        if not _is_authorized():
            return jsonify({"error": "Unauthorized."}), 401

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON payload."}), 400

        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            return jsonify({"error": "Field 'text' is required."}), 400

        cleaned_text = text.strip()
        if len(cleaned_text) > cfg.max_text_length:
            return (
                jsonify(
                    {
                        "error": (
                            f"Field 'text' exceeds maximum length of "
                            f"{cfg.max_text_length} characters."
                        )
                    }
                ),
                400,
            )

        raw_session_id = payload.get("session_id")
        session_id: str | None = None
        if raw_session_id is not None:
            if not isinstance(raw_session_id, str) or not raw_session_id.strip():
                return jsonify({"error": "Field 'session_id' must be a non-empty string."}), 400
            session_id = raw_session_id.strip()
            if len(session_id) > MAX_SESSION_ID_LENGTH:
                return (
                    jsonify(
                        {
                            "error": (
                                f"Field 'session_id' exceeds maximum length of "
                                f"{MAX_SESSION_ID_LENGTH} characters."
                            )
                        }
                    ),
                    400,
                )

        try:
            result = neo.handle_message(cleaned_text, session_id=session_id)
            response_body = {
                "response": result.get("response", ""),
                "actions": result.get("actions", []),
                "devices": hw.get_state(),
            }
            return jsonify(response_body), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except (AssistantConfigError, HardwareConnectionError) as exc:
            logger.error("Service dependency error: %s", exc)
            return jsonify({"error": str(exc)}), 503
        except RuntimeError as exc:
            logger.error("Runtime error processing request: %s", exc)
            return jsonify({"error": str(exc)}), 500
        except Exception:
            logger.exception("Unexpected error processing /api request")
            return jsonify({"error": "Failed to process assistant request."}), 500

    return app


if __name__ == "__main__":
    cfg = Settings.from_env()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    create_app(settings=cfg).run(host=cfg.host, port=cfg.port, debug=cfg.flask_debug)
