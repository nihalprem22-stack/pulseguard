#include <stdio.h>
#include "pulse_signal_quality.h"
#include "demo_hr_dataset.h"

static int tests = 0;
static int failures = 0;

static void expect(const char *name, bool condition) {
  ++tests;
  if (!condition) {
    ++failures;
    printf("FAIL %s\n", name);
  }
}

int main() {
  PulseSignalState state;
  bool candidate = updatePulseSignalQuality(state, 500, 540, 50);
  expect("one good frame stays in contact-check state", candidate && !state.fingerPresent);
  candidate = updatePulseSignalQuality(state, 500, 540, 50);
  expect("two consecutive good frames confirm signal", candidate && state.fingerPresent);
  expect("adaptive threshold moves toward pulse envelope", state.threshold == 543);
  lockPulseThresholdAfterStableBeat(state);
  const uint16_t lockedThreshold = state.threshold;
  updatePulseSignalQuality(state, 520, 580, 50);
  expect("threshold stops being rewritten after beat lock", state.threshold == lockedThreshold);
  rearmPulseThresholdAfterSignalLoss(state);
  expect("automatic tuning rearms after contact loss", !state.thresholdLocked);

  candidate = updatePulseSignalQuality(state, 510, 513, 50);
  expect("one quiet frame tolerates a brief contact dropout", !candidate && state.fingerPresent);
  candidate = updatePulseSignalQuality(state, 510, 513, 50);
  expect("two quiet frames confirm finger removal", !candidate && !state.fingerPresent);

  PulseSignalState saturated;
  updatePulseSignalQuality(saturated, 0, 200, 50);
  updatePulseSignalQuality(saturated, 0, 200, 50);
  expect("clipped ADC input is not treated as contact", !saturated.fingerPresent);

  PulseSignalState noisy;
  updatePulseSignalQuality(noisy, 300, 600, 50);
  updatePulseSignalQuality(noisy, 300, 600, 50);
  expect("large motion-like envelope does not retune threshold", noisy.threshold == 550);

  PulseSignalState highRange;
  for (int i = 0; i < 40; ++i)
    updatePulseSignalQuality(highRange, 930, 970, 50);
  expect("automatic threshold stays within supported range", highRange.threshold <= 950);

  PulseSignalState lowRange;
  for (int i = 0; i < 40; ++i)
    updatePulseSignalQuality(lowRange, 10, 50, 50);
  expect("automatic threshold lower bound is enforced", lowRange.threshold >= 100);

  PulseSignalState manual;
  manual.automaticThreshold = false;
  manual.threshold = 600;
  updatePulseSignalQuality(manual, 500, 540, 50);
  updatePulseSignalQuality(manual, 500, 540, 50);
  expect("manual threshold is preserved", manual.threshold == 600);

  expect("fresh pulse requires sensor readiness and signal", pulseReadingFresh(true, true, 72, 5000, 7000));
  expect("pulse is unavailable without signal estimate", !pulseReadingFresh(true, false, 72, 5000, 7000));
  expect("stale pulse is unavailable", !pulseReadingFresh(true, true, 72, 1000, 5001));
  expect("invalid BPM is unavailable", !pulseReadingFresh(true, true, 239, 5000, 5001));
  expect("pulse freshness handles millis wrap", pulseReadingFresh(true, true, 72, 0xFFFFFFF0u, 0x20u));

  expect("clean BPM waits for two beats", !cleanHeartRateValid(true, true, true, false, 72, 1, 5000, 7000));
  expect("clean BPM waits for three samples before median is stable", !cleanHeartRateValid(true, true, true, false, 72, 2, 5000, 7000));
  expect("clean BPM requires still motion and ready IMU", cleanHeartRateValid(true, true, true, false, 72, 3, 5000, 7000));
  expect("movement invalidates clean BPM", !cleanHeartRateValid(true, true, true, true, 72, 2, 5000, 7000));
  expect("missing IMU invalidates clean BPM", !cleanHeartRateValid(true, false, true, false, 72, 2, 5000, 7000));
  expect("stable last BPM may be held briefly for display", cleanBpmCanBeHeld(72, 3, true, false, 5000, 9000, 8000));
  expect("held BPM expires after display grace period", !cleanBpmCanBeHeld(72, 3, true, false, 5000, 14001, 8000));
  expect("held BPM is hidden after signal loss", !cleanBpmCanBeHeld(72, 3, false, false, 5000, 9000, 8000));
  expect("held BPM is hidden during movement", !cleanBpmCanBeHeld(72, 3, true, true, 5000, 9000, 8000));
  expect("held BPM is hidden when IMU verification is unavailable", !cleanBpmCanBeHeld(72, 3, false, false, 5000, 9000, 8000));

  PulseRateFilter rateFilter;
  expect("first plausible pulse estimate is accepted", acceptPulseEstimate(rateFilter, 72, 833));
  expect("single abrupt high BPM spike is rejected", !acceptPulseEstimate(rateFilter, 200, 300));
  expect("repeated similar spike remains provisional", !acceptPulseEstimate(rateFilter, 202, 297));
  expect("persistent new rate can be accepted after confirmation", acceptPulseEstimate(rateFilter, 198, 303));
  expect("out-of-range IBI is rejected", !acceptPulseEstimate(rateFilter, 90, 200));
  expect("out-of-range BPM is rejected", !acceptPulseEstimate(rateFilter, 240, 250));

  int bpm = 77;
  uint32_t beatMs = 9000;
  clearPulseReadingOnSignalLoss(false, bpm, beatMs);
  expect("contact still present preserves current BPM", bpm == 77 && beatMs == 9000);
  clearPulseReadingOnSignalLoss(true, bpm, beatMs);
  expect("lost signal clears stale BPM and timestamp", bpm == 0 && beatMs == 0);

  expect("finger-contact demo starts immediately with very high BPM",
         demoHrSampleAt(0).bpm > SIMULATED_HIGH_BPM && demoHrSampleAt(0).abnormal);
  expect("initial simulated high BPM stays variable near the end of three minutes",
         demoHrSampleAt(179).bpm > SIMULATED_HIGH_BPM &&
             demoHrSampleAt(178).bpm != demoHrSampleAt(179).bpm);
  bool demoHighValuesValid = true;
  for (uint32_t second = 0; second < DEMO_HR_HIGH_SECONDS; ++second)
    demoHighValuesValid = demoHighValuesValid && demoHrSampleAt(second).bpm > 180;
  expect("every initial simulated high BPM remains above 180", demoHighValuesValid);
  expect("initial demo transitions to recovery after three minutes",
         demoHrSampleAt(DEMO_HR_HIGH_SECONDS).bpm == 86);
  expect("demo dataset does not invent a second abnormal episode",
         !demoHrSampleAt(DEMO_HR_HIGH_SECONDS + 1).abnormal);
  expect("demo dataset returns to baseline after its recovery interval",
         !demoHrSampleAt(DEMO_HR_HIGH_SECONDS + 5).abnormal &&
             demoHrSampleAt(DEMO_HR_HIGH_SECONDS + 5).bpm == 76);
  expect("explicit test event provides a sustained abnormal sample",
         simulatedTestEventSample(0).bpm > 180 &&
             simulatedTestEventSample(0).bpm != simulatedTestEventSample(1000).bpm);
  bool testHighValuesValid = true;
  for (uint32_t second = 0; second < SIM_TEST_EVENT_HIGH_MS / 1000; ++second)
    testHighValuesValid = testHighValuesValid &&
                          simulatedTestEventSample(second * 1000).bpm > 180;
  expect("every second simulated high BPM remains above 180", testHighValuesValid);
  expect("second sequence remains variable after its former 20-second cutoff",
         simulatedTestEventSample(25000).bpm > 180 &&
             simulatedTestEventSample(25000).bpm != simulatedTestEventSample(26000).bpm);
  expect("second sequence sustains high BPM through 179 seconds",
         simulatedTestEventSample(179000).bpm > 180);
  expect("explicit test event returns to recovery after its high phase",
         simulatedTestEventSample(SIM_TEST_EVENT_HIGH_MS).bpm == 86);
  expect("button press begun before six-second deadline stays eligible after debounce",
         simulatedAckPressWithinWindow(1000, 6990, 6000));
  expect("button press begun at the deadline cannot suppress escalation",
         !simulatedAckPressWithinWindow(1000, 7000, 6000));
  expect("button deadline comparison survives millis wraparound",
         simulatedAckPressWithinWindow(0xFFFFFF00UL, 0x00001500UL, 6000));
  PulseSignalState simulatedContact;
  bool contactCandidate = updatePulseSignalQuality(simulatedContact, 500, 540, 50);
  expect("first finger sample does not start simulation", contactCandidate && !simulatedBpmAvailable(simulatedContact.fingerPresent));
  updatePulseSignalQuality(simulatedContact, 500, 540, 50);
  expect("confirmed finger contact enables simulated bpm", simulatedBpmAvailable(simulatedContact.fingerPresent));
  updatePulseSignalQuality(simulatedContact, 510, 513, 50);
  expect("one missing contact window tolerates short dropout", simulatedBpmAvailable(simulatedContact.fingerPresent));
  updatePulseSignalQuality(simulatedContact, 510, 513, 50);
  expect("confirmed finger removal disables simulated bpm", !simulatedBpmAvailable(simulatedContact.fingerPresent));

  SimulatedHrAlertState alert;
  alert.eventActive = true;
  alert.abnormalWindows = 4;
  alert.abnormalMotionWindows = 2;
  alert.recoveryWindows = 1;
  alert.repeatCallRequested = true;
  acknowledgeSimulatedEvent(alert, 9000);
  expect("patient ACK resets event and starts a fresh three-minute cooldown",
         !alert.eventActive && alert.abnormalWindows == 0 &&
             alert.abnormalMotionWindows == 0 && alert.recoveryWindows == 0 &&
             alert.haveLastCalm && alert.lastCalmMs == 9000 &&
             !alert.repeatCallRequested &&
             !simulatedRepeatCooldownElapsed(alert, 9000,
                                             3UL * 60UL * 1000UL));

  SimulatedHrAlertState initialAlert;
  for (uint32_t t = 0; t < 5000; t += 1000)
    expect("high BPM alone does not trigger without movement",
           !stepSimulatedHrAlert(initialAlert, 180, false, t).started);
  expect("first synchronized movement window is not enough",
         !stepSimulatedHrAlert(initialAlert, 180, true, 5000).started);
  SimulatedHrAlertTransition firstAlert = stepSimulatedHrAlert(initialAlert, 180, true, 6000);
  expect("high BPM plus two movement windows starts first alert",
         firstAlert.started && !firstAlert.callRequested);
  stepSimulatedHrAlert(initialAlert, 85, false, 7000);
  stepSimulatedHrAlert(initialAlert, 85, false, 8000);
  expect("alert clears only after recovery confirmation",
         stepSimulatedHrAlert(initialAlert, 85, false, 9000).calmed);
  for (uint32_t t = 10000; t < 14000; t += 1000)
    expect("early repeat waits through high-rate confirmation",
           !stepSimulatedHrAlert(initialAlert, 190, false, t).started);
  expect("early repeat waits for synchronized motion",
         !stepSimulatedHrAlert(initialAlert, 190, true, 14000).started);
  SimulatedHrAlertTransition earlyRepeat = stepSimulatedHrAlert(initialAlert, 190, true, 15000);
  expect("repeat event before cooldown does not request a call",
         earlyRepeat.started && !earlyRepeat.callRequested);

  expect("sim alert acknowledgement stays open before six seconds",
         !simulatedAckExpired(true, 1000, 6999, 6000));
  expect("sim alert acknowledgement expires at six seconds",
         simulatedAckExpired(true, 1000, 7000, 6000));
  expect("no-ack escalation sends nothing before six seconds",
         simulatedEscalationAtDeadline(true, 1000, 6999, 6000, false) ==
             SimulatedEscalationAction::NONE);
  expect("first event selects a message at six seconds",
         simulatedEscalationAtDeadline(true, 1000, 7000, 6000, false) ==
             SimulatedEscalationAction::MESSAGE);
  expect("confirmed repeat with motion selects a call at six seconds",
         simulatedEscalationAtDeadline(true, 1000, 7000, 6000, true) ==
             SimulatedEscalationAction::CALL);
  expect("button acknowledgement cancels pending escalation",
         simulatedEscalationAtDeadline(false, 1000, 9000, 6000, true) ==
             SimulatedEscalationAction::NONE);
  expect("acknowledged sim alert does not expire",
         !simulatedAckExpired(false, 1000, 9000, 6000));
  const uint32_t wrapStart = 0xFFFFFF00UL;
  expect("sim ack timeout remains correct across millis wrap",
         simulatedAckExpired(true, wrapStart,
                             static_cast<uint32_t>(wrapStart + 6000UL), 6000));

  SimulatedHrAlertState repeatAtBoundary;
  repeatAtBoundary.haveLastCalm = true;
  repeatAtBoundary.lastCalmMs = 10000;
  repeatAtBoundary.abnormalWindows = 4;
  repeatAtBoundary.abnormalMotionWindows = 1;
  SimulatedHrAlertTransition exactRepeat = stepSimulatedHrAlert(
      repeatAtBoundary, 175, true, 190000, 3UL * 60UL * 1000UL);
  expect("repeat alert after three-minute cooldown requests call",
         exactRepeat.started && exactRepeat.callRequested);
  expect("repeat-call opportunity is not consumed before notification is sent",
         !repeatAtBoundary.repeatCallRequested);
  markSimulatedRepeatCallRequested(repeatAtBoundary);
  expect("repeat-call opportunity is consumed after call request",
         repeatAtBoundary.repeatCallRequested);
  SimulatedHrAlertState beforeCooldown;
  beforeCooldown.haveLastCalm = true;
  beforeCooldown.lastCalmMs = 10000;
  beforeCooldown.abnormalWindows = 4;
  beforeCooldown.abnormalMotionWindows = 1;
  SimulatedHrAlertTransition earlyRepeatAtBoundary = stepSimulatedHrAlert(
      beforeCooldown, 175, true, 189999, 3UL * 60UL * 1000UL);
  expect("repeat alert before cooldown expiry does not request a call",
         earlyRepeatAtBoundary.started && !earlyRepeatAtBoundary.callRequested);
  expect("repeat cooldown expires exactly at three minutes",
         simulatedRepeatCooldownElapsed(beforeCooldown, 190000,
                                        3UL * 60UL * 1000UL));

  SimulatedHrAlertState lowAlert;
  for (uint32_t t = 0; t < 4000; t += 1000)
    expect("low-rate alert waits through confirmation window",
           !stepSimulatedHrAlert(lowAlert, 45, true, t).started);
  expect("sustained simulated low rate starts an alert",
         stepSimulatedHrAlert(lowAlert, 45, true, 4000).started);

  printf("{\"passed\":%d,\"total\":%d,\"failed\":%d}\n", tests - failures, tests, failures);
  return failures == 0 ? 0 : 1;
}
