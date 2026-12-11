#pragma once
#include <stdint.h>

static constexpr uint8_t PULSE_CONTACT_CONFIRM_WINDOWS = 2;
static constexpr uint8_t PULSE_CONTACT_LOSS_WINDOWS = 2;

struct PulseSignalState {
  bool fingerPresent = false;
  bool automaticThreshold = true;
  bool thresholdLocked = false;
  bool manualThreshold = false;
  uint8_t presentWindows = 0;
  uint8_t absentWindows = 0;
  uint16_t threshold = 550;
};

struct PulseRateFilter {
  int acceptedBpm = 0;
  int pendingBpm = 0;
  uint8_t pendingCount = 0;
};

inline bool acceptPulseEstimate(PulseRateFilter &filter, int bpm, int ibiMs) {
  if (bpm < 40 || bpm > 220 || ibiMs < 273 || ibiMs > 1500) return false;
  if (filter.acceptedBpm == 0) {
    filter.acceptedBpm = bpm;
    filter.pendingCount = 0;
    return true;
  }

  const int difference = bpm > filter.acceptedBpm
                             ? bpm - filter.acceptedBpm
                             : filter.acceptedBpm - bpm;
  const int allowedDifference = filter.acceptedBpm * 35 / 100;
  if (difference <= allowedDifference) {
    filter.acceptedBpm = bpm;
    filter.pendingCount = 0;
    filter.pendingBpm = 0;
    return true;
  }

  const int pendingDifference = bpm > filter.pendingBpm
                                    ? bpm - filter.pendingBpm
                                    : filter.pendingBpm - bpm;
  if (filter.pendingCount == 0 || pendingDifference > filter.pendingBpm * 15 / 100) {
    filter.pendingBpm = bpm;
    filter.pendingCount = 1;
    return false;
  }

  filter.pendingBpm = (filter.pendingBpm + bpm) / 2;
  if (filter.pendingCount < 3) ++filter.pendingCount;
  if (filter.pendingCount < 3) return false;

  filter.acceptedBpm = filter.pendingBpm;
  filter.pendingBpm = 0;
  filter.pendingCount = 0;
  return true;
}

inline bool updatePulseSignalQuality(PulseSignalState &state, int minimum, int maximum,
                                     uint16_t samples) {
  const int span = maximum - minimum;
  const bool notSaturated = samples >= 20 && minimum > 5 && maximum < 1018;
  const bool candidate = notSaturated && span >= 8;

  if (candidate) {
    state.absentWindows = 0;
    if (state.presentWindows < PULSE_CONTACT_CONFIRM_WINDOWS) ++state.presentWindows;
    if (state.presentWindows >= PULSE_CONTACT_CONFIRM_WINDOWS) state.fingerPresent = true;
  } else {
    state.presentWindows = 0;
    if (state.absentWindows < PULSE_CONTACT_LOSS_WINDOWS) ++state.absentWindows;
    if (state.absentWindows >= PULSE_CONTACT_LOSS_WINDOWS) state.fingerPresent = false;
  }

  if (state.automaticThreshold && !state.thresholdLocked &&
      state.fingerPresent && notSaturated &&
      span >= 14 && span <= 220) {
    int target = minimum + (span * 55) / 100;
    if (target < 100) target = 100;
    if (target > 950) target = 950;
    const int delta = target - static_cast<int>(state.threshold);
    if (delta >= 4 || delta <= -4) {
      int step = delta / 4;
      if (step > 16) step = 16;
      if (step < -16) step = -16;
      int next = static_cast<int>(state.threshold) + step;
      if (next < 100) next = 100;
      if (next > 950) next = 950;
      state.threshold = static_cast<uint16_t>(next);
    }
  }
  return candidate;
}

inline void lockPulseThresholdAfterStableBeat(PulseSignalState &state) {
  if (state.automaticThreshold) state.thresholdLocked = true;
}

inline void rearmPulseThresholdAfterSignalLoss(PulseSignalState &state) {
  if (state.automaticThreshold && !state.manualThreshold)
    state.thresholdLocked = false;
}

inline bool pulseReadingFresh(bool pulseReady, bool signalPresent, int bpm,
                              uint32_t lastBeatMs, uint32_t now,
                              uint32_t staleMs = 3000) {
  return pulseReady && signalPresent && bpm >= 40 && bpm <= 220 &&
         lastBeatMs != 0 && static_cast<uint32_t>(now - lastBeatMs) <= staleMs;
}

inline bool cleanHeartRateValid(bool pulseReady, bool imuReady, bool signalPresent,
                                bool motionArtifact, int bpm, uint8_t beatCount,
                                uint32_t lastBeatMs, uint32_t now,
                                uint32_t staleMs = 3000) {
  return pulseReady && imuReady && signalPresent && !motionArtifact &&
         beatCount >= 3 && bpm >= 40 && bpm <= 220 && lastBeatMs != 0 &&
         static_cast<uint32_t>(now - lastBeatMs) <= staleMs;
}

inline bool cleanBpmCanBeHeld(int bpm, uint8_t beatCount, bool signalPresent,
                              bool motionArtifact, uint32_t lastBeatMs,
                              uint32_t now, uint32_t holdMs) {
  return signalPresent && !motionArtifact && beatCount >= 3 &&
         bpm >= 40 && bpm <= 220 && lastBeatMs != 0 &&
         static_cast<uint32_t>(now - lastBeatMs) <= holdMs;
}

inline void clearPulseReadingOnSignalLoss(bool signalLost, int &latestBpm,
                                          uint32_t &lastBeatMs) {
  if (signalLost) {
    latestBpm = 0;
    lastBeatMs = 0;
  }
}
