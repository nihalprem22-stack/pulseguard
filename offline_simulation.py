"""Offline simulation for the PulseGuard bridge. Uses mocked serial devices and mocked
notification providers only. No hardware, network, SMS or calls. Run from the folder
containing pulseguard_bridge.py:  python offline_simulation.py"""
import sys, os, json, time, threading, http.client, types, urllib.error, shutil, subprocess, tempfile
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pulseguard_bridge as B, pulseguard_notifications as N


class FakeSerial:
    def __init__(s, lines=(), block=1.0):
        s.lines = list(lines); s.written = []; s.closed = False; s.block = block
    def readline(s, *a):
        if s.lines: time.sleep(0.01); return (s.lines.pop(0) + "\n").encode()
        time.sleep(s.block); return b""
    def write(s, b): s.written.append(b)
    def flush(s): pass
    def close(s): s.closed = True

def tel(ts, hr=72, **k):
    d = dict(type="telemetry", ts_ms=ts, event_id=0, hr=hr, bpm=hr, motion=0.02, peak=0.04, finger=True,
             pulse_ok=True, imu_ok=True, lcd_ok=True, motion_active=False, hr_status="VALID",
             ppg_raw=500, event_state="IDLE", source="LIVE"); d.update(k); return json.dumps(d)
def act(ts, eid, a): return json.dumps(dict(type="action", ts_ms=ts, event_id=eid, action=a))
def mk(notifier=None, stale=3.0):
    st = B.BridgeState("DEMO-001", stale)
    return st, B.SerialWorker("COMX", 115200, st, notifier or N.NotificationRouter(False))

class Resp:
    def __init__(s, body): s.b = body; s.status = 200
    def read(s): return s.b
    def __enter__(s): return s
    def __exit__(s, *a): pass

ENV = dict(EXOTEL_API_KEY="k", EXOTEL_API_TOKEN="t", EXOTEL_ACCOUNT_SID="sid",
           PULSEGUARD_CAREGIVER_PHONE="+910000000000", EXOTEL_SMS_FROM="EXOTEL",
           EXOTEL_DLT_ENTITY_ID="123456", TELEGRAM_BOT_TOKEN="tok", TELEGRAM_CHAT_ID="1",
           EXOTEL_CALLER_ID="c", EXOTEL_CALL_FLOW_URL="http://f")

def run(mode, action="CAREGIVER_MESSAGE_REQUEST", simulated=False):
    calls = []; requests = []
    def uo(req, timeout=None):
        exo = "exotel" in req.full_url
        requests.append(req)
        calls.append(req.full_url.split("/v1/")[-1] if exo else "telegram")
        if exo:
            if mode == "4xx": raise urllib.error.HTTPError(req.full_url, 403, "no", {}, None)
            if mode == "timeout": raise TimeoutError()
            if mode == "5xx": raise urllib.error.HTTPError(req.full_url, 500, "x", {}, None)
            if mode == "html": return Resp(b"<xml/>")
            return Resp(json.dumps({"SMSMessage": {"Sid": "x", "Status": "queued"},
                                    "Call": {"Sid": "y", "Status": "in-progress"}}).encode())
        return Resp(b'{"ok":true}')
    with mock.patch.dict("os.environ", ENV), mock.patch.object(N, "urlopen", uo):
        o = N.NotificationRouter(True).send(action, "DEMO-001", 1, simulated=simulated)
    return (o.status, o.provider, o.firmware_command, calls, requests)

R = {}
R["sms_ok"] = run("ok"); R["sms_4xx_fallback"] = run("4xx"); R["sms_timeout_nofallback"] = run("timeout")
R["sms_5xx"] = run("5xx"); R["sms_nonjson"] = run("html"); R["call_ok"] = run("ok", "CAREGIVER_CALL_REQUEST")
R["simulated_message"] = run("ok", simulated=True)
R["simulated_call"] = run("ok", "CAREGIVER_CALL_REQUEST", simulated=True)
R["sensor_fault_message"] = run("ok", "CAREGIVER_SENSOR_FAULT_REQUEST")
R["sensor_fault_fallback_message"] = run("4xx", "CAREGIVER_SENSOR_FAULT_REQUEST")
R["disabled"] = N.NotificationRouter(False).send("CAREGIVER_MESSAGE_REQUEST", "D", 1).status
R["disabled_message_outcome"] = N.NotificationRouter(False).send("CAREGIVER_MESSAGE_REQUEST", "D", 1).firmware_command
R["disabled_sensor_fault_outcome"] = N.NotificationRouter(False).send("CAREGIVER_SENSOR_FAULT_REQUEST", "D", 1).firmware_command
with mock.patch.dict("os.environ", {}, clear=True):
    R["not_configured"] = N.NotificationRouter(True).send("CAREGIVER_CALL_REQUEST", "D", 1).status
    R["not_configured_message_outcome"] = N.NotificationRouter(True).send("CAREGIVER_MESSAGE_REQUEST", "D", 1).firmware_command
    R["not_configured_call_outcome"] = N.NotificationRouter(True).send("CAREGIVER_CALL_REQUEST", "D", 1).firmware_command

st, w = mk(); w._serial = FakeSerial()
R["offline_commands_accepted"] = (w.write_command("MSG_OFFLINE"), w.write_command("CALL_OFFLINE"))

st, w = mk(N.NotificationRouter(True)); sensor_fault_actions = []
w._notification_pool = mock.Mock(); w._notification_pool.submit = lambda f, *a: sensor_fault_actions.append(a)
w._handle_line(act(2, 9, "CAREGIVER_SENSOR_FAULT_REQUEST"))
w._handle_line(act(3, 9, "CAREGIVER_SENSOR_FAULT_REQUEST"))
R["sensor_fault_bridge_dispatch_deduplicated"] = len(sensor_fault_actions) == 1 and sensor_fault_actions[0] == ("CAREGIVER_SENSOR_FAULT_REQUEST", 9, False)

class BrokenRouter:
    def send(self, *args): raise RuntimeError("simulated provider router error")
st, w = mk(BrokenRouter()); w._serial = FakeSerial()
w._dispatch_notification("CAREGIVER_SENSOR_FAULT_REQUEST", 9)
R["sensor_fault_exception_reports_message_failure"] = w._serial.written == [b"MSG_FAILED\n"]

with open(os.path.join(os.path.dirname(__file__), "PulseGuardSensors.ino"), encoding="utf-8") as fw:
    firmware_source = fw.read()
with open(os.path.join(os.path.dirname(__file__), "pulse_signal_quality.h"), encoding="utf-8") as header:
    pulse_quality_header = header.read()
with open(os.path.join(os.path.dirname(__file__), "demo_hr_dataset.h"), encoding="utf-8") as dataset:
    dataset_source = dataset.read()
R["movement_disconnection_does_not_change_simulated_bpm"] = (
    "simulatedBpmAvailable(pulseQuality.fingerPresent)" in firmware_source and
    "if (mpuReady)" in firmware_source and '"hr_source' in firmware_source
)
R["firmware_checks_full_accel_register_read"] = (
    "static bool readMpuSample" in firmware_source and
    "MPU6050_ACCEL_XOUT_H = 0x3B" in firmware_source and
    "Wire.write(MPU6050_ACCEL_XOUT_H)" in firmware_source and
    "Wire.requestFrom(mpuAddress" in firmware_source and
    "received != 14" in firmware_source and "isfinite(sample.ax)" in firmware_source and
    "rawGx" in firmware_source and "DEGREES_TO_RADIANS" in firmware_source and
    "accel_x_mps2" in firmware_source and "gyro_x_rad_s" in firmware_source
)
R["firmware_raw_wire_mpu_init_supports_both_addresses"] = (
    "mpu.begin(" not in firmware_source and
    "writeMpuRegister(address, 0x6B, 0x00)" in firmware_source and
    "MPU6050_ADDRESS_LOW" in firmware_source and "MPU6050_ADDRESS_HIGH" in firmware_source
)
reset_start = firmware_source.find("static void clearCleanBpmHistory()")
reset_end = firmware_source.find("static int addCleanBpmSample", reset_start)
reset_body = firmware_source[reset_start:reset_end]
R["firmware_bpm_history_reset_is_not_recursive"] = (
    reset_start >= 0 and reset_end > reset_start and
    "clearCleanBpmHistory();" not in reset_body and
    "latestCleanBpm = 0;" in reset_body and "lastCleanBeatMs = 0;" in reset_body
)
mpu_lost_start = firmware_source.find("static void markMpuLost(")
mpu_lost_end = firmware_source.find("static void updateAccelerometer", mpu_lost_start)
mpu_lost_body = firmware_source[mpu_lost_start:mpu_lost_end]
R["firmware_imu_fault_reports_loss_without_bypassing_acknowledgement"] = (
    'if (movementEventActive) emitAction("CAREGIVER_SENSOR_FAULT_REQUEST");' in mpu_lost_body and
    'setLcdNotice("MPU OFFLINE")' in mpu_lost_body and
    "simulationAckPending = false;" not in mpu_lost_body and
    "startBeep(" not in mpu_lost_body
)
R["firmware_pulse_health_has_live_and_init_fields"] = (
    'Serial.print(",\\\"pulse_ok\\\":");\n  Serial.print("false");' in firmware_source and
    'Serial.print(",\\\"pulse_init_ok\\\":");' in firmware_source
)
R["firmware_workflow_state_survives_imu_loss"] = (
    'if (!mpuReady) return "IMU_OFFLINE";' not in firmware_source and
    'Serial.print(",\\\"imu_ok\\\":");' in firmware_source
)
R["firmware_ack_deadline_checked_before_ack_clear"] = (
    "static void acknowledgeByPatient(uint32_t now, uint32_t pressedAtMs)" in firmware_source and
    "simulatedAckPressWithinWindow(simulationAckStartedAtMs, pressedAtMs" in firmware_source and
    "serviceSimulationEscalation(now);" in firmware_source
)
R["firmware_simulated_ack_deadline_checked_before_ack_clear"] = (
    "if (simulationAckPending &&" in firmware_source and
    "serviceSimulationEscalation(now);" in firmware_source and
    "if (!simulationAckPending && !simulationMessageRequested" in firmware_source
)
sim_ack_start = firmware_source.find("if (transition.started)")
sim_ack_start_end = firmware_source.find("if (transition.calmed)", sim_ack_start)
sim_ack_start_body = firmware_source[sim_ack_start:sim_ack_start_end]
sim_ack_service_start = firmware_source.find("static void serviceSimulationEscalation(")
sim_ack_service_end = firmware_source.find("static void acknowledgeByPatient", sim_ack_service_start)
sim_ack_service_body = firmware_source[sim_ack_service_start:sim_ack_service_end]
lcd_update_start = firmware_source.find("static void updateLcd(")
lcd_update_end = firmware_source.find("void setup()", lcd_update_start)
lcd_update_body = firmware_source[lcd_update_start:lcd_update_end]
R["firmware_sim_alert_beeps_and_starts_six_second_ack_at_detection"] = (
    "SIM_ALERT_BEEP_MS = 6000" in firmware_source and
    "SIM_ALERT_ACK_WINDOW_MS = 6000" in firmware_source and
    "startBeep(now, SIM_ALERT_BEEP_MS)" in sim_ack_start_body and
    "simulationAckPending = true" in sim_ack_start_body
)
sim_hr_start = firmware_source.find("static void serviceSimulatedHeartRate(")
sim_hr_end = firmware_source.find("static void startMovementEvent", sim_hr_start)
sim_hr_body = firmware_source[sim_hr_start:sim_hr_end]
R["firmware_initial_high_rate_continues_after_alert_starts"] = (
    sim_hr_start >= 0 and sim_hr_end > sim_hr_start and
    "else if (simulationAckForcedNormal)" in sim_hr_body and
    "simulationAckForcedNormal || simulationInitialEventPlayed" not in sim_hr_body
)
R["firmware_sends_message_at_sim_ack_deadline"] = (
    "simulatedEscalationAtDeadline(" in sim_ack_service_body and
    "SIM_ALERT_ACK_WINDOW_MS" in sim_ack_service_body and
    "if (action == SimulatedEscalationAction::CALL)" in sim_ack_service_body and
    "requestSimulationRepeatMessage();" in sim_ack_service_body and
    'emitSimulatedAction("CAREGIVER_MESSAGE_REQUEST")' in firmware_source and
    'emitSimulatedAction("CAREGIVER_CALL_REQUEST")' not in firmware_source
)
R["firmware_lcd_keeps_ack_countdown_visible_without_finger"] = (
    lcd_update_body.find("if (simulationAckPending)") >= 0 and
    lcd_update_body.find("if (simulationAckPending)") < lcd_update_body.find("if (lcdNotice[0]") and
    '"ACK MSG %02lus"' in lcd_update_body and '"ACK CALL %02lus"' not in lcd_update_body
)
R["firmware_lcd_ack_cooldown_reset_is_immediately_visible"] = (
    'if (showAckCooldownOnLcd &&' in lcd_update_body and
    '"MSG IN %02lu:%02lu"' in lcd_update_body and
    "acknowledgeSimulatedEvent(simulatedHrAlertState, now);" in firmware_source
)
R["firmware_exposes_current_simulated_event_state"] = (
    'return "SIM_HR_ALERT"' in firmware_source and
    'return "SIM_ACK_PENDING"' in firmware_source
)
R["firmware_lcd_reports_message_and_call_delivery_results"] = (
    'strcmp(command, "MSG_SENT")' in firmware_source and
    'strcmp(command, "CALL_SENT")' in firmware_source and
    'strncpy(caregiverStatus, "MSG SENT"' in firmware_source and
    'strncpy(caregiverStatus, "CALL SENT"' in firmware_source and
    'snprintf(pages[pageCount++], sizeof(pages[0]), "%s", caregiverStatus)' in firmware_source
)
movement_start = firmware_source.find("static void startMovementEvent(")
movement_start_end = firmware_source.find("static void endMovementEvent", movement_start)
movement_start_body = firmware_source[movement_start:movement_start_end]
R["firmware_second_sim_event_requires_explicit_command_after_first_calms"] = (
    'strcmp(command, "SIM_EVENT")' in firmware_source and
    "if (!simulationAvailable)" in firmware_source and
    "if (simulationAckPending || simulationTestEventActive" in firmware_source and
    "!simulatedRepeatCooldownElapsed(simulatedHrAlertState, now" in firmware_source and
    "simulationTestEventActive = true" in firmware_source
)
R["firmware_repeat_event_routes_to_caregiver_sms"] = (
    "simulatedHrAlertState, simulatedBpm, movementArtifactNow(), now," in firmware_source and
    "simulationCallPending = transition.callRequested;" in firmware_source and
    'emitSimulatedAction("CAREGIVER_MESSAGE_REQUEST")' in firmware_source and
    'emitSimulatedAction("CAREGIVER_CALL_REQUEST")' not in firmware_source
)
R["firmware_movement_alone_does_not_send_caregiver_call"] = (
    movement_start_body and
    'emitAction("CAREGIVER_CALL_REQUEST")' not in movement_start_body and
    'CAREGIVER_MESSAGE_REQUEST' not in movement_start_body
)
R["firmware_patient_ack_stops_buzzer"] = (
    "static void acknowledgeByPatient(uint32_t now, uint32_t pressedAtMs)" in firmware_source and
    "noTone(BUZZER_PIN);\n  buzzerOn = false;" in firmware_source and
    "simulationCallPending = false;\n  simulationEventAcknowledged = true;" in firmware_source and
    "acknowledgeSimulatedEvent(simulatedHrAlertState, now);" in firmware_source and
    "showAckCooldownOnLcd = true;" in firmware_source and
    "lcdNotice[0] = '\\0';" in firmware_source
)
button_poll_start = firmware_source.find("static void pollAckButton(")
button_poll_end = firmware_source.find("static void processHostCommand", button_poll_start)
button_poll_body = firmware_source[button_poll_start:button_poll_end]
R["firmware_button_is_debounced_and_acknowledges_on_press"] = (
    button_poll_start >= 0 and button_poll_end > button_poll_start and
    "digitalRead(ACK_BUTTON_PIN)" in button_poll_body and
    "BUTTON_DEBOUNCE_MS" in button_poll_body and
    "stableButtonState == LOW" in button_poll_body and
    "acknowledgeByPatient(now, ackButtonPressedAtMs)" in button_poll_body
)
R["firmware_uses_audible_tone_for_passive_speaker"] = (
    "tone(BUZZER_PIN, BUZZER_FREQUENCY_HZ);" in firmware_source and
    "noTone(BUZZER_PIN);" in firmware_source and
    'strcmp(command, "BEEP_TEST")' in firmware_source and
    "startBeep(now, 1000);" in firmware_source
)
R["firmware_repeat_window_is_three_minutes"] = (
    "STANDARD_REPEAT_EVENT_WINDOW_MS = 3UL * 60UL * 1000UL" in firmware_source and
    '"MSG IN %02lu:%02lu"' in firmware_source and
    '"MSG READY"' in firmware_source
)
R["firmware_initial_finger_data_varies_above_180"] = (
    "DEMO_HIGH_BPM_PATTERN[] = {\n    184" in dataset_source and
    "DEMO_HR_HIGH_SECONDS = 3UL * 60UL" in dataset_source and
    "SIM_TEST_EVENT_HIGH_MS = 3UL * 60UL * 1000UL" in dataset_source and
    "DEMO_HIGH_BPM_PATTERN[elapsedSeconds % DEMO_HIGH_BPM_PATTERN_LENGTH]" in dataset_source and
    "TEST_EVENT_BPM_PATTERN[second % TEST_EVENT_BPM_PATTERN_LENGTH]" in dataset_source
)
R["firmware_lcd_waits_for_finger_then_shows_zero_without_contact"] = (
    '"HR: 000 BPM"' in firmware_source and "PLACE FINGER" in firmware_source
)
hr_valid_start = firmware_source.find("static bool heartRateValid(uint32_t now)")
hr_valid_end = firmware_source.find("static bool pulseReadingFresh", hr_valid_start)
hr_valid_body = firmware_source[hr_valid_start:hr_valid_end]
R["firmware_hr_validity_requires_finger_contact"] = (
    hr_valid_start >= 0 and hr_valid_end > hr_valid_start and
    "simulatedBpmAvailable(pulseQuality.fingerPresent)" in hr_valid_body
)
R["firmware_pulse_loss_clears_stale_rate"] = (
    "if (signalLost)" in firmware_source and
    "clearPulseReadingOnSignalLoss(signalLost, latestPulseBpm, lastPulseBeatMs)" in firmware_source and
    "latestBpm = 0;" in pulse_quality_header and "lastBeatMs = 0;" in pulse_quality_header
)
R["firmware_contact_estimate_has_settling_status"] = (
    'Serial.print("CHECKING_SIGNAL");' in firmware_source and
    "finger_status" in firmware_source and "ppgContactCandidate" in firmware_source
)
R["firmware_wifi_is_optional_and_retried"] = (
    'static constexpr char WIFI_SSID[] = "";' in firmware_source and
    "WiFi.begin(WIFI_SSID, WIFI_PASSWORD)" in firmware_source and
    "WIFI_RETRY_MS" in firmware_source and "wifi_ok" in firmware_source
)
R["firmware_has_finger_contact_gate_and_buzzer"] = (
    "simulatedBpmAvailable(" in firmware_source and
    "pulseQuality.fingerPresent" in firmware_source and
    "SIMULATION_SWITCH_PIN" not in firmware_source and
    "tone(BUZZER_PIN, BUZZER_FREQUENCY_HZ);" in firmware_source and
    'hrValid ? "SIMULATED" : "NO_FINGER"' in firmware_source
)
R["firmware_reads_fake_scenario_and_never_live_bpm"] = (
    '#include "demo_hr_dataset.h"' in firmware_source and
    "demoHrSampleAt(" in firmware_source and
    "pulseSensor.getBeatsPerMinute()" not in firmware_source
)
R["firmware_routes_synthetic_hr_abnormal_alerts"] = (
    "stepSimulatedHrAlert(" in firmware_source and
    'emitSimulatedAction("CAREGIVER_MESSAGE_REQUEST")' in firmware_source and
    'emitSimulatedAction("CAREGIVER_CALL_REQUEST")' not in firmware_source and
    '"SIMULATED_HR_ALERT_STARTED"' in firmware_source and
    '"SIMULATED_HR_ALERT_CALMED"' in firmware_source and
    "serviceSimulationEscalation(now)" in firmware_source
)

compiler = shutil.which("g++")
if compiler:
    with tempfile.TemporaryDirectory(prefix="pulseguard-sim-") as sim_dir:
        sim_exe = os.path.join(sim_dir, "pulse_signal_quality_sim.exe")
        compile_result = subprocess.run(
            [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I",
             os.path.dirname(os.path.abspath(__file__)),
             os.path.join(os.path.dirname(os.path.abspath(__file__)), "pulse_signal_quality_sim.cpp"),
             "-o", sim_exe], capture_output=True, text=True)
        if compile_result.returncode == 0:
            sim_result = subprocess.run([sim_exe], capture_output=True, text=True)
            try:
                R["firmware_pulse_quality_simulation"] = json.loads(sim_result.stdout.strip().splitlines()[-1])
                R["firmware_pulse_quality_simulation"]["returncode"] = sim_result.returncode
                if sim_result.stderr:
                    R["firmware_pulse_quality_simulation"]["stderr"] = sim_result.stderr
            except (IndexError, json.JSONDecodeError):
                R["firmware_pulse_quality_simulation"] = {
                    "passed": 0, "total": 18, "failed": 18,
                    "output": sim_result.stdout + sim_result.stderr,
                    "returncode": sim_result.returncode}
        else:
            R["firmware_pulse_quality_simulation"] = {
                "passed": 0, "total": 18, "failed": 18,
                "compile_error": compile_result.stdout + compile_result.stderr,
                "returncode": compile_result.returncode}
else:
    R["firmware_pulse_quality_simulation"] = {
        "passed": 0, "total": 18, "failed": 18,
        "compile_error": "g++ is required to run the shared firmware pulse-logic simulation"}

st, w = mk(); sent = []
w._notification_pool = mock.Mock(); w._notification_pool.submit = lambda f, *a: sent.append(a)
for l in [act(5000, 1, "CAREGIVER_MESSAGE_REQUEST"), act(5100, 1, "CAREGIVER_MESSAGE_REQUEST"),
          act(100, 1, "CAREGIVER_MESSAGE_REQUEST")]: w._handle_line(l)
R["dedup_submits_expect_2"] = len(sent)

st, w = mk(); w._handle_line(act(1, 1, "CAREGIVER_MESSAGE_REQUEST"))
for i in range(1100): w._handle_line(tel(i + 10))
ev = st.events_after(0, 2000)
R["action_survives_telemetry_flood"] = any(e.get("event_type") == "action" for e in ev["events"])
R["truncation"] = (ev["truncated"], ev["important_events_truncated"])
R["cursor_ahead"] = st.events_after(99999, 10)["cursor_ahead"]

st, w = mk()
for l in ["garbage", "[1]", '{"type":"telemetry","hr":NaN}', '{"type":"x"}',
          '{"type":"telemetry","hr":300,"pulse_ok":true,"finger":true,"imu_ok":true,"motion":-1}', tel(1, hr=True)]:
    w._handle_line(l)
R["malformed_parse_errors_expect_3"] = st._parse_errors
R["bool_hr_becomes_null"] = st._latest_telemetry["hr"] is None

st, w = mk()
st.set_connection(True, "COMX")
offline_bpm = json.loads(tel(1, hr=None, bpm=72, imu_ok=False,
                            hr_status="IMU_OFFLINE_UNVERIFIED", motion=None, peak=None))
st.add_telemetry(offline_bpm)
offline_snapshot = st.snapshot()
R["imu_offline_bpm_is_visible_but_unverified"] = (
    offline_snapshot["hr"] is None and offline_snapshot["bpm"] == 72 and
    offline_snapshot["hr_status"] == "IMU_OFFLINE_UNVERIFIED"
)
unsafe_hr = json.loads(tel(2, hr=72, bpm=72, imu_ok=False,
                           hr_status="VALID", motion=None, peak=None))
st.add_telemetry(unsafe_hr)
R["bridge_rejects_clean_hr_without_imu"] = st.snapshot()["hr"] is None
moving_hr = json.loads(tel(3, hr=100, bpm=100, motion_active=True,
                           hr_status="MOTION_ARTIFACT"))
st.add_telemetry(moving_hr)
R["bridge_hides_motion_affected_bpm"] = (
    st.snapshot()["hr"] is None and st.snapshot()["bpm"] is None
)
held_bpm = json.loads(tel(4, hr=None, bpm=72, pulse_ok=False,
                          bpm_display_status="HOLD_LAST", bpm_display_age_ms=4200,
                          hr_status="NO_RECENT_BEAT"))
st.add_telemetry(held_bpm)
R["bridge_preserves_labeled_last_good_bpm"] = (
    st.snapshot()["hr"] is None and st.snapshot()["bpm"] == 72 and
    st.snapshot().get("bpm_display_status") == "HOLD_LAST"
)
held_moving_bpm = json.loads(tel(5, hr=None, bpm=72, pulse_ok=False,
                                 bpm_display_status="HOLD_LAST", motion_active=True,
                                 hr_status="MOTION_ARTIFACT"))
st.add_telemetry(held_moving_bpm)
R["bridge_rejects_held_bpm_during_motion"] = st.snapshot()["bpm"] is None
simulated_hr = json.loads(tel(
    6, hr=152, bpm=152, hr_source="SIMULATED", source="LIVE",
    simulation_active=True, pulse_ok=False,
    finger=True, motion_active=True, hr_status="SIMULATED",
    bpm_display_status="SIMULATED", bpm_display_age_ms=0))
st.add_telemetry(simulated_hr)
R["bridge_preserves_simulated_hr_even_during_motion"] = (
    st.snapshot()["hr"] == 152 and st.snapshot()["bpm"] == 152 and
    st.snapshot()["hr_source"] == "SIMULATED" and st.snapshot()["source"] == "LIVE"
)
st, w = mk()
st.set_connection(True, "COMX")
simulated_without_finger = json.loads(tel(
    61, hr=152, bpm=152, hr_source="SIMULATED", simulation_active=True,
    pulse_ok=False, finger=False, motion_active=True, hr_status="SIMULATED",
    bpm_display_status="SIMULATED"))
st.add_telemetry(simulated_without_finger)
R["bridge_rejects_simulated_hr_without_finger_contact"] = (
    st.snapshot()["hr"] is None and st.snapshot()["bpm"] is None
)
sim_sensor_offline = json.loads(tel(
    7, hr=None, bpm=0, hr_source="UNAVAILABLE", simulation_active=False,
    pulse_ok=False, finger=False,
    hr_status="NO_FINGER", bpm_display_status="NO_FINGER"))
st.add_telemetry(sim_sensor_offline)
R["bridge_preserves_zero_for_simulated_sensor_disconnect"] = (
    st.snapshot()["hr"] is None and st.snapshot()["bpm"] == 0 and
    st.snapshot()["bpm_display_status"] == "NO_FINGER"
)

st, w = mk()
w._feed_serial_chunk(b"x" * (B.MAX_SERIAL_LINE_BYTES + 1))
R["oversized_serial_line_counted"] = st._parse_errors == 1
R["oversized_serial_line_discarded"] = w._discarding_oversized_serial_line
w._feed_serial_chunk(b"discarded-tail\n")
w._feed_serial_chunk((tel(2) + "\n").encode())
R["valid_line_after_oversize"] = st._latest_telemetry is not None and st._latest_telemetry["ts_ms"] == 2

st, w = mk(stale=0.2); st.set_connection(True, "COMX"); st.add_telemetry(json.loads(tel(1)))
a = st.snapshot()["freshness"]; time.sleep(0.3); b = st.snapshot()
st.set_connection(False, "COMX", "x"); c = st.snapshot()
R["freshness_LIVE_STALE_OFFLINE"] = (a, b["freshness"], b["hr"], b["bpm"], c["freshness"], c["hr"], c["bpm"])

devs = [FakeSerial([tel(1), "bad", act(2, 7, "CAREGIVER_MESSAGE_REQUEST")], block=0.2), FakeSerial([tel(1)], block=0.2)]
orig = devs[0].readline; fail = {"on": False}
def rl(*a):
    if not devs[0].lines: fail["on"] = True
    if fail["on"]: raise OSError("unplug")
    return orig()
devs[0].readline = rl; opens = []
def Serial(port, baud, timeout=1):
    opens.append(port)
    if len(opens) == 2: raise OSError("port busy")
    return devs[0] if len(opens) == 1 else devs[1]
fake = types.ModuleType("serial"); fake.Serial = Serial
B.SERIAL_RETRY_SECONDS = 0.2
st, w = mk()
with mock.patch.dict(sys.modules, {"serial": fake}):
    w.start(); time.sleep(1.5); R["ack_after_reconnect"] = w.write_command("ACK"); w.stop(); w.join(3)
R["open_fail_events"] = [e.get("detail") for e in st._history if e["event_type"] == "connection_error"]
R["connection_events"] = [e["status"] for e in st._history if e["event_type"] == "connection"]

st, w = mk(); srv = B.BridgeHTTPServer(("127.0.0.1", 0), st, w, False); port = srv.server_address[1]
server_thread = threading.Thread(target=srv.serve_forever, daemon=True); server_thread.start()
def post(path, body, h=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=3); hh = {"Content-Type": "application/json"}; hh.update(h or {})
    c.request("POST", path, body=body, headers=hh); r = c.getresponse(); r.read()
    if path != "/nope": c.close()
    return r.status, c
ACK = '{"command":"ACK"}'
R["ack_offline_503"] = post("/api/v1/commands", ACK)[0]
w._serial = FakeSerial()
R["ack_ok_202"] = post("/api/v1/commands", ACK)[0]
SIM_EVENT = '{"command":"SIM_EVENT"}'
R["sim_event_ok_202"] = post("/api/v1/commands", SIM_EVENT)[0]
R["text_plain_415"] = post("/api/v1/commands", ACK, {"Content-Type": "text/plain"})[0]
R["origin_403"] = post("/api/v1/commands", ACK, {"Origin": "http://evil"})[0]
R["bad_host_403"] = post("/api/v1/commands", ACK, {"Host": "evil.example"})[0]
R["other_command_400"] = post("/api/v1/commands", '{"command":"MSG_SENT"}')[0]
R["oversize_400"] = post("/api/v1/commands", '{"command":"ACK","x":"' + "a" * 5000 + '"}')[0]
R["nan_400"] = post("/api/v1/commands", '{"command":NaN}')[0]
R["ack_and_sim_event_writes_expect_2"] = len(w._serial.written)
s, c = post("/nope", ACK); c.request("GET", "/healthz"); health_response = c.getresponse(); health_response.read()
R["keepalive_after_error"] = (s, health_response.status); c.close()
c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
for q in ["after=x", "limit=abc", "after=-5&limit=0", "limit=999999"]:
    c.request("GET", "/api/v1/events?" + q); r = c.getresponse(); r.read(); R["events?" + q] = r.status
srv.shutdown(); srv.server_close(); server_thread.join(2); c.close()

st, w = mk(); w._serial = FakeSerial(block=1.0)
def reader():
    while not w.stop_event.is_set():
        with w._serial_lock: d = w._serial
        d.readline()
threading.Thread(target=reader, daemon=True).start(); time.sleep(0.1)
t0 = time.time(); w.write_command("ACK"); R["ack_latency_s_during_blocking_read"] = round(time.time() - t0, 3); w.stop_event.set()

checks = {
    "SMS accepted": R["sms_ok"][0:3] == ("REQUEST_ACCEPTED", "EXOTEL_SMS", "MSG_SENT") and R["sms_ok"][3][0].endswith("Sms/send.json"),
    "simulated caregiver SMS is explicitly identified as synthetic": R["simulated_message"][0] == "REQUEST_ACCEPTED" and b"SIMULATED+PROTOTYPE+TEST+ONLY" in R["simulated_message"][4][0].data,
    "4xx falls back to Telegram": R["sms_4xx_fallback"][0:3] == ("REQUEST_ACCEPTED", "TELEGRAM", "MSG_SENT") and R["sms_4xx_fallback"][3][-1] == "telegram",
    "timeout, 5xx and non-JSON do not fallback": all(R[k][0] == "FAILED" and len(R[k][3]) == 1 for k in ("sms_timeout_nofallback", "sms_5xx", "sms_nonjson")),
    "voice accepted": R["call_ok"][0:3] == ("REQUEST_ACCEPTED", "EXOTEL_VOICE", "CALL_SENT") and R["call_ok"][3][0].endswith("Calls/connect.json"),
    "simulated caregiver call is tagged as a demo test": R["simulated_call"][0] == "REQUEST_ACCEPTED" and b"SIMULATED+DEMO+TEST" in R["simulated_call"][4][0].data,
    "sensor fault sends a distinct caregiver text": R["sensor_fault_message"][0:3] == ("REQUEST_ACCEPTED", "EXOTEL_SMS", "MSG_SENT") and R["sensor_fault_message"][3][0].endswith("Sms/send.json") and b"MPU6050" in R["sensor_fault_message"][4][0].data and b"unusual+repeated+movement" not in R["sensor_fault_message"][4][0].data,
    "sensor fault fallback preserves the fault message": R["sensor_fault_fallback_message"][0:3] == ("REQUEST_ACCEPTED", "TELEGRAM", "MSG_SENT") and len(R["sensor_fault_fallback_message"][4]) == 2 and b"MPU6050" in R["sensor_fault_fallback_message"][4][1].data and b"unusual repeated movement" not in R["sensor_fault_fallback_message"][4][1].data,
    "sensor fault action dispatch is deduplicated": R["sensor_fault_bridge_dispatch_deduplicated"],
    "sensor fault router exception reports a message failure": R["sensor_fault_exception_reports_message_failure"],
    "disabled sensor fault message reports offline": R["disabled_sensor_fault_outcome"] == "MSG_OFFLINE",
    "notifications disabled and missing credentials handled": R["disabled"] == "DISABLED" and R["not_configured"] == "NOT_CONFIGURED",
    "notification setup failures reach LCD": R["disabled_message_outcome"] == "MSG_OFFLINE" and R["not_configured_message_outcome"] == "MSG_OFFLINE" and R["not_configured_call_outcome"] == "CALL_OFFLINE" and R["offline_commands_accepted"] == (True, True),
    "MPU availability is independent from simulated HR": R["movement_disconnection_does_not_change_simulated_bpm"],
    "MPU samples are checked before motion processing": R["firmware_checks_full_accel_register_read"],
    "MPU uses raw Wire initialization and address fallback": R["firmware_raw_wire_mpu_init_supports_both_addresses"],
    "clean BPM history reset stays non-recursive": R["firmware_bpm_history_reset_is_not_recursive"],
    "MPU loss reports offline status without bypassing the ACK flow": R["firmware_imu_fault_reports_loss_without_bypassing_acknowledgement"],
    "pulse initialization and live signal are reported separately": R["firmware_pulse_health_has_live_and_init_fields"],
    "event workflow state remains visible during IMU loss": R["firmware_workflow_state_survives_imu_loss"],
    "late ACK cannot suppress an overdue caregiver message": R["firmware_ack_deadline_checked_before_ack_clear"],
    "late simulated ACK cannot suppress an overdue message": R["firmware_simulated_ack_deadline_checked_before_ack_clear"],
    "sim alert starts six-second beep and ACK countdown on synchronized event": R["firmware_sim_alert_beeps_and_starts_six_second_ack_at_detection"],
    "sim alert escalates at six-second no-ACK deadline": R["firmware_sends_message_at_sim_ack_deadline"],
    "LCD keeps sim ACK countdown visible after finger removal": R["firmware_lcd_keeps_ack_countdown_visible_without_finger"],
    "dashboard event state includes sim alert and ACK": R["firmware_exposes_current_simulated_event_state"],
    "LCD reports caregiver message and call results": R["firmware_lcd_reports_message_and_call_delivery_results"],
    "second simulated event is explicitly started after first calm": R["firmware_second_sim_event_requires_explicit_command_after_first_calms"],
    "repeat event sends caregiver SMS after synchronized abnormal HR and movement": R["firmware_repeat_event_routes_to_caregiver_sms"],
    "movement alone cannot request a caregiver call": R["firmware_movement_alone_does_not_send_caregiver_call"],
    "patient acknowledgement stops buzzer": R["firmware_patient_ack_stops_buzzer"],
    "repeat event window is three minutes": R["firmware_repeat_window_is_three_minutes"],
    "finger contact starts variable simulated BPM above 180": R["firmware_initial_finger_data_varies_above_180"],
    "LCD waits for finger and shows zero without contact": R["firmware_lcd_waits_for_finger_then_shows_zero_without_contact"],
    "simulated BPM requires finger contact": R["firmware_hr_validity_requires_finger_contact"],
    "lost finger signal clears stale BPM": R["firmware_pulse_loss_clears_stale_rate"],
    "finger estimate exposes its settling state": R["firmware_contact_estimate_has_settling_status"],
    "Wi-Fi stays optional and retries after loss": R["firmware_wifi_is_optional_and_retried"],
    "finger contact gate and buzzer are wired in firmware": R["firmware_has_finger_contact_gate_and_buzzer"],
    "firmware uses deterministic fake HR scenario, not real BPM": R["firmware_reads_fake_scenario_and_never_live_bpm"],
    "simulated abnormal HR starts caregiver alert flow": R["firmware_routes_synthetic_hr_abnormal_alerts"],
    "shared firmware pulse logic simulation": (
        R["firmware_pulse_quality_simulation"].get("returncode") == 0 and
        R["firmware_pulse_quality_simulation"].get("passed") == R["firmware_pulse_quality_simulation"].get("total")
    ),
    "dedup resets on clock reset": R["dedup_submits_expect_2"] == 2,
    "important action survives telemetry flood": R["action_survives_telemetry_flood"] is True and R["truncation"] == (True, False),
    "future cursor reported": R["cursor_ahead"] is True,
    "malformed records counted and bool heart rate nulled": R["malformed_parse_errors_expect_3"] == 3 and R["bool_hr_becomes_null"] is True,
    "BPM display and clean HR validation respect sensor state": R["imu_offline_bpm_is_visible_but_unverified"] and R["bridge_rejects_clean_hr_without_imu"] and R["bridge_hides_motion_affected_bpm"],
    "bridge keeps hold BPM separate from current HR": R["bridge_preserves_labeled_last_good_bpm"] and R["bridge_rejects_held_bpm_during_motion"],
    "bridge carries simulated rate with explicit provenance": R["bridge_preserves_simulated_hr_even_during_motion"],
    "bridge rejects simulated rate without finger contact": R["bridge_rejects_simulated_hr_without_finger_contact"],
    "bridge shows zero when simulated sensor is disconnected": R["bridge_preserves_zero_for_simulated_sensor_disconnect"],
    "oversized serial frame discarded and recovery succeeds": R["oversized_serial_line_counted"] and R["oversized_serial_line_discarded"] and R["valid_line_after_oversize"],
    "freshness and offline readings": R["freshness_LIVE_STALE_OFFLINE"] == ("LIVE", "STALE", None, None, "OFFLINE", None, None),
    "serial reconnect emits errors and accepts ACK": R["ack_after_reconnect"] is True and R["open_fail_events"] == ["Serial open failed (OSError)."] and R["connection_events"] == ["CONNECTED", "DISCONNECTED", "CONNECTED", "DISCONNECTED"],
    "HTTP ACK and SIM_EVENT commands are accepted and invalid commands are rejected": (R["ack_offline_503"], R["ack_ok_202"], R["sim_event_ok_202"], R["text_plain_415"], R["origin_403"], R["bad_host_403"], R["other_command_400"], R["oversize_400"], R["nan_400"], R["ack_and_sim_event_writes_expect_2"]) == (503, 202, 202, 415, 403, 403, 400, 400, 400, 2),
    "rejected request closes cleanly": R["keepalive_after_error"] == (404, 200),
    "event query validation and clamping": [R["events?" + q] for q in ("after=x", "limit=abc", "after=-5&limit=0", "limit=999999")] == [400, 400, 200, 200],
    "ACK write is not blocked by a serial read": R["ack_latency_s_during_blocking_read"] < 0.5,
}
failed = [name for name, passed in checks.items() if not passed]
print(json.dumps({"passed": len(checks) - len(failed), "total": len(checks), "failed": failed, "results": R}, indent=1, default=str))
if failed:
    raise SystemExit(1)
