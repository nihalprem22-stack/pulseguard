# PulseGuard Review Fixes Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make sensor and alert status truthful, prevent missed escalation at the ACK deadline, and notify the caregiver if the MPU6050 fails during an active movement event.

**Architecture:** Keep the ESP32 as the sensor/state authority and the laptop bridge as the notification transport. Replace the MPU library initialization/read with checked raw Wire register writes and a checked 14-byte burst, distinct sensor-health and event-workflow fields, and one explicit sensor-fault message action; preserve active movement state until the MPU recovers and confirms calm.

**Tech Stack:** ESP32 Arduino C++, Python bridge and notification router, existing offline simulation, Arduino CLI.

**Spec:** Approved scope in the conversation on 2026-12-11, following the read-only review of `PulseGuardSensors.ino`.

## Global Constraints

- Prototype display only; no diagnosis, treatment, or cure claims.
- Never interpret missing or invalid sensor data as zero or as proof an event calmed.
- Keep GPIO assignments: pulse 34, SDA 18, SCL 19, buzzer 25, ACK button 27.
- Keep provider credentials on the laptop bridge.
- Use raw I²C register access at `0x68` then `0x69`; wake through register `0x6B = 0x00`.
- Convert accelerometer values to m/s² and gyroscope values to rad/s.
- Send a sensor-fault caregiver message only when the MPU is lost during an active movement event.

## Review Focus

- A partial or invalid 14-byte MPU register read must not update motion or validate HR.
- MPU loss during movement must retain the event and emit one sensor-fault notification request.
- `pulse_ok` must mean recent usable pulse signal; initialization status must be separate.
- IMU health and alert workflow state must remain independently visible.
- ACK after the deadline must not suppress a caregiver message already due.

---

### Task 1: Regression checks and notification route

**Files:** Modify `offline_simulation.py`, `pulseguard_notifications.py`, and `pulseguard_bridge.py`.

- [x] Add failing simulations for the sensor-fault action route, message wording, dedupe, and offline command.
- [x] Run `python offline_simulation.py` and confirm these new cases fail for the expected reasons.
- [x] Add `CAREGIVER_SENSOR_FAULT_REQUEST` to bridge dispatch and route it through the existing text-notification providers with a sensor-fault-specific message and `MSG_SENT`/`MSG_FAILED`/`MSG_OFFLINE` response.
- [x] Re-run the simulation and confirm all checks pass, including Exotel-to-Telegram fallback and exception handling.

### Task 2: Firmware sensor and alert-state handling

**Files:** Modify `PulseGuardSensors.ino`; add source-level regression checks in `offline_simulation.py` where hardware simulation is unavailable.

- [x] Add failing checks for checked 14-byte MPU reads, a one-shot caregiver sensor-fault request only during active movement, live pulse health, independent workflow state, deadline ACK behavior, LCD waiting wording, raw MPU initialization, and non-recursive BPM history reset.
- [x] Run the regression checks and confirm expected failures.
- [x] Replace `Adafruit_MPU6050::begin()` with raw I²C initialization at `0x68` / `0x69`, wake the device, and configure ±8 g, ±500 °/s, and the low-pass filter.
- [x] Read all 14 bytes starting at `0x3B`; convert acceleration to m/s² and gyro to rad/s; treat incomplete or implausible/non-finite samples as MPU loss.
- [x] On MPU loss during an active movement event, emit the sensor-fault caregiver request once, keep the movement event active, and do not start recovery/ACK timers until calm is later confirmed. Do not request a caregiver message for MPU loss outside an active movement event.
- [x] Report pulse initialization separately from recent pulse availability; separate IMU health from workflow state.
- [x] Ensure late ACK first triggers any overdue message, then records ACK.
- [x] Make LCD status distinguish no recent beat from pulse-library initialization failure.
- [x] Preserve `clearCleanBpmHistory()` as a non-recursive reset.
- [x] Run the regression simulations and compile the ESP32 sketch.

### Task 3: Final review

- [x] Re-run bridge and policy simulations plus Arduino compilation.
- [x] Request a read-only review of the changed firmware and bridge behavior; address valid findings and obtain a clean re-review of the notification paths.
- [x] Report software validation separately from physical sensor and notification-provider testing.
