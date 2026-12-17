"""Environment-driven configuration for the NEO backend."""
from __future__ import annotations

import os
from dataclasses import dataclass

VALID_LLM_API_MODES: tuple[str, ...] = ("responses", "chat_completions")


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean value: {raw!r}")


def _parse_int(
    raw: str | None,
    default: int,
    *,
    name: str,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    value = default if raw is None or not raw.strip() else int(raw.strip())
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")
    return value


def _parse_float(
    raw: str | None,
    default: float,
    *,
    name: str,
    min_value: float | None = None,
) -> float:
    value = default if raw is None or not raw.strip() else float(raw.strip())
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    return value


def _parse_csv(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings loaded from environment variables."""

    openai_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    openai_base_url: str = ""
    llm_api_mode: str = "responses"
    openai_timeout: float = 20.0
    host: str = "127.0.0.1"
    port: int = 5000
    flask_debug: bool = False
    serial_port: str = ""
    serial_baudrate: int = 9600
    serial_mock: bool = False
    serial_timeout: float = 1.0
    serial_boot_delay: float = 2.0
    api_key: str = ""
    cors_origins: tuple[str, ...] = ()
    max_text_length: int = 500
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> Settings:
        """Load and validate configuration from process environment variables."""
        log_level = (os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper()
        if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError(f"Invalid LOG_LEVEL: {log_level!r}")

        base_url = os.getenv("OPENAI_BASE_URL", "").strip()
        raw_mode = os.getenv("LLM_API_MODE", "").strip().lower()
        if not raw_mode:
            llm_api_mode = "chat_completions" if base_url else "responses"
        elif raw_mode in VALID_LLM_API_MODES:
            llm_api_mode = raw_mode
        else:
            raise ValueError(
                f"Invalid LLM_API_MODE: {raw_mode!r}. "
                "Expected 'responses' or 'chat_completions'."
            )

        return cls(
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-5-mini").strip() or "gpt-5-mini",
            openai_base_url=base_url,
            llm_api_mode=llm_api_mode,
            openai_timeout=_parse_float(
                os.getenv("OPENAI_TIMEOUT"), 20.0, name="OPENAI_TIMEOUT", min_value=1.0
            ),
            host=os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=_parse_int(
                os.getenv("PORT"), 5000, name="PORT", min_value=1, max_value=65535
            ),
            flask_debug=_parse_bool(os.getenv("FLASK_DEBUG"), False),
            serial_port=os.getenv("SERIAL_PORT", "").strip(),
            serial_baudrate=_parse_int(
                os.getenv("SERIAL_BAUDRATE"),
                9600,
                name="SERIAL_BAUDRATE",
                min_value=1,
            ),
            serial_mock=_parse_bool(os.getenv("SERIAL_MOCK"), False),
            serial_timeout=_parse_float(
                os.getenv("SERIAL_TIMEOUT"), 1.0, name="SERIAL_TIMEOUT", min_value=0.05
            ),
            serial_boot_delay=_parse_float(
                os.getenv("SERIAL_BOOT_DELAY"),
                2.0,
                name="SERIAL_BOOT_DELAY",
                min_value=0.0,
            ),
            api_key=os.getenv("API_KEY", "").strip(),
            cors_origins=_parse_csv(os.getenv("CORS_ORIGINS")),
            max_text_length=_parse_int(
                os.getenv("MAX_TEXT_LENGTH"),
                500,
                name="MAX_TEXT_LENGTH",
                min_value=1,
                max_value=10000,
            ),
            log_level=log_level,
        )
