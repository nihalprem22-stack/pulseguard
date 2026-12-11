# PulseGuard Laptop Bridge Implementation Plan

> **For agentic workers:** Execute inline in this workspace. Use the offline simulation for hardware/provider paths; do not connect to real hardware or contact providers during simulation.

**Goal:** Connect the existing ESP32 sketch to the dashboard with a local serial bridge, a stable `hr`-based JSON contract, freshness/offline handling, ACK input, and truthful optional caregiver notification status.

**Architecture:** `pulseguard_bridge.py` owns USB serial and serves a loopback-only HTTP API. It preserves firmware keys, enriches telemetry with patient ID, receive time, source, and freshness, and stores separate bounded telemetry and important-event histories. Optional Exotel/Telegram provider adapters run off the serial reader thread and are disabled until explicitly enabled.

**Tech Stack:** Python 3.10+, pySerial, Python standard-library `ThreadingHTTPServer` and `urllib`.

---

## Workspace map

- `pulseguard_bridge.py` — bridge configuration, state and normalization, serial reconnect/read/write, localhost HTTP routes, notification routing.
- `pulseguard_notifications.py` — opt-in Exotel SMS/voice and Telegram notification adapters.
- `requirements.txt` — pySerial runtime dependency.
- `.env.example` — names and placeholders for opt-in provider settings.
- `BRIDGE.md` — setup, API schema, dashboard integration, provider notes, and run instructions.
- `docs/superpowers/specs/2026-12-11-pulseguard-bridge-design.md` — approved design and serial/API contract.

## Task 1: Build serial normalization and local API

**Files:**

- Create `pulseguard_bridge.py`
- Create `requirements.txt`

- [x] Implement CLI configuration for serial port, baud (default `115200`), API port (default `8765`), patient ID (`DEMO-001`), stale timeout (default `3` seconds), and a disabled-by-default notification opt-in.
- [x] Implement a state store that preserves raw firmware fields (`hr`, `motion`, `peak`, `pulse_ok`, `imu_ok`, `event_state`, etc.), adds `patient_id`, `received_at`, `freshness`, `hr_source`, `motion_source`, and device connection metadata, and keeps a bounded event queue with monotonic sequence IDs.
- [x] Record each `LIVE`/`STALE`/`OFFLINE`/`UNKNOWN` data-quality transition once in the event feed, including recovery to `LIVE`; timestamp it when the dashboard next polls state or events.
- [x] Keep bounded telemetry and non-telemetry event histories separately; expose truncation, future-cursor, and bridge-instance metadata.
- [x] Reset notification deduplication after serial reconnect or detected firmware restart, and record a `device_reset` event.
- [x] Require JSON and loopback Host/no-Origin for ACKs; close rejected POST connections to avoid unread-body carryover.
- [x] Bound serial JSON lines and discard oversized frames through the next newline.
- [x] Normalize `hr` as integer or `null`; use null motion/peak when `imu_ok` is false. On stale/offline state, null current live values rather than repeating plausible old numbers. Preserve received historical values with source/time labels.
- [x] Implement a serial worker with JSON-lines parsing, serial reconnect, parse-error reporting, thread-safe `ACK\n` writes, and async notification dispatch. Unknown JSON types must not crash the worker.
- [x] Reject nonstandard and non-finite JSON numbers at serial/API input boundaries so corrupted values cannot produce invalid JSON responses.
- [x] Implement loopback HTTP routes: `GET /healthz`, `GET /api/v1/state`, `GET /api/v1/events?after=<seq>`, and `POST /api/v1/commands` accepting only `{"command":"ACK"}`.
- [x] Set `requirements.txt` to `pyserial>=3.5,<4`.

## Task 2: Implement opt-in notification adapters

**Files:**

- Modify `pulseguard_bridge.py`
- Create `.env.example`

- [x] Handle only live `CAREGIVER_MESSAGE_REQUEST` and `CAREGIVER_CALL_REQUEST` actions; deduplicate each `(event_id, action)` per device session and reset after reconnect or detected firmware restart.
- [x] Prefer Exotel SMS when its required settings exist; otherwise use Telegram when its token and chat ID exist. Add Exotel call-flow support for call requests.
- [x] Use environment credentials only. Require explicit `--enable-notifications`; without it, do not make network requests. Missing provider settings produce a `NOT_CONFIGURED` outcome and never a `*_SENT` host command.
- [x] Treat a successful provider acceptance as request-accepted status only. On acceptance send the matching `MSG_SENT` or `CALL_SENT` to firmware; on provider failure send `MSG_FAILED` or `CALL_FAILED`. Keep call answer/delivery unconfirmed in events.
- [x] Keep provider calls off the serial reader thread and limit each request to a short timeout.
- [x] Add only placeholder environment variable names to `.env.example`; include no real secret values.

## Task 3: Document the dashboard handoff and verify syntax

**Files:**

- Create `BRIDGE.md`

- [x] Document Windows installation with `python -m pip install -r requirements.txt` and startup with `python pulseguard_bridge.py --port COM5`.
- [x] Document the four API routes with example request/response JSON, the unchanged `hr` field name, stale/offline null behavior, event cursor use, and ACK commands.
- [x] Document that dashboard simulators should use the same shape with `source: "SIMULATED"` or `"REPLAY"`; the bridge itself reports actual serial input as `LIVE`.
- [x] Document provider variables and the opt-in flag; describe Exotel acceptance as call request started/SMS accepted, not caregiver answered/SMS delivered. Include Telegram text fallback and no-provider `NOT_CONFIGURED` behavior.
- [x] Add and run the supplied offline simulation with mocked hardware/providers and explicit pass/fail assertions.
- [x] Require a fresh sample after serial reconnect before restoring `LIVE`; the simulation covers quick reconnect without new telemetry.
- [x] Run `python -m py_compile pulseguard_bridge.py pulseguard_notifications.py`; output was empty and exit code was `0`.
- [x] Read the final source and documentation against the design contract; no hardware or provider delivery verification was performed because no board or credentials are connected/configured.

## Scope check

This one plan is a single bridge subsystem. It does not change the Arduino sketch or implement the caregiver dashboard. The offline simulation uses mocked serial devices and mocked notification providers; it does not access hardware or the network.
