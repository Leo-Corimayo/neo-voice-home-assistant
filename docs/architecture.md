# NEO — Technical Architecture & Engineering Decisions

This document explains the system design, trade-offs, safety controls, and hardware integration choices behind **NEO — Voice-Controlled Smart Home Assistant**.

---

## End-to-End Request Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as User (Spanish Voice / Text)
    participant App as Flutter Client (/mobile)
    participant API as Flask API (/backend/app.py)
    participant LLM as Dual-Mode LLM Adapter (/backend/llm.py)
    participant HW as HardwareController (/backend/hardware.py)
    participant MCU as Arduino Firmware (/firmware)

    User->>App: Voice utterance or typed command
    App->>API: POST /api {text, session_id} (+ optional X-API-Key)
    API->>API: Validate JSON, length limit, auth
    API->>LLM: handle_message(text, session_id)
    LLM->>LLM: Build prompt + bounded session context
    Note over LLM: First turn via OpenAI Responses API<br/>or Chat Completions (Ollama / compatible)
    LLM-->>LLM: Model emits strict function_call(s)
    LLM->>HW: send("encender_cocina") / get_state()
    HW->>HW: Acquire lock & validate against VALID_COMMANDS allowlist
    HW->>MCU: "encender_cocina\n" (9600 baud UART)
    MCU->>MCU: Non-blocking buffer parse + GPIO write
    MCU-->>HW: "OK:encender_cocina\n"
    HW-->>LLM: Execution confirmed + mirrored state updated
    LLM->>LLM: Follow-up turn for natural Spanish TTS reply
    LLM-->>API: {response, actions}
    API-->>App: 200 OK {response, actions, devices}
    App->>User: Render response & action chips + speak via TTS
```

---

## Key Engineering Decisions (ADRs)

### 1. Dual-Mode LLM Provider Architecture (`Responses API` + `Chat Completions`)
- **Context:** OpenAI recommends the **Responses API (`/v1/responses`)** for new agentic/tool-calling workloads and scheduled deprecation of legacy `gpt-4o-mini` endpoints, while open-source/local servers (Ollama, LM Studio, Groq, OpenRouter) expose **Chat Completions (`/v1/chat/completions`)**.
- **Decision:** Define a single canonical `TOOL_SPECS` list in `backend/llm.py` that derives both wire schemas (`RESPONSES_TOOLS` and `CHAT_COMPLETIONS_TOOLS`) and delegates transport to two lightweight adapters (`ResponsesAPIAdapter` and `ChatCompletionsAdapter`).
- **Trade-off:** Adds ~100 lines of adapter code, but completely decouples domain logic from provider wire formats and lets evaluators run NEO either with OpenAI's modern Responses API (`gpt-5-mini`, `store=False`) or 100% locally and free with Ollama via `OPENAI_BASE_URL`.

### 2. Defense-in-Depth Between LLM Output and Physical Hardware
- **Context:** Connecting an LLM directly to physical actuators (relays and motors) introduces risks from hallucinations, malformed JSON, or prompt injection.
- **Decision:** Enforce multiple independent safety layers:
  1. **Strict Function Schemas (`"strict": true`, `additionalProperties: false`):** Restricts arguments to typed enums (`ROOMS`, `on`/`off`, `open`/`close`).
  2. **Deterministic Resolver (`resolve_tool_call`):** Re-validates every tool name and parameter in Python; malformed JSON or invalid arguments are caught per-tool without crashing half-executed batches.
  3. **Hardware Command Allowlist (`VALID_COMMANDS`):** `HardwareController.send()` rejects any command outside an explicit `frozenset` before touching the UART stream.
  4. **HTTP Hardening:** `16 KiB` body cap, `MAX_TEXT_LENGTH` validation, and optional constant-time (`hmac.compare_digest`) `API_KEY` authentication for LAN deployments.

### 3. Non-Blocking Embedded Firmware on ATmega328P (2 KB SRAM)
- **Context:** Earlier firmware used Arduino `String` concatenation, blocking `Serial.readStringUntil('\n')`, and `delay()` chains totaling ~14.6 seconds during `presentacion` (preventing emergency commands and risking heap fragmentation on a 2 KB SRAM MCU). Additionally, `cerrarPuerta()` only drove a single pin `LOW`, failing to reverse the motor.
- **Decision:**
  - Replace dynamic `String` with a fixed 64-byte static `rxBuffer` filled non-blockingly in `loop()` and Flash-resident literals (`F(...)`).
  - Drive both the 1-second door motor pulse and the presentation light sequence via `millis()` overflow-safe state machines (`now - startMs >= interval`), allowing immediate `OK:presentacion` ACKs and clean preemption when any new light command arrives.
  - Upgrade door actuation to a two-pin H-bridge control (`D8` IN1 open, `D9` IN2 close) with a mandatory `detenerMotorPuerta()` interlock so both bridge inputs are never `HIGH` simultaneously.
  - Provide `#define RELAY_ACTIVE_LOW` to support both active-HIGH and standard active-LOW relay modules without code rewrites.

### 4. Thread-Safe UART Ownership & Serial Reliability
- **Context:** Flask serves concurrent requests across threads, while an Arduino Uno/Nano resets on DTR assertion whenever a new serial connection opens.
- **Decision:**
  - Protect connection lifecycle, UART I/O, bounded history (`deque`), and mirrored device state with a `threading.Lock`.
  - Deploy Gunicorn with `--workers 1 --threads 4` so a single process owns the serial file descriptor and in-memory LRU session store.
  - Apply configurable `SERIAL_BOOT_DELAY` (2.0s default on real serial) + `reset_input_buffer()`, flush writes, verify `OK:`/`ERR:` firmware acknowledgements, and close/reset the handle on `OSError` or timeout for automatic reconnection on the next command.

### 5. Accessibility-First Mobile Architecture
- **Context:** NEO targets users with reduced mobility; broken Android 9+ cleartext HTTP, missing Android 11+ `RecognitionService` queries, premature mid-sentence STT cutoffs (`confidence > 0.8`), and English TTS defaults directly break usability.
- **Decision:**
  - Refactor Flutter client into `config`, `models`, `services` (`NeoApiClient`, `VoiceService` interface + `DeviceVoiceService`), and `pages` (`HomePage`) with dependency injection for deterministic widget tests.
  - Configure Spanish STT/TTS locales, stop TTS before listening to prevent audio self-capture, dispatch voice commands on `finalResult` (or manual stop) only, expose `Semantics(liveRegion: true)` announcements for screen readers, and include a text command fallback bar.

---

## Hardware Wiring Reference (Arduino Uno / Nano)

```text
                      +---------------------------+
                      |     Arduino Uno / Nano    |
                      |                           |
   USB UART (9600) <==| USB                    D2 |---> Relay CH1 (Garaje)
                      |                        D3 |---> Relay CH2 (Cocina)
                      |                        D4 |---> Relay CH3 (Comedor)
                      |                        D5 |---> Relay CH4 (Bano)
                      |                        D6 |---> Relay CH5 (Habitacion 1)
                      |                        D7 |---> Relay CH6 (Habitacion 2)
                      |                           |
                      |                        D8 |---> L298N IN1 (Door Open)
                      |                        D9 |---> L298N IN2 (Door Close)
                      |                       GND |---> Common GND (Relays + L298N)
                      +---------------------------+
                                                    L298N OUT1/OUT2 ---> Door DC Motor
```

> **Note:** Power the relay coils and DC door motor from an external 5V/12V power supply sharing a common `GND` with the Arduino rather than drawing motor/coil current through the board's 5V regulator.
