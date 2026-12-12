"""Mock Engine.update() records for every required alert.state.

Used both for the sidebar Mock State Inspector dropdown (Build Step 2) and for
automated unit/UI tests across all alert states without touching alert logic.
"""

from __future__ import annotations

from typing import Any


def get_mock_state_records(base_ts: float = 1760000000.0) -> dict[str, dict[str, Any]]:
    """Return contract-compliant mock records keyed by preview label."""
    return {
        "STABLE": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.4},
            "hr": {
                "value": 72.0,
                "source": "SIMULATED",
                "quality": "GOOD",
                "baseline": 71.8,
                "recovered": True,
            },
            "motion": {"value": 0.06, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "STABLE",
                "tier": "NONE",
                "reason": "Quiet rest; pulse is within resting baseline with no sustained movement.",
            },
            "ack": {"required": False, "seconds_left": None, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 10, "type": "STATE_STABLE", "detail": "Quiet rest baseline established (72 BPM)."}
            ],
        },
        "MOVEMENT": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.5},
            "hr": {
                "value": None,
                "source": "UNAVAILABLE",
                "quality": "MOTION_ARTIFACT",
                "baseline": 72.0,
                "recovered": False,
            },
            "motion": {"value": 0.89, "active": True, "source": "SIMULATED"},
            "alert": {
                "state": "MOVEMENT",
                "tier": "LOW",
                "reason": "Sustained movement detected; HR display paused (-- BPM) to avoid motion artifacts.",
            },
            "ack": {"required": False, "seconds_left": None, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 4, "type": "STATE_MOVEMENT", "detail": "Sustained movement started (motionactive=True)."}
            ],
        },
        "RECOVERY_WAIT": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.3},
            "hr": {
                "value": None,
                "source": "UNAVAILABLE",
                "quality": "RECOVERING",
                "baseline": 72.0,
                "recovered": False,
            },
            "motion": {"value": 0.11, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "RECOVERY_WAIT",
                "tier": "MODERATE",
                "reason": "Movement stopped; waiting up to 6 seconds for a fresh valid pulse reading.",
            },
            "ack": {"required": False, "seconds_left": None, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 8, "type": "STATE_MOVEMENT", "detail": "Sustained movement detected."},
                {"ts": base_ts - 2, "type": "STATE_RECOVERY_WAIT", "detail": "Motion stopped; waiting up to 6s for fresh pulse."},
            ],
        },
        "PENDING_ACK": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.6},
            "hr": {
                "value": 96.0,
                "source": "SIMULATED",
                "quality": "GOOD",
                "baseline": 72.0,
                "recovered": True,
            },
            "motion": {"value": 0.08, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "PENDING_ACK",
                "tier": "HIGH",
                "reason": "Sustained movement followed by a +24 BPM change from baseline — caregiver acknowledgement requested.",
            },
            "ack": {"required": True, "seconds_left": 18.0, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 10, "type": "STATE_MOVEMENT", "detail": "Sustained movement (8s)."},
                {"ts": base_ts - 2, "type": "STATE_PENDING_ACK", "detail": "Caregiver ACK requested (20s window)."},
            ],
        },
        "PENDING_ACK (Unrecovered HR)": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.5},
            "hr": {
                "value": 85.0,
                "source": "SIMULATED",
                "quality": "POOR",
                "baseline": 72.0,
                "recovered": False,
            },
            "motion": {"value": 0.09, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "PENDING_ACK",
                "tier": "HIGH",
                "reason": "Movement stopped, but pulse did not recover within 6 seconds — HR kept unavailable pending ACK.",
            },
            "ack": {"required": True, "seconds_left": 14.0, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 12, "type": "STATE_RECOVERY_WAIT", "detail": "Waiting for fresh pulse."},
                {"ts": base_ts - 6, "type": "STATE_PENDING_ACK", "detail": "Pulse unrecovered; caregiver ACK required."},
            ],
        },
        "MESSAGE_REQUESTED": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.8},
            "hr": {
                "value": 92.0,
                "source": "SIMULATED",
                "quality": "GOOD",
                "baseline": 72.0,
                "recovered": True,
            },
            "motion": {"value": 0.07, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "MESSAGE_REQUESTED",
                "tier": "HIGH",
                "reason": "Acknowledgement countdown expired with no response; mock caregiver message alert requested.",
            },
            "ack": {"required": True, "seconds_left": 0.0, "acknowledged_by": None},
            "escalation": {"message": "REQUESTED", "call": "NONE"},
            "actions": [{"channel": "message", "tier": "HIGH", "mock": True}],
            "events": [
                {"ts": base_ts - 20, "type": "STATE_PENDING_ACK", "detail": "ACK requested."},
                {"ts": base_ts, "type": "ACTION_QUEUED_MESSAGE", "detail": "MOCK message alert queued (REQUESTED)."},
            ],
        },
        "CALL_REQUESTED": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.4},
            "hr": {
                "value": 106.0,
                "source": "SIMULATED",
                "quality": "GOOD",
                "baseline": 72.0,
                "recovered": True,
            },
            "motion": {"value": 0.14, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "CALL_REQUESTED",
                "tier": "CRITICAL",
                "reason": "Second movement event occurred within the repeat window; higher-priority mock call requested.",
            },
            "ack": {"required": True, "seconds_left": 19.0, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "REQUESTED"},
            "actions": [{"channel": "call", "tier": "CRITICAL", "mock": True}],
            "events": [
                {"ts": base_ts - 18, "type": "STATE_PENDING_ACK", "detail": "First movement event."},
                {"ts": base_ts, "type": "ACTION_QUEUED_CALL", "detail": "MOCK caregiver call queued (CRITICAL)."},
            ],
        },
        "ACKNOWLEDGED": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "SIMULATED",
            "device": {"connected": True, "age_s": 0.2},
            "hr": {
                "value": 76.0,
                "source": "SIMULATED",
                "quality": "GOOD",
                "baseline": 72.0,
                "recovered": True,
            },
            "motion": {"value": 0.05, "active": False, "source": "SIMULATED"},
            "alert": {
                "state": "ACKNOWLEDGED",
                "tier": "NONE",
                "reason": "Alert acknowledged by Caregiver On-Duty; mock escalation stopped.",
            },
            "ack": {"required": False, "seconds_left": 0.0, "acknowledged_by": "Caregiver On-Duty"},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 15, "type": "STATE_PENDING_ACK", "detail": "ACK requested."},
                {"ts": base_ts, "type": "ACK", "detail": "Acknowledged by Caregiver On-Duty."},
            ],
        },
        "OFFLINE": {
            "ts": base_ts,
            "patient_id": "PG-SYNTH-001",
            "mode": "OFFLINE",
            "device": {"connected": False, "age_s": 12.0},
            "hr": {
                "value": None,
                "source": "UNAVAILABLE",
                "quality": "UNAVAILABLE",
                "baseline": 72.0,
                "recovered": False,
            },
            "motion": {"value": None, "active": False, "source": "UNAVAILABLE"},
            "alert": {
                "state": "OFFLINE",
                "tier": "OFFLINE",
                "reason": "No telemetry received for 12s; DEVICE OFFLINE.",
            },
            "ack": {"required": False, "seconds_left": None, "acknowledged_by": None},
            "escalation": {"message": "NONE", "call": "NONE"},
            "actions": [],
            "events": [
                {"ts": base_ts - 7, "type": "STATE_OFFLINE", "detail": "Device stopped sending telemetry rows."}
            ],
        },
    }


def build_mock_history_for_state(state_key: str, base_ts: float = 1760000000.0) -> list[dict[str, Any]]:
    """Build a realistic 30-second history buffer matching a mock state preview."""
    history: list[dict[str, Any]] = []
    for i in range(30):
        t = base_ts - 29 + i
        hr_val: float | None = 72.0 + ((i % 3) - 1) * 0.8
        motion_val: float | None = 0.06
        motion_active = False

        alert_st = "STABLE"
        if state_key == "MOVEMENT" and i >= 22:
            hr_val = None
            motion_val = 0.88
            motion_active = True
            alert_st = "MOVEMENT"
        elif state_key == "RECOVERY_WAIT" and i >= 20:
            hr_val = None
            if i <= 26:
                motion_val = 0.86
                motion_active = True
                alert_st = "MOVEMENT"
            else:
                motion_val = 0.11
                motion_active = False
                alert_st = "RECOVERY_WAIT"
        elif state_key in {"PENDING_ACK", "MESSAGE_REQUESTED", "ACKNOWLEDGED"}:
            if 14 <= i <= 21:
                hr_val = None
                motion_val = 0.86
                motion_active = True
                alert_st = "MOVEMENT"
            elif 22 <= i <= 23:
                hr_val = None
                motion_val = 0.10
                alert_st = "RECOVERY_WAIT"
            elif i >= 24:
                hr_val = 96.0 if state_key == "PENDING_ACK" else (92.0 if state_key == "MESSAGE_REQUESTED" else 76.0)
                motion_val = 0.06
                alert_st = state_key
        elif state_key == "PENDING_ACK (Unrecovered HR)" and i >= 16:
            hr_val = None
            if i <= 23:
                motion_val = 0.85
                motion_active = True
                alert_st = "MOVEMENT"
            else:
                motion_val = 0.09
                alert_st = "PENDING_ACK"
        elif state_key == "CALL_REQUESTED":
            if (8 <= i <= 13) or (18 <= i <= 23):
                hr_val = None
                motion_val = 0.91
                motion_active = True
                alert_st = "MOVEMENT"
            elif i in {14, 15, 24, 25}:
                hr_val = None
                motion_val = 0.12
                alert_st = "RECOVERY_WAIT"
            elif 16 <= i <= 17:
                hr_val = 92.0
                alert_st = "PENDING_ACK"
            elif i >= 26:
                hr_val = 106.0
                motion_val = 0.10
                alert_st = "CALL_REQUESTED"
        elif state_key == "OFFLINE" and i >= 20:
            hr_val = None
            motion_val = None
            alert_st = "OFFLINE"

        history.append(
            {
                "ts": t,
                "hr": hr_val,
                "baseline": 72.0,
                "motion": motion_val,
                "motion_active": motion_active,
                "alert_state": alert_st,
            }
        )
    return history
