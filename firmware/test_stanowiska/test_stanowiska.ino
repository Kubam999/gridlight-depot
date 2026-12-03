// GridLight Depot: konsola testowa stanowiska 12 V (ESP32-C3-Zero-M).
//
// To NIE jest docelowy firmware z docs/architektura.md (protokół JSON, fw_fallback, komendy laptopa).
// Służy do uruchomienia sprzętu krok po kroku: oba czujniki ACS712, trzy kanały PWM,
// wyłącznik główny, dioda alarmu, kalibracja kanałów i strażnik mocy z czujnika B.
// Komendy wpisuje się w Monitorze portu szeregowego Arduino IDE (115200, "New Line").
//
// Płytka w Arduino IDE: "ESP32C3 Dev Module", USB CDC On Boot: Enabled.
// Wgrywanie: przytrzymać BOOT, podłączyć USB-C, puścić BOOT; po wgraniu nacisnąć RESET.
//
// Liczby pochodzą z data/params.json (sekcja "stanowisko") i z docs/architektura.md
// (piny, czujnik). C++ na płytce nie czyta pliku JSON, więc przy zmianie tam trzeba
// zmienić też tutaj.

#include <Arduino.h>

// --- Piny (docs/architektura.md, "Piny ESP32-C3-Zero-M") ---
const int PIN_ACS_A = 0;              // czujnik A: pomiar sterownika (przez dzielnik 10k/10k)
const int PIN_ACS_B = 1;              // czujnik B: strażnik mocy "po stronie operatora"
const int PIN_PWM[3] = {3, 4, 5};     // wyjścia 1, 2, 3 (autobusy)
const int PIN_ALARM = 6;              // czerwona dioda alarmu przez 220 R
const int PIN_MAIN = 7;               // wyłącznik główny biura i warsztatu (4. IRLZ44N)
const int PIN_RGB = 10;               // wbudowana dioda RGB, tylko status

// --- Parametry (data/params.json -> stanowisko) ---
const float LIMIT_A = 1.0;            // stanowisko.limit_a
const float TRIP_AFTER_MS = 1000.0;   // stanowisko.wylaczenie_po_s * 1000
const float MAX_SUM_A = 0.9;          // stanowisko.maks_suma_wyjsc_a (sprawdzane po kalibracji)
const float SENSOR_OK_MIN_A = -0.2;   // docs/architektura.md, pole "ok" (propozycja)
const float SENSOR_OK_MAX_A = 1.6;

// --- Czujnik i PWM (firmware/README.md) ---
const float MV_PER_A = 185.0 / 2.0;   // ACS712-05: 185 mV/A, po dzielniku 10k/10k połowa
const int PWM_HZ = 5000;              // ok. 5 kHz
const int PWM_BITS = 10;              // 10 bit: 0..1023
const int PWM_MAX = (1 << PWM_BITS) - 1;
const int SAMPLES = 200;              // próbek na jeden odczyt (średnia z wielu okresów PWM)
const int TARE_SAMPLES = 3000;        // próbek do tarowania zera

float zeroA_mV = 1250.0, zeroB_mV = 1250.0;   // nadpisywane przy tarowaniu
float iA = 0, iB = 0;                         // ostatni odczyt [A]
int dutyPct[3] = {0, 0, 0};                   // ustawione wypełnienie [%]
bool mainOn = false;
bool alarmManual = false;
bool tripped = false;
bool streamOn = true;
float calib_A[3] = {0, 0, 0};                 // prąd kanału przy wypełnieniu 100 % [A]
unsigned long overSince = 0;                  // od kiedy B > limit (0 = nie)
unsigned long lastPrint = 0;
String line = "";

void rgb(uint8_t r, uint8_t g, uint8_t b) {
  // neopixelWrite działa w rdzeniu 2.x i 3.x (w 3.x to alias rgbLedWrite).
  neopixelWrite(PIN_RGB, r, g, b);
}

void pwmSetup() {
  for (int k = 0; k < 3; k++) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcAttach(PIN_PWM[k], PWM_HZ, PWM_BITS);
#else
    ledcSetup(k, PWM_HZ, PWM_BITS);
    ledcAttachPin(PIN_PWM[k], k);
#endif
  }
}

void pwmWrite(int k, int pct) {
  pct = constrain(pct, 0, 100);
  int raw = (int)((long)pct * PWM_MAX / 100);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(PIN_PWM[k], raw);
#else
  ledcWrite(k, raw);
#endif
}

void applyOutputs() {
  for (int k = 0; k < 3; k++) pwmWrite(k, tripped ? 0 : dutyPct[k]);
  digitalWrite(PIN_MAIN, (mainOn && !tripped) ? HIGH : LOW);
}

void allOff() {
  for (int k = 0; k < 3; k++) dutyPct[k] = 0;
  mainOn = false;
  applyOutputs();
}

float readMilliVolts(int pin, int n) {
  uint32_t sum = 0;
  for (int i = 0; i < n; i++) sum += analogReadMilliVolts(pin);
  return (float)sum / n;
}

void readSensors() {
  iA = (readMilliVolts(PIN_ACS_A, SAMPLES) - zeroA_mV) / MV_PER_A;
  iB = (readMilliVolts(PIN_ACS_B, SAMPLES) - zeroB_mV) / MV_PER_A;
}

void tare() {
  // Zero obu czujników przy wyłączonych wyjściach (firmware/README.md).
  allOff();
  rgb(0, 0, 20);
  delay(300);
  zeroA_mV = readMilliVolts(PIN_ACS_A, TARE_SAMPLES);
  zeroB_mV = readMilliVolts(PIN_ACS_B, TARE_SAMPLES);
  Serial.printf("TARE  zero A = %.1f mV, zero B = %.1f mV (expected about 1250 mV each)\n",
                zeroA_mV, zeroB_mV);
  if (zeroA_mV < 1000 || zeroA_mV > 1500) Serial.println("WARNING: zero A far from 1250 mV, check sensor A wiring (guide: stage 6)");
  if (zeroB_mV < 1000 || zeroB_mV > 1500) Serial.println("WARNING: zero B far from 1250 mV, check sensor B wiring (guide: stage 6)");
  rgb(0, 20, 0);
}

void trip() {
  tripped = true;
  applyOutputs();
  digitalWrite(PIN_ALARM, HIGH);
  rgb(30, 0, 0);
  Serial.printf("TRIPPED  sensor B = %.3f A above %.2f A for more than %.0f ms. All 4 transistors off. Type r to reset.\n",
                iB, LIMIT_A, TRIP_AFTER_MS);
}

void guard() {
  // Strażnik mocy: tylko czujnik B, niezależnie od czujnika A i od laptopa.
  if (tripped) return;
  if (iB > LIMIT_A) {
    if (overSince == 0) overSince = millis();
    if (millis() - overSince > TRIP_AFTER_MS) trip();
  } else {
    overSince = 0;
  }
}

void calibrate() {
  // Kalibracja kanałów: wypełnienie 100 % po kolei, wyłącznik główny wyłączony
  // (docs/architektura.md, "Kolejność przy starcie", punkt 2).
  if (tripped) { Serial.println("Reset first (r)."); return; }
  Serial.println("CALIBRATION  main switch off, each channel 100 % for 2 s ...");
  allOff();
  rgb(0, 0, 20);
  delay(500);
  readSensors();
  float base = iA;
  for (int k = 0; k < 3; k++) {
    dutyPct[k] = 100;
    applyOutputs();
    delay(1500);
    readSensors();
    calib_A[k] = iA - base;
    dutyPct[k] = 0;
    applyOutputs();
    Serial.printf("  channel %d: %.3f A at 100 %% (sensor B says %.3f A)\n", k + 1, calib_A[k], iB - base);
    delay(500);
  }
  float sum = calib_A[0] + calib_A[1] + calib_A[2];
  Serial.printf("  sum of three channels at 100 %%: %.3f A (firmware limit for the sum: %.2f A)\n", sum, MAX_SUM_A);
  Serial.println("  Write these numbers into the calibration table of the guide.");
  rgb(0, 20, 0);
}

void help() {
  Serial.println();
  Serial.println("GridLight Depot bench test console. Commands (then Enter):");
  Serial.println("  1 50   channel 1 to 50 %   (channels 1, 2, 3; 0..100)");
  Serial.println("  w 40   all three channels to 40 %");
  Serial.println("  m 1    main switch (office + workshop) on;  m 0 off");
  Serial.println("  a 1    alarm LED on (test);  a 0 off");
  Serial.println("  0      everything off");
  Serial.println("  k      calibrate channels (each 100 % in turn)");
  Serial.println("  z      tare zero of both sensors (everything off)");
  Serial.println("  r      reset after TRIPPED");
  Serial.println("  s      status lines on/off");
  Serial.println("  ?      this help");
  Serial.println();
}

void handle(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;
  char c = cmd.charAt(0);
  int val = cmd.length() > 1 ? cmd.substring(1).toInt() : 0;

  if (c == 'r') {
    tripped = false;
    overSince = 0;
    allOff();
    digitalWrite(PIN_ALARM, alarmManual ? HIGH : LOW);
    rgb(0, 20, 0);
    Serial.println("RESET  everything off, alarm cleared.");
    return;
  }
  if (c == '?') { help(); return; }
  if (c == 's') { streamOn = !streamOn; return; }
  if (tripped) { Serial.println("TRIPPED: commands ignored. Type r to reset."); return; }

  if (c >= '1' && c <= '3') {
    dutyPct[c - '1'] = constrain(val, 0, 100);
  } else if (c == 'w') {
    for (int k = 0; k < 3; k++) dutyPct[k] = constrain(val, 0, 100);
  } else if (c == 'm') {
    mainOn = (val != 0);
  } else if (c == 'a') {
    alarmManual = (val != 0);
    digitalWrite(PIN_ALARM, alarmManual ? HIGH : LOW);
  } else if (c == '0') {
    allOff();
  } else if (c == 'k') {
    calibrate();
  } else if (c == 'z') {
    tare();
  } else {
    Serial.println("Unknown command. Type ? for help.");
    return;
  }
  applyOutputs();
}

void setup() {
  // Najpierw wszystkie bramki w stan niski: tranzystory wyłączone.
  for (int k = 0; k < 3; k++) { pinMode(PIN_PWM[k], OUTPUT); digitalWrite(PIN_PWM[k], LOW); }
  pinMode(PIN_MAIN, OUTPUT);  digitalWrite(PIN_MAIN, LOW);
  pinMode(PIN_ALARM, OUTPUT); digitalWrite(PIN_ALARM, LOW);
  pwmSetup();
  applyOutputs();

  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);

  Serial.println();
  Serial.println("GridLight Depot bench test console (not the final firmware)");
  tare();
  help();
}

void loop() {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') { handle(line); line = ""; }
    else if (line.length() < 40) line += ch;
  }

  readSensors();
  guard();

  if (streamOn && millis() - lastPrint >= 500) {
    lastPrint = millis();
    bool okA = (iA >= SENSOR_OK_MIN_A && iA <= SENSOR_OK_MAX_A);
    Serial.printf("A=%6.3f A%s  B=%6.3f A  | ch %3d%% %3d%% %3d%% | main %s | %s%s\n",
                  iA, okA ? "" : " (sensor A NOT OK)", iB,
                  dutyPct[0], dutyPct[1], dutyPct[2],
                  mainOn ? "ON " : "off",
                  tripped ? "TRIPPED" : "normal",
                  (!tripped && overSince) ? "  (B over limit!)" : "");
  }
}
