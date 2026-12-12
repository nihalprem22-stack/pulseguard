"""Temporary contract-compatible PulseGuard engine stub.

Used ONLY when the teammate's `engine.py` is not present in the workspace.
Never rename or overwrite `engine.py` with this file; `adapter.load_engine_backend()`
automatically prefers `engine.py` as soon as it exists.
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any


@dataclass(frozen=True)
class Config:
    """Timing configuration for PulseGuard alert and escalation windows."""

    ack_timeout_s: int = 300
    repeat_window_s: int = 300
    recovery_window_s: int = 6
    sustained_motion_s: int = 5
    offline_timeout_s: int = 5
    baseline_alpha: float = 0.12
    hr_change_threshold_bpm: float = 14.0
    is_demo: bool = False

    @classmethod
    def demo(cls) -> "Config":
        """Compressed timings for live demo rehearsals (20s ack, 30s repeat)."""
        return cls(
            ack_timeout_s=20,
            repeat_window_s=30,
            recovery_window_s=6,
            sustained_motion_s=5,
            offline_timeout_s=5,
            is_demo=True,
        )


class Engine:
    """Contract-compatible state machine matching the PulseGuard Engine API."""

    def __init__(self, config: Config | None = None, patient_id: str = "PG-SYNTH-001") -> None:
        self.config = config or Config()
        self.patient_id = patient_id

        self._last_rx_ts: float | None = None
        self._last_source: str = "OFFLINE"
        self._hr_source: str = "UNAVAILABLE"
        self._baseline_hr: float | None = 72.0
        self._current_hr: float | None = None
        self._hr_quality: str = "UNAVAILABLE"
        self._hr_recovered: bool = True

        self._motion_value: float | None = None
        self._motion_active: bool = False
        self._motion_source: str = "UNAVAILABLE"

        self._alert_state: str = "STABLE"
        self._alert_tier: str = "NONE"
        self._alert_reason: str = "Resting reading is near the demo baseline; no sustained movement detected."

        self._motion_started_at: float | None = None
        self._recovery_started_at: float | None = None
        self._ack_started_at: float | None = None
        self._ack_required: bool = False
        self._acknowledged_by: str | None = None
        self._last_event_ts: float | None = None
        self._event_count_in_window: int = 0
        self._pending_from_motion: bool = False

        self._msg_status: str = "NONE"
        self._call_status: str = "NONE"
        self._actions: list[dict[str, Any]] = []
        self._events: list[dict[str, Any]] = []

        self._log_event(time.time(), "ENGINE_INIT", f"Monitor ready ({'fast demo' if self.config.is_demo else 'standard'} timers)")

    def _log_event(self, ts: float, event_type: str, detail: str) -> None:
        self._events.append({"ts": float(ts), "type": event_type, "detail": detail})
        if len(self._events) > 250:
            self._events = self._events[-250:]

    def _set_state(self, ts: float, state: str, tier: str, reason: str) -> None:
        if state != self._alert_state:
            self._log_event(ts, f"STATE_{state}", reason)
        self._alert_state = state
        self._alert_tier = tier
        self._alert_reason = reason

    def _queue_action(self, ts: float, channel: str, tier: str, reason: str) -> None:
        action = {
            "ts": float(ts),
            "channel": channel,
            "tier": tier,
            "reason": reason,
            "patient_id": self.patient_id,
            "mock": True,
        }
        self._actions.append(action)
        self._log_event(ts, f"ACTION_QUEUED_{channel.upper()}", f"MOCK {channel} alert queued ({tier}): {reason}")

    def update(self, now: float, raw_row: dict[str, Any] | None = None, source: str | None = None) -> dict[str, Any]:
        """Advance engine state by one second with an optional raw row."""
        ts = float(now)

        if raw_row is not None:
            self._process_incoming_row(ts, raw_row, source)
        else:
            self._handle_no_row(ts)

        return self._build_record(ts)

    def _handle_no_row(self, ts: float) -> None:
        if self._last_rx_ts is None:
            age_s = None
            is_offline = True
        else:
            age_s = max(0.0, ts - self._last_rx_ts)
            is_offline = age_s >= self.config.offline_timeout_s

        if is_offline:
            self._current_hr = None
            self._hr_quality = "UNAVAILABLE"
            self._motion_value = None
            self._motion_active = False
            self._motion_source = "UNAVAILABLE"
            if self._alert_state != "OFFLINE":
                self._set_state(
                    ts,
                    "OFFLINE",
                    "OFFLINE",
                    f"No telemetry received for {int(age_s) if age_s is not None else 'over 5'}s; device connection lost.",
                )

    def _process_incoming_row(self, ts: float, raw_row: dict[str, Any], source: str | None) -> None:
        row_source = (source or raw_row.get("source") or "SIMULATED").upper()
        if row_source not in {"LIVE", "SIMULATED", "REPLAY"}:
            row_source = "SIMULATED"
        if raw_row.get("patient_id"):
            self.patient_id = str(raw_row["patient_id"]).strip()
        hr_row_source = str(raw_row.get("hr_source") or row_source).upper()
        if hr_row_source not in {"LIVE", "SIMULATED", "REPLAY", "UNAVAILABLE"}:
            hr_row_source = row_source
        self._last_rx_ts = ts
        self._last_source = row_source
        self._hr_source = hr_row_source
        self._motion_source = row_source

        hr_val = raw_row.get("hr")
        if hr_val is None:
            hr_val = raw_row.get("bpm")
        pulse_ok = bool(raw_row.get("pulseok", hr_val is not None))
        finger_ok = bool(raw_row.get("finger", True))
        imu_ok = bool(raw_row.get("imuok", True))

        motion_val = raw_row.get("motion")
        if motion_val is None:
            motion_val = raw_row.get("peak")
        motion_active = bool(raw_row.get("motionactive", False))

        self._motion_value = float(motion_val) if isinstance(motion_val, (int, float)) else None
        self._motion_active = motion_active if imu_ok else False

        valid_pulse = (
            isinstance(hr_val, (int, float))
            and 25.0 <= float(hr_val) <= 240.0
            and pulse_ok
            and finger_ok
        )

        # Recover from OFFLINE when fresh data returns
        if self._alert_state == "OFFLINE":
            self._log_event(ts, "DEVICE_RECONNECTED", f"Telemetry resumed from {row_source} source.")
            if not self._ack_required:
                self._set_state(ts, "STABLE", "NONE", "Telemetry resumed; resting state active.")
            elif self._call_status == "REQUESTED":
                self._set_state(ts, "CALL_REQUESTED", "CRITICAL", "Telemetry resumed; mock caregiver call still pending ACK.")
            elif self._msg_status == "REQUESTED":
                self._set_state(ts, "MESSAGE_REQUESTED", "HIGH", "Telemetry resumed; mock message alert still pending ACK.")
            else:
                self._set_state(ts, "PENDING_ACK", "HIGH", "Telemetry resumed; caregiver acknowledgement still pending.")

        # Countdown handling for active unacknowledged alert
        if self._ack_required and self._ack_started_at is not None:
            elapsed_ack = ts - self._ack_started_at
            if elapsed_ack >= self.config.ack_timeout_s and self._msg_status == "NONE":
                self._msg_status = "REQUESTED"
                reason = "Acknowledgement window elapsed without caregiver response; mock message alert queued."
                self._set_state(ts, "MESSAGE_REQUESTED", "HIGH", reason)
                self._queue_action(ts, "message", "HIGH", reason)

        # Movement handling
        if self._motion_active:
            self._current_hr = None
            self._hr_quality = "MOTION_ARTIFACT"
            self._hr_recovered = False
            self._recovery_started_at = None

            if self._motion_started_at is None:
                self._motion_started_at = ts

            motion_duration = ts - self._motion_started_at
            if motion_duration >= 1.0:
                self._pending_from_motion = True
                if not self._ack_required:
                    self._set_state(
                        ts,
                        "MOVEMENT",
                        "LOW",
                        "Sustained movement detected; HR display paused to prevent motion-artifact misreading.",
                    )
            return

        # Motion is inactive
        if self._motion_started_at is not None:
            motion_duration = ts - self._motion_started_at
            self._motion_started_at = None
            if motion_duration >= self.config.sustained_motion_s:
                self._recovery_started_at = ts
                self._hr_recovered = False
                self._current_hr = None
                self._hr_quality = "RECOVERING"
                if not self._ack_required:
                    self._set_state(
                        ts,
                        "RECOVERY_WAIT",
                        "MODERATE",
                        "Movement stopped; waiting up to 6 seconds for a fresh valid pulse reading.",
                    )
                return

        # Inside RECOVERY_WAIT window (up to 6s)
        if self._recovery_started_at is not None:
            wait_elapsed = ts - self._recovery_started_at
            if valid_pulse:
                self._current_hr = float(hr_val)
                self._hr_quality = "GOOD"
                self._hr_recovered = True
                self._recovery_started_at = None
                self._trigger_post_movement_evaluation(ts)
                return
            if wait_elapsed >= self.config.recovery_window_s:
                self._current_hr = None
                self._hr_quality = "UNAVAILABLE"
                self._hr_recovered = False
                self._recovery_started_at = None
                self._escalate_or_request_ack(
                    ts,
                    "Movement stopped, but a fresh valid pulse did not recover within 6 seconds — caregiver check requested.",
                )
                return
            self._current_hr = None
            self._hr_quality = "RECOVERING"
            return

        # Normal/quiet sample update
        if valid_pulse:
            self._current_hr = float(hr_val)
            self._hr_quality = "GOOD"
            self._hr_recovered = True

            if self._alert_state == "STABLE":
                if self._baseline_hr is None:
                    self._baseline_hr = self._current_hr
                else:
                    self._baseline_hr = (
                        (1.0 - self.config.baseline_alpha) * self._baseline_hr
                        + self.config.baseline_alpha * self._current_hr
                    )

                # Check synthetic HR deviation if elevated after baseline established
                if (
                    self._baseline_hr is not None
                    and abs(self._current_hr - self._baseline_hr) >= self.config.hr_change_threshold_bpm
                ):
                    delta = self._current_hr - self._baseline_hr
                    sign = "+" if delta >= 0 else ""
                    self._escalate_or_request_ack(
                        ts,
                        f"Pulse shifted {sign}{delta:.0f} BPM from resting baseline ({self._baseline_hr:.0f} BPM) — caregiver check requested.",
                    )
            elif self._alert_state == "PENDING_ACK" and not self._hr_recovered:
                # Keep HR unavailable until recovered
                pass
        else:
            self._current_hr = None
            self._hr_quality = "UNAVAILABLE"

    def _trigger_post_movement_evaluation(self, ts: float) -> None:
        hr_note = ""
        if self._current_hr is not None and self._baseline_hr is not None:
            delta = self._current_hr - self._baseline_hr
            if abs(delta) >= self.config.hr_change_threshold_bpm:
                sign = "+" if delta >= 0 else ""
                hr_note = f" with a {sign}{delta:.0f} BPM pulse change from baseline"
        reason = f"Sustained movement event completed{hr_note} — caregiver acknowledgement requested."
        self._escalate_or_request_ack(ts, reason)

    def _escalate_or_request_ack(self, ts: float, reason: str) -> None:
        in_repeat_window = (
            self._last_event_ts is not None
            and (ts - self._last_event_ts) <= self.config.repeat_window_s
        )
        if in_repeat_window:
            self._event_count_in_window += 1
        else:
            self._event_count_in_window = 1
        self._last_event_ts = ts

        self._ack_required = True
        self._ack_started_at = ts
        self._acknowledged_by = None

        if self._event_count_in_window >= 2:
            self._call_status = "REQUESTED"
            call_reason = (
                f"Repeated event within {self.config.repeat_window_s}s repeat window; "
                "higher-priority mock caregiver call requested."
            )
            self._set_state(ts, "CALL_REQUESTED", "CRITICAL", call_reason)
            self._queue_action(ts, "call", "CRITICAL", call_reason)
        else:
            self._set_state(ts, "PENDING_ACK", "HIGH", reason)

    def acknowledge(self, now: float, by: str = "Caregiver") -> dict[str, Any]:
        """Record caregiver acknowledgement and stop further mock escalation."""
        ts = float(now)
        responder = (by or "Caregiver").strip() or "Caregiver"
        self._ack_required = False
        self._ack_started_at = None
        self._acknowledged_by = responder
        self._actions.clear()
        self._set_state(
            ts,
            "ACKNOWLEDGED",
            "NONE",
            f"Alert acknowledged by {responder}; mock escalation stopped.",
        )
        self._log_event(ts, "ACK", f"Acknowledged by {responder}")
        return self._build_record(ts)

    def drain_actions(self) -> list[dict[str, Any]]:
        """Return and clear pending mock alert actions."""
        drained = list(self._actions)
        self._actions.clear()
        return drained

    def notify_result(self, now: float, channel: str, ok: bool) -> dict[str, Any]:
        """Record a simulated notification provider response (message or call)."""
        ts = float(now)
        ch = (channel or "").lower().strip()
        status = "SENT" if ok else "FAILED"
        if ch == "message":
            self._msg_status = status
            self._log_event(ts, f"SIM_NOTIFY_MESSAGE_{status}", f"Simulated message provider response: {status}")
        elif ch == "call":
            self._call_status = status
            self._log_event(ts, f"SIM_NOTIFY_CALL_{status}", f"Simulated call provider response: {status}")
        else:
            self._log_event(ts, "SIM_NOTIFY_UNKNOWN", f"Unknown notification channel: {channel}")
        return self._build_record(ts)

    def _build_record(self, ts: float) -> dict[str, Any]:
        age_s = round(max(0.0, ts - self._last_rx_ts), 1) if self._last_rx_ts is not None else None
        connected = age_s is not None and age_s < self.config.offline_timeout_s

        mode = "OFFLINE" if not connected else self._last_source

        seconds_left: float | None = None
        if self._ack_required and self._ack_started_at is not None:
            seconds_left = max(0.0, round(self.config.ack_timeout_s - (ts - self._ack_started_at), 1))

        hr_display_val = round(self._current_hr, 1) if (connected and self._hr_recovered and self._current_hr is not None) else None
        hr_source = self._hr_source if (connected and hr_display_val is not None) else "UNAVAILABLE"

        return {
            "ts": ts,
            "patient_id": self.patient_id,
            "mode": mode,
            "device": {
                "connected": connected,
                "age_s": age_s,
            },
            "hr": {
                "value": hr_display_val,
                "source": hr_source,
                "quality": self._hr_quality if connected else "UNAVAILABLE",
                "baseline": round(self._baseline_hr, 1) if self._baseline_hr is not None else None,
                "recovered": bool(self._hr_recovered),
            },
            "motion": {
                "value": round(self._motion_value, 2) if (connected and self._motion_value is not None) else None,
                "active": bool(self._motion_active) if connected else False,
                "source": self._motion_source if connected else "UNAVAILABLE",
            },
            "alert": {
                "state": self._alert_state,
                "tier": self._alert_tier,
                "reason": self._alert_reason,
            },
            "ack": {
                "required": self._ack_required,
                "seconds_left": seconds_left,
                "acknowledged_by": self._acknowledged_by,
            },
            "escalation": {
                "message": self._msg_status,
                "call": self._call_status,
            },
            "actions": list(self._actions),
            "events": list(self._events),
        }
