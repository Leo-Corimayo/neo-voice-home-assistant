# NEO — Voice-Controlled Smart Home Assistant (AI + IoT)

[![CI](https://github.com/Leo-Corimayo/neo-voice-home-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/Leo-Corimayo/neo-voice-home-assistant/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](backend)
[![Flutter 3.x](https://img.shields.io/badge/Flutter-3.x-02569B?logo=flutter&logoColor=white)](mobile)
[![Arduino Uno / Nano](https://img.shields.io/badge/Arduino-Uno%20%2F%20Nano-00979D?logo=arduino&logoColor=white)](firmware)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

End-to-end **accessibility-focused smart home voice assistant** combining a modular **Flutter** mobile client (on-device Speech-to-Text, Text-to-Speech, and text fallback), a **Python Flask** backend with a **dual-mode LLM provider layer** (OpenAI **Responses API** `gpt-5-mini` by default + **OpenAI-compatible Chat Completions** for local Ollama / Groq / OpenRouter), and a non-blocking **Arduino UART serial firmware** controller for home lighting and motorized door access.

Designed to help people with reduced mobility operate physical home environments naturally through conversational Spanish voice commands rather than rigid trigger phrases.

---

## Engineering Highlights

- **Dual-Mode LLM Architecture:** Clean adapter pattern supporting OpenAI's modern **Responses API** (`/v1/responses`, `store=False`) and **Chat Completions** (`/v1/chat/completions` + `OPENAI_BASE_URL` for local Ollama without an API key) from a single canonical tool schema.
- **Defense-in-Depth Hardware Safety:** Strict JSON schemas (`strict: true`), deterministic tool resolution, explicit UART command allowlist (`VALID_COMMANDS`), payload/text caps, and optional constant-time `API_KEY` authentication.
- **Non-Blocking Embedded Firmware:** Fixed-buffer UART parser (zero dynamic `String` heap fragmentation on ATmega328P's 2 KB SRAM), `millis()` state machines for interruptible lighting demos and door pulses, and a two-pin H-bridge interlock (`D8`/`D9`).
- **Production & CI Ready:** Containerized Gunicorn backend (`Dockerfile` + `docker-compose.yml`), OpenAPI 3.1 contract, and multi-job GitHub Actions CI (Ruff lint, 27 Python tests, Flutter analyze/test, and Docker build validation).

Deep dive: **[Architecture & Engineering Decisions](docs/architecture.md)** · **[OpenAPI 3.1 Specification](docs/openapi.yaml)**

---

## Architecture & Components

```mermaid
flowchart LR
    U["User Voice / Text (Spanish)"] -->|"On-device STT + Text Input"| M["Mobile Client (/mobile - Flutter)"]
    M -->|"POST /api {text, session_id}"| B["Backend API (/backend - Flask + Python)"]
    B -->|"Responses API / Chat Completions"| AI["LLM Provider (OpenAI gpt-5-mini / Ollama)"]
    AI -->|"Structured Tool Calls"| B
    B -->|"Allowlisted UART Commands + ACK (9600 baud)"| F["Arduino Firmware (/firmware - controlhogar.ino)"]
    F -->|"Non-blocking GPIO & H-Bridge (Pins 2-9)"| H["Lights & Door Motor"]
    B -->|"Natural Spanish Confirmation + Device State"| M
    M -->|"Spoken Feedback (TTS)"| U
```

| Directory | Stack | Responsibility |
| --- | --- | --- |
| [`/mobile`](mobile) | Flutter, Dart, `speech_to_text`, `flutter_tts`, `http` | Modular architecture (`config`, `models`, `services`, `pages`), captures voice or typed commands, monitors `/health`, renders conversation & action chips, and speaks replies via Spanish TTS. |
| [`/backend`](backend) | Python 3.10+, Flask, OpenAI SDK (`responses` + `chat_completions`), `pyserial`, Gunicorn | Validated `Settings`, dual-mode LLM adapter, thread-safe `HardwareController` with ACK verification & state tracking, bounded session memory, optional `API_KEY` auth, and CORS. |
| [`/firmware`](firmware) | Arduino C/C++ (`controlhogar.ino`) | Non-blocking `millis()` state machines for door motor & welcome sequence, fixed-buffer serial parser, H-bridge door interlock (`D8`/`D9`), configurable relay polarity, and `ping`/`estado` diagnostics. |
| [`/docs`](docs) | Markdown, Mermaid, OpenAPI 3.1 | Architecture ADRs, hardware wiring reference, and machine-readable API contract. |

---

## OpenAI / LLM Tool Definitions

The backend maps natural-language requests (including **multiple actions in a single utterance**, such as *"Prendé el garaje y abrí la puerta"*) onto four strict function tools in [`backend/llm.py`](backend/llm.py):

| Tool Name | Parameters | Mapped Action / Serial Command |
| --- | --- | --- |
| `control_light` | `room`: `garaje \| cocina \| comedor \| bano \| habitacion1 \| habitacion2 \| todo`<br>`state`: `on \| off` | `encender_<room>`, `apagar_<room>`, `encender_todo`, `apagar_todo` |
| `control_door` | `action`: `open \| close` | `abrir_puerta`, `cerrar_puerta` |
| `run_presentation` | *(none)* | `presentacion` (non-blocking welcome light sequence + NEO accessibility introduction) |
| `get_home_status` | *(none)* | Queries mirrored device state (`lights` & `door`) without touching serial hardware |

---

## Hardware Pinout & Serial Protocol

Target board: **Arduino Uno / Nano** (`9600` baud, `\n`-terminated ASCII commands, `OK:` / `ERR:` acknowledgements). See [`docs/architecture.md`](docs/architecture.md#hardware-wiring-reference-arduino-uno--nano) for the wiring schematic.

| Pin | Device | Supported Serial Commands |
| --- | --- | --- |
| `D2` | Garage light (`garaje`) | `encender_garaje`, `apagar_garaje`, `encender_todo`, `apagar_todo` |
| `D3` | Kitchen light (`cocina`) | `encender_cocina`, `apagar_cocina`, `encender_todo`, `apagar_todo` |
| `D4` | Dining room light (`comedor`) | `encender_comedor`, `apagar_comedor`, `encender_todo`, `apagar_todo` |
| `D5` | Bathroom light (`bano`) | `encender_bano`, `apagar_bano`, `encender_todo`, `apagar_todo` |
| `D6` | Bedroom 1 light (`habitacion1`) | `encender_habitacion1`, `apagar_habitacion1`, `encender_todo`, `apagar_todo` |
| `D7` | Bedroom 2 light (`habitacion2`) | `encender_habitacion2`, `apagar_habitacion2`, `encender_todo`, `apagar_todo` |
| `D8` | Door motor — Open (`PIN_MOTOR_ABRIR`, H-bridge IN1) | `abrir_puerta` (1s non-blocking pulse) |
| `D9` | Door motor — Close (`PIN_MOTOR_CERRAR`, H-bridge IN2) | `cerrar_puerta` (1s non-blocking pulse with interlock) |
| `D2`–`D7` | Demo sequence | `presentacion` |
| *(UART)* | Diagnostics | `ping` (`OK:pong`), `estado` (`OK:estado:...`) |

> **Relay polarity:** Set `#define RELAY_ACTIVE_LOW 1` at the top of [`firmware/controlhogar/controlhogar.ino`](firmware/controlhogar/controlhogar.ino) if your relay board triggers on `LOW`.

---

## Quickstart

### Option A — 1-Command Docker Setup (Fastest)

```bash
git clone https://github.com/Leo-Corimayo/neo-voice-home-assistant.git
cd neo-voice-home-assistant
cp .env.example .env   # add OPENAI_API_KEY (or configure Ollama below)
docker compose up --build
```

Test the running backend immediately with `curl`:

```bash
curl http://127.0.0.1:5000/health
curl http://127.0.0.1:5000/status
curl -X POST http://127.0.0.1:5000/api \
  -H "Content-Type: application/json" \
  -d '{"text": "Prendé la luz de la cocina y abrí la puerta", "session_id": "demo-1"}'
```

### Option B — Local Python Environment

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r backend/requirements.txt
python -m backend.app
```

**Run 100% locally & free with Ollama (no OpenAI key required):**
```env
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=qwen2.5:7b
# LLM_API_MODE auto-selects 'chat_completions' when OPENAI_BASE_URL is set
```

Keep `SERIAL_MOCK=true` to test without physical Arduino hardware, or set `SERIAL_MOCK=false` and `SERIAL_PORT=COM3` (Windows) / `/dev/ttyUSB0` (Linux). Set `API_KEY` to require `X-API-Key` / `Authorization: Bearer` on `/api` and `/status`.

### Flash the Firmware (Optional for Hardware Mode)

Open [`firmware/controlhogar/controlhogar.ino`](firmware/controlhogar/controlhogar.ino) in the Arduino IDE, select your board and serial port, and upload.

### Run the Mobile App

```bash
cd mobile
flutter pub get

# Android emulator (connects to host localhost via 10.0.2.2)
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:5000

# Physical device on LAN (with optional API_KEY)
flutter run --dart-define=API_BASE_URL=http://<YOUR_LAN_IP>:5000 --dart-define=API_KEY=<YOUR_API_KEY>
```

---

## API Contract

Full machine-readable specification: [`docs/openapi.yaml`](docs/openapi.yaml).

### `GET /health`

```json
{
  "status": "ok",
  "version": "2.0.0",
  "model": "gpt-5-mini",
  "llm_api_mode": "responses",
  "hardware_mode": "mock"
}
```

### `GET /status`

```json
{
  "hardware_mode": "mock",
  "devices": {
    "lights": {
      "garaje": false,
      "cocina": false,
      "comedor": false,
      "bano": false,
      "habitacion1": false,
      "habitacion2": false
    },
    "door": "closed"
  }
}
```

### `POST /api`

Request (`session_id` is optional for multi-turn conversational context):
```json
{
  "text": "Prendé la luz de la cocina y abrí la puerta",
  "session_id": "mobile-1"
}
```

Response (`200 OK`):
```json
{
  "response": "Encendí la luz de la cocina y abrí la puerta.",
  "actions": ["encender_cocina", "abrir_puerta"],
  "devices": {
    "lights": {
      "garaje": false,
      "cocina": true,
      "comedor": false,
      "bano": false,
      "habitacion1": false,
      "habitacion2": false
    },
    "door": "open"
  }
}
```

---

## Testing & Quality Checks

Backend mocked unit & API test suite (no OpenAI network calls or physical Arduino required):

```bash
python -m unittest discover -s backend/tests -p "test_*.py" -v
pytest -v
ruff check backend/
```

Mobile static analysis & widget test suite:

```bash
cd mobile
flutter analyze
flutter test
```

---

## License

MIT License — see [LICENSE](LICENSE).
