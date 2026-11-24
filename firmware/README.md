# Firmware (ESP32-C3 SuperMini)

Do zrobienia (Arduino, płytka „ESP32C3 Dev Module” albo wariant SuperMini, USB CDC On Boot: Enabled):

- odczyt INA219 (biblioteka Adafruit_INA219) 10 razy na sekundę, I²C na GPIO 6 (SDA) i 7 (SCL);
- PWM LEDC na GPIO 3, 4, 5, ok. 1 kHz, 10 bit;
- protokół JSON po USB zgodnie z `docs/architektura.md`;
- watchdog: 3 s bez komendy → `SAFE_DUTY` na wszystkich kanałach;
- limit sumy trzech wyjść 0,9 A (szacunek z kalibracji).

Piny są do potwierdzenia na konkretnej płytce.
