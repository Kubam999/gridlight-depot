#include <Arduino.h>

const int PIN_ACS_A = 0;
const int PIN_ACS_B = 1;
const int PIN_PWM[3] = {3, 4, 5};
const int PIN_ALARM = 6;
const int PIN_MAIN = 7;
const int PIN_RGB = 10;

const float LIMIT_A = 1.0;
const float TRIP_AFTER_MS = 1000.0;
const float MAX_SUM_A = 0.9;
const float SENSOR_OK_MIN_A = -0.2;
const float SENSOR_OK_MAX_A = 1.6;

const float MV_PER_A = 185.0 / 2.0;
const int PWM_HZ = 5000;
const int PWM_BITS = 10;
const int PWM_MAX = (1 << PWM_BITS) - 1;
const int SAMPLES = 200;
const int TARE_SAMPLES = 3000;

float zeroA_mV = 1250.0, zeroB_mV = 1250.0;
float iA = 0, iB = 0;
int dutyPct[3] = {0, 0, 0};
bool mainOn = false;
bool alarmManual = false;
bool tripped = false;
bool streamOn = true;
float calib_A[3] = {0, 0, 0};
unsigned long overSince = 0;
unsigned long lastPrint = 0;
String line = "";

void rgb(uint8_t r, uint8_t g, uint8_t b) {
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
  if (tripped) return;
  if (iB > LIMIT_A) {
    if (overSince == 0) overSince = millis();
    if (millis() - overSince > TRIP_AFTER_MS) trip();
  } else {
    overSince = 0;
  }
}

void calibrate() {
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
