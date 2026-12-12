"""Deterministic scenario simulator for PulseGuard.

Generates raw telemetry rows (using unconfirmed firmware-style keys) for each
rehearsal scenario. All rows pass through `adapter.translate_raw_row()` before
reaching `Engine.update()` — identical to the live hardware path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from adapter import translate_raw_row

SCENARIO_DEFINITIONS: dict[str, dict[str, str]] = {
    "auto_cycle": {
        "label": "Guided Walkthrough (Full Story)",
        "description": "Walks automatically through Quiet Rest → Movement → Pulse Check → Alert → Priority Call → Offline → Reconnect.",
        "source": "SIMULATED",
    },
    "stable": {
        "label": "1. Quiet Rest (Stable)",
        "description": "Calm resting pulse (~72 BPM) with no sustained movement.",
        "source": "SIMULATED",
    },
    "movement": {
        "label": "2. Movement & Pulse Recovery",
        "description": "8 seconds of movement, followed by calm rest and a fresh pulse reading.",
        "source": "SIMULATED",
    },
    "simulated_event": {
        "label": "3. Repeated Event & Pulse Change",
        "description": "Two movement bursts followed by a synthetic pulse shift (SIMULATED).",
        "source": "SIMULATED",
    },
    "no_ack": {
        "label": "4. No Response Escalation",
        "description": "Runs a movement event without checking in until the countdown expires.",
        "source": "SIMULATED",
    },
    "device_offline": {
        "label": "5. Sensor Disconnected",
        "description": "Sends 5 seconds of normal readings, then stops sending data.",
        "source": "SIMULATED",
    },
    "replay": {
        "label": "Recorded Sample (Replay)",
        "description": "Plays back a pre-recorded synthetic session (REPLAY).",
        "source": "REPLAY",
    },
}


@dataclass
class ScenarioRunner:
    """Generates deterministic 1-Hz raw rows for a selected scenario."""

    scenario_id: str = "auto_cycle"
    tick: int = 0

    def reset(self, scenario_id: str) -> None:
        if scenario_id not in SCENARIO_DEFINITIONS:
            raise ValueError(f"Unknown scenario_id: {scenario_id}")
        self.scenario_id = scenario_id
        self.tick = 0

    def next_raw_row(self) -> dict[str, Any] | None:
        """Produce the next raw row for `self.tick`, then advance `self.tick`."""
        t = self.tick
        self.tick += 1

        if self.scenario_id == "auto_cycle":
            return self._auto_cycle_row(t)
        if self.scenario_id == "stable":
            return self._stable_row(t)
        if self.scenario_id in {"movement", "no_ack"}:
            return self._movement_row(t)
        if self.scenario_id == "simulated_event":
            return self._simulated_event_row(t)
        if self.scenario_id == "device_offline":
            return self._device_offline_row(t)
        if self.scenario_id == "replay":
            return self._replay_row(t)
        return None

    @staticmethod
    def _quiet_hr(t: int, base: float = 72.0) -> float:
        pattern = (0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5)
        return round(base + pattern[t % len(pattern)], 1)

    def _auto_cycle_row(self, t: int) -> dict[str, Any] | None:
        """Continuous multi-occasion journey shown automatically on a single chart."""
        # 0..5s: Quiet rest (STABLE)
        if t <= 5:
            return self._stable_row(t)
        # 6..12s: First sustained movement burst (MOVEMENT)
        if 6 <= t <= 12:
            return {
                "hr": None,
                "motion": round(0.84 + (t % 3) * 0.04, 2),
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "SIMULATED",
            }
        # 13..14s: Recovery wait (RECOVERY_WAIT)
        if 13 <= t <= 14:
            return {
                "hr": None,
                "motion": 0.11,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "eventstate": "RECOVERING",
                "source": "SIMULATED",
            }
        # 15..18s: Elevated HR recovered (PENDING_ACK)
        if 15 <= t <= 18:
            return {
                "hr": round(93.0 + (t % 2) * 1.5, 1),
                "motion": 0.08,
                "finger": True,
                "pulseok": True,
                "imuok": True,
                "motionactive": False,
                "eventstate": "ELEVATED",
                "source": "SIMULATED",
            }
        # 19..24s: Second movement burst within repeat window (MOVEMENT)
        if 19 <= t <= 24:
            return {
                "hr": None,
                "motion": round(0.90 + (t % 3) * 0.03, 2),
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "SIMULATED",
            }
        # 25..26s: Second recovery wait
        if 25 <= t <= 26:
            return {
                "hr": None,
                "motion": 0.10,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "eventstate": "RECOVERING",
                "source": "SIMULATED",
            }
        # 27..32s: Synthetic HR change after repeat movement (CALL_REQUESTED)
        if 27 <= t <= 32:
            return {
                "hr": self._quiet_hr(t, 105.0),
                "motion": 0.07,
                "finger": True,
                "pulseok": True,
                "imuok": True,
                "motionactive": False,
                "eventstate": "SYNTHETIC_CHANGE",
                "source": "SIMULATED",
            }
        # 33..40s: Telemetry stops (OFFLINE after 5s)
        if 33 <= t <= 40:
            return None
        # 41s+: Telemetry reconnects with resting baseline
        return self._stable_row(t)

    def _stable_row(self, t: int) -> dict[str, Any]:
        return {
            "hr": self._quiet_hr(t, 72.0),
            "motion": round(0.05 + (t % 3) * 0.01, 2),
            "finger": True,
            "pulseok": True,
            "imuok": True,
            "motionactive": False,
            "eventstate": "REST",
            "source": "SIMULATED",
        }

    def _movement_row(self, t: int) -> dict[str, Any]:
        # 0..2: baseline rest (3s)
        if t < 3:
            return self._stable_row(t)
        # 3..10: 8 seconds sustained motion
        if 3 <= t <= 10:
            return {
                "hr": None,
                "motion": round(0.84 + ((t - 3) % 4) * 0.03, 2),
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "SIMULATED",
            }
        # 11..12: 2 seconds recovery wait before fresh pulse locks
        if 11 <= t <= 12:
            return {
                "hr": None,
                "motion": 0.11,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "eventstate": "RECOVERING",
                "source": "SIMULATED",
            }
        # 13+: quiet with fresh valid pulse
        return {
            "hr": self._quiet_hr(t, 78.0 if t < 20 else 74.0),
            "motion": 0.06,
            "finger": True,
            "pulseok": True,
            "imuok": True,
            "motionactive": False,
            "eventstate": "REST",
            "source": "SIMULATED",
        }

    def _simulated_event_row(self, t: int) -> dict[str, Any]:
        # 0..2: baseline rest
        if t < 3:
            return self._stable_row(t)
        # 3..8: first movement burst (6s)
        if 3 <= t <= 8:
            return {
                "hr": None,
                "motion": round(0.86 + (t % 3) * 0.03, 2),
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "SIMULATED",
            }
        # 9..10: recovery wait
        if 9 <= t <= 10:
            return {
                "hr": None,
                "motion": 0.12,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "eventstate": "RECOVERING",
                "source": "SIMULATED",
            }
        # 11..12: synthetic elevated pulse after 1st burst
        if 11 <= t <= 12:
            return {
                "hr": 92.0,
                "motion": 0.08,
                "finger": True,
                "pulseok": True,
                "imuok": True,
                "motionactive": False,
                "eventstate": "ELEVATED",
                "source": "SIMULATED",
            }
        # 13..18: second movement burst within repeat window (6s)
        if 13 <= t <= 18:
            return {
                "hr": None,
                "motion": round(0.90 + (t % 3) * 0.03, 2),
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "SIMULATED",
            }
        # 19..20: recovery wait
        if 19 <= t <= 20:
            return {
                "hr": None,
                "motion": 0.10,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "eventstate": "RECOVERING",
                "source": "SIMULATED",
            }
        # 21+: synthetic HR change (SIMULATED)
        return {
            "hr": self._quiet_hr(t, 104.0),
            "motion": 0.07,
            "finger": True,
            "pulseok": True,
            "imuok": True,
            "motionactive": False,
            "eventstate": "SYNTHETIC_CHANGE",
            "source": "SIMULATED",
        }

    def _device_offline_row(self, t: int) -> dict[str, Any] | None:
        if t < 5:
            return self._stable_row(t)
        return None

    def _replay_row(self, t: int) -> dict[str, Any]:
        # Uses `bpm` and `peak` keys intentionally to exercise adapter translation
        cycle = t % 18
        if 5 <= cycle <= 10:
            return {
                "bpm": None,
                "peak": 0.85,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": True,
                "source": "REPLAY",
            }
        if 11 <= cycle <= 12:
            return {
                "bpm": None,
                "peak": 0.11,
                "finger": True,
                "pulseok": False,
                "imuok": True,
                "motionactive": False,
                "source": "REPLAY",
            }
        return {
            "bpm": self._quiet_hr(t, 73.0),
            "peak": 0.06,
            "finger": True,
            "pulseok": True,
            "imuok": True,
            "motionactive": False,
            "source": "REPLAY",
        }


def step_engine_with_row(
    engine: Any,
    now: float,
    raw_row: Any,
    default_source: str = "SIMULATED",
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    """Translate a raw row through the adapter, call Engine.update, and drain actions.

    Live, simulated, and replayed values all flow through this exact function.
    """
    normalized_row, issues = translate_raw_row(raw_row, default_source=default_source)
    if normalized_row is None:
        record = engine.update(now, None, None)
    else:
        record = engine.update(now, normalized_row, normalized_row["source"])
    actions = engine.drain_actions()
    return record, issues, actions


def run_scenario_steps(
    engine_cls: Any,
    config: Any,
    scenario_id: str,
    steps: int,
    start_ts: float = 1000.0,
    patient_id: str = "PG-SYNTH-001",
) -> list[dict[str, Any]]:
    """Run a scenario end-to-end from a freshly reset engine and return all records."""
    engine = engine_cls(config=config, patient_id=patient_id)
    runner = ScenarioRunner()
    runner.reset(scenario_id)
    default_src = SCENARIO_DEFINITIONS[scenario_id]["source"]

    records: list[dict[str, Any]] = []
    for i in range(steps):
        now = start_ts + float(i)
        raw_row = runner.next_raw_row()
        record, _issues, _actions = step_engine_with_row(
            engine, now, raw_row, default_source=default_src
        )
        records.append(record)
    return records
