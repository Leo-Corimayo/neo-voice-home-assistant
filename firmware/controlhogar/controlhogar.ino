// Firmware de control domótico para Asistente NEO (Arduino Uno / Nano)
// Comunicación serial UART a 9600 baud, comandos terminados en '\n'

const int luzGaraje = 2;
const int luzCocina = 3;
const int luzComedor = 4;
const int luzBano = 5;
const int luzHabitacion1 = 6;
const int luzHabitacion2 = 7;
const int motorPuerta = 8;

bool estadoGaraje = false;
bool estadoCocina = false;
bool estadoComedor = false;
bool estadoBano = false;
bool estadoHabitacion1 = false;
bool estadoHabitacion2 = false;
bool estadoPuerta = false;

void setup() {
  Serial.begin(9600);

  pinMode(luzGaraje, OUTPUT);
  pinMode(luzCocina, OUTPUT);
  pinMode(luzComedor, OUTPUT);
  pinMode(luzBano, OUTPUT);
  pinMode(luzHabitacion1, OUTPUT);
  pinMode(luzHabitacion2, OUTPUT);
  pinMode(motorPuerta, OUTPUT);

  apagarTodo();
  digitalWrite(motorPuerta, LOW);
}

void loop() {
  if (Serial.available() > 0) {
    String comando = Serial.readStringUntil('\n');
    comando.trim();
    if (comando.length() > 0) {
      ejecutarComando(comando);
    }
  }
}

void ejecutarComando(const String& comando) {
  if (comando == "encender_todo") {
    encenderTodo();
    Serial.println("OK:" + comando);
  } else if (comando == "apagar_todo") {
    apagarTodo();
    Serial.println("OK:" + comando);
  } else if (comando.startsWith("encender_")) {
    if (controlarLuz(comando, true)) {
      Serial.println("OK:" + comando);
    } else {
      Serial.println("ERR:unknown_command");
    }
  } else if (comando.startsWith("apagar_")) {
    if (controlarLuz(comando, false)) {
      Serial.println("OK:" + comando);
    } else {
      Serial.println("ERR:unknown_command");
    }
  } else if (comando == "abrir_puerta") {
    abrirPuerta();
    Serial.println("OK:" + comando);
  } else if (comando == "cerrar_puerta") {
    cerrarPuerta();
    Serial.println("OK:" + comando);
  } else if (comando == "presentacion") {
    presentacion();
    Serial.println("OK:" + comando);
  } else {
    Serial.println("ERR:unknown_command");
  }
}

bool controlarLuz(const String& comando, bool encender) {
  int nivel = encender ? HIGH : LOW;

  if (comando == "encender_garaje" || comando == "apagar_garaje") {
    estadoGaraje = encender;
    digitalWrite(luzGaraje, nivel);
    return true;
  }
  if (comando == "encender_cocina" || comando == "apagar_cocina") {
    estadoCocina = encender;
    digitalWrite(luzCocina, nivel);
    return true;
  }
  if (comando == "encender_comedor" || comando == "apagar_comedor") {
    estadoComedor = encender;
    digitalWrite(luzComedor, nivel);
    return true;
  }
  if (comando == "encender_bano" || comando == "apagar_bano") {
    estadoBano = encender;
    digitalWrite(luzBano, nivel);
    return true;
  }
  if (comando == "encender_habitacion1" || comando == "apagar_habitacion1") {
    estadoHabitacion1 = encender;
    digitalWrite(luzHabitacion1, nivel);
    return true;
  }
  if (comando == "encender_habitacion2" || comando == "apagar_habitacion2") {
    estadoHabitacion2 = encender;
    digitalWrite(luzHabitacion2, nivel);
    return true;
  }
  return false;
}

void encenderTodo() {
  estadoGaraje = true;
  estadoCocina = true;
  estadoComedor = true;
  estadoBano = true;
  estadoHabitacion1 = true;
  estadoHabitacion2 = true;

  digitalWrite(luzGaraje, HIGH);
  digitalWrite(luzCocina, HIGH);
  digitalWrite(luzComedor, HIGH);
  digitalWrite(luzBano, HIGH);
  digitalWrite(luzHabitacion1, HIGH);
  digitalWrite(luzHabitacion2, HIGH);
}

void apagarTodo() {
  estadoGaraje = false;
  estadoCocina = false;
  estadoComedor = false;
  estadoBano = false;
  estadoHabitacion1 = false;
  estadoHabitacion2 = false;

  digitalWrite(luzGaraje, LOW);
  digitalWrite(luzCocina, LOW);
  digitalWrite(luzComedor, LOW);
  digitalWrite(luzBano, LOW);
  digitalWrite(luzHabitacion1, LOW);
  digitalWrite(luzHabitacion2, LOW);
}

void abrirPuerta() {
  estadoPuerta = true;
  digitalWrite(motorPuerta, HIGH);
  delay(1000);
  digitalWrite(motorPuerta, LOW);
}

void cerrarPuerta() {
  estadoPuerta = false;
  digitalWrite(motorPuerta, LOW);
  delay(1000);
  digitalWrite(motorPuerta, LOW);
}

void presentacion() {
  encenderTodo();
  delay(2800);

  apagarTodo();
  delay(4500);

  for (int i = 0; i < 4; i++) {
    secuenciaLucesRapida();
  }

  apagarTodo();
  encenderTodo();
  delay(2500);
  apagarTodo();
}

void secuenciaLucesRapida() {
  const int pines[] = {
    luzGaraje,
    luzCocina,
    luzComedor,
    luzBano,
    luzHabitacion1,
    luzHabitacion2
  };
  for (int i = 0; i < 6; i++) {
    digitalWrite(pines[i], HIGH);
    delay(200);
    digitalWrite(pines[i], LOW);
  }
}
