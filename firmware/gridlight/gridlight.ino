// GridLight Depot: firmware stanowiska 12 V (ESP32-C3-Zero-M), wersja docelowa.
//
// Kontrakt: docs/architektura.md (piny, tor prądu, protokół USB, stany, kolejność przy starcie).
// Ten sam protokół i ta sama maszyna stanów są w controller/symulator.py; przy zmianie tutaj
// zmień też tam (test controller/test_sterownik.py porównuje stałe z data/params.json).
//
// Płytka: "ESP32C3 Dev Module", USB CDC On Boot: Enabled
//   arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc firmware/gridlight
// Wgrywanie: przytrzymać BOOT, podłączyć USB-C, puścić BOOT; po wgraniu nacisnąć RESET.
// Bez dodatkowych bibliotek (JSON czytamy sami, komendy są krótkie i mają stały kształt).
//
// Skąd są liczby (C++ na płytce nie czyta pliku JSON, więc przy zmianie tam trzeba zmienić też tutaj):
//   LIMIT_A          1.0   data/params.json -> stanowisko.limit_a
//   TRIP_AFTER_MS    1000  data/params.json -> stanowisko.wylaczenie_po_s × 1000
//   BLINK_HZ         1     data/params.json -> stanowisko.miganie_diody_hz
//   SENSOR_OK_MIN_A  -0.2  docs/architektura.md, pole "ok" (propozycja do sprawdzenia na stanowisku)
//   SENSOR_OK_MAX_A  1.6   jw. (zasilacz daje najwyżej stanowisko.zasilacz_a = 1,5 A)
//   REPORT_MS        100   docs/architektura.md, ESP32 -> laptop 10 razy na sekundę
//   WATCHDOG_MS      3000  docs/architektura.md, brak komendy duty przez 3 s -> fw_fallback
//   MV_PER_A         92.5  ACS712-05: 185 mV/A, po dzielniku 10k/10k połowa (firmware/README.md)
//   ZERO_NOMINAL_MV  1250  połowa 5 V po dzielniku; tarowanie przy starcie zastępuje tę wartość
//   ZERO_MIN/MAX_MV  1000..1500  zakres wiarygodnego zera, jak w firmware/test_stanowiska
//   PWM_HZ, PWM_BITS 5000, 10    docs/architektura.md, PWM ok. 5 kHz, 10 bit
//
// Limit sumy trzech wyjść (stanowisko.maks_suma_wyjsc_a = 0,9 A) pilnuje laptop: tylko on zna
// kalibrację kanałów (docs/architektura.md, komenda safe_duty). Firmware ma twardy strażnik z czujnika B.
//
// Stany: tripped > fw_fallback > stan laptopa (normal, hold, safe).
//   tripped      czujnik B powyżej LIMIT_A dłużej niż TRIP_AFTER_MS: 4 tranzystory wyłączone, dioda
//                alarmu świeci ciągle; duty i main ignorowane; wyjście tylko {"reset":true}.
//                Dodatkowo (fail-safe, poza kontraktem): niewiarygodny odczyt B (np. odłączony przewód
//                OUT czujnika B) dłużej niż TRIP_AFTER_MS też kończy się tripped, bo strażnik bez
//                pomiaru nie może działać.
//   fw_fallback  brak komendy duty przez WATCHDOG_MS: wyjścia na safe_duty (do czasu tej komendy
//                wyłączone), dioda alarmu miga BLINK_HZ. Pierwsza poprawna komenda duty kończy stan.

#include <Arduino.h>
#include <stdlib.h>
#include <string.h>

// --- Piny (docs/architektura.md, "Piny ESP32-C3-Zero-M"); GPIO 2, 8, 9 nieużywane ---
const int PIN_ACS_A = 0;              // ACS712 A: pomiar sterownika, wysyłany jako "i"
const int PIN_ACS_B = 1;              // ACS712 B: strażnik mocy "po stronie operatora", czyta tylko firmware
const int PIN_PWM[3] = {3, 4, 5};     // wyjścia 1, 2, 3 (autobusy)
const int PIN_ALARM = 6;              // czerwona dioda alarmu przez 220 R
const int PIN_MAIN = 7;               // wyłącznik główny biura i warsztatu (4. IRLZ44N)
const int PIN_RGB = 10;               // wbudowana dioda RGB, tylko status

// --- Parametry (opis źródeł w nagłówku) ---
const float LIMIT_A = 1.0f;
const unsigned long TRIP_AFTER_MS = 1000;
const float BLINK_HZ = 1.0f;
const float SENSOR_OK_MIN_A = -0.2f;
const float SENSOR_OK_MAX_A = 1.6f;
const unsigned long REPORT_MS = 100;
const unsigned long WATCHDOG_MS = 3000;
const float MV_PER_A = 185.0f / 2.0f;
const float ZERO_NOMINAL_MV = 1250.0f;
const float ZERO_MIN_MV = 1000.0f;
const float ZERO_MAX_MV = 1500.0f;
const int PWM_HZ = 5000;
const int PWM_BITS = 10;
const int PWM_MAX = (1 << PWM_BITS) - 1;

// Próbkowanie: w każdym obiegu pętli BLOCK próbek z każdego czujnika; średnia z całego okna
// REPORT_MS (kilkaset okresów PWM) daje średni prąd taśm.
const int BLOCK = 16;
const int TARE_SAMPLES = 3000;
const int CMD_LINE_MAX = 160;            // nie LINE_MAX: to makro z nagłówków systemowych

enum LaptopState { L_NORMAL = 0, L_HOLD, L_SAFE };
const char *LAPTOP_STATE_NAMES[] = {"normal", "hold", "safe"};

float zeroA_mV = ZERO_NOMINAL_MV, zeroB_mV = ZERO_NOMINAL_MV;
double sumA_mV = 0, sumB_mV = 0;      // suma próbek w bieżącym oknie REPORT_MS
uint32_t nSamples = 0;

float duty[3] = {0, 0, 0};            // ostatnia komenda duty laptopa
float safeDuty[3] = {0, 0, 0};        // wypełnienie dla fw_fallback (komenda safe_duty)
bool haveSafeDuty = false;
float appliedDuty[3] = {0, 0, 0};     // to, co naprawdę jest na wyjściach (po kwantyzacji 10 bit)
bool mainCmd = false;                 // wyłącznik główny według laptopa; po starcie wyłączony
bool tripped = false;
bool fallback = false;
LaptopState laptopState = L_NORMAL;
unsigned long lastDutyMs = 0;         // ostatnia poprawna komenda duty (albo start / reset)
bool over = false;                    // czy czujnik B jest teraz poza limitem
unsigned long overSince = 0;
unsigned long lastReportMs = 0;

char lineBuf[CMD_LINE_MAX + 1];
int lineLen = 0;
bool lineOverflow = false;

uint32_t lastRgb = 0xFFFFFFFF;

// ---------------------------------------------------------------- wyjścia

void rgb(uint8_t r, uint8_t g, uint8_t b) {
  uint32_t c = ((uint32_t)r << 16) | ((uint32_t)g << 8) | b;
  if (c == lastRgb) return;           // zapis do diody trwa, więc tylko przy zmianie
  lastRgb = c;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  rgbLedWrite(PIN_RGB, r, g, b);      // rdzeń 3.x i nowszy
#else
  neopixelWrite(PIN_RGB, r, g, b);    // rdzeń 2.x
#endif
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

void pwmWrite(int k, float d) {
  if (d < 0) d = 0;
  if (d > 1) d = 1;
  int raw = (int)(d * PWM_MAX + 0.5f);
  appliedDuty[k] = (float)raw / PWM_MAX;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(PIN_PWM[k], raw);
#else
  ledcWrite(k, raw);
#endif
}

void applyOutputs() {
  for (int k = 0; k < 3; k++) {
    float d = 0;
    if (tripped) d = 0;
    else if (fallback) d = haveSafeDuty ? safeDuty[k] : 0;
    else d = duty[k];
    pwmWrite(k, d);
  }
  digitalWrite(PIN_MAIN, (mainCmd && !tripped) ? HIGH : LOW);
}

void updateLeds(unsigned long now) {
  bool alarm = false;
  if (tripped) alarm = true;                                  // świeci ciągle
  else if (fallback) {                                        // miga BLINK_HZ
    unsigned long half = (unsigned long)(500.0f / BLINK_HZ);
    alarm = ((now / half) % 2) == 0;
  }
  digitalWrite(PIN_ALARM, alarm ? HIGH : LOW);

  if (tripped) rgb(40, 0, 0);
  else if (fallback) rgb(alarm ? 40 : 0, alarm ? 12 : 0, 0);
  else if (laptopState == L_SAFE) rgb(30, 0, 30);
  else if (laptopState == L_HOLD) rgb(30, 20, 0);
  else rgb(0, 20, 0);
}

// ---------------------------------------------------------------- czujniki

float readMilliVolts(int pin, int n) {
  uint32_t sum = 0;
  for (int i = 0; i < n; i++) sum += analogReadMilliVolts(pin);
  return (float)sum / n;
}

void sampleBlock() {
  uint32_t a = 0, b = 0;
  for (int i = 0; i < BLOCK; i++) {
    a += analogReadMilliVolts(PIN_ACS_A);
    b += analogReadMilliVolts(PIN_ACS_B);
  }
  sumA_mV += a;
  sumB_mV += b;
  nSamples += BLOCK;
}

float plausibleZero(float mv) {
  // Odłączony przewód OUT przy starcie dałby zero 0 mV i odczyt 0 A; wtedy bierzemy zero nominalne,
  // odczyt wyjdzie ok. -13 A i będzie widać, że czujnika nie ma.
  return (mv < ZERO_MIN_MV || mv > ZERO_MAX_MV) ? ZERO_NOMINAL_MV : mv;
}

void tare() {
  // Zero obu czujników przy wyłączonych wyjściach i wyłączniku głównym (firmware/README.md).
  rgb(0, 0, 30);
  delay(300);
  zeroA_mV = plausibleZero(readMilliVolts(PIN_ACS_A, TARE_SAMPLES));
  zeroB_mV = plausibleZero(readMilliVolts(PIN_ACS_B, TARE_SAMPLES));
}

// ---------------------------------------------------------------- stany

void trip() {
  tripped = true;
  fallback = false;
  applyOutputs();
}

void guard(float iB, unsigned long now) {
  // Strażnik mocy: tylko czujnik B, niezależnie od czujnika A i od laptopa.
  if (tripped) return;
  bool bad = (iB > LIMIT_A) || (iB < SENSOR_OK_MIN_A);
  if (!bad) { over = false; return; }
  if (!over) { over = true; overSince = now; return; }
  if (now - overSince > TRIP_AFTER_MS) trip();
}

void resetAfterTrip(unsigned long now) {
  // Stan jak po starcie, bez ponownego tarowania; safe_duty zostaje (to wynik kalibracji laptopa).
  tripped = false;
  fallback = false;
  over = false;
  for (int k = 0; k < 3; k++) duty[k] = 0;
  mainCmd = false;
  laptopState = L_NORMAL;
  lastDutyMs = now;
  applyOutputs();
}

// ---------------------------------------------------------------- komendy JSON

// Wskaźnik na wartość po kluczu (np. "\"duty\""), za dwukropkiem i spacjami; NULL, gdy klucza nie ma.
// Klucz z cudzysłowem na początku: "\"duty\"" nie trafia w "\"safe_duty\"".
const char *findValue(const char *s, const char *key) {
  const char *p = strstr(s, key);
  if (!p) return NULL;
  p += strlen(key);
  while (*p == ' ') p++;
  if (*p != ':') return NULL;
  p++;
  while (*p == ' ') p++;
  return p;
}

bool parseArray3(const char *p, float out[3]) {
  if (!p || *p != '[') return false;
  p++;
  for (int k = 0; k < 3; k++) {
    while (*p == ' ') p++;
    char *end;
    float v = strtof(p, &end);
    if (end == p || isnan(v)) return false;
    out[k] = v < 0 ? 0 : (v > 1 ? 1 : v);
    p = end;
    while (*p == ' ') p++;
    if (k < 2) { if (*p != ',') return false; p++; }
  }
  return *p == ']';
}

int parseBool(const char *p) {           // 1 = true, 0 = false, -1 = brak albo błąd
  if (!p) return -1;
  if (strncmp(p, "true", 4) == 0) return 1;
  if (strncmp(p, "false", 5) == 0) return 0;
  return -1;
}

void handleLine(const char *s, unsigned long now) {
  float v[3];

  if (parseBool(findValue(s, "\"reset\"")) == 1 && tripped) {
    resetAfterTrip(now);
    return;
  }
  if (parseArray3(findValue(s, "\"safe_duty\""), v)) {
    for (int k = 0; k < 3; k++) safeDuty[k] = v[k];
    haveSafeDuty = true;
  }
  if (!tripped) {                        // w stanie tripped duty i main są ignorowane
    if (parseArray3(findValue(s, "\"duty\""), v)) {
      for (int k = 0; k < 3; k++) duty[k] = v[k];
      lastDutyMs = now;
      fallback = false;
      const char *st = findValue(s, "\"state\"");
      if (st && *st == '"') {
        for (int j = 0; j < 3; j++) {
          size_t n = strlen(LAPTOP_STATE_NAMES[j]);
          if (strncmp(st + 1, LAPTOP_STATE_NAMES[j], n) == 0 && st[1 + n] == '"') laptopState = (LaptopState)j;
        }
      }
    }
    int m = parseBool(findValue(s, "\"main\""));
    if (m >= 0) mainCmd = (m == 1);
  }
  applyOutputs();
}

void readSerial(unsigned long now) {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') {
      if (lineLen > 0 && !lineOverflow) {
        lineBuf[lineLen] = 0;
        handleLine(lineBuf, now);
      }
      lineLen = 0;
      lineOverflow = false;
    } else if (lineLen < CMD_LINE_MAX) {
      lineBuf[lineLen++] = ch;
    } else {
      lineOverflow = true;               // za długa linia: odrzucamy całą
    }
  }
}

// ---------------------------------------------------------------- raport

const char *stateName() {
  if (tripped) return "tripped";
  if (fallback) return "fw_fallback";
  return LAPTOP_STATE_NAMES[laptopState];
}

void report(unsigned long now) {
  if (nSamples == 0) return;
  float iA = ((float)(sumA_mV / nSamples) - zeroA_mV) / MV_PER_A;
  float iB = ((float)(sumB_mV / nSamples) - zeroB_mV) / MV_PER_A;
  sumA_mV = sumB_mV = 0;
  nSamples = 0;

  guard(iB, now);
  bool ok = (iA >= SENSOR_OK_MIN_A && iA <= SENSOR_OK_MAX_A);

  char out[128];
  int n = snprintf(out, sizeof(out),
                   "{\"t\":%lu,\"i\":%.3f,\"ok\":%s,\"duty\":[%.3f,%.3f,%.3f],\"state\":\"%s\"}\n",
                   now, iA, ok ? "true" : "false",
                   appliedDuty[0], appliedDuty[1], appliedDuty[2], stateName());
  // Bez czekania na laptopa: gdy bufor USB jest pełny (nikt nie czyta), pomijamy wiadomość,
  // żeby pętla i strażnik mocy nie stały.
  if (n > 0 && Serial.availableForWrite() >= n) Serial.write((const uint8_t *)out, n);
}

// ---------------------------------------------------------------- setup i pętla

void setup() {
  // Najpierw wszystkie bramki w stan niski: cztery tranzystory wyłączone.
  for (int k = 0; k < 3; k++) { pinMode(PIN_PWM[k], OUTPUT); digitalWrite(PIN_PWM[k], LOW); }
  pinMode(PIN_MAIN, OUTPUT);  digitalWrite(PIN_MAIN, LOW);
  pinMode(PIN_ALARM, OUTPUT); digitalWrite(PIN_ALARM, LOW);
  pwmSetup();
  applyOutputs();
  analogSetPinAttenuation(PIN_ACS_A, ADC_11db);   // zakres do ok. 2,5 V
  analogSetPinAttenuation(PIN_ACS_B, ADC_11db);

  Serial.begin(115200);
  tare();

  unsigned long now = millis();
  lastDutyMs = now;                               // watchdog liczy od startu
  lastReportMs = now;
}

void loop() {
  unsigned long now = millis();
  readSerial(now);
  sampleBlock();

  now = millis();
  if (!tripped && !fallback && now - lastDutyMs > WATCHDOG_MS) {
    fallback = true;
    applyOutputs();
  }
  if (now - lastReportMs >= REPORT_MS) {
    lastReportMs += REPORT_MS;
    if (now - lastReportMs >= REPORT_MS) lastReportMs = now;   // po dłuższej przerwie bez nadrabiania
    report(now);
  }
  updateLeds(now);
}
