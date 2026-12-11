# PulseGuard Laptop Bridge Design

## Goal

Connect the existing ESP32 sketch to a laptop dashboard through USB serial, expose a stable local data contract, and report caregiver notification outcomes without duplicating the firmware state machine.

## Current firmware contract

At 115200 baud the sketch emits one JSON object per line. Telemetry objects use `type: "telemetry"` and include `ts_ms`, `event_id`, `hr` (integer or `null`), `motion`, `peak`, `finger`, `pulse_ok`, `imu_ok`, `lcd_ok`, `motion_active`, `hr_status`, `ppg_raw`, `event_state`, and `source: "LIVE"`. Action objects use `type: "action"`, `ts_ms`, `event_id`, and an `action` name. The bridge must preserve these names; the application consumes `hr`, not an invented `bpm` alias.

The firmware accepts newline-terminated `ACK`, `MSG_SENT`, `MSG_FAILED`, `CALL_SENT`, and `CALL_FAILED` commands. It already owns movement detection, six-second HR recovery, the patient acknowledgement timer, and repeat-event escalation.

## Architecture

Create a Python process that owns the serial port and serves a loopback-only HTTP API. A serial worker reconnects after USB errors, parses bounded JSON lines, normalizes telemetry and action events, and updates an in-memory current state plus separate bounded telemetry and important-event histories. The HTTP layer exposes state/history to the dashboard and accepts patient/dashboard ACK commands. The dashboard reads the API server-side, so no browser cross-origin access is needed.

The bridge does not classify health events or recalculate firmware timers. It returns `null` for sensor values when the corresponding sensor is unavailable; once telemetry is stale or the device is offline it also hides prior numeric values from current state. Historical events retain their original source and receive time.

## Data contract

`GET /api/v1/state` returns the sketch telemetry fields at the top level, plus:

- `patient_id`: configured synthetic/demo identifier;
- `received_at`: laptop UTC receive timestamp;
- `freshness`: `LIVE`, `STALE`, `OFFLINE`, or `UNKNOWN`;
- `bridge_instance_id`: a process-specific ID used to detect bridge restarts;
- `hr_source` and `motion_source`: `LIVE` or `UNAVAILABLE`;
- `device`: `connected`, `status`, `port`, and `last_seen_at`.

The bridge preserves `hr` as integer-or-null. A fresh `imu_ok: false` reading becomes `motion: null` and `peak: null`; stale/offline current state exposes no old live numeric readings. The firmware's `source` remains `LIVE` only for actual serial telemetry.

`GET /api/v1/events?after=<sequence>` returns ordered telemetry, action, connection, data-quality transition, parse-error, and notification events with monotonically increasing in-process sequence numbers. Freshness transitions (`LIVE`, `STALE`, `OFFLINE`, and `UNKNOWN`) are recorded when state or events are next polled; their timestamp is the detection time. Telemetry and non-telemetry events are retained in separate 1000-event buffers so a telemetry flood cannot evict recent alerts. Responses report truncation, cursor-ahead state, and a process-specific `bridge_instance_id` so a dashboard can detect bridge restarts.

`POST /api/v1/commands` accepts only `{"command":"ACK"}`. The bridge writes `ACK\n` to serial; firmware decides whether an acknowledgement is currently valid.

## Notifications

Only `CAREGIVER_MESSAGE_REQUEST` and `CAREGIVER_CALL_REQUEST` actions from the live serial device can trigger a provider. Requests run asynchronously so a slow web call cannot stop telemetry reads. Deduplicate the same action for the same `event_id` during one device session; reset deduplication on serial reconnect or when the firmware clock moves backward.

Message delivery preference is configured Exotel SMS, then Telegram text as a fallback. Voice calls require Exotel credentials, a caregiver number, a caller ID, and an Exotel call-flow URL. If credentials are absent, the dashboard event says `NOT_CONFIGURED`, and the bridge never sends a `*_SENT` command to the LCD. Provider HTTP acceptance maps to `MSG_SENT`/`CALL_SENT`; it is explicitly not treated as proof of caregiver delivery or answer. Failed provider responses map to `*_FAILED`.

Notifications are disabled by default and require the user to opt in at runtime. Credentials come only from environment variables; no secret is checked in. Development and hardware bring-up do not call providers.

## Error and freshness behavior

- Bad JSON lines and non-finite numeric constants are counted and emitted as parse-error events; the worker continues. API serialization rejects non-finite values so responses remain valid JSON.
- Serial JSON lines are read with a 16,384-byte cap; an oversized line is discarded through its newline and counted once.
- A serial read/write error marks the device offline and triggers bounded reconnect attempts.
- Serial reconnect or a backwards firmware clock starts a new device session for notification deduplication; clock resets are logged as `device_reset` events.
- After each serial connection or reconnect, freshness remains `UNKNOWN` and current values are nulled until telemetry arrives on that connection. State becomes `STALE` after three seconds without telemetry (configurable); current sensor values are nulled.
- Provider timeouts/failures create explicit notification events and do not stop serial telemetry.
- API binds to `127.0.0.1` only; command input is restricted to `ACK`.
- ACK POSTs require JSON, a loopback `Host`, and no `Origin`; rejected POSTs close the connection so unread body bytes cannot affect the next request.

## Files

- `pulseguard_bridge.py`: serial lifecycle, normalization, in-memory state/event feed, local HTTP API, and provider dispatch.
- `requirements.txt`: pySerial dependency.
- `.env.example`: safe placeholder settings for Exotel and Telegram; never includes credentials.
- `BRIDGE.md`: install/startup, dashboard API contract, Windows COM-port instructions, provider setup, and limitations.
- `offline_simulation.py`: offline mocked serial/provider simulations with pass/fail assertions.

## Scope limits

No firmware edits, dashboard UI, diagnosis, ML, real emergency-service calls, or additional patient vitals. The simulator UI remains the dashboard member's responsibility; it should use the same field names and source/freshness contract.
