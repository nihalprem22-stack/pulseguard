# PulseGuard prototype

ESP32 wearable and laptop bridge for simulated pulse/motion alerts, a caregiver dashboard, and event history. This is an educational demonstration, not a medical device or diagnostic tool.

## Arduino firmware

Create a sketch folder named `PulseGuardSensors`, copy `PulseGuardSensors.ino`, `demo_hr_dataset.h`, and `pulse_signal_quality.h` into it, then open `PulseGuardSensors.ino` in Arduino IDE. Install **PulseSensor Playground** and **hd44780 by Bill Perry** from Library Manager. The MPU6050 uses raw I2C `Wire` reads, so `Adafruit_MPU6050` is not required.

## Laptop bridge

Install Python 3.10 or later, then run `python -m pip install -r requirements.txt`. Connect the ESP32 and start the bridge with `python .\pulseguard_bridge.py --port COM5`, replacing `COM5` with the board's port. The bridge setup, API contract, and optional notification configuration are documented in [BRIDGE.md](BRIDGE.md). Notifications are disabled unless configured and explicitly enabled.

Run `python offline_simulation.py` to check the bridge and firmware logic with mocked serial and notification providers. It does not use hardware or send network requests. The synthetic BPM is test data; it is not a patient dataset or clinical signal.
