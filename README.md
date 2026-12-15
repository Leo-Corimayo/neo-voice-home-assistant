# NEO — Voice-Controlled Smart Home Assistant (AI + IoT)

End-to-end **accessibility-focused smart home voice assistant** combining a **Flutter** mobile client (on-device Speech-to-Text & Text-to-Speech), a **Python Flask + OpenAI Tool Calling** backend (`gpt-4o-mini`), and an **Arduino UART serial firmware** controller for home lighting and motorized door access.

Designed to help people with reduced mobility operate physical home environments naturally through conversational Spanish voice commands rather than rigid trigger phrases.

---

## Architecture & Components

```mermaid
flowchart LR
    U["User Voice (Spanish)"] -->|"On-device STT"| M["Mobile Client (/mobile - Flutter)"]
    M -->|"POST /api {text}"| B["Backend API (/backend - Flask + Python)"]
    B -->|"tools + tool_choice=auto"| AI["OpenAI API (gpt-4o-mini)"]
    AI -->|"Structured Tool Calls"| B
    B -->|"Allowlisted UART Commands (9600 baud)"| F["Arduino Firmware (/firmware - controlhogar.ino)"]
    F -->|"GPIO Actuation (Pins 2-8)"| H["Lights & Door Motor"]
    B -->|"Natural Spanish Confirmation"| M
    M -->|"Spoken Feedback (TTS)"| U
```

| Directory | Stack | Responsibility |
| --- | --- | --- |
| [`/mobile`](mobile) | Flutter, Dart, `speech_to_text`, `flutter_tts`, `http` | Captures voice input, dispatches transcribed utterances to `/api` (configurable via `API_BASE_URL`), and speaks back the assistant response. |
| [`/backend`](backend) | Python 3.10+, Flask, OpenAI SDK v1+, `pyserial`, `python-dotenv` | Interprets natural language via OpenAI `tools` (`gpt-4o-mini`), validates commands against an allowlist, dispatches newline-terminated UART frames (or runs in `SERIAL_MOCK=true` mode), and generates spoken confirmations. |
| [`/firmware`](firmware) | Arduino C/C++ (`controlhogar.ino`) | Listens on `Serial` at `9600` baud, trims incoming commands, drives GPIO pins `2`–`8`, tracks device states, and replies with `OK:` / `ERR:` acknowledgements. |

---

## OpenAI Tool Definitions

The backend maps natural-language requests (including **multiple actions in a single utterance**, such as *"Prendé el garaje y abrí la puerta"*) onto three strictly typed OpenAI function tools in [`backend/llm.py`](backend/llm.py):

| Tool Name | Parameters | Mapped Serial Commands |
| --- | --- | --- |
| `control_light` | `room`: `garaje \| cocina \| comedor \| bano \| habitacion1 \| habitacion2 \| todo`<br>`state`: `on \| off` | `encender_<room>`, `apagar_<room>`, `encender_todo`, `apagar_todo` |
| `control_door` | `action`: `open \| close` | `abrir_puerta`, `cerrar_puerta` |
| `run_presentation` | *(none)* | `presentacion` (runs welcome light sequence + returns NEO accessibility introduction) |

---

## Hardware Pinout & Serial Protocol

Target board: **Arduino Uno / Nano** (`9600` baud, `\n`-terminated ASCII commands).

| Pin | Device | Supported Serial Commands |
| --- | --- | --- |
| `D2` | Garage light (`luzGaraje`) | `encender_garaje`, `apagar_garaje`, `encender_todo`, `apagar_todo` |
| `D3` | Kitchen light (`luzCocina`) | `encender_cocina`, `apagar_cocina`, `encender_todo`, `apagar_todo` |
| `D4` | Dining room light (`luzComedor`) | `encender_comedor`, `apagar_comedor`, `encender_todo`, `apagar_todo` |
| `D5` | Bathroom light (`luzBano`) | `encender_bano`, `apagar_bano`, `encender_todo`, `apagar_todo` |
| `D6` | Bedroom 1 light (`luzHabitacion1`) | `encender_habitacion1`, `apagar_habitacion1`, `encender_todo`, `apagar_todo` |
| `D7` | Bedroom 2 light (`luzHabitacion2`) | `encender_habitacion2`, `apagar_habitacion2`, `encender_todo`, `apagar_todo` |
| `D8` | Door motor (`motorPuerta`) | `abrir_puerta`, `cerrar_puerta` |
| `D2`–`D7` | Demo sequence | `presentacion` |

---

## Quickstart

### 1. Configure Environment

```bash
git clone https://github.com/Leo-Corimayo/neo-voice-home-assistant.git
cd neo-voice-home-assistant
cp .env.example .env
```

Edit `.env` and set `OPENAI_API_KEY`. Keep `SERIAL_MOCK=true` to test without physical Arduino hardware, or set `SERIAL_MOCK=false` and `SERIAL_PORT=COM3` (Windows) / `/dev/ttyUSB0` (Linux).

### 2. Run the Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

The server binds to `HOST:PORT` (defaults to `127.0.0.1:5000`; set `HOST=0.0.0.0` when connecting from a physical phone on your LAN).

### 3. Flash the Firmware (Optional for Hardware Mode)

Open [`firmware/controlhogar/controlhogar.ino`](firmware/controlhogar/controlhogar.ino) in the Arduino IDE, select your board and serial port, and upload.

### 4. Run the Mobile App

```bash
cd mobile
flutter pub get

# Android emulator (connects to host localhost via 10.0.2.2)
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:5000

# Physical device on LAN
flutter run --dart-define=API_BASE_URL=http://<YOUR_LAN_IP>:5000
```

---

## API Contract

### `GET /health`

```json
{
  "status": "ok",
  "model": "gpt-4o-mini",
  "hardware_mode": "mock"
}
```

### `POST /api`

Request:
```json
{
  "text": "Prendé la luz de la cocina y abrí la puerta"
}
```

Response (`200 OK`):
```json
{
  "response": "Encendí la luz de la cocina y abrí la puerta.",
  "actions": ["encender_cocina", "abrir_puerta"]
}
```

---

## Testing

The backend includes a mocked unit & endpoint test suite (no OpenAI network calls or physical Arduino required):

```bash
python -m unittest discover -s backend/tests -p "test_*.py" -v
```

Mobile widget smoke test:

```bash
cd mobile
flutter test
```

---

## License

MIT License — see [LICENSE](LICENSE).
