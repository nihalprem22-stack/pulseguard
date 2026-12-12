# PulseGuard — Project Presentation Dossier

**Project category:** Healthcare & Assistive Technologies\
**Challenge reference:** HN-11 — IoT-enabled Remote Patient Monitoring and Intelligent Emergency Alert System\
**Project type:** ESP32 and laptop based educational prototype\
**Status snapshot:** 12 December 2026

> **Safety statement:** PulseGuard is a demonstration prototype. It is not a medical device, seizure detector, diagnosis, treatment, or emergency service. Its generated heart-rate values are synthetic test values, not measurements from a person or a clinical dataset.

## 1. Project summary

PulseGuard demonstrates how a connected sensor prototype can monitor contact and movement, show status locally, and request a caregiver notification after a patient acknowledgement countdown. An ESP32 reads an HW-827 optical pulse sensor for finger-contact presence and an MPU6050 for real movement data. Because the HW-827 produced unstable beat estimates in the prototype, the firmware uses finger contact to enable a clearly identified, deterministic synthetic BPM stream instead of presenting unreliable readings as real heart rate.

The ESP32 displays BPM and system status on a 16×2 LCD, sounds a six-second warning through a driven speaker, and reads an acknowledgement button. It sends telemetry and event requests over USB serial to a Python bridge on a laptop. The bridge can send a Telegram message using the Telegram Bot API and returns the provider outcome to the ESP32 for display.

The movement rule is a simple demo threshold. It does not identify or diagnose seizures. The project demonstrates a sensing-to-alert workflow, not medical performance.

## 2. Problem statement and prototype response

The HN-11 challenge calls for a real-time remote monitoring prototype using wearable or simulated vital-sign data, abnormal-trend detection, risk alerts, patient history, a caregiver dashboard, and alert escalation or acknowledgement.

| Challenge element | PulseGuard prototype response | Current status |
| --- | --- | --- |
| Vital-sign input | HW-827 contact detection gates a generated synthetic BPM signal. The value is marked `SIMULATED`. | Implemented in firmware; it is not live BPM measurement. |
| Movement input | MPU6050 supplies real accelerometer/gyroscope readings. A threshold rule detects sustained movement. | Implemented in firmware; generic movement only. |
| Abnormal-trend rule | Repeated high synthetic BPM windows combined with movement windows start a demo event. | Implemented as fixed rules, not ML. |
| Local alert | LCD status, six-second buzzer warning, physical acknowledgement button. | Implemented in firmware. |
| Caregiver notification | Python bridge sends a message through Telegram when firmware emits a caregiver-message request. | Provider path is integrated; a manual Telegram test was confirmed. End-to-end device-triggered delivery still needs a demo check. |
| Caregiver dashboard | Streamlit dashboard reads live telemetry and notification events from the local bridge. | Included in this repository and runs beside the bridge on the Arduino-connected laptop. |
| Patient history | Bridge keeps bounded event and telemetry histories in memory while it runs. | No persistent clinical record or database is included here. |

## 3. System architecture

```mermaid
flowchart LR
    P[HW-827 pulse sensor<br/>finger contact signal] --> E[ESP32 firmware<br/>synthetic BPM + event rules]
    M[MPU6050<br/>real acceleration and gyro data] --> E
    B[Push button] --> E
    E --> L[16x2 LCD]
    E --> S[Speaker + BC547 driver]
    E <-->|USB serial, JSON telemetry and actions| H[Python laptop bridge]
    H -->|HTTPS Bot API request| T[Telegram bot]
    T --> C[Configured Telegram chat]
    H <-->|localhost REST API| D[Streamlit dashboard<br/>same laptop]
```

### What the connection means

- **Sensor and alert logic:** runs on the ESP32.
- **Device-to-laptop link:** USB serial at 115200 baud. The bridge owns the ESP32 COM port while it is running.
- **Internet notification:** sent by the laptop bridge over the laptop’s internet connection. The ESP32 does not send Telegram messages directly.
- **Telegram destination:** configured using a bot token and a chat ID. The recipient must start the bot first. Tokens and chat IDs are runtime settings and must not be committed to the repository or included in a presentation.
- **Optional ESP32 Wi-Fi:** Wi-Fi status code exists, but the SSID and password are blank in the checked-in sketch. Wi-Fi is not the current notification transport.
- **Dashboard:** runs on the same laptop and consumes the bridge’s loopback-only HTTP API. The dashboard never opens the COM port; only the bridge owns serial.

## 4. Hardware and wiring

### Parts used or planned for the prototype

| Part | Purpose |
| --- | --- |
| ESP32 DevKit / ESP32-WROOM-32 development board | Main controller, serial link, sensor processing, LCD and alert control. |
| HW-827 pulse sensor | Optical signal used to estimate whether a finger is present. In this build it gates synthetic BPM; its unstable BPM estimate is not used as the displayed/alert value. |
| MPU6050 IMU module | Real accelerometer and gyroscope readings for movement detection. |
| 16×2 LCD with I²C serial backpack | Displays BPM, sensor status, countdown and caregiver outcome. |
| Momentary push button | Patient acknowledgement input. |
| Small passive speaker / PC speaker | Audible warning tone. The speaker uses a transistor driver; it must not be connected directly to an ESP32 GPIO. |
| BC547 NPN transistor and resistors | Speaker driver for the passive speaker. |
| Breadboard, jumper wires, USB data cable | Prototype wiring and ESP32 power/data connection. |
| 100 kΩ pull-down resistor | Recommended on the HW-827 signal to establish a low reading when disconnected on classic ESP32 GPIO34. |

### Current firmware pin map

| Signal | ESP32 connection | Notes |
| --- | --- | --- |
| HW-827 VCC | 3.3 V | Use the sensor’s signal output on the analog input. |
| HW-827 GND | GND | Common ground with ESP32. |
| HW-827 signal | GPIO34 | ADC input; classic ESP32 GPIO34 is input-only and has no internal pull-down. |
| MPU6050 SDA | GPIO18 | Shared I²C bus. |
| MPU6050 SCL | GPIO19 | Shared I²C bus. |
| MPU6050 VCC/GND | Module-appropriate supply and common GND | Firmware checks address 0x68 and falls back to 0x69. |
| LCD backpack SDA/SCL | GPIO18 / GPIO19 | Same I²C bus as the MPU6050; LCD address and backpack mapping are auto-detected by the library. |
| LCD VCC/GND | As required by the specific LCD/backpack | Ensure I²C pull-ups presented to the ESP32 are 3.3 V safe. |
| Acknowledge button | GPIO27 to GND | Uses `INPUT_PULLUP`; pressed is LOW. |
| Speaker driver input | GPIO25 through the base resistor to BC547 | Firmware generates a 2.2 kHz tone. Use the transistor driver and common ground. |
| ESP32 to laptop | USB data cable | Python bridge uses the selected COM port at 115200 baud. |

The repository’s bridge guide describes a low-volume test wiring for an 8 Ω speaker using a BC547, GPIO25 base resistor, common ground, and a series resistor on the speaker supply. Confirm the actual speaker impedance and module wiring before powering it. Do not connect a low-impedance speaker coil directly to GPIO25.

## 5. Firmware behavior and demo rules

### Finger contact and synthetic BPM

1. The firmware samples the pulse sensor signal for contact-quality diagnostics.
2. A contact window must have at least 20 samples, stay away from ADC saturation (minimum above 5 and maximum below 1018), and vary by at least 8 counts. Two consecutive qualifying windows confirm contact; two quiet/invalid windows remove it.
3. With contact present, the firmware generates a deterministic high-BPM test pattern. Without contact, the display shows `000 BPM`, telemetry uses `hr: null`, and the simulation is inactive.
4. The LCD uses `HR*` to indicate generated BPM. The `*` is a provenance cue: it is not a pulse measurement.

When there is no finger contact, the firmware reports `hr: null`, `bpm: 0`, `bpm_display_status: NO_FINGER`, and `simulation_active: false`. In simulated mode it deliberately reports `pulse_ok: false`; this does not mean the finger-contact gate is false. Read the explicit `finger` and `hr_source` fields to interpret those states.

The synthetic patterns are defined in `demo_hr_dataset.h`; despite the filename, these are coded demonstration values, not data downloaded from patients or a medical study. The first pattern cycles through 182–205 BPM, and the explicit second test pattern cycles through 184–205 BPM. Each high pattern lasts three minutes, varying once per second, then moves to an 86 BPM recovery value and a 76 BPM baseline. A button acknowledgement ends the active synthetic episode early. These values are chosen only to exercise the prototype logic and are not medically representative.

### Movement rule

- MPU6050 is sampled approximately every 20 ms (about 50 Hz).
- The firmware reads raw I²C registers at 0x68 or 0x69 and converts acceleration to m/s² and angular velocity to rad/s.
- The configured MPU6050 ranges are ±8 g for acceleration and ±500 degrees/second for gyroscope input. If the device is offline, initialization is retried about once per second.
- A gravity estimate is subtracted to form a simple dynamic-motion proxy.
- A motion event starts after three consecutive one-second windows above the configured active-motion threshold of 0.25 g.
- It calms after two consecutive one-second windows below the configured stillness threshold of 0.08 g.
- If the MPU6050 disconnects during an active movement event, the firmware reports it, retries initialization periodically, and requests a distinct caregiver sensor-fault message. Missing IMU data is not treated as proof that movement calmed, and the fault notice does not clear the existing acknowledgement flow.

These are transparent thresholds, not a trained classifier. Movement by itself does not send a caregiver message.

### First demo event

1. Finger contact enables the synthetic high BPM pattern.
2. The rule treats BPM at or above 130 (or a nonzero BPM at or below 50) as abnormal. It requires five consecutive abnormal one-second report windows and movement abnormality in at least two of them. The generated demo uses high BPM values.
3. When the combined condition is met, the device sounds a 2.2 kHz tone and starts a six-second acknowledgement countdown on the LCD.
4. Pressing the GPIO27 button during the acknowledgement window acknowledges the event, stops the tone, cancels the pending caregiver request, ends the high-BPM demo episode, and starts/resets the three-minute repeat cooldown.
5. If no acknowledgement arrives before the six-second deadline, firmware emits `CAREGIVER_MESSAGE_REQUEST`. The bridge routes it to Telegram (or to Exotel SMS if Exotel SMS is fully configured and takes priority). A successful provider API response is returned to the board as `MSG_SENT`; failures return `MSG_FAILED` or offline status.

### Repeat demo event

- The three-minute cooldown is measured from the first event’s calm/acknowledgement point. The LCD shows `MSG IN mm:ss` and then `MSG READY`.
- The code does **not** automatically start a second episode. After the cooldown, the dashboard exposes a `Start Repeat Test Event` control when firmware reports the window ready and finger contact is present. It sends `SIM_EVENT` through the bridge; firmware checks its cooldown and contact conditions again.
- The second test pattern remains high and varies for three minutes. The same movement-plus-BPM condition starts its six-second `ACK MSG` countdown.
- If the second event’s six-second window is not acknowledged, it displays `MSG REQUESTED` and sends a message request through the same provider route. When Telegram accepts it, the bridge returns `MSG_SENT` and the LCD can show `MSG SENT`.
- Pressing the button during the second countdown cancels the pending action and resets the cooldown.

**Verification note:** the dashboard-to-bridge `SIM_EVENT` control is integrated and tested with a mocked serial device. Physical second-event and Telegram delivery should still be demonstrated on the Arduino-connected laptop before claiming the full hardware-to-recipient path was verified.

## 6. LCD, speaker, button, and serial commands

### Local interface

- LCD top row: synthetic BPM when finger contact is detected; otherwise `HR: 000 BPM`.
- LCD status row can show states such as `PLACE FINGER`, `MOTION ACTIVE`, `MPU OFFLINE`, `ACK MSG`, `MSG REQUESTED`, `MSG IN`, `MSG READY`, Wi-Fi status, and caregiver outcome.
- The 16×2 display rotates among lower-priority status pages because there is only one status row. Countdown/acknowledgement status receives priority.
- Normal status pages rotate approximately every 2.5 seconds.
- The button is active-low on GPIO27 and is debounced for 40 ms.
- The speaker tone is generated on GPIO25 at 2.2 kHz for the six-second alert. A one-second `BEEP_TEST` command is available for hardware testing.

### Serial commands accepted by the sketch

| Command | Effect |
| --- | --- |
| `ACK` | Acknowledge the current pending alert if timing/state allows. |
| `SIM_EVENT` | Start the explicit second synthetic test episode only when the device is ready, finger contact is present, and the three-minute cooldown has elapsed. |
| `BEEP_TEST` | Sound the speaker for one second. |
| `DEMO_FAST`, `DEMO_5M` | Report that the fixed six-second/three-minute timers are unchanged. |
| `MSG_SENT`, `MSG_FAILED`, `MSG_OFFLINE` | Update the local caregiver status after bridge notification handling. |
| `CALL_SENT`, `CALL_FAILED`, `CALL_OFFLINE` | Legacy call status commands; actual call delivery requires Exotel configuration. |

All telemetry and action output from the ESP32 is newline-delimited JSON at 115200 baud. Important fields include `hr`, `bpm`, `finger`, `pulse_ok`, `imu_ok`, `lcd_ok`, `motion`, `peak`, `motion_active`, `event_state`, `source`, `hr_source`, `simulation_active`, Wi-Fi status, and timer values. `source: LIVE` means the ESP32 sent the row over serial; `hr_source: SIMULATED` means the BPM itself is generated.

## 7. Laptop bridge, Telegram, and dashboard handoff

### Bridge responsibilities

`pulseguard_bridge.py` owns the COM port, parses the ESP32 JSON stream, tracks current state and bounded event history, exposes a local HTTP API, and passes caregiver requests to the notification provider without blocking serial telemetry. It deduplicates the same `(event_id, action)` within a device session and reconnects after serial interruptions. It binds only to `127.0.0.1`.

### Telegram notification path

- `pulseguard_notifications.py` uses the Telegram Bot API `sendMessage` endpoint.
- Runtime settings are `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- The recipient must start the bot first.
- Start the bridge with `--enable-notifications`; notifications are disabled by default.
- Exotel SMS is preferred if its required settings are present; otherwise Telegram is used.
- Telegram is a Telegram chat message, not carrier SMS, and it does not place a phone call.
- An API success means Telegram accepted the send request; it is not proof that the recipient read the message.
- Simulated alerts are labeled as prototype/simulation test messages. Use a consenting test recipient.

### Dashboard API

The dashboard uses these local bridge APIs:

- `GET http://127.0.0.1:8765/healthz` for bridge/device health.
- `GET http://127.0.0.1:8765/api/v1/state` for normalized current telemetry.
- `GET http://127.0.0.1:8765/api/v1/events?after=0&limit=200` for recent actions and notification outcomes.
- `POST http://127.0.0.1:8765/api/v1/commands` for `ACK` and gated `SIM_EVENT` commands.

Freshness states include `LIVE`, `STALE`, `OFFLINE`, and `UNKNOWN`. Current values are invalidated when telemetry becomes stale/offline. The event history is in memory and bounded; it is not a persistent patient record.

## 8. Repository contents and dependencies

| File | Role |
| --- | --- |
| `PulseGuardSensors.ino` | ESP32 sensor processing, generated BPM, event logic, LCD, button, speaker, Wi-Fi status, JSON serial protocol. |
| `pulse_signal_quality.h` | Signal-contact windows, pulse quality helpers, BPM filtering helpers. |
| `demo_hr_dataset.h` | Deterministic synthetic BPM patterns and rule-state helpers; not a real patient dataset. |
| `pulseguard_bridge.py` | Python serial bridge, local REST API, event/state history, caregiver-action routing. |
| `pulseguard_notifications.py` | Telegram and optional Exotel provider adapters. |
| `requirements.txt` | Python runtime dependency: pySerial. |
| `.env.example` | Names of supported provider settings; contains no credentials. The bridge does not automatically load `.env`. |
| `BRIDGE.md` | Windows setup, API handoff, notification configuration, and technical constraints. |
| `offline_simulation.py` | Mocked offline checks for bridge and firmware-related behavior; it does not contact Telegram or use hardware. |

### Arduino libraries

- ESP32 Arduino board support package (built-in `WiFi`, `Wire`, and Arduino APIs).
- PulseSensor Playground.
- `hd44780` by Bill Perry.
- MPU6050 uses raw `Wire` register access; `Adafruit_MPU6050` is not required.

### Python

- Python 3.10 or later.
- `pyserial` installed from `requirements.txt`.

No machine-learning library or trained model is used. The current prototype is deterministic and rule-based.

## 9. Setup and live-demo checklist

1. Put `PulseGuardSensors.ino`, `demo_hr_dataset.h`, and `pulse_signal_quality.h` in an Arduino sketch folder named `PulseGuardSensors`.
2. Install the Arduino libraries above, select the correct ESP32 board/COM port, compile and upload.
3. Connect HW-827, MPU6050, LCD, button, and driven speaker; confirm `PULSE_SENSOR_READY`, `MPU6050_READY`, and `LCD1602_READY` events or equivalent visible status.
4. Close Arduino Serial Monitor before starting the bridge; only one process can own COM10.
5. In a PowerShell window, set the bot token and chat ID as environment variables. Keep the token private and use the same window to start the bridge.
6. Start with `python .\pulseguard_bridge.py --port COM10 --enable-notifications`, substituting the board’s actual COM port.
7. Confirm the bridge reports notification requests enabled and connects to the serial device. Keep the terminal running and connect the laptop to the internet.
8. Confirm the Telegram bot test message reaches the intended test chat.
9. Place a finger on HW-827 and move the MPU6050/board enough to meet the demo movement rule. Confirm the LCD shows the simulated BPM and the warning/countdown.
10. For the message-path test, do not press the acknowledgement button during the six-second countdown. Check Telegram and the LCD result. Pressing the button is the cancellation test and should suppress the pending message.
11. For a repeat-event demonstration, account for the current `SIM_EVENT` limitation described above; do not promise it is automatic.

### Latest reported setup evidence

On 12 December 2026, the user confirmed that Telegram `getMe` returned `ok=True`, a direct `sendMessage` test returned `ok=True` with a message ID, and the bridge was launched on COM10 with notifications enabled. This confirms the bot credentials/API and manual Telegram send path. The report does **not** yet confirm that a firmware-generated alert travelled end-to-end from the ESP32 through the bridge and dashboard into Telegram.

## 10. Known limitations and next work

1. **Synthetic BPM only:** the HW-827 is used as a contact gate. The current displayed high BPM is not the person’s measured pulse.
2. **No seizure classification:** the firmware only combines a fixed BPM threshold and generic motion windows. It cannot identify a seizure or other medical condition.
3. **End-to-end physical demo:** the repeat-test dashboard control and bridge API are integrated; a physical second-event and notification run has not yet been witnessed in this checkout.
4. **Persistent history:** the dashboard and bridge event/history buffers are memory-only; no long-term database is included.
5. **Network dependency:** Telegram needs internet and a running laptop bridge. Wi-Fi code in the ESP32 is optional and currently unconfigured.
6. **Delivery confirmation:** Telegram API acceptance is not a read receipt. Telegram messages are not SMS or voice calls.
7. **Demo vs. clinical use:** no patient trial, clinical validation, or medical dataset is part of this project.

## 11. Short presentation pitch

> “PulseGuard is an educational remote-monitoring prototype built around an ESP32. It combines real movement sensing from an MPU6050 with a finger-contact signal from an HW-827. Since this pulse sensor produced unreliable BPM readings in our prototype, we label and use deterministic synthetic BPM for the alert demonstration. When the demo’s high-rate and movement rules are met, the LCD and speaker provide a six-second acknowledgement window. If there is no acknowledgement, the ESP32 sends an event over USB to a laptop bridge, which can notify a consenting caregiver through Telegram. Our focus is the complete sensing, acknowledgement, and notification workflow; this is not a medical diagnostic device.”

## 12. Presentation Q&A

**Is this detecting or diagnosing seizures?**\
No. It detects a deliberately simple combination of simulated BPM and generic movement thresholds for demonstration only.

**Is the BPM real?**\
No. The displayed BPM is synthetic and marked with `HR*`. The HW-827 only gates whether the synthetic stream is active. The MPU6050 movement readings are real sensor readings.

**Why use synthetic BPM?**\
The HW-827 beat-rate readings were unstable in the prototype. Synthetic values make the alert sequence repeatable while avoiding presenting unreliable sensor output as a valid BPM measurement.

**Is machine learning used?**\
No. The current version uses deterministic value patterns and explicit thresholds. There is no trained model or patient dataset.

**How does the caregiver receive a message?**\
The ESP32 sends a caregiver request over USB serial. The laptop bridge sends a Telegram bot message over the internet to the configured chat. The laptop must remain connected and the bridge must be running.

**Is Telegram the same as SMS?**\
No. It is a Telegram chat message. A carrier SMS or phone call requires a separate provider and setup.

**What happens if the patient presses the button?**\
During the six-second acknowledgement window, the button stops the warning and cancels the pending caregiver message. The prototype then enters the repeat cooldown.

**What is not included?**\
Clinical diagnosis, a validated seizure model, automatic emergency-service contact, a wearable enclosure, and a long-term patient database.
