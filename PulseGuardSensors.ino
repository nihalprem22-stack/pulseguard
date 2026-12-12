/*
  PulseGuard sensor + LCD + patient acknowledgement prototype

  Board assumption: classic ESP32 DevKit V1 / DevKitC (ESP32-WROOM-32).
  Sensors: HW-827 pulse sensor + MPU6050.
  Display: 16x2 LCD with PCF8574 I2C backpack.

  This sketch reports sensor telemetry and caregiver-action requests over USB
  serial. Optional Wi-Fi station mode reports network connectivity; USB serial
  remains the telemetry and caregiver-action transport. A laptop bridge must deliver real notifications and reply with
  MSG_SENT / MSG_FAILED / CALL_SENT / CALL_FAILED / MSG_OFFLINE / CALL_OFFLINE.
  MPU6050_LOST / MPU6050_RECOVERED actions report IMU disconnect/reconnect.
  Send DEMO_FAST or DEMO_5M to switch visibly reported timer modes. Keep provider
  credentials on the laptop, not in this sketch. No real message or phone call is
  sent here.
  The bridge can also send ACK to acknowledge from the dashboard; the physical
  GPIO27 button sends the same patient acknowledgement action.

  Suggested libraries (Arduino Library Manager):
    - PulseSensor Playground
    - hd44780 by Bill Perry
*/

#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <ctype.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include <PulseSensorPlayground.h>
#include <hd44780.h>
#include <hd44780ioClass/hd44780_I2Cexp.h>
#include "pulse_signal_quality.h"
#include "demo_hr_dataset.h"

struct MpuSample {
  float ax, ay, az;       // m/s^2
  float gx, gy, gz;       // rad/s
  float temperatureC;
};

// Classic ESP32 DevKit V1 / DevKitC pin map.
static constexpr uint8_t PULSE_PIN = 34;  // ADC1 input-only pin
static constexpr uint8_t MPU6050_ADDRESS_LOW = 0x68;
static constexpr uint8_t MPU6050_ADDRESS_HIGH = 0x69;
static constexpr uint8_t MPU6050_ACCEL_XOUT_H = 0x3B;
static constexpr uint8_t MPU6050_PWR_MGMT_1 = 0x6B;
static constexpr float MPU6050_ACCEL_LSB_PER_G = 4096.0f; // ±8 g
static constexpr float MPU6050_GYRO_LSB_PER_DPS = 65.5f; // ±500 degrees/s
static constexpr float DEGREES_TO_RADIANS = 0.01745329252f;
// Alternate I2C pins: rewire both the MPU6050 and LCD backpack to this shared bus.
static constexpr uint8_t I2C_SDA_PIN = 18;
static constexpr uint8_t I2C_SCL_PIN = 19;
static constexpr uint8_t BUZZER_PIN = 25; // Passive speaker through transistor driver
static constexpr uint16_t BUZZER_FREQUENCY_HZ = 2200;
static constexpr uint8_t ACK_BUTTON_PIN = 27; // button from GPIO27 to GND

// Optional Wi-Fi status connection. Enter the demo network credentials here;
// leave both empty to keep Wi-Fi disabled. Never commit real credentials.
static constexpr char WIFI_SSID[] = "";
static constexpr char WIFI_PASSWORD[] = "";

// Sensor / demo settings. Tune the motion values with the actual mount.
static constexpr uint16_t PULSE_THRESHOLD_DEFAULT = 550;
static constexpr uint16_t PULSE_THRESHOLD_MIN = 100;
static constexpr uint16_t PULSE_THRESHOLD_MAX = 950;
static constexpr float GRAVITY_MPS2 = 9.80665f;
static constexpr float ACTIVE_MOTION_G = 0.25f;
static constexpr float STILL_MOTION_G = 0.08f;
static constexpr uint8_t ACTIVE_WINDOWS_TO_TRIGGER = 3; // 3 consecutive 1s windows
static constexpr uint8_t STILL_WINDOWS_TO_END = 2;      // 2 consecutive 1s windows

// User-requested prototype timing.
static constexpr uint32_t SENSOR_SAMPLE_MS = 20;       // MPU6050 sample at ~50 Hz
static constexpr uint32_t MPU_RETRY_MS = 1000;
static constexpr uint32_t REPORT_INTERVAL_MS = 1000;   // one JSON telemetry row / second
static constexpr uint32_t HR_STALE_MS = 3000;          // stale BPM becomes null
static constexpr uint32_t HR_DISPLAY_HOLD_MS = 8000;   // labeled last-good value only
static constexpr uint32_t BPM_SMOOTH_RESET_MS = 5000;  // restart smoothing after a long gap
static constexpr uint32_t PPG_DIAGNOSTIC_SAMPLE_MS = 20;
static constexpr uint32_t WIFI_RETRY_MS = 10000;
static constexpr uint32_t STANDARD_REPEAT_EVENT_WINDOW_MS = 3UL * 60UL * 1000UL;
static constexpr uint32_t SIM_TEST_EVENT_DURATION_MS = SIM_TEST_EVENT_HIGH_MS + 5000UL;
static constexpr uint32_t BUTTON_DEBOUNCE_MS = 40;
static constexpr uint32_t SIM_ALERT_BEEP_MS = 6000;
static constexpr uint32_t SIM_ALERT_ACK_WINDOW_MS = 6000;
static constexpr uint32_t NOTICE_MS = 4000;
static constexpr uint32_t LCD_STATUS_PAGE_MS = 2500;
PulseSignalState pulseQuality;
PulseRateFilter pulseRateFilter;
bool ppgContactCandidate = false;
bool pulseEstimateRejected = false;
int simulatedBpm = 0;
DemoHrPhase simulatedHrPhase = DemoHrPhase::BASELINE;
SimulatedHrAlertState simulatedHrAlertState;
bool simulationAvailable = false;
uint32_t simulationStartedAtMs = 0;
uint32_t lastSimulationStepMs = 0;
bool simulationAckPending = false;
bool simulationMessageRequested = false;
bool simulationCallRequested = false;
bool simulationCallPending = false;
bool simulationEventAcknowledged = false;
bool simulationAckForcedNormal = false;
bool simulationInitialEventPlayed = false;
bool simulationTestEventActive = false;
uint32_t simulationTestEventStartedAtMs = 0;
uint32_t simulationAckStartedAtMs = 0;
bool simulatedActionContext = false;
bool ackButtonCandidate = false;
uint32_t ackButtonPressedAtMs = 0;
bool showAckCooldownOnLcd = false;
uint32_t lastPatientAckAtMs = 0;

PulseSensorPlayground pulseSensor;
hd44780_I2Cexp lcd; // auto-detect common PCF8574 address/backpack pin mapping
uint8_t mpuAddress = MPU6050_ADDRESS_LOW;

bool mpuReady = false;
bool pulseReady = false;
bool lcdReady = false;

// High-pass acceleration state and per-second motion summary.
bool gravityInitialized = false;
float gravityX = 0.0f, gravityY = 0.0f, gravityZ = 0.0f;
float motionSumG = 0.0f;
float motionPeakG = 0.0f;
uint16_t motionSamples = 0;
float motionWindowAvgG = 0.0f;
float motionWindowPeakG = 0.0f;
float latestDynamicG = 0.0f;
float latestAccelXMps2 = 0.0f;
float latestAccelYMps2 = 0.0f;
float latestAccelZMps2 = 0.0f;
float latestGyroXRadS = 0.0f;
float latestGyroYRadS = 0.0f;
float latestGyroZRadS = 0.0f;
float latestMpuTemperatureC = 0.0f;

// Clean BPM feeds safety logic; the most recent sensor BPM can also be shown
// as unverified when the IMU is offline.
int latestCleanBpm = 0;
uint32_t lastCleanBeatMs = 0;
int lastStableBpm = 0;
uint32_t lastStableBpmBeatMs = 0;
int latestPulseBpm = 0;
uint32_t lastPulseBeatMs = 0;
int cleanBpmHistory[3] = {0, 0, 0};
uint8_t cleanBpmHistoryCount = 0;
uint8_t cleanBpmHistoryNext = 0;
int latestRawPpg = 0;
int latestPulseAmplitude = 0;
int latestInterBeatMs = 0;
int ppgWindowMin = 1023;
int ppgWindowMax = 0;
uint16_t ppgWindowSamples = 0;
uint32_t lastPpgDiagnosticSampleMs = 0;

// Motion-event state. This is a generic movement-pattern demo rule, not seizure
// classification or diagnosis.
bool movementEventActive = false;
uint8_t activeWindows = 0;
uint8_t stillWindows = 0;
uint32_t eventId = 0;

bool buzzerOn = false;
uint32_t buzzerOffAtMs = 0;

char hostLine[64];
uint8_t hostLineLength = 0;
bool hostLineOverflow = false;

bool lastRawButtonState = HIGH;
bool stableButtonState = HIGH;
uint32_t buttonDebounceAtMs = 0;

char lcdNotice[17] = "";
char caregiverStatus[17] = "";
uint32_t lcdNoticeUntilMs = 0;
uint32_t lastLcdUpdateMs = 0;
uint32_t lastLcdPageMs = 0;
uint8_t lcdPageIndex = 0;
uint32_t lastReportMs = 0;
uint32_t lastMotionSampleMs = 0;
uint32_t lastMpuRetryMs = 0;
bool wifiConfigured = false;
bool wifiWasConnected = false;
uint32_t lastWifiAttemptMs = 0;

static uint32_t elapsedMs(uint32_t now, uint32_t then) {
  return static_cast<uint32_t>(now - then); // safe across millis() wrap
}

static void emitAction(const char *action);
static void startBeep(uint32_t now, uint32_t durationMs);

static void setLcdNotice(const char *text, uint32_t durationMs = NOTICE_MS) {
  strncpy(lcdNotice, text, sizeof(lcdNotice) - 1);
  lcdNotice[sizeof(lcdNotice) - 1] = '\0';
  lcdNoticeUntilMs = millis() + durationMs;
}

static void printLcdLine(uint8_t row, const char *text) {
  if (!lcdReady) return;
  lcd.setCursor(0, row);
  uint8_t i = 0;
  while (i < 16 && text[i] != '\0') {
    lcd.print(text[i++]);
  }
  while (i++ < 16) lcd.print(' ');
}

static bool movementArtifactNow() {
  return movementEventActive || latestDynamicG >= ACTIVE_MOTION_G ||
         motionWindowAvgG >= ACTIVE_MOTION_G;
}

static bool heartRateValid(uint32_t now) {
  (void)now;
  return simulatedBpmAvailable(pulseQuality.fingerPresent);
}

static bool pulseReadingFresh(uint32_t now) {
  return pulseReadingFresh(pulseReady, pulseQuality.fingerPresent,
                           latestPulseBpm, lastPulseBeatMs, now, HR_STALE_MS);
}

static void clearCleanBpmHistory() {
  cleanBpmHistory[0] = cleanBpmHistory[1] = cleanBpmHistory[2] = 0;
  cleanBpmHistoryCount = 0;
  cleanBpmHistoryNext = 0;
  latestCleanBpm = 0;
  lastCleanBeatMs = 0;
}

static int addCleanBpmSample(int bpm) {
  cleanBpmHistory[cleanBpmHistoryNext] = bpm;
  cleanBpmHistoryNext = static_cast<uint8_t>((cleanBpmHistoryNext + 1) % 3);
  if (cleanBpmHistoryCount < 3) ++cleanBpmHistoryCount;
  if (cleanBpmHistoryCount == 1) return cleanBpmHistory[0];
  if (cleanBpmHistoryCount == 2)
    return (cleanBpmHistory[0] + cleanBpmHistory[1]) / 2;

  const int a = cleanBpmHistory[0];
  const int b = cleanBpmHistory[1];
  const int c = cleanBpmHistory[2];
  return max(min(a, b), min(max(a, b), c)); // median of the latest 3 beats
}

static void resetPpgDiagnostics() {
  ppgWindowMin = 1023;
  ppgWindowMax = 0;
  ppgWindowSamples = 0;
}

static void updatePulseQualityWindow() {
  const bool wasPresent = pulseQuality.fingerPresent;
  const uint16_t previousThreshold = pulseQuality.threshold;
  ppgContactCandidate = updatePulseSignalQuality(
      pulseQuality, ppgWindowMin, ppgWindowMax, ppgWindowSamples);
  const bool signalLost = wasPresent && !pulseQuality.fingerPresent;
  if (signalLost) {
    clearCleanBpmHistory();
    clearPulseReadingOnSignalLoss(signalLost, latestPulseBpm, lastPulseBeatMs);
    pulseRateFilter = PulseRateFilter();
    lastStableBpm = 0;
    lastStableBpmBeatMs = 0;
    rearmPulseThresholdAfterSignalLoss(pulseQuality);
  }
  if (pulseQuality.threshold != previousThreshold)
    pulseSensor.setThreshold(pulseQuality.threshold);
}

static void serviceWifi(uint32_t now) {
  if (!wifiConfigured) return;

  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected != wifiWasConnected) {
    wifiWasConnected = connected;
    emitAction(connected ? "WIFI_CONNECTED" : "WIFI_DISCONNECTED");
    setLcdNotice(connected ? "WIFI CONNECTED" : "WIFI DISCONNECTED");
  }
  if (!connected && elapsedMs(now, lastWifiAttemptMs) >= WIFI_RETRY_MS) {
    lastWifiAttemptMs = now;
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }
}

static const char *eventStateName() {
  if (simulatedHrAlertState.eventActive && !simulationEventAcknowledged) return "SIM_HR_ALERT";
  if (simulatedHrAlertState.eventActive && simulationEventAcknowledged) return "SIM_HR_ACKED";
  if (simulationAckPending) return "SIM_ACK_PENDING";
  if (simulationMessageRequested || simulationCallRequested) return "SIM_ESCALATED";
  if (movementEventActive) return "MOVING";
  if (simulatedRepeatCooldownElapsed(simulatedHrAlertState, millis(),
                                     STANDARD_REPEAT_EVENT_WINDOW_MS)) return "CALL_READY";
  if (simulatedHrAlertState.haveLastCalm) return "CALL_COOLDOWN";
  if (!mpuReady) return "SENSOR_FAULT";
  return "IDLE";
}

static void emitAction(const char *action) {
  Serial.print("{\"type\":\"action\",\"ts_ms\":");
  Serial.print(millis());
  Serial.print(",\"event_id\":");
  Serial.print(eventId);
  Serial.print(",\"action\":\"");
  Serial.print(action);
  Serial.print("\",\"simulated\":");
  Serial.print(simulatedActionContext ? "true" : "false");
  Serial.println("}");
}

static void emitSimulatedAction(const char *action) {
  simulatedActionContext = true;
  emitAction(action);
  simulatedActionContext = false;
}

static void requestSimulationRepeatMessage() {
  if (simulationCallRequested) return;
  simulationCallRequested = true;
  simulationCallPending = false;
  markSimulatedRepeatCallRequested(simulatedHrAlertState);
  emitSimulatedAction("CAREGIVER_MESSAGE_REQUEST");
  strncpy(caregiverStatus, "MSG REQUESTED", sizeof(caregiverStatus) - 1);
  caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
  setLcdNotice("MSG REQUESTED");
}

static void serviceSimulatedHeartRate(uint32_t now) {
  const bool available = simulatedBpmAvailable(pulseQuality.fingerPresent);
  if (!available) {
    simulatedBpm = 0;
    simulatedHrPhase = DemoHrPhase::BASELINE;
    if (simulationAvailable) {
      emitSimulatedAction("SIMULATION_INPUT_LOST");
    }
    simulationAvailable = false;
    return;
  }

  if (!simulationAvailable) {
    simulationAvailable = true;
    simulationStartedAtMs = now;
    lastSimulationStepMs = now - REPORT_INTERVAL_MS;
    emitSimulatedAction("SIMULATION_INPUT_READY");
  }

  const uint32_t elapsedSeconds = elapsedMs(now, simulationStartedAtMs) / 1000;
  DemoHrSample sample;
  if (simulationTestEventActive) {
    const uint32_t testEventAge = elapsedMs(now, simulationTestEventStartedAtMs);
    sample = simulatedTestEventSample(testEventAge);
    if (testEventAge >= SIM_TEST_EVENT_DURATION_MS) simulationTestEventActive = false;
  } else if (simulationAckForcedNormal) {
    sample = {76, DemoHrPhase::BASELINE, false};
  } else {
    sample = demoHrSampleAt(elapsedSeconds);
  }
  simulatedBpm = sample.bpm;
  simulatedHrPhase = sample.phase;
  if (elapsedMs(now, lastSimulationStepMs) < REPORT_INTERVAL_MS) return;
  lastSimulationStepMs = now;

  const SimulatedHrAlertTransition transition = stepSimulatedHrAlert(
      simulatedHrAlertState, simulatedBpm, movementArtifactNow(), now,
      STANDARD_REPEAT_EVENT_WINDOW_MS);
  if (transition.started) {
    if (!simulationTestEventActive) simulationInitialEventPlayed = true;
    ++eventId;
    caregiverStatus[0] = '\0';
    simulationMessageRequested = false;
    simulationCallRequested = false;
    simulationCallPending = transition.callRequested;
    simulationEventAcknowledged = false;
    simulationAckForcedNormal = false;
    simulationAckPending = true;
    simulationAckStartedAtMs = now;
    emitSimulatedAction("SIMULATED_HR_ALERT_STARTED");
    startBeep(now, SIM_ALERT_BEEP_MS);
    setLcdNotice("SIM HR ALERT", 1000);
  }
  if (transition.calmed) {
    emitSimulatedAction("SIMULATED_HR_ALERT_CALMED");
    setLcdNotice("HR EVENT CALMED", 1500);
  }
}

static void startMovementEvent(uint32_t now) {
  movementEventActive = true;
  activeWindows = 0;
  stillWindows = 0;
  ++eventId;
  emitAction("MOVEMENT_EVENT_STARTED");
  setLcdNotice("MOTION ACTIVE", 2500);
  (void)now;
}

static void endMovementEvent(uint32_t now) {
  movementEventActive = false;
  emitAction("MOVEMENT_EVENT_CALMED");
  setLcdNotice("MOTION CALMED", 1500);
  (void)now;
}

static void evaluateMotionWindow(uint32_t now) {
  if (!mpuReady) return;

  if (motionWindowAvgG >= ACTIVE_MOTION_G) {
    if (activeWindows < 255) ++activeWindows;
    stillWindows = 0;
  } else if (motionWindowAvgG < STILL_MOTION_G) {
    activeWindows = 0;
    if (stillWindows < 255) ++stillWindows;
  } else {
    activeWindows = 0;
    stillWindows = 0;
  }

  if (!movementEventActive && activeWindows >= ACTIVE_WINDOWS_TO_TRIGGER) {
    startMovementEvent(now);
  } else if (movementEventActive && stillWindows >= STILL_WINDOWS_TO_END) {
    endMovementEvent(now);
  }
}

static void startBeep(uint32_t now, uint32_t durationMs) {
  tone(BUZZER_PIN, BUZZER_FREQUENCY_HZ);
  buzzerOn = true;
  buzzerOffAtMs = now + durationMs;
}

static void serviceBuzzer(uint32_t now) {
  if (buzzerOn && static_cast<int32_t>(now - buzzerOffAtMs) >= 0) {
    noTone(BUZZER_PIN);
    buzzerOn = false;
  }
}

static void serviceSimulationEscalation(uint32_t now) {
  if (simulationMessageRequested || simulationCallRequested) return;
  // Let a press that began before the deadline finish debouncing before escalation.
  if (simulationAckPending && ackButtonCandidate &&
      simulatedAckPressWithinWindow(simulationAckStartedAtMs, ackButtonPressedAtMs,
                                    SIM_ALERT_ACK_WINDOW_MS)) return;
  const SimulatedEscalationAction action = simulatedEscalationAtDeadline(
      simulationAckPending, simulationAckStartedAtMs, now,
      SIM_ALERT_ACK_WINDOW_MS, simulationCallPending);
  if (action == SimulatedEscalationAction::NONE) return;
  simulationAckPending = false;
  if (action == SimulatedEscalationAction::CALL) {
    requestSimulationRepeatMessage();
  } else {
    simulationMessageRequested = true;
    emitSimulatedAction("CAREGIVER_MESSAGE_REQUEST");
    strncpy(caregiverStatus, "MSG REQUESTED", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("MSG REQUESTED");
  }
}

static void acknowledgeByPatient(uint32_t now, uint32_t pressedAtMs) {
  if (simulationAckPending &&
      !simulatedAckPressWithinWindow(simulationAckStartedAtMs, pressedAtMs,
                                     SIM_ALERT_ACK_WINDOW_MS)) {
    serviceSimulationEscalation(now);
  }
  if (!simulationAckPending && !simulationMessageRequested &&
      !simulationCallRequested) return;

  if (simulationAckPending) {
    simulationAckPending = false;
  }
  simulationCallPending = false;
  simulationEventAcknowledged = true;
  simulationAckForcedNormal = true;
  simulationTestEventActive = false;
  simulatedBpm = 76;
  simulatedHrPhase = DemoHrPhase::BASELINE;
  acknowledgeSimulatedEvent(simulatedHrAlertState, now);

  noTone(BUZZER_PIN);
  buzzerOn = false;
  showAckCooldownOnLcd = true;
  lastPatientAckAtMs = now;
  if (!simulationMessageRequested && !simulationCallRequested)
    caregiverStatus[0] = '\0';
  lcdNotice[0] = '\0';
  lcdNoticeUntilMs = now;
  lcdPageIndex = 0;
  emitSimulatedAction("PATIENT_ACK");
}

static void pollAckButton(uint32_t now) {
  const bool raw = digitalRead(ACK_BUTTON_PIN);
  if (raw != lastRawButtonState) {
    lastRawButtonState = raw;
    buttonDebounceAtMs = now;
    if (raw == LOW) {
      ackButtonCandidate = true;
      ackButtonPressedAtMs = now;
    } else {
      ackButtonCandidate = false;
    }
  }
  if (elapsedMs(now, buttonDebounceAtMs) >= BUTTON_DEBOUNCE_MS &&
      stableButtonState != lastRawButtonState) {
    stableButtonState = lastRawButtonState;
    if (stableButtonState == LOW) acknowledgeByPatient(now, ackButtonPressedAtMs);
  }
}

static void processHostCommand(char *command, uint32_t now) {
  while (*command == ' ' || *command == '\t') ++command;
  size_t length = strlen(command);
  while (length > 0 && (command[length - 1] == ' ' || command[length - 1] == '\t')) {
    command[--length] = '\0';
  }
  for (size_t i = 0; i < length; ++i) {
    command[i] = static_cast<char>(toupper(static_cast<unsigned char>(command[i])));
  }

  if (strncmp(command, "PULSE_THRESHOLD ", 16) == 0) {
    char *valueStart = command + 16;
    char *valueEnd = nullptr;
    const long requested = strtol(valueStart, &valueEnd, 10);
    if (valueEnd != valueStart && *valueEnd == '\0' &&
        requested >= PULSE_THRESHOLD_MIN && requested <= PULSE_THRESHOLD_MAX) {
      pulseQuality.threshold = static_cast<uint16_t>(requested);
      pulseQuality.automaticThreshold = false;
      pulseQuality.manualThreshold = true;
      pulseQuality.thresholdLocked = true;
      pulseSensor.setThreshold(pulseQuality.threshold);
      emitAction("PULSE_THRESHOLD_UPDATED");
      setLcdNotice("THRESHOLD SET");
    } else {
      emitAction("PULSE_THRESHOLD_REJECTED");
      setLcdNotice("BAD THRESHOLD");
    }
  } else if (strcmp(command, "PULSE_AUTO_THRESHOLD") == 0) {
    pulseQuality.automaticThreshold = true;
    pulseQuality.manualThreshold = false;
    pulseQuality.thresholdLocked = false;
    emitAction("PULSE_AUTO_THRESHOLD_ENABLED");
    setLcdNotice("PULSE AUTO SET");
  } else if (strcmp(command, "ACK") == 0) {
    acknowledgeByPatient(now, now);
  } else if (strcmp(command, "BEEP_TEST") == 0) {
    startBeep(now, 1000);
    emitAction("BUZZER_TEST_STARTED");
    setLcdNotice("SPEAKER TEST", 1000);
  } else if (strcmp(command, "SIM_EVENT") == 0) {
    if (!simulationAvailable || !pulseQuality.fingerPresent) {
      emitSimulatedAction("SIM_EVENT_REJECTED_NO_FINGER");
      setLcdNotice("PLACE FINGER");
    } else if (simulationAckPending || simulationTestEventActive ||
               simulatedHrAlertState.eventActive || !simulationInitialEventPlayed ||
               !simulatedHrAlertState.haveLastCalm) {
      emitSimulatedAction("SIM_EVENT_REJECTED_NOT_READY");
      setLcdNotice("EVENT NOT READY");
    } else if (!simulatedRepeatCooldownElapsed(simulatedHrAlertState, now,
                                               STANDARD_REPEAT_EVENT_WINDOW_MS)) {
      emitSimulatedAction("SIM_EVENT_REJECTED_COOLDOWN");
      setLcdNotice("WAIT 3 MIN");
    } else {
      simulationTestEventActive = true;
      simulationTestEventStartedAtMs = now;
      simulationAckForcedNormal = false;
      caregiverStatus[0] = '\0';
      setLcdNotice("TEST EVENT SET", 1500);
      emitSimulatedAction("SIM_TEST_EVENT_STARTED");
    }
  } else if (strcmp(command, "DEMO_FAST") == 0) {
    emitAction("DEMO_TIMERS_FIXED");
    setLcdNotice("ACK 6S / MSG 3M");
  } else if (strcmp(command, "DEMO_5M") == 0) {
    emitAction("DEMO_TIMERS_FIXED");
    setLcdNotice("ACK 6S / MSG 3M");
  } else if (strcmp(command, "MSG_SENT") == 0) {
    strncpy(caregiverStatus, "MSG SENT", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("MSG SENT");
  } else if (strcmp(command, "MSG_FAILED") == 0) {
    strncpy(caregiverStatus, "MSG FAILED", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("MSG FAILED");
  } else if (strcmp(command, "CALL_SENT") == 0) {
    strncpy(caregiverStatus, "CALL SENT", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("CALL SENT");
  } else if (strcmp(command, "CALL_FAILED") == 0) {
    strncpy(caregiverStatus, "CALL FAILED", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("CALL FAILED");
  } else if (strcmp(command, "MSG_OFFLINE") == 0) {
    strncpy(caregiverStatus, "MSG OFFLINE", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("MSG OFFLINE");
  } else if (strcmp(command, "CALL_OFFLINE") == 0) {
    strncpy(caregiverStatus, "CALL OFFLINE", sizeof(caregiverStatus) - 1);
    caregiverStatus[sizeof(caregiverStatus) - 1] = '\0';
    setLcdNotice("CALL OFFLINE");
  }
}

static void readHostCommands(uint32_t now) {
  while (Serial.available() > 0) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\n') {
      if (!hostLineOverflow) {
        hostLine[hostLineLength] = '\0';
        processHostCommand(hostLine, now);
      }
      hostLineLength = 0;
      hostLineOverflow = false;
    } else if (c != '\r' && !hostLineOverflow) {
      if (hostLineLength < sizeof(hostLine) - 1) {
        hostLine[hostLineLength++] = c;
      } else {
        hostLineOverflow = true;
      }
    }
  }
}

static bool writeMpuRegister(uint8_t address, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

static bool readMpuRegister(uint8_t address, uint8_t reg, uint8_t &value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(address, static_cast<uint8_t>(1), true) != 1 ||
      Wire.available() < 1) {
    while (Wire.available() > 0) Wire.read();
    return false;
  }
  value = static_cast<uint8_t>(Wire.read());
  return true;
}

static bool initializeMpuAtAddress(uint8_t address) {
  Wire.beginTransmission(address);
  if (Wire.endTransmission() != 0) return false;
  if (!writeMpuRegister(address, 0x6B, 0x00)) return false; // wake from sleep
  delay(100);

  // DLPF_CFG=4 (~20 Hz), gyro ±500 deg/s, accelerometer ±8 g.
  if (!writeMpuRegister(address, 0x1A, 0x04) ||
      !writeMpuRegister(address, 0x1B, 0x08) ||
      !writeMpuRegister(address, 0x1C, 0x10)) {
    return false;
  }
  uint8_t powerMode = 0xFF;
  uint8_t gyroRange = 0xFF;
  uint8_t accelRange = 0xFF;
  return readMpuRegister(address, 0x6B, powerMode) && powerMode == 0x00 &&
         readMpuRegister(address, 0x1B, gyroRange) && gyroRange == 0x08 &&
         readMpuRegister(address, 0x1C, accelRange) && accelRange == 0x10;
}

static bool initializeMpu() {
  if (initializeMpuAtAddress(MPU6050_ADDRESS_LOW)) {
    mpuAddress = MPU6050_ADDRESS_LOW;
    return true;
  }
  if (initializeMpuAtAddress(MPU6050_ADDRESS_HIGH)) {
    mpuAddress = MPU6050_ADDRESS_HIGH;
    return true;
  }
  return false;
}

static void resetMotionFilter() {
  gravityInitialized = false;
  motionSumG = 0.0f;
  motionPeakG = 0.0f;
  motionSamples = 0;
  motionWindowAvgG = 0.0f;
  motionWindowPeakG = 0.0f;
  latestDynamicG = 0.0f;
  latestAccelXMps2 = latestAccelYMps2 = latestAccelZMps2 = 0.0f;
  latestGyroXRadS = latestGyroYRadS = latestGyroZRadS = 0.0f;
  latestMpuTemperatureC = 0.0f;
  activeWindows = 0;
  stillWindows = 0;
}

static int16_t decodeSigned16(const uint8_t *data, uint8_t index) {
  const uint16_t bits = (static_cast<uint16_t>(data[index]) << 8) | data[index + 1];
  return static_cast<int16_t>(bits);
}

static bool readMpuSample(MpuSample &sample) {
  // Read accelerometer, temperature, and gyroscope in one 14-byte burst.
  Wire.beginTransmission(mpuAddress);
  Wire.write(MPU6050_ACCEL_XOUT_H);
  if (Wire.endTransmission(false) != 0) return false;

  const size_t received = Wire.requestFrom(mpuAddress, static_cast<uint8_t>(14), true);
  if (received != 14 || Wire.available() < 14) {
    while (Wire.available() > 0) Wire.read();
    return false;
  }
  uint8_t data[14];
  for (uint8_t i = 0; i < sizeof(data); ++i) data[i] = static_cast<uint8_t>(Wire.read());

  const int16_t rawAx = decodeSigned16(data, 0);
  const int16_t rawAy = decodeSigned16(data, 2);
  const int16_t rawAz = decodeSigned16(data, 4);
  const int16_t rawTemp = decodeSigned16(data, 6);
  const int16_t rawGx = decodeSigned16(data, 8);
  const int16_t rawGy = decodeSigned16(data, 10);
  const int16_t rawGz = decodeSigned16(data, 12);

  sample.ax = static_cast<float>(rawAx) * GRAVITY_MPS2 / MPU6050_ACCEL_LSB_PER_G;
  sample.ay = static_cast<float>(rawAy) * GRAVITY_MPS2 / MPU6050_ACCEL_LSB_PER_G;
  sample.az = static_cast<float>(rawAz) * GRAVITY_MPS2 / MPU6050_ACCEL_LSB_PER_G;
  sample.temperatureC = static_cast<float>(rawTemp) / 340.0f + 36.53f;
  sample.gx = (static_cast<float>(rawGx) / MPU6050_GYRO_LSB_PER_DPS) * DEGREES_TO_RADIANS;
  sample.gy = (static_cast<float>(rawGy) / MPU6050_GYRO_LSB_PER_DPS) * DEGREES_TO_RADIANS;
  sample.gz = (static_cast<float>(rawGz) / MPU6050_GYRO_LSB_PER_DPS) * DEGREES_TO_RADIANS;

  if (!isfinite(sample.ax) || !isfinite(sample.ay) || !isfinite(sample.az) ||
      !isfinite(sample.gx) || !isfinite(sample.gy) || !isfinite(sample.gz) ||
      !isfinite(sample.temperatureC) ||
      fabsf(sample.ax) > 8.1f * GRAVITY_MPS2 ||
      fabsf(sample.ay) > 8.1f * GRAVITY_MPS2 ||
      fabsf(sample.az) > 8.1f * GRAVITY_MPS2 ||
      fabsf(sample.gx) > 8.8f || fabsf(sample.gy) > 8.8f || fabsf(sample.gz) > 8.8f ||
      sample.temperatureC < -40.0f || sample.temperatureC > 85.0f) {
    return false;
  }
  const float magnitudeG =
      sqrtf(sample.ax * sample.ax + sample.ay * sample.ay + sample.az * sample.az) /
      GRAVITY_MPS2;
  return isfinite(magnitudeG) && magnitudeG >= 0.10f && magnitudeG <= 14.0f;
}

static void markMpuLost(uint32_t now) {
  if (!mpuReady) return;
  mpuReady = false;
  lastMpuRetryMs = now;
  resetMotionFilter();
  emitAction("MPU6050_LOST");
  if (movementEventActive) emitAction("CAREGIVER_SENSOR_FAULT_REQUEST");
  setLcdNotice("MPU OFFLINE");

  // Keep the movement event open: missing IMU samples cannot prove it calmed.
  // A one-shot caregiver request reports lost monitoring during active movement.
}

static void updateAccelerometer(uint32_t now) {
  if (elapsedMs(now, lastMotionSampleMs) < SENSOR_SAMPLE_MS) return;
  lastMotionSampleMs = now;

  if (!mpuReady) {
    if (elapsedMs(now, lastMpuRetryMs) < MPU_RETRY_MS) return;
    lastMpuRetryMs = now;
    if (initializeMpu()) {
      mpuReady = true;
      resetMotionFilter();
      emitAction("MPU6050_RECOVERED");
      setLcdNotice("IMU RECOVERED");
    }
    return;
  }

  MpuSample sample;
  if (!readMpuSample(sample)) {
    markMpuLost(now);
    return;
  }
  const float ax = latestAccelXMps2 = sample.ax;
  const float ay = latestAccelYMps2 = sample.ay;
  const float az = latestAccelZMps2 = sample.az;
  latestGyroXRadS = sample.gx;
  latestGyroYRadS = sample.gy;
  latestGyroZRadS = sample.gz;
  latestMpuTemperatureC = sample.temperatureC;

  if (!gravityInitialized) {
    gravityX = ax;
    gravityY = ay;
    gravityZ = az;
    gravityInitialized = true;
    latestDynamicG = 0.0f;
  } else {
    // Low-pass gravity estimate; the remainder is a simple dynamic-motion proxy.
    constexpr float GRAVITY_ALPHA = 0.96f; // at 50 Hz
    gravityX = GRAVITY_ALPHA * gravityX + (1.0f - GRAVITY_ALPHA) * ax;
    gravityY = GRAVITY_ALPHA * gravityY + (1.0f - GRAVITY_ALPHA) * ay;
    gravityZ = GRAVITY_ALPHA * gravityZ + (1.0f - GRAVITY_ALPHA) * az;
    const float dx = ax - gravityX;
    const float dy = ay - gravityY;
    const float dz = az - gravityZ;
    latestDynamicG = sqrtf(dx * dx + dy * dy + dz * dz) / GRAVITY_MPS2;
  }

  motionSumG += latestDynamicG;
  ++motionSamples;
  if (latestDynamicG > motionPeakG) motionPeakG = latestDynamicG;
}

static void handlePulse(uint32_t now) {
  (void)now;
  // The HW-827 is retained as a physical connection/presence gate only. Its
  // unstable BPM output is intentionally excluded from displayed/alert values.
  if (!pulseReady) return;
  latestPulseAmplitude = pulseSensor.getPulseAmplitude();
  latestRawPpg = pulseSensor.getLatestSample();
  if (elapsedMs(now, lastPpgDiagnosticSampleMs) >= PPG_DIAGNOSTIC_SAMPLE_MS) {
    lastPpgDiagnosticSampleMs = now;
    if (latestRawPpg >= 0 && latestRawPpg <= 1023) {
      if (latestRawPpg < ppgWindowMin) ppgWindowMin = latestRawPpg;
      if (latestRawPpg > ppgWindowMax) ppgWindowMax = latestRawPpg;
      if (ppgWindowSamples < 65535) ++ppgWindowSamples;
    }
  }
}

static void emitTelemetry(uint32_t now, bool hrValid) {
  const bool bpmDisplayValid = hrValid;
  const char *bpmStatus = hrValid ? "SIMULATED" : "NO_FINGER";
  Serial.print("{\"type\":\"telemetry\",\"ts_ms\":");
  Serial.print(now);
  Serial.print(",\"event_id\":");
  Serial.print(eventId);
  Serial.print(",\"hr\":");
  if (hrValid) Serial.print(simulatedBpm);
  else Serial.print("null");
  Serial.print(",\"motion\":");
  if (mpuReady) Serial.print(motionWindowAvgG, 3);
  else Serial.print("null");
  Serial.print(",\"accel_x_mps2\":");
  if (mpuReady) Serial.print(latestAccelXMps2, 3);
  else Serial.print("null");
  Serial.print(",\"accel_y_mps2\":");
  if (mpuReady) Serial.print(latestAccelYMps2, 3);
  else Serial.print("null");
  Serial.print(",\"accel_z_mps2\":");
  if (mpuReady) Serial.print(latestAccelZMps2, 3);
  else Serial.print("null");
  Serial.print(",\"gyro_x_rad_s\":");
  if (mpuReady) Serial.print(latestGyroXRadS, 4);
  else Serial.print("null");
  Serial.print(",\"gyro_y_rad_s\":");
  if (mpuReady) Serial.print(latestGyroYRadS, 4);
  else Serial.print("null");
  Serial.print(",\"gyro_z_rad_s\":");
  if (mpuReady) Serial.print(latestGyroZRadS, 4);
  else Serial.print("null");
  Serial.print(",\"imu_temp_c\":");
  if (mpuReady) Serial.print(latestMpuTemperatureC, 2);
  else Serial.print("null");
  Serial.print(",\"peak\":");
  if (mpuReady) Serial.print(motionWindowPeakG, 3);
  else Serial.print("null");
  Serial.print(",\"finger\":");
  // This is a raw-signal contact estimate, not a dedicated touch measurement.
  Serial.print(pulseQuality.fingerPresent ? "true" : "false");
  Serial.print(",\"finger_status\":\"");
  if (pulseQuality.fingerPresent) Serial.print("SIGNAL_DETECTED");
  else if (ppgContactCandidate) Serial.print("CHECKING_SIGNAL");
  else Serial.print("NO_SIGNAL");
  Serial.print("\"");
  Serial.print(",\"pulse_ok\":");
  Serial.print("false");
  Serial.print(",\"pulse_init_ok\":");
  Serial.print(pulseReady ? "true" : "false");
  Serial.print(",\"imu_ok\":");
  Serial.print(mpuReady ? "true" : "false");
  Serial.print(",\"lcd_ok\":");
  Serial.print(lcdReady ? "true" : "false");
  Serial.print(",\"motion_active\":");
  if (mpuReady) {
    Serial.print((movementEventActive || movementArtifactNow()) ? "true" : "false");
  } else {
    Serial.print("null");
  }
  Serial.print(",\"timer_mode\":\"");
  Serial.print("FIXED_6S_ACK_3M_COOLDOWN");
  Serial.print("\",\"sim_ack_timeout_ms\":");
  Serial.print(SIM_ALERT_ACK_WINDOW_MS);
  Serial.print(",\"sim_repeat_window_ms\":");
  Serial.print(STANDARD_REPEAT_EVENT_WINDOW_MS);
  Serial.print(",\"sim_repeat_remaining_ms\":");
  if (simulatedHrAlertState.haveLastCalm &&
      !simulatedRepeatCooldownElapsed(simulatedHrAlertState, now,
                                      STANDARD_REPEAT_EVENT_WINDOW_MS)) {
    Serial.print(STANDARD_REPEAT_EVENT_WINDOW_MS -
                 elapsedMs(now, simulatedHrAlertState.lastCalmMs));
  } else {
    Serial.print(0);
  }
  Serial.print(",\"sim_ack_pending\":");
  Serial.print(simulationAckPending ? "true" : "false");
  Serial.print(",\"sim_ack_remaining_ms\":");
  if (simulationAckPending) {
    const uint32_t ackElapsed = elapsedMs(now, simulationAckStartedAtMs);
    Serial.print(ackElapsed >= SIM_ALERT_ACK_WINDOW_MS
                     ? 0
                     : SIM_ALERT_ACK_WINDOW_MS - ackElapsed);
  } else {
    Serial.print(0);
  }
  Serial.print(",\"hr_status\":\"");
  Serial.print(bpmStatus);
  Serial.print("\",\"ppg_raw\":");
  Serial.print(latestRawPpg);
  Serial.print(",\"pulse_amplitude\":");
  Serial.print(latestPulseAmplitude);
  Serial.print(",\"pulse_estimate_rejected\":");
  Serial.print(pulseEstimateRejected ? "true" : "false");
  Serial.print(",\"pulse_outlier_streak\":");
  Serial.print(pulseRateFilter.pendingCount);
  Serial.print(",\"ibi_ms\":");
  if (lastPulseBeatMs != 0 && elapsedMs(now, lastPulseBeatMs) <= HR_STALE_MS)
    Serial.print(latestInterBeatMs);
  else Serial.print("null");
  Serial.print(",\"beat_age_ms\":");
  if (lastPulseBeatMs != 0) Serial.print(elapsedMs(now, lastPulseBeatMs));
  else Serial.print("null");
  Serial.print(",\"ppg_min\":");
  if (ppgWindowSamples > 0) Serial.print(ppgWindowMin);
  else Serial.print("null");
  Serial.print(",\"ppg_max\":");
  if (ppgWindowSamples > 0) Serial.print(ppgWindowMax);
  else Serial.print("null");
  Serial.print(",\"ppg_span\":");
  if (ppgWindowSamples > 0) Serial.print(ppgWindowMax - ppgWindowMin);
  else Serial.print("null");
  Serial.print(",\"pulse_threshold\":");
  Serial.print(pulseQuality.threshold);
  Serial.print(",\"pulse_threshold_auto\":");
  Serial.print((pulseQuality.automaticThreshold && !pulseQuality.thresholdLocked)
                   ? "true" : "false");
  Serial.print(",\"pulse_threshold_locked\":");
  Serial.print(pulseQuality.thresholdLocked ? "true" : "false");
  Serial.print(",\"bpm_display_age_ms\":0");
  Serial.print(",\"wifi_ok\":");
  Serial.print((wifiConfigured && WiFi.status() == WL_CONNECTED) ? "true" : "false");
  Serial.print(",\"wifi_ip\":\"");
  if (wifiConfigured && WiFi.status() == WL_CONNECTED) Serial.print(WiFi.localIP());
  Serial.print("\"");
  Serial.print(",\"event_state\":\"");
  Serial.print(eventStateName());
  Serial.print("\",\"source\":\"LIVE\",\"hr_source\":\"");
  Serial.print(hrValid ? "SIMULATED" : "UNAVAILABLE");
  Serial.print("\",\"bpm\":");
  if (bpmDisplayValid) Serial.print(simulatedBpm);
  else Serial.print("0");
  Serial.print(",\"simulation_active\":");
  Serial.print(hrValid ? "true" : "false");
  Serial.print(",\"bpm_display_status\":\"");
  Serial.print(bpmStatus);
  Serial.print("\"");
  Serial.println("}");
}

static void updateLcd(uint32_t now, bool hrValid) {
  if (!lcdReady || elapsedMs(now, lastLcdUpdateMs) < 250) return;
  lastLcdUpdateMs = now;

  char line0[17];
  char line1[17];
  if (hrValid) snprintf(line0, sizeof(line0), "HR* %3d BPM", simulatedBpm);
  else snprintf(line0, sizeof(line0), "HR: 000 BPM");

  if (simulationAckPending) {
    const uint32_t elapsed = elapsedMs(now, simulationAckStartedAtMs);
    const uint32_t left = elapsed >= SIM_ALERT_ACK_WINDOW_MS
                              ? 0 : SIM_ALERT_ACK_WINDOW_MS - elapsed;
    snprintf(line1, sizeof(line1), "ACK MSG %02lus",
             static_cast<unsigned long>((left + 999) / 1000));
  } else if (showAckCooldownOnLcd &&
             elapsedMs(now, lastPatientAckAtMs) < 5000 &&
             simulatedHrAlertState.haveLastCalm &&
             !simulatedRepeatCooldownElapsed(simulatedHrAlertState, now,
                                             STANDARD_REPEAT_EVENT_WINDOW_MS)) {
    const uint32_t remaining = STANDARD_REPEAT_EVENT_WINDOW_MS -
        elapsedMs(now, simulatedHrAlertState.lastCalmMs);
    snprintf(line1, sizeof(line1), "MSG IN %02lu:%02lu",
             static_cast<unsigned long>((remaining / 1000) / 60),
             static_cast<unsigned long>((remaining / 1000) % 60));
  } else if (lcdNotice[0] && static_cast<int32_t>(lcdNoticeUntilMs - now) > 0) {
    snprintf(line1, sizeof(line1), "%s", lcdNotice);
  } else {
    if (showAckCooldownOnLcd && elapsedMs(now, lastPatientAckAtMs) >= 5000)
      showAckCooldownOnLcd = false;
    // The 16x2 LCD has one status row, so rotate through simultaneous statuses.
    char pages[10][17];
    uint8_t pageCount = 0;

    if (simulatedHrAlertState.eventActive && !simulationEventAcknowledged) {
      snprintf(pages[pageCount++], sizeof(pages[0]), "SIM HR ALERT");
    } else if (!pulseQuality.fingerPresent) {
      snprintf(pages[pageCount++], sizeof(pages[0]), "PLACE FINGER");
    } else if (hrValid) {
      snprintf(pages[pageCount++], sizeof(pages[0]), "SIM HR ACTIVE");
    }
    if (!mpuReady) snprintf(pages[pageCount++], sizeof(pages[0]), "MPU OFFLINE");
    if (mpuReady && (movementEventActive || movementArtifactNow()))
      snprintf(pages[pageCount++], sizeof(pages[0]), "MOTION ACTIVE");
    if (simulatedHrAlertState.haveLastCalm &&
        !simulatedRepeatCooldownElapsed(simulatedHrAlertState, now,
                                        STANDARD_REPEAT_EVENT_WINDOW_MS)) {
      const uint32_t remaining = STANDARD_REPEAT_EVENT_WINDOW_MS -
          elapsedMs(now, simulatedHrAlertState.lastCalmMs);
      snprintf(pages[pageCount++], sizeof(pages[0]), "MSG IN %02lu:%02lu",
               static_cast<unsigned long>((remaining / 1000) / 60),
               static_cast<unsigned long>((remaining / 1000) % 60));
    } else if (simulatedHrAlertState.haveLastCalm &&
               !simulatedHrAlertState.repeatCallRequested) {
      snprintf(pages[pageCount++], sizeof(pages[0]), "MSG READY");
    }
    if (caregiverStatus[0])
      snprintf(pages[pageCount++], sizeof(pages[0]), "%s", caregiverStatus);
    if (wifiConfigured)
      snprintf(pages[pageCount++], sizeof(pages[0]), "%s",
               WiFi.status() == WL_CONNECTED ? "WIFI CONNECTED" : "WIFI OFFLINE");
    if (pageCount == 0) {
      snprintf(pages[pageCount++], sizeof(pages[0]), "%s",
               hrValid ? "SIMULATED DATA" : "HR UNAVAILABLE");
    }

    if (elapsedMs(now, lastLcdPageMs) >= LCD_STATUS_PAGE_MS) {
      lastLcdPageMs = now;
      lcdPageIndex = static_cast<uint8_t>((lcdPageIndex + 1) % pageCount);
    } else if (lcdPageIndex >= pageCount) {
      lcdPageIndex = 0;
    }
    snprintf(line1, sizeof(line1), "%s", pages[lcdPageIndex]);
  }

  printLcdLine(0, line0);
  printLcdLine(1, line1);
}

void setup() {
  pinMode(BUZZER_PIN, OUTPUT);
  noTone(BUZZER_PIN);
  pinMode(ACK_BUTTON_PIN, INPUT_PULLUP);

  Serial.begin(115200);
  pulseQuality.threshold = PULSE_THRESHOLD_DEFAULT;
  wifiConfigured = WIFI_SSID[0] != '\0';
  if (wifiConfigured) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    lastWifiAttemptMs = millis();
  }
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setTimeOut(50);

  analogReadResolution(10); // PulseSensorPlayground's ESP32 example uses 10-bit ADC
  pulseSensor.analogInput(PULSE_PIN);
  pulseSensor.setThreshold(pulseQuality.threshold);
  pulseReady = pulseSensor.begin();

  mpuReady = initializeMpu();
  lastMpuRetryMs = millis();

  lcdReady = (lcd.begin(16, 2) == 0);
  if (lcdReady) {
    lcd.backlight();
    printLcdLine(0, "PulseGuard ready");
    printLcdLine(1, "Starting sensors");
  }

  // Do not print plain-text boot logs: every serial line is JSON for the bridge.
  emitAction(pulseReady ? "PULSE_SENSOR_READY" : "PULSE_SENSOR_UNAVAILABLE");
  emitAction(mpuReady ? "MPU6050_READY" : "MPU6050_UNAVAILABLE");
  emitAction(lcdReady ? "LCD1602_READY" : "LCD1602_UNAVAILABLE");
}

void loop() {
  const uint32_t now = millis();

  readHostCommands(now);
  pollAckButton(now);
  serviceWifi(now);
  updateAccelerometer(now);
  handlePulse(now);
  serviceBuzzer(now);

  if (elapsedMs(now, lastReportMs) >= REPORT_INTERVAL_MS) {
    lastReportMs = now;

    motionWindowAvgG = motionSamples ? motionSumG / motionSamples : 0.0f;
    motionWindowPeakG = motionPeakG;
    motionSumG = 0.0f;
    motionPeakG = 0.0f;
    motionSamples = 0;

    updatePulseQualityWindow();
    serviceSimulatedHeartRate(now);

    evaluateMotionWindow(now);
    const bool hrValid = heartRateValid(now);
    serviceSimulationEscalation(now);
    emitTelemetry(now, hrValid);
    resetPpgDiagnostics();
  }

  updateLcd(now, heartRateValid(now));
}
