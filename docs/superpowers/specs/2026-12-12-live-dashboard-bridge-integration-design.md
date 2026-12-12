# Live Dashboard and Bridge Integration Design

## Goal

Run the ESP32 firmware, USB-to-HTTP bridge, Telegram notification sender, and caregiver dashboard together on the Arduino-connected teammate's Windows laptop, with live sensor data and device-originated alert status visible on that laptop.

## Architecture

The ESP32 remains the source of sensor readings and event decisions. `pulseguard_bridge.py` remains the only process that owns the USB serial port and Telegram credentials. It publishes state and event history on its loopback HTTP API at `127.0.0.1:8765`. The Streamlit dashboard runs on the same laptop, reads those endpoints, and sends caregiver check-ins to the bridge API. Streamlit serves the dashboard locally at `127.0.0.1:8501`.

The dashboard must not independently run a second alert engine against live ESP32 telemetry. In live mode, it displays the firmware/bridge event state and notification events as received. The existing simulator remains available as a clearly marked mode separate from the live bridge feed. This prevents duplicate or misleading mock escalations while hardware is connected.

## Data and status behavior

- Poll `/api/v1/state` and `/api/v1/events` on the existing one-second live refresh cadence.
- Show BPM together with its provenance. The ESP32's generated BPM remains marked `SIMULATED`; missing finger contact remains unavailable/zero as reported by the firmware, never represented as a measured pulse.
- Show movement and IMU availability from bridge telemetry, plus the device event state, bridge connection/freshness, and recent device events.
- Use bridge notification events for live caregiver-message status. Label `REQUEST_ACCEPTED` as accepted by Telegram, not proof that it reached or was read on the recipient's phone. Show failures and disabled-notification state distinctly.
- Preserve demo-mode mock alerts, but label them as simulated and keep them separate from live bridge notifications.
- Preserve the existing ESP32 LCD wording, firmware timing, sensor logic, and Telegram routing behavior.

## Files and dependencies

- Add the dashboard application and its supporting adapter, styles, charts, simulator, components, static assets, review notes, and dashboard tests from `nihal/main`.
- Keep the existing local `PulseGuardSensors.ino`, `pulseguard_bridge.py`, `pulseguard_notifications.py`, `BRIDGE.md`, synthetic-data files, and offline simulation changes. Do not replace these with divergent versions from `nihal/main`.
- Merge the dashboard packages (`streamlit`, `plotly`, `pandas`, and `numpy`) into the existing `requirements.txt`, retaining `pyserial`.
- Update the project README with Windows setup and two-terminal startup instructions for the teammate's laptop. Keep Telegram tokens in environment variables on that laptop; never place tokens in source, dashboard configuration, or committed files.

## Failure handling and security

- A stopped bridge, stale telemetry, disconnected serial device, or missing sensors must show an explicit offline/unavailable state rather than fabricated live readings.
- Keep the bridge bound to loopback. Do not expose serial commands or notification credentials over the LAN.
- The dashboard's ACK control uses the existing loopback-only `POST /api/v1/commands` endpoint; bridge/API failure is visible to the user.
- No live Telegram send is part of automated validation. Tests use stubbed bridge/network interactions.

## Validation

- Test bridge telemetry translation, simulated-BPM provenance, finger-absent behavior, IMU and stale/offline states, and notification event labels/status.
- Run the upstream dashboard unit tests, the existing `offline_simulation.py`, a Streamlit import/startup smoke check, and the existing firmware compile check where the toolchain is available.
- On the teammate's laptop, verify the ESP32 is on its actual COM port, `/healthz` reports connected, the dashboard shows the live feed and changes with telemetry, and a deliberate test notification is reported as Telegram-accepted without claiming recipient delivery confirmation.

## Alternatives considered

1. **Bring the dashboard into the current project and use the existing loopback bridge (recommended).** One source tree and one set of dependencies; the ESP32, bridge, Telegram sender, and dashboard run on the same laptop.
2. **Keep dashboard and firmware/bridge in separate project folders.** This can work on the same laptop but leaves setup and dependency drift between folders.
3. **Host the dashboard on another computer.** This requires changing network binding/security and is unnecessary for the requested same-laptop deployment.
