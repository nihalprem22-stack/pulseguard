# Live Dashboard Integration Implementation Plan

> **For agentic workers:** Execute this plan inline, in order, preserving unrelated working-tree changes.

**Goal:** Add Nihal's Streamlit dashboard to the PulseGuard project and show live ESP32/bridge readings and Telegram event status on the Arduino-connected laptop.

**Architecture:** Keep ESP32 firmware authoritative for sensing and event decisions. Keep the Python bridge as the single serial and Telegram owner. Add the dashboard as a localhost HTTP client, and keep its simulator separate from live device mode.

**Tech Stack:** Python 3.10+, Streamlit, Plotly, pandas, NumPy, pySerial, existing ESP32 Arduino firmware.

---

### Task 1: Bring in dashboard source and dependencies

**Files:** Add dashboard files from `nihal/main`: `.streamlit/config.toml`, `UI-REVIEW.md`, `adapter.py`, `app.py`, `charts.py`, `components/live_trend/chart.js`, `components/live_trend/index.html`, `live_chart_component.py`, `mock_engine.py`, `mock_states.py`, `simulator.py`, `static/live_chart.html`, `static/live_chart.js`, `static/live_chart_data.json`, `styles.py`, and `tests/test_pulseguard.py`. Modify `.gitignore`, `requirements.txt`, and `README.md` without replacing local bridge, firmware, or BRIDGE documentation.

- [x] Add dashboard-owned files from `nihal/main` while preserving firmware and bridge files.
- [x] Merge dashboard packages with existing `pyserial` requirement.
- [x] Document install, bridge start with actual COM port and Telegram environment, dashboard start in a second terminal, localhost URLs, and offline/demo behavior.

### Task 2: Make live dashboard state authoritative

**Files:** Modify `adapter.py`, `app.py`, `tests/test_pulseguard.py`.

- [x] Normalize bridge telemetry, source provenance, sensor availability, event state, and notification status for direct live rendering.
- [x] Ensure live mode does not run the dashboard's independent alert engine or emit mock alert events from live readings.
- [x] Keep the existing simulator and its mock status clearly separate from bridge live mode.
- [x] Show Telegram `REQUEST_ACCEPTED` as provider acceptance, not recipient delivery confirmation; display failed/disabled outcomes separately.
- [x] Preserve dashboard ACK routing and add the gated repeat-test command through the loopback bridge endpoint.

### Task 3: Verify the combined prototype

**Files:** No additional files.

- [x] Install/resolve Python dependencies and run the dashboard unit suite.
- [x] Run `python .\offline_simulation.py` to check bridge/firmware integration without real notifications.
- [x] Compile the ESP32 firmware where Arduino CLI is available.
- [x] Inspect the final diff and preserve the firmware, bridge, and presentation edits while integrating the dashboard.
