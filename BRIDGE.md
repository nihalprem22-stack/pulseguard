# PulseGuard laptop bridge

The bridge connects the existing ESP32 sketch to the caregiver dashboard over USB serial. It serves a local HTTP API and keeps the firmware's field names, including `hr` (integer or `null`). It does not implement another movement/recovery/acknowledgement state machine; those timings remain in the sketch. MPU6050 communication uses raw Wire register reads, so the sketch does not require the Adafruit MPU6050 library.

## Setup on Windows

1. Install Python 3.10 or newer.
2. In PowerShell, from the project folder, install the bridge and dashboard dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Connect the ESP32 with a USB data cable and identify its COM port:

   ```powershell
   Get-CimInstance Win32_SerialPort | Select-Object DeviceID, Name
   ```

4. Set the notification credentials in this PowerShell window if you want Telegram alerts, then start the bridge, replacing `COM5` with the device's port:

   ```powershell
   python .\pulseguard_bridge.py --port COM5
   ```

The firmware uses 115200 baud. The API is available only on `http://127.0.0.1:8765`. Stop the bridge with Ctrl+C. Opening the serial port may reset the ESP32, which then sends its sensor-ready actions again. The Streamlit dashboard runs on the same laptop in a second PowerShell window with `python -m streamlit run app.py --server.address 127.0.0.1`; open `http://127.0.0.1:8501`.

### Offline simulation

Run `python .\offline_simulation.py` from this folder to exercise the bridge with mocked serial devices and notification providers. It does not use hardware or send network notifications. The script exits nonzero if a check fails.

The bridge starts with caregiver notifications disabled. To opt in, set the provider variables from `.env.example` in that PowerShell window and add `--enable-notifications` to the command. For Telegram, set `TELEGRAM_BOT_TOKEN` and the numeric `TELEGRAM_CHAT_ID`. The bridge does not load `.env` files. Keep actual credentials in environment variables and out of source control.

## Dashboard connection

The integrated dashboard calls this API from its Python server process. It is loopback-only and does not enable browser CORS. Live device and Telegram event state comes from this bridge; the dashboard's separate simulator is used only for an offline demo.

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
  "bpm": 72,
  "hr_status": "VALID",
  "bpm_display_status": "LIVE",
  "bpm_display_age_ms": 0,
  "hr_source": "LIVE",
  "motion": 0.02,
  "peak": 0.04,
  "accel_x_mps2": 0.03,
  "accel_y_mps2": -0.01,
  "accel_z_mps2": 9.79,
  "gyro_x_rad_s": 0.001,
  "gyro_y_rad_s": -0.002,
  "gyro_z_rad_s": 0.000,
  "imu_temp_c": 29.4,
  "motion_source": "LIVE",
  "finger": true,
  "pulse_ok": true,
  "pulse_init_ok": true,
  "imu_ok": true,
  "lcd_ok": true,
  "motion_active": false,
  "ppg_raw": 512,
  "ppg_min": 498,
  "ppg_max": 526,
  "ppg_span": 28,
  "pulse_threshold": 550,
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

This prototype deliberately displays a deterministic, generated demo BPM instead of the HW-827's unstable measured BPM. The generated scenario is synthetic rule-driven test data; it is not a patient dataset, ML output, diagnosis, or a real heart-rate measurement. The HW-827's optical contact estimate controls whether the simulation is active: confirmed finger contact enables generated BPM, and confirmed contact loss returns the display to `000 BPM`. On the LCD, `HR*` marks synthetic BPM and `PLACE FINGER` means there is no confirmed contact. In the API, `source: "LIVE"` means ESP32 telemetry arrived over serial, while `hr_source: "SIMULATED"` means the BPM itself was generated. The dashboard must show this provenance. Without finger contact, `hr` is `null`, `bpm` is `0`, and `bpm_display_status` is `NO_FINGER`; do not interpret 0 as a measured physiological rate. `pulse_ok` remains false because the firmware no longer uses live beat estimates.

No separate simulation switch is used. Connect HW-827 VCC to 3.3 V, GND to ESP32 GND, and signal to GPIO34. The firmware looks for a changing optical signal to confirm finger contact; it enables synthetic BPM only after two consecutive contact windows and disables it after two quiet windows. Add an external 100 kΩ pull-down from GPIO34 to GND so a disconnected signal settles low; classic ESP32 GPIO34 has no internal pull-down. Test the contact-detection range with your specific sensor because its analog signal varies with finger position and ambient light.

The initial demo generates a deterministic, varying 182–205 BPM pattern for three minutes while finger contact is confirmed. It continues after the first alert starts; a button acknowledgement ends that episode early. Without acknowledgement, it transitions to a five-second recovery and then baseline. These values are synthetic test data, not a patient dataset or medically representative seizure profile. High BPM must persist for five report windows, with above-threshold MPU movement detected in at least two of those windows, before an alert starts. The alert sounds a 2.2 kHz tone for six seconds and the LCD shows the `ACK MSG` countdown. Pressing the physical GPIO27 button or sending `ACK` during that window stops the tone, cancels the pending caregiver message, and starts/resets the three-minute repeat-message cooldown. A button press that begins before the deadline is allowed to finish its 40 ms debounce before escalation. For five seconds after ACK, the LCD directly shows the restarted `MSG IN mm:ss` timer. If there is no acknowledgement after six seconds, the first event requests a caregiver message.

The three-minute message cooldown starts when the first event calms or when it is acknowledged. The LCD shows `MSG IN mm:ss` and then `MSG READY`. Only after the cooldown expires, start the second synthetic episode explicitly with `SIM_EVENT` while finger contact is present. The dashboard exposes this command through the bridge only while firmware reports the repeat window ready and contact present. This second episode uses the same synchronized, varying synthetic high-BPM and movement rule. The high pattern continues for three minutes, then transitions to recovery unless ACK stops it sooner. With no ACK during its six-second tone/countdown, the repeat escalation sends a caregiver message through the same configured route as the first event; pressing the button cancels a pending message and resets the cooldown. The `SIM_EVENT` command is rejected during cooldown or while another event/ACK is active. Movement alone cannot request a caregiver message. If the MPU disconnects during active movement, firmware reports a local sensor fault and emits one distinct caregiver sensor-fault request; this does not clear or bypass the current acknowledgement workflow. Telemetry exposes `sim_ack_timeout_ms`, `sim_repeat_window_ms`, and `sim_repeat_remaining_ms`. Legacy `DEMO_FAST` and `DEMO_5M` commands do not change these fixed timers. Simulated action events include `simulated: true`; notification text identifies the message as a simulated prototype test.

The sketch generates a 2.2 kHz tone on GPIO25 using the ESP32 Arduino tone API. Send `BEEP_TEST` in Serial Monitor to test the speaker for one second without triggering a caregiver action. A passive PC speaker needs a transistor/amplifier driver; do not connect a low-impedance speaker coil directly to GPIO25. For an 8 Ω speaker with the BC547, one conservative low-volume test wiring is GPIO25 through 1 kΩ to the base, emitter to common GND, collector to speaker negative, and speaker positive to 3.3 V through 47 Ω / 0.5 W. Use an audio driver module if that is too quiet; verify the speaker impedance before connecting it.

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

To start the repeat test when the dashboard reports `MSG READY`, post `{"command":"SIM_EVENT"}` to the same endpoint. The dashboard exposes this control only when finger contact is present.

The request must be `Content-Type: application/json`, sent to `127.0.0.1`/`localhost`, and carry no `Origin` header (so web pages cannot trigger it); otherwise it gets 415/403. Supported commands are `ACK` and `SIM_EVENT`. The dashboard shows the repeat-test button only when firmware reports `MSG READY` and finger contact is present; the firmware still applies its own cooldown and finger checks. `202 QUEUED` means the command was written to serial, not that the firmware accepted it. Wait for a `PATIENT_ACK` event before showing acknowledgement as complete. If the device is offline, the bridge responds `503` and does not queue the command.

## Shared live/simulated shape

For deterministic offline demo controls, the dashboard simulator uses its own mock alert engine. In live mode, it displays device state and bridge notification events directly and does not run a second alert engine. For firmware-generated BPM, use `hr_source: "SIMULATED"`, `source: "LIVE"` for the USB telemetry transport, and the `simulation_active` and `finger` fields for availability. The bridge marks synthetic action events with `source: "SIMULATED"` and permits provider routing only for firmware caregiver-request actions; synthetic notification text identifies itself as a test.

When the firmware loses the MPU6050 during an active movement event, it leaves the event open, reports the sensor fault locally, and emits one separate caregiver sensor-fault request; missing data is not treated as proof the event calmed. The sensor-fault notice does not bypass the six-second patient acknowledgement flow. The bridge does not create risk tiers or explanatory alert text. The dashboard derives and displays the prototype's transparent demo rules without claiming a medical conclusion.

## Optional caregiver notification providers

Notifications require both configured credentials and the explicit `--enable-notifications` flag. No provider call occurs during normal startup.

### Exotel

Set `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, and `PULSEGUARD_CAREGIVER_PHONE`. For SMS also set `EXOTEL_SMS_FROM` and `EXOTEL_DLT_ENTITY_ID`; `EXOTEL_DLT_TEMPLATE_ID` is optional. For calls also set `EXOTEL_CALLER_ID` and `EXOTEL_CALL_FLOW_URL` to a call flow configured in the Exotel dashboard. `EXOTEL_HOST` defaults to `api.in.exotel.com`; `api.exotel.com` is also supported.

For India, Exotel's current SMS API documentation requires DLT entity registration and may require an approved template/sender. Trial account permissions and KYC can also block API use. The bridge reports those provider failures; it does not show `SENT` unless Exotel accepts the request. An accepted SMS request is not proof of handset delivery. An accepted call request is not proof the caregiver answered.

### Telegram text fallback

If Exotel SMS is not configured, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Create the bot and have the consenting recipient start it before the demo. Telegram is text only; it does not satisfy the call request. A call without Exotel voice settings is shown as `NOT_CONFIGURED` and never as `CALL_SENT`.

If Exotel clearly rejects an SMS request (for example, a 4xx response or rejected SMS status), the bridge tries Telegram when it is configured. Timeouts and 5xx responses do not trigger Telegram fallback. It does not retry through Telegram after a timeout or server error because Exotel may have accepted the first request and a retry could duplicate the alert. The event feed records the outcome.

Movement and sensor-fault alert text says this is a prototype and not a diagnosis. Use a consenting recipient for any live test. Do not contact emergency services.

## Current scope and hardware check

The dashboard, Arduino sketch, bridge, and notification routing live in this project. The Arduino-connected teammate's laptop must run both the bridge and dashboard because the API is deliberately loopback-only. A physical sensor, COM port, caregiver account, and provider credentials still need to be configured on that laptop for the live demo.

## Notification de-duplication

A caregiver request is sent at most once per `(event_id, action)` per device session. A session ends on serial reconnect or when the firmware `ts_ms` goes backwards, because the board's event IDs restart after a reset. Exotel requests use the `.json` endpoints so responses can be parsed; this comes from Exotel's developer docs and has not been tested against a live account.
