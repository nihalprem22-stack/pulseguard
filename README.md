# PulseGuard Prototype

> **Educational prototype — not medical.** PulseGuard displays sensor or synthetic demo data and may queue mock caregiver alerts. It does not diagnose, treat, predict, or prevent any condition, and does not contact emergency services.

PulseGuard combines ESP32 firmware, a local USB-serial bridge, and a Streamlit caregiver dashboard. The dashboard can also run without hardware using deterministic synthetic scenarios.

## Quick start: dashboard demo

Install Python 3.10 or later and the project dependencies:

```powershell
python -m pip install -r requirements.txt
```

Start the dashboard:

```powershell
python -m streamlit run app.py
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501), then click **Start Guided Demo** or **Start Simulation**. Demo readings are synthetic and are not patient data.

## Live ESP32 setup

### Prepare and upload firmware

Create an Arduino sketch folder named `PulseGuardSensors`. Copy `PulseGuardSensors.ino`, `demo_hr_dataset.h`, and `pulse_signal_quality.h` from this repository root into it, then open the sketch in Arduino IDE. Install **PulseSensor Playground** and **hd44780 by Bill Perry** from Library Manager. The MPU6050 uses raw I2C `Wire` reads; `Adafruit_MPU6050` is not required.

Connect the ESP32 to the computer using a USB data cable and upload the firmware. Find the board's USB serial port in Device Manager (for example, a CP210x, CH340, or USB Serial/JTAG COM port). Do not use a Bluetooth COM port for this USB bridge.

### Start bridge and dashboard

In one PowerShell window, start the bridge with the board's actual COM port:

```powershell
python .\pulseguard_bridge.py --port COM5
```

Replace `COM5` with the port assigned to the ESP32 and leave this window open. The bridge API is loopback-only at `http://127.0.0.1:8765`; its root `/` is not a web page. Check connection status at `http://127.0.0.1:8765/healthz`.

In another window, start the dashboard as described above. It polls bridge telemetry and events automatically; caregiver check-ins are sent to the bridge. Bridge setup, API details, and optional notification configuration are in [BRIDGE.md](BRIDGE.md).

Notifications are disabled by default. Keep them disabled for a demo unless a provider and consenting recipient have been deliberately configured. See [BRIDGE.md](BRIDGE.md) for safety and setup details.

## Tests and offline checks

Run the dashboard test suite:

```powershell
python -m unittest discover -s tests -v
```

Run the bridge and firmware offline checks:

```powershell
python .\offline_simulation.py
```

The offline simulation uses mocked serial and notification providers; it does not use hardware or send network requests. A C++ compiler (`g++`) is required for its shared firmware pulse-logic simulation.

## Project structure

- `app.py` — Streamlit caregiver dashboard.
- `adapter.py` — telemetry normalization, engine loading, and bridge API client.
- `simulator.py`, `mock_engine.py`, `mock_states.py` — deterministic synthetic scenarios and demo engine.
- `charts.py`, `live_chart_component.py`, `components/`, `static/` — trend visualizations and local assets.
- `pulseguard_bridge.py`, `pulseguard_notifications.py` — USB-serial bridge and optional notification routing.
- `PulseGuardSensors.ino`, `demo_hr_dataset.h`, `pulse_signal_quality.h` — ESP32 firmware sources.
- `offline_simulation.py` — hardware-free bridge and firmware checks.
- `tests/test_pulseguard.py` — dashboard and adapter tests.
- `UI-REVIEW.md` — dashboard review notes.
- `BRIDGE.md` — bridge API, hardware, and notification documentation.

## Demo walkthrough

1. Enable **Demo timers (compressed)** to use the 20-second ACK and 30-second repeat windows.
2. Select **Stable** to show simulated baseline readings.
3. Select **Movement** to show movement, recovery, pending acknowledgement, and caregiver ACK.
4. Select **Simulated event** or **No acknowledgement** to demonstrate mock escalation.
5. Select **Device offline** to demonstrate stale-data handling.

All readings and alerts in the walkthrough are simulated. No real emergency services are contacted.
