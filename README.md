# PulseGuard prototype

**Educational prototype, not a medical device.** PulseGuard displays sensor and generated demo data and can send a caregiver test message through Telegram. It does not diagnose, treat, predict, or prevent any condition and does not contact emergency services.

The ESP32, USB bridge, Telegram sender, and caregiver dashboard run together on the Arduino-connected laptop. The ESP32 owns sensing and event decisions; the Python bridge owns the USB serial port and Telegram connection; the dashboard reads the bridge on localhost.

## ESP32 firmware

Create an Arduino sketch folder named `PulseGuardSensors`, copy `PulseGuardSensors.ino`, `demo_hr_dataset.h`, and `pulse_signal_quality.h` into it, then open the sketch in Arduino IDE. Install **PulseSensor Playground** and **hd44780 by Bill Perry** from Library Manager. The MPU6050 uses raw I2C `Wire` reads, so `Adafruit_MPU6050` is not required.

Connect the ESP32 to the Arduino laptop with a USB data cable and upload the firmware. In Device Manager, find the ESP32's actual COM port. Do not use a Bluetooth COM port for the USB bridge.

The generated BPM is synthetic demo data, not a sensor measurement or patient dataset. On the LCD, `HR*` marks synthetic BPM and `000 BPM` means finger contact is not detected. The dashboard marks synthetic BPM as `SIMULATED` and shows the IMU/movement and firmware event state separately.

## One-time laptop setup

On the Arduino-connected laptop, install the official 64-bit CPython 3.12 from python.org. If `python` currently opens an MSYS path such as `C:\msys64\ucrt64\bin\python.exe`, use the Windows `py -3.12` launcher below; the dashboard packages need standard Windows wheels.

```powershell
py -3.12 -m pip install -r requirements.txt
```

The bridge needs `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in its process environment to send real Telegram messages. Set them in the PowerShell window that will run the bridge. Keep the bot token private and never save it in project files or share screenshots containing it. Find the numeric chat ID using the bot's `/start` update, not a display name or username.

## Start the live prototype

Use two PowerShell windows on the **same laptop that has the ESP32 plugged in**. Replace `COM5` with the port shown for the ESP32.

**Window 1 — bridge and Telegram:**

```powershell
Set-Location -LiteralPath 'C:\path\to\PulseGuard'
$secure = Read-Host 'Paste the BotFather token' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $env:TELEGRAM_BOT_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}
$env:TELEGRAM_CHAT_ID = '<numeric Telegram chat ID>'
py -3.12 .\pulseguard_bridge.py --port COM5 --enable-notifications
```

Leave the bridge running. Check `http://127.0.0.1:8765/healthz` to confirm serial connection; the API root `/` is not a web page.

**Window 2 — dashboard:**

```powershell
Set-Location -LiteralPath 'C:\path\to\PulseGuard'
py -3.12 -m streamlit run app.py --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501`. The dashboard refreshes live ESP32 telemetry and bridge notification events. Telegram `REQUEST_ACCEPTED` means Telegram accepted the send request; it does not confirm delivery or that the recipient read the message. Caregiver ACKs and the explicit repeat-test event command are sent to the ESP32 through the local bridge; the repeat-test button appears only when firmware reports the repeat window ready and finger contact is present.

Both processes must run on the Arduino-connected laptop because the bridge deliberately listens only on loopback. No Wi-Fi connection to the ESP32 is needed for this USB-to-laptop dashboard path.

## Demo mode and validation

The dashboard simulator can be used when no ESP32 bridge is connected. Its readings and mock alerts are clearly separate from live device events. Do not run demo simulations as if they were patient data.

Run dashboard checks:

```powershell
py -3.12 -m unittest discover -s tests -v
```

Run bridge and firmware offline checks:

```powershell
py -3.12 .\offline_simulation.py
```

The offline simulation uses mocked serial and notification providers; it does not use hardware or send Telegram messages. A C++ compiler (`g++`) is required for its shared firmware pulse-logic simulation.

## Project files

- `PulseGuardSensors.ino`, `demo_hr_dataset.h`, `pulse_signal_quality.h` — ESP32 firmware.
- `pulseguard_bridge.py`, `pulseguard_notifications.py` — USB serial bridge and Telegram routing.
- `app.py`, `adapter.py`, `charts.py`, `styles.py` — dashboard and live bridge adapter.
- `simulator.py`, `mock_engine.py`, `mock_states.py` — offline dashboard demo scenarios.
- `components/`, `static/`, `live_chart_component.py` — live trend chart.
- `tests/test_pulseguard.py` — dashboard and adapter tests.
- `offline_simulation.py` — hardware-free bridge and firmware checks.
- `BRIDGE.md` — API, hardware, and Telegram setup details.
