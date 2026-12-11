# PulseGuard laptop bridge

The bridge connects the existing ESP32 sketch to the caregiver dashboard over USB serial. It serves a local HTTP API and keeps the firmware's field names, including `hr` (integer or `null`). It does not implement another movement/recovery/acknowledgement state machine; those timings remain in the sketch.

## Setup on Windows

1. Install Python 3.10 or newer.
2. In PowerShell, from the project folder, install the one runtime dependency:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Connect the ESP32 with a USB data cable and identify its COM port:

   ```powershell
   Get-CimInstance Win32_SerialPort | Select-Object DeviceID, Name
   ```

4. Start the bridge, replacing `COM5` with the device's port:

   ```powershell
   python .\pulseguard_bridge.py --port COM5
   ```

The firmware uses 115200 baud. The API is available only on `http://127.0.0.1:8765`. Stop the bridge with Ctrl+C. Opening the serial port may reset the ESP32, which then sends its sensor-ready actions again.

### Offline simulation

Run `python .\offline_simulation.py` from this folder to exercise the bridge with mocked serial devices and notification providers. It does not use hardware or send network notifications. The script exits nonzero if a check fails.

The bridge starts with caregiver notifications disabled. To opt in after configuring a provider, set `PULSEGUARD_*` variables in that PowerShell window and add `--enable-notifications` to the command. `.env.example` lists the variable names; the bridge does not load `.env` files. Keep actual credentials in environment variables and out of source control.

## API for the dashboard member

The dashboard should call this API from its Python server process. It is loopback-only and does not enable browser CORS.

### `GET /healthz`

Reports whether the bridge process is running, serial connection/freshness, malformed-line count, and `bridge_instance_id`. A healthy API process can report an offline device.

### `GET /api/v1/state`

Returns the latest normalized telemetry. Fresh live data resembles:

```json
{
  "type": "telemetry",
  "patient_id": "DEMO-001",
  "ts_ms": 15101,
  "event_id": 0,
  "received_at": "2026-12-11T12:00:01.000Z",
  "source": "LIVE",
  "freshness": "LIVE",
  "bridge_instance_id": "a1b2c3d4e5f6",
  "age_seconds": 0.1,
  "hr": 72,
  "hr_status": "VALID",
  "hr_source": "LIVE",
  "motion": 0.02,
  "peak": 0.04,
  "motion_source": "LIVE",
  "finger": true,
  "pulse_ok": true,
  "imu_ok": true,
  "lcd_ok": true,
  "motion_active": false,
  "ppg_raw": 512,
  "event_state": "IDLE",
  "device": {
    "connected": true,
    "status": "LIVE",
    "port": "COM5",
    "last_seen_at": "2026-12-11T12:00:01.000Z"
  },
  "notification_mode": "DISABLED"
}
```

The response preserves other firmware fields too. `hr` stays `null` when the pulse is invalid, the finger/signal is unavailable, or motion makes it unreliable. `motion` and `peak` are `null` when the IMU is unavailable. Nonstandard or non-finite JSON numbers from the serial stream are rejected and counted as parse errors, keeping API responses valid JSON. Serial lines are capped at 16,384 bytes; oversized lines are discarded through their newline and counted once. After three seconds without telemetry, `freshness` becomes `STALE`; when the serial port closes it becomes `OFFLINE`. After a reconnect, freshness remains `UNKNOWN` and current sensor values stay null until the bridge receives a new telemetry sample from that connection. Current numeric readings and sensor-ready flags are nulled unless freshness is `LIVE`, so the dashboard cannot present old values as current. `source: "LIVE"` means the last record came from hardware; use `freshness` and each `*_source` field to decide whether a value is currently displayable. `bridge_instance_id` changes whenever the bridge process restarts.

The default synthetic patient ID is `DEMO-001`; change it with `--patient-id`. The stale timeout can be changed with `--stale-after 3`.

### `GET /api/v1/events?after=0&limit=200`

Returns a bounded history of telemetry, firmware actions, connection changes, parse errors, notification outcomes, and `data_quality` transitions (`LIVE`, `STALE`, `OFFLINE`, or `UNKNOWN`). A recovery to `LIVE` is recorded too. These bridge-generated events use `source: "BRIDGE"`, since a quality status describes the connection/data path rather than a sensor reading. The bridge records a transition when the dashboard next polls state or events, so its event timestamp is the detection time rather than an estimate of the exact disconnect time.

```json
{
  "events": [],
  "oldest_seq": 1,
  "latest_seq": 12,
  "next_after": 12,
  "truncated": false,
  "important_events_truncated": false,
  "cursor_ahead": false,
  "bridge_instance_id": "a1b2c3d4e5f6"
}
```

Poll with the last `next_after` value to fetch only newer events. Telemetry (last 1000) and non-telemetry events such as actions, ACKs, notifications and connection changes (last 1000) are retained separately, so high-rate telemetry cannot push alerts out of the feed. `truncated: true` means some events after your cursor were dropped; `important_events_truncated: true` means non-telemetry events were dropped. `bridge_instance_id` changes whenever the bridge restarts, and `cursor_ahead: true` means your cursor is newer than anything this bridge has produced (usually a restart); reset your cursor to 0 and refresh state. A `device_reset` event means the firmware clock went backwards (board restart). Each event has `seq`, `patient_id`, and `received_at`.

### `POST /api/v1/commands`

The only accepted command is the caregiver dashboard acknowledgement:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/commands `
  -ContentType 'application/json' -Body '{"command":"ACK"}'
```

The request must be `Content-Type: application/json`, sent to `127.0.0.1`/`localhost`, and carry no `Origin` header (so web pages cannot trigger it); otherwise it gets 415/403. `202 QUEUED` means the command was written to serial, not that the firmware accepted it. Wait for a `PATIENT_ACK` event before showing acknowledgement as complete. If the device is offline, the bridge responds `503` and does not queue the command.

## Shared live/simulated shape

For deterministic demo controls, the dashboard member can produce the same normalized field shape and pass it through the same chart/alert/timeline rendering path. Mark generated rows `source: "SIMULATED"` or `source: "REPLAY"`; never label them `LIVE`. The bridge labels only physical serial input `LIVE`, and only live firmware caregiver-request actions can reach configured providers.

The bridge does not create risk tiers or explanatory alert text. The dashboard derives and displays the prototype's transparent demo rules without claiming a medical conclusion.

## Optional caregiver notification providers

Notifications require both configured credentials and the explicit `--enable-notifications` flag. No provider call occurs during normal startup.

### Exotel

Set `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, and `PULSEGUARD_CAREGIVER_PHONE`. For SMS also set `EXOTEL_SMS_FROM` and `EXOTEL_DLT_ENTITY_ID`; `EXOTEL_DLT_TEMPLATE_ID` is optional. For calls also set `EXOTEL_CALLER_ID` and `EXOTEL_CALL_FLOW_URL` to a call flow configured in the Exotel dashboard. `EXOTEL_HOST` defaults to `api.in.exotel.com`; `api.exotel.com` is also supported.

For India, Exotel's current SMS API documentation requires DLT entity registration and may require an approved template/sender. Trial account permissions and KYC can also block API use. The bridge reports those provider failures; it does not show `SENT` unless Exotel accepts the request. An accepted SMS request is not proof of handset delivery. An accepted call request is not proof the caregiver answered.

### Telegram text fallback

If Exotel SMS is not configured, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Create the bot and have the consenting recipient start it before the demo. Telegram is text only; it does not satisfy the call request. A call without Exotel voice settings is shown as `NOT_CONFIGURED` and never as `CALL_SENT`.

If Exotel clearly rejects an SMS request (for example, a 4xx response or rejected SMS status), the bridge tries Telegram when it is configured. Timeouts and 5xx responses do not trigger Telegram fallback. It does not retry through Telegram after a timeout or server error because Exotel may have accepted the first request and a retry could duplicate the alert. The event feed records the outcome.

All alert text says this is a prototype movement-pattern demo and not a diagnosis. Use a consenting recipient for any live test. Do not contact emergency services.

## Current scope and hardware check

This folder currently contains the Arduino sketch and this bridge; the dashboard repo is not present here. This API contract is the handoff to its author. A physical sensor, COM port, caregiver account, and provider credentials have not been connected/configured in this workspace, so real hardware/provider behavior still needs the team's demo setup.

## Notification de-duplication

A caregiver request is sent at most once per `(event_id, action)` per device session. A session ends on serial reconnect or when the firmware `ts_ms` goes backwards, because the board's event IDs restart after a reset. Exotel requests use the `.json` endpoints so responses can be parsed; this comes from Exotel's developer docs and has not been tested against a live account.
