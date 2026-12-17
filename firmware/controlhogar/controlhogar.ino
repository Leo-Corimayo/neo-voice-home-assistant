// Firmware de control domótico para Asistente NEO (Arduino Uno / Nano)
// Comunicación serial UART a 9600 baud, comandos ASCII terminados en '\n'

#include <Arduino.h>
#include <string.h>

// Cambiar a 1 si el módulo de relés se activa con nivel LOW
#define RELAY_ACTIVE_LOW 0

constexpr uint8_t PIN_MOTOR_ABRIR = 8;   // Puente H IN1
constexpr uint8_t PIN_MOTOR_CERRAR = 9;  // Puente H IN2

constexpr unsigned long SERIAL_BAUDRATE = 9600UL;
constexpr unsigned long DOOR_PULSE_MS = 1000UL;
constexpr size_t RX_BUFFER_SIZE = 64;

struct LightChannel {
  const char* name;
  uint8_t pin;
  bool isOn;
};

LightChannel LIGHTS[] = {
  {"garaje", 2, false},
  {"cocina", 3, false},
  {"comedor", 4, false},
  {"bano", 5, false},
  {"habitacion1", 6, false},
  {"habitacion2", 7, false},
};
constexpr size_t NUM_LIGHTS = sizeof(LIGHTS) / sizeof(LIGHTS[0]);

// Estado del motor de la puerta (no bloqueante)
bool estadoPuerta = false;
bool doorMotorActive = false;
unsigned long doorPulseStartMs = 0;

// Estado de la secuencia de presentación (no bloqueante)
enum PresentationPhase : uint8_t {
  PRES_IDLE = 0,
  PRES_INTRO_ON,
  PRES_INTRO_OFF,
  PRES_CHASE,
  PRES_FINALE,
};

PresentationPhase presPhase = PRES_IDLE;
unsigned long presStepStartMs = 0;
uint8_t presChaseCycle = 0;
uint8_t presChaseIndex = 0;
bool presChaseLedOn = false;

// Buffer de recepción serial sin asignación dinámica (evita fragmentación de heap)
char rxBuffer[RX_BUFFER_SIZE];
size_t rxLen = 0;
bool rxOverflow = false;

inline uint8_t relayLevel(bool on) {
#if RELAY_ACTIVE_LOW
  return on ? LOW : HIGH;
#else
  return on ? HIGH : LOW;
#endif
}

void setAllLights(bool on) {
  const uint8_t level = relayLevel(on);
  for (size_t i = 0; i < NUM_LIGHTS; ++i) {
    LIGHTS[i].isOn = on;
    digitalWrite(LIGHTS[i].pin, level);
  }
}

bool setLightByName(const char* name, bool on) {
  for (size_t i = 0; i < NUM_LIGHTS; ++i) {
    if (strcmp(LIGHTS[i].name, name) == 0) {
      LIGHTS[i].isOn = on;
      digitalWrite(LIGHTS[i].pin, relayLevel(on));
      return true;
    }
  }
  return false;
}

void detenerMotorPuerta() {
  // Interlock de seguridad: garantiza que IN1 e IN2 nunca queden en HIGH al mismo tiempo
  digitalWrite(PIN_MOTOR_ABRIR, LOW);
  digitalWrite(PIN_MOTOR_CERRAR, LOW);
  doorMotorActive = false;
}

void abrirPuerta(unsigned long now) {
  detenerMotorPuerta();
  estadoPuerta = true;
  digitalWrite(PIN_MOTOR_ABRIR, HIGH);
  doorMotorActive = true;
  doorPulseStartMs = now;
}

void cerrarPuerta(unsigned long now) {
  detenerMotorPuerta();
  estadoPuerta = false;
  digitalWrite(PIN_MOTOR_CERRAR, HIGH);
  doorMotorActive = true;
  doorPulseStartMs = now;
}

void actualizarMotorPuerta(unsigned long now) {
  if (doorMotorActive && (now - doorPulseStartMs >= DOOR_PULSE_MS)) {
    detenerMotorPuerta();
  }
}

void detenerPresentacion() {
  presPhase = PRES_IDLE;
  presChaseCycle = 0;
  presChaseIndex = 0;
  presChaseLedOn = false;
}

void iniciarPresentacion(unsigned long now) {
  detenerPresentacion();
  setAllLights(true);
  presPhase = PRES_INTRO_ON;
  presStepStartMs = now;
}

void actualizarPresentacion(unsigned long now) {
  switch (presPhase) {
    case PRES_IDLE:
      return;

    case PRES_INTRO_ON:
      if (now - presStepStartMs >= 2800UL) {
        setAllLights(false);
        presPhase = PRES_INTRO_OFF;
        presStepStartMs = now;
      }
      break;

    case PRES_INTRO_OFF:
      if (now - presStepStartMs >= 1500UL) {
        presPhase = PRES_CHASE;
        presChaseCycle = 0;
        presChaseIndex = 0;
        presChaseLedOn = true;
        digitalWrite(LIGHTS[0].pin, relayLevel(true));
        presStepStartMs = now;
      }
      break;

    case PRES_CHASE:
      if (now - presStepStartMs >= 200UL) {
        presStepStartMs = now;
        if (presChaseLedOn) {
          digitalWrite(LIGHTS[presChaseIndex].pin, relayLevel(false));
          presChaseLedOn = false;
          presChaseIndex++;
          if (presChaseIndex >= NUM_LIGHTS) {
            presChaseIndex = 0;
            presChaseCycle++;
            if (presChaseCycle >= 4) {
              setAllLights(true);
              presPhase = PRES_FINALE;
              return;
            }
          }
          digitalWrite(LIGHTS[presChaseIndex].pin, relayLevel(true));
          presChaseLedOn = true;
        }
      }
      break;

    case PRES_FINALE:
      if (now - presStepStartMs >= 2500UL) {
        setAllLights(false);
        detenerPresentacion();
      }
      break;
  }
}

void enviarEstado() {
  Serial.print(F("OK:estado:"));
  for (size_t i = 0; i < NUM_LIGHTS; ++i) {
    Serial.print(LIGHTS[i].name);
    Serial.print('=');
    Serial.print(LIGHTS[i].isOn ? '1' : '0');
    Serial.print(',');
  }
  Serial.print(F("puerta="));
  Serial.println(estadoPuerta ? '1' : '0');
}

void trimInPlace(char* buf) {
  size_t len = strlen(buf);
  while (len > 0 && (buf[len - 1] == ' ' || buf[len - 1] == '\t')) {
    buf[--len] = '\0';
  }
  size_t start = 0;
  while (buf[start] == ' ' || buf[start] == '\t') {
    start++;
  }
  if (start > 0) {
    memmove(buf, buf + start, len - start + 1);
  }
}

void ejecutarComando(const char* comando, unsigned long now) {
  if (strcmp(comando, "ping") == 0) {
    Serial.println(F("OK:pong"));
    return;
  }
  if (strcmp(comando, "estado") == 0) {
    enviarEstado();
    return;
  }
  if (strcmp(comando, "encender_todo") == 0) {
    detenerPresentacion();
    setAllLights(true);
    Serial.print(F("OK:"));
    Serial.println(comando);
    return;
  }
  if (strcmp(comando, "apagar_todo") == 0) {
    detenerPresentacion();
    setAllLights(false);
    Serial.print(F("OK:"));
    Serial.println(comando);
    return;
  }
  if (strncmp(comando, "encender_", 9) == 0) {
    detenerPresentacion();
    if (setLightByName(comando + 9, true)) {
      Serial.print(F("OK:"));
      Serial.println(comando);
    } else {
      Serial.println(F("ERR:unknown_command"));
    }
    return;
  }
  if (strncmp(comando, "apagar_", 7) == 0) {
    detenerPresentacion();
    if (setLightByName(comando + 7, false)) {
      Serial.print(F("OK:"));
      Serial.println(comando);
    } else {
      Serial.println(F("ERR:unknown_command"));
    }
    return;
  }
  if (strcmp(comando, "abrir_puerta") == 0) {
    abrirPuerta(now);
    Serial.print(F("OK:"));
    Serial.println(comando);
    return;
  }
  if (strcmp(comando, "cerrar_puerta") == 0) {
    cerrarPuerta(now);
    Serial.print(F("OK:"));
    Serial.println(comando);
    return;
  }
  if (strcmp(comando, "presentacion") == 0) {
    iniciarPresentacion(now);
    Serial.print(F("OK:"));
    Serial.println(comando);
    return;
  }

  Serial.println(F("ERR:unknown_command"));
}

void procesarSerial(unsigned long now) {
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      if (rxOverflow) {
        rxLen = 0;
        rxOverflow = false;
        Serial.println(F("ERR:command_too_long"));
      } else {
        rxBuffer[rxLen] = '\0';
        rxLen = 0;
        trimInPlace(rxBuffer);
        if (rxBuffer[0] != '\0') {
          ejecutarComando(rxBuffer, now);
        }
      }
      continue;
    }

    if (!rxOverflow) {
      if (rxLen < RX_BUFFER_SIZE - 1) {
        rxBuffer[rxLen++] = c;
      } else {
        rxOverflow = true;
      }
    }
  }
}

void setup() {
  Serial.begin(SERIAL_BAUDRATE);

  for (size_t i = 0; i < NUM_LIGHTS; ++i) {
    pinMode(LIGHTS[i].pin, OUTPUT);
  }
  pinMode(PIN_MOTOR_ABRIR, OUTPUT);
  pinMode(PIN_MOTOR_CERRAR, OUTPUT);

  setAllLights(false);
  detenerMotorPuerta();

  Serial.println(F("READY:NEO_FIRMWARE_V2"));
}

void loop() {
  const unsigned long now = millis();
  procesarSerial(now);
  actualizarMotorPuerta(now);
  actualizarPresentacion(now);
}
