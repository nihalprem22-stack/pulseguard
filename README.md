# pulseguard
ESP32 wearable + caregiver dashboard prototype: live/simulated pulse and motion, trend alerts, mock escalation, and event history. Educational only, not a medical device.

## Laptop bridge

Member 1's serial-to-HTTP bridge setup, API contract, and optional notification configuration are documented in [BRIDGE.md](BRIDGE.md). Start with notifications disabled; the bridge does not provide clinical monitoring.

Run `python offline_simulation.py` to check the bridge with mocked serial and notification providers. The simulation does not use hardware or send network requests.
