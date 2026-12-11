#pragma once

#include <stdint.h>

// Fully synthetic, deterministic one-second scenarios for the demo only.
// They are not copied from patients or intended for clinical interpretation.
static constexpr uint8_t DEMO_HR_SCENARIO_SECONDS = 40;
static constexpr uint8_t SIM_HR_CONFIRM_WINDOWS = 5;
static constexpr uint8_t SIM_HR_RECOVERY_WINDOWS = 3;
static constexpr uint8_t DEMO_HR_HIGH_SECONDS = 30;
// Keep the second test episode high long enough for the ACK/message/call flow.
static constexpr uint32_t SIM_TEST_EVENT_HIGH_MS = 60000;
static constexpr int SIMULATED_HIGH_BPM = 180;
static constexpr uint16_t DEMO_HIGH_BPM_PATTERN[] = {
    184, 191, 187, 198, 193, 186, 196, 189, 201, 192,
    185, 197, 190, 203, 188, 195, 182, 199, 191, 205};
static constexpr uint8_t DEMO_HIGH_BPM_PATTERN_LENGTH =
    sizeof(DEMO_HIGH_BPM_PATTERN) / sizeof(DEMO_HIGH_BPM_PATTERN[0]);
static constexpr uint16_t TEST_EVENT_BPM_PATTERN[] = {
    186, 194, 188, 201, 192, 198, 184, 205, 190, 197};
static constexpr uint8_t TEST_EVENT_BPM_PATTERN_LENGTH =
    sizeof(TEST_EVENT_BPM_PATTERN) / sizeof(TEST_EVENT_BPM_PATTERN[0]);

enum class DemoHrPhase : uint8_t {
  BASELINE,
  RISING_PHASE,
  HIGH_PHASE,
  RECOVERY
};

struct DemoHrSample {
  uint16_t bpm;
  DemoHrPhase phase;
  bool abnormal;
};

inline DemoHrSample demoHrSampleAt(uint32_t elapsedSeconds) {
  const uint8_t second = elapsedSeconds < DEMO_HR_SCENARIO_SECONDS
                             ? static_cast<uint8_t>(elapsedSeconds)
                             : DEMO_HR_SCENARIO_SECONDS;
  if (second < DEMO_HR_HIGH_SECONDS) {
    const uint16_t bpm = DEMO_HIGH_BPM_PATTERN[second % DEMO_HIGH_BPM_PATTERN_LENGTH];
    return {bpm, DemoHrPhase::HIGH_PHASE, true};
  }
  if (second < DEMO_HR_HIGH_SECONDS + 5)
    return {86, DemoHrPhase::RECOVERY, false};
  return {76, DemoHrPhase::BASELINE, false};
}

inline DemoHrSample simulatedTestEventSample(uint32_t elapsedMs) {
  if (elapsedMs < SIM_TEST_EVENT_HIGH_MS) {
    const uint32_t second = elapsedMs / 1000;
    const uint16_t bpm = TEST_EVENT_BPM_PATTERN[second % TEST_EVENT_BPM_PATTERN_LENGTH];
    return {bpm, DemoHrPhase::HIGH_PHASE, true};
  }
  return {86, DemoHrPhase::RECOVERY, false};
}

inline bool simulatedBpmAvailable(bool fingerContactPresent) {
  return fingerContactPresent;
}

inline bool simulatedAckExpired(bool pending, uint32_t startedAtMs,
                                uint32_t nowMs, uint32_t timeoutMs) {
  return pending && static_cast<uint32_t>(nowMs - startedAtMs) >= timeoutMs;
}

inline bool simulatedAckPressWithinWindow(uint32_t startedAtMs,
                                          uint32_t pressedAtMs,
                                          uint32_t timeoutMs) {
  return static_cast<uint32_t>(pressedAtMs - startedAtMs) < timeoutMs;
}

enum class SimulatedEscalationAction : uint8_t { NONE, MESSAGE, CALL };

inline SimulatedEscalationAction simulatedEscalationAtDeadline(
    bool ackPending, uint32_t startedAtMs, uint32_t nowMs,
    uint32_t timeoutMs, bool repeatCallPending) {
  if (!simulatedAckExpired(ackPending, startedAtMs, nowMs, timeoutMs))
    return SimulatedEscalationAction::NONE;
  return repeatCallPending ? SimulatedEscalationAction::CALL
                           : SimulatedEscalationAction::MESSAGE;
}

struct SimulatedHrAlertState {
  bool eventActive = false;
  bool haveLastCalm = false;
  bool repeatCallRequested = false;
  uint8_t abnormalWindows = 0;
  uint8_t abnormalMotionWindows = 0;
  uint8_t recoveryWindows = 0;
  uint32_t lastCalmMs = 0;
};

inline bool simulatedRepeatCooldownElapsed(const SimulatedHrAlertState &state,
                                           uint32_t now, uint32_t cooldownMs) {
  return state.haveLastCalm &&
         static_cast<uint32_t>(now - state.lastCalmMs) >= cooldownMs;
}

inline void acknowledgeSimulatedEvent(SimulatedHrAlertState &state, uint32_t now) {
  state.eventActive = false;
  state.abnormalWindows = 0;
  state.abnormalMotionWindows = 0;
  state.recoveryWindows = 0;
  state.haveLastCalm = true;
  state.lastCalmMs = now;
  state.repeatCallRequested = false;
}

struct SimulatedHrAlertTransition {
  bool started = false;
  bool calmed = false;
  bool callRequested = false;
};

inline void markSimulatedRepeatCallRequested(SimulatedHrAlertState &state) {
  state.repeatCallRequested = true;
}

inline SimulatedHrAlertTransition stepSimulatedHrAlert(
    SimulatedHrAlertState &state, int bpm, bool movementAbnormal, uint32_t now,
    uint32_t repeatWindowMs = 3UL * 60UL * 1000UL,
    int highBpm = 130, int lowBpm = 50) {
  SimulatedHrAlertTransition transition;
  if (state.haveLastCalm &&
      static_cast<uint32_t>(now - state.lastCalmMs) > repeatWindowMs) {
    state.repeatCallRequested = false;
  }

  const bool abnormalRate = bpm >= highBpm || (bpm > 0 && bpm <= lowBpm);
  const bool recovered = bpm >= 60 && bpm <= highBpm - 10;
  if (!state.eventActive) {
    if (!abnormalRate) {
      state.abnormalWindows = 0;
      state.abnormalMotionWindows = 0;
      return transition;
    }
    if (state.abnormalWindows < SIM_HR_CONFIRM_WINDOWS)
      ++state.abnormalWindows;
    if (movementAbnormal && state.abnormalMotionWindows < 2)
      ++state.abnormalMotionWindows;
    if (state.abnormalWindows < SIM_HR_CONFIRM_WINDOWS ||
        state.abnormalMotionWindows < 2) return transition;

    state.eventActive = true;
    state.abnormalWindows = 0;
    state.abnormalMotionWindows = 0;
    state.recoveryWindows = 0;
    transition.started = true;
    if (simulatedRepeatCooldownElapsed(state, now, repeatWindowMs) &&
        !state.repeatCallRequested) {
      transition.callRequested = true;
    }
    return transition;
  }

  if (!recovered) {
    state.recoveryWindows = 0;
    return transition;
  }
  if (state.recoveryWindows < SIM_HR_RECOVERY_WINDOWS)
    ++state.recoveryWindows;
  if (state.recoveryWindows >= SIM_HR_RECOVERY_WINDOWS) {
    state.eventActive = false;
    state.recoveryWindows = 0;
    state.haveLastCalm = true;
    state.lastCalmMs = now;
    transition.calmed = true;
  }
  return transition;
}
