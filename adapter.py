"""Single adapter boundary for PulseGuard field translation, engine loading, and bridge polling.

All unconfirmed/bridge raw keys (`hr`, `bpm`, `motion`, `peak`, `finger`,
`pulseok`/`pulse_ok`, `imuok`/`imu_ok`, `motionactive`/`motion_active`,
`eventstate`/`event_state`, `hr_source`, `simulation_active`, `freshness`)
are translated ONLY in this module. The UI never reads raw keys directly and
never computes alert state.
"""

from __future__ import annotations

import importlib
import json
import math
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

VALID_MODES = {"LIVE", "SIMULATED", "REPLAY", "OFFLINE"}
VALID_SOURCES = {"LIVE", "SIMULATED", "REPLAY", "UNAVAILABLE", "UNKNOWN"}
VALID_ESCALATION_STATES = {"NONE", "REQUESTED", "SENT", "FAILED", "NOT_CONFIGURED"}
UNAVAILABLE_HR_STATES = {"MOVEMENT", "RECOVERY_WAIT", "OFFLINE"}

DEFAULT_BRIDGE_URL = "http://127.0.0.1:8765"

ESCALATION_LABELS = {
    "message": {
        "NONE": "NONE",
        "REQUESTED": "MESSAGE REQUESTED",
        "SENT": "MESSAGE SENT (SIMULATED)",
        "FAILED": "MESSAGE FAILED",
        "NOT_CONFIGURED": "NOT CONFIGURED",
    },
    "call": {
        "NONE": "NONE",
        "REQUESTED": "CALL REQUESTED",
        "SENT": "CALL SENT (SIMULATED)",
        "FAILED": "CALL FAILED",
        "NOT_CONFIGURED": "NOT CONFIGURED",
    },
}


def load_engine_backend() -> tuple[Any, Any, bool]:
    """Load `engine.py` if present; otherwise load the temporary `mock_engine.py` stub."""
    workspace_engine = Path(__file__).resolve().parent / "engine.py"
    if workspace_engine.exists():
        mod = importlib.import_module("engine")
        return mod.Engine, mod.Config, False

    stub_mod = importlib.import_module("mock_engine")
    return stub_mod.Engine, stub_mod.Config, True


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _coerce_bool(value: Any, default: bool | None = None) -> tuple[bool | None, bool]:
    """Coerce a raw boolean field safely. Returns (parsed_value, was_malformed)."""
    if value is None:
        return default, False
    if isinstance(value, bool):
        return value, False
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value), False
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"true", "1", "yes", "on"}:
            return True, False
        if norm in {"false", "0", "no", "off"}:
            return False, False
    return default, True


def _pick_key(raw_row: dict[str, Any], *keys: str) -> tuple[bool, Any]:
    """Return (key_present, value) checking keys in priority order."""
    for k in keys:
        if k in raw_row:
            return True, raw_row.get(k)
    return False, None


def translate_raw_row(
    raw_row: Any,
    default_source: str = "SIMULATED",
) -> tuple[dict[str, Any] | None, list[str]]:
    """Translate raw telemetry (local simulator or upstream pulseguard_bridge.py) for Engine.update().

    Supports both no-underscore keys (`pulseok`, `imuok`, `motionactive`, `eventstate`)
    and upstream bridge underscore keys (`pulse_ok`, `imu_ok`, `motion_active`,
    `event_state`, `hr_source`, `bpm_display_status`, `freshness`, `simulation_active`).
    """
    if raw_row is None:
        return None, []

    if not isinstance(raw_row, dict):
        return None, [f"Malformed raw row (expected dict, got {type(raw_row).__name__}); surfaced as unknown."]

    if len(raw_row) == 0:
        return None, ["Empty raw row received; surfaced as unknown."]

    issues: list[str] = []

    # If upstream bridge explicitly marks state as STALE / OFFLINE / disconnected, treat as no fresh row
    freshness = str(raw_row.get("freshness") or "").upper().strip()
    dev_block = raw_row.get("device") if isinstance(raw_row.get("device"), dict) else {}
    if freshness in {"OFFLINE", "STALE"} or dev_block.get("connected") is False:
        return None, []

    raw_source = str(raw_row.get("source") or default_source or "UNKNOWN").strip().upper()
    if raw_source not in {"LIVE", "SIMULATED", "REPLAY"}:
        issues.append(f"Unknown row source '{raw_source}'; surfaced as unknown.")
        raw_source = "SIMULATED"

    # Bridge distinguishes transport `source` ("LIVE") from `hr_source` ("SIMULATED" vs "LIVE" vs "UNAVAILABLE")
    raw_hr_source = str(raw_row.get("hr_source") or raw_source).strip().upper()
    if raw_hr_source not in {"LIVE", "SIMULATED", "REPLAY", "UNAVAILABLE"}:
        raw_hr_source = raw_source

    bpm_display_status = str(raw_row.get("bpm_display_status") or "").strip().upper()

    # Translate HR (`hr` or `bpm`)
    has_hr_key = "hr" in raw_row or "bpm" in raw_row
    hr_candidate = raw_row.get("hr") if ("hr" in raw_row and raw_row.get("hr") is not None) else raw_row.get("bpm")
    hr_val: float | None = None
    if not has_hr_key:
        issues.append("Missing hr/bpm field; HR marked unknown/unavailable.")
    elif hr_candidate is None or bpm_display_status == "NO_FINGER":
        # Upstream bridge sends bpm=0 and hr=None with bpm_display_status="NO_FINGER" when finger absent
        hr_val = None
    elif _is_finite_number(hr_candidate):
        numeric_hr = float(hr_candidate)
        if numeric_hr == 0.0 and raw_row.get("finger") is False:
            hr_val = None
        elif 20.0 <= numeric_hr <= 250.0:
            hr_val = numeric_hr
        else:
            issues.append(f"Out-of-range HR value ({hr_candidate}); rejected as unavailable.")
            hr_val = None
    else:
        issues.append(f"Malformed HR value ({hr_candidate!r}); surfaced as unknown.")
        hr_val = None

    # Translate motion (`motion` or `peak`)
    has_motion_key = "motion" in raw_row or "peak" in raw_row
    motion_candidate = (
        raw_row.get("motion")
        if ("motion" in raw_row and raw_row.get("motion") is not None)
        else raw_row.get("peak")
    )
    motion_val: float | None = None
    if not has_motion_key:
        issues.append("Missing motion/peak field; motion magnitude marked unknown.")
    elif motion_candidate is None:
        motion_val = None
    elif _is_finite_number(motion_candidate) and float(motion_candidate) >= 0.0:
        motion_val = float(motion_candidate)
    else:
        issues.append(f"Malformed motion value ({motion_candidate!r}); surfaced as unknown.")
        motion_val = None

    # Translate boolean flags (supporting both `motionactive` and `motion_active`, etc.)
    has_ma, ma_raw = _pick_key(raw_row, "motionactive", "motion_active")
    motion_active, bad_ma = _coerce_bool(ma_raw, default=False)
    if not has_ma:
        issues.append("Missing motionactive/motion_active field; defaulting motion_active=False.")
    elif bad_ma:
        issues.append(f"Malformed motionactive ({ma_raw!r}); surfaced as unknown.")
        motion_active = False

    has_po, po_raw = _pick_key(raw_row, "pulseok", "pulse_ok")
    # Note: In upstream firmware, `pulse_ok` is False when `hr_source == "SIMULATED"` & `simulation_active == True`
    sim_active, _ = _coerce_bool(raw_row.get("simulation_active"), default=False)
    default_po = (hr_val is not None)
    if has_po and po_raw is None:
        pulse_ok = False
    elif sim_active and raw_hr_source == "SIMULATED" and hr_val is not None:
        pulse_ok = True
    else:
        pulse_ok, bad_po = _coerce_bool(po_raw, default=default_po)
        if bad_po:
            issues.append(f"Malformed pulseok ({po_raw!r}); pulse marked unavailable.")
            pulse_ok = False

    _, finger_raw = _pick_key(raw_row, "finger")
    finger_ok, bad_finger = _coerce_bool(finger_raw, default=True)
    if bad_finger:
        issues.append(f"Malformed finger flag ({finger_raw!r}); treating finger contact as unknown/false.")
        finger_ok = False

    _, imu_raw = _pick_key(raw_row, "imuok", "imu_ok")
    imu_ok, bad_imu = _coerce_bool(imu_raw, default=True)
    if bad_imu:
        issues.append(f"Malformed imuok flag ({imu_raw!r}); treating IMU as unknown/false.")
        imu_ok = False

    _, event_state = _pick_key(raw_row, "eventstate", "event_state")
    if event_state is not None and not isinstance(event_state, str):
        issues.append(f"Malformed eventstate ({event_state!r}); ignored.")
        event_state = None

    normalized: dict[str, Any] = {
        "hr": hr_val,
        "bpm": hr_val,
        "motion": motion_val,
        "peak": motion_val,
        "finger": bool(finger_ok),
        "pulseok": bool(pulse_ok) and (hr_val is not None),
        "imuok": bool(imu_ok),
        "motionactive": bool(motion_active),
        "eventstate": event_state,
        "source": raw_source,
        "hr_source": raw_hr_source if hr_val is not None else "UNAVAILABLE",
        "patient_id": raw_row.get("patient_id"),
        "_malformed": len(issues) > 0,
    }
    return normalized, issues


def format_escalation_label(channel: str, status: Any) -> str:
    """Format escalation status string according to strict non-diagnostic rules."""
    ch = channel.lower()
    st_val = str(status).upper().strip() if status is not None else "UNKNOWN"
    mapping = ESCALATION_LABELS.get(ch, {})
    return mapping.get(st_val, "unknown")


def adapt_engine_record(record: Any) -> dict[str, Any]:
    """Normalize an Engine.update() record into a safe UI view-model.

    Never computes or overrides alert.state. Missing or malformed fields are
    surfaced as 'unknown', 'UNAVAILABLE', or 'OFFLINE' — never as healthy/normal.
    """
    if not isinstance(record, dict):
        record = {}

    ts = record.get("ts")
    ts_val = float(ts) if _is_finite_number(ts) else None

    patient_id_raw = record.get("patient_id")
    patient_id = str(patient_id_raw).strip() if patient_id_raw else "unknown"

    raw_mode = str(record.get("mode") or "OFFLINE").upper().strip()
    mode = raw_mode if raw_mode in VALID_MODES else "unknown"

    dev = record.get("device") if isinstance(record.get("device"), dict) else {}
    if "connected" in dev and isinstance(dev.get("connected"), bool):
        connected: bool | None = dev["connected"]
        conn_label = "CONNECTED" if connected else "DEVICE OFFLINE"
    else:
        connected = None
        conn_label = "unknown"

    age_raw = dev.get("age_s")
    age_s = round(float(age_raw), 1) if _is_finite_number(age_raw) and float(age_raw) >= 0 else None
    age_label = f"{age_s:.0f}s ago" if age_s is not None else "unknown"

    alert_raw = record.get("alert") if isinstance(record.get("alert"), dict) else {}
    alert_state = str(alert_raw.get("state") or "unknown").upper().strip()
    alert_tier = str(alert_raw.get("tier") or "unknown").upper().strip()
    alert_reason = str(alert_raw.get("reason") or "Status unknown — no explanation provided by engine.").strip()

    hr_raw = record.get("hr") if isinstance(record.get("hr"), dict) else {}
    hr_recovered = hr_raw.get("recovered") if isinstance(hr_raw.get("recovered"), bool) else False
    hr_source_raw = str(hr_raw.get("source") or "unknown").upper().strip()
    hr_source = hr_source_raw if hr_source_raw in VALID_SOURCES else "unknown"
    hr_quality = str(hr_raw.get("quality") or "unknown").upper().strip()

    hr_val_raw = hr_raw.get("value")
    hr_numeric = float(hr_val_raw) if _is_finite_number(hr_val_raw) and float(hr_val_raw) > 0 else None

    baseline_raw = hr_raw.get("baseline")
    hr_baseline = round(float(baseline_raw), 1) if _is_finite_number(baseline_raw) and float(baseline_raw) > 0 else None

    if alert_state in UNAVAILABLE_HR_STATES or not hr_recovered or hr_numeric is None:
        hr_plot_value: float | None = None
        if alert_state == "OFFLINE" or connected is False:
            hr_display = "-- BPM"
            hr_status_note = "DEVICE OFFLINE"
        elif alert_state in {"MOVEMENT", "RECOVERY_WAIT"} or not hr_recovered:
            hr_display = "-- BPM"
            hr_status_note = "SIGNAL UNAVAILABLE"
        elif hr_raw == {}:
            hr_display = "unknown"
            hr_status_note = "SIGNAL UNAVAILABLE"
        else:
            hr_display = "-- BPM"
            hr_status_note = "SIGNAL UNAVAILABLE"
    else:
        hr_plot_value = round(hr_numeric, 1)
        hr_display = f"{hr_numeric:.0f} BPM"
        hr_status_note = hr_quality

    mot_raw = record.get("motion") if isinstance(record.get("motion"), dict) else {}
    mot_val_raw = mot_raw.get("value")
    mot_numeric = round(float(mot_val_raw), 2) if _is_finite_number(mot_val_raw) and float(mot_val_raw) >= 0 else None
    mot_active = mot_raw.get("active") if isinstance(mot_raw.get("active"), bool) else None
    mot_source_raw = str(mot_raw.get("source") or "unknown").upper().strip()
    mot_source = mot_source_raw if mot_source_raw in VALID_SOURCES else "unknown"
    if mot_active is None:
        mot_display = "unknown"
    elif mot_active:
        mot_display = f"ACTIVE ({mot_numeric:.2f})" if mot_numeric is not None else "ACTIVE"
    else:
        mot_display = f"QUIET ({mot_numeric:.2f})" if mot_numeric is not None else "QUIET"

    ack_raw = record.get("ack") if isinstance(record.get("ack"), dict) else {}
    ack_required = bool(ack_raw.get("required", False))
    sec_raw = ack_raw.get("seconds_left")
    seconds_left = max(0.0, round(float(sec_raw), 1)) if _is_finite_number(sec_raw) else None
    ack_by = str(ack_raw.get("acknowledged_by")).strip() if ack_raw.get("acknowledged_by") else None

    esc_raw = record.get("escalation") if isinstance(record.get("escalation"), dict) else {}
    msg_status = str(esc_raw.get("message") or "unknown").upper().strip()
    call_status = str(esc_raw.get("call") or "unknown").upper().strip()

    events_raw = record.get("events") if isinstance(record.get("events"), list) else []
    events: list[dict[str, Any]] = []
    for ev in events_raw:
        if isinstance(ev, dict):
            events.append(
                {
                    "ts": float(ev["ts"]) if _is_finite_number(ev.get("ts")) else None,
                    "type": str(ev.get("type") or "UNKNOWN"),
                    "detail": str(ev.get("detail") or ""),
                }
            )

    actions = record.get("actions") if isinstance(record.get("actions"), list) else []

    return {
        "ts": ts_val,
        "patient_id": patient_id,
        "mode": mode,
        "device": {
            "connected": connected,
            "age_s": age_s,
            "conn_label": conn_label,
            "age_label": age_label,
        },
        "hr": {
            "value": hr_plot_value,
            "display": hr_display,
            "status_note": hr_status_note,
            "source": hr_source,
            "quality": hr_quality,
            "baseline": hr_baseline,
            "recovered": hr_recovered,
        },
        "motion": {
            "value": mot_numeric,
            "active": mot_active,
            "display": mot_display,
            "source": mot_source,
        },
        "alert": {
            "state": alert_state,
            "tier": alert_tier,
            "reason": alert_reason,
        },
        "ack": {
            "required": ack_required,
            "seconds_left": seconds_left,
            "acknowledged_by": ack_by,
        },
        "escalation": {
            "message": msg_status if msg_status in VALID_ESCALATION_STATES else "unknown",
            "call": call_status if call_status in VALID_ESCALATION_STATES else "unknown",
            "message_label": format_escalation_label("message", msg_status),
            "call_label": format_escalation_label("call", call_status),
        },
        "actions": actions,
        "events": events,
    }


def adapt_bridge_state(
    raw_state: Any,
    notification: Any = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Build the dashboard view directly from ESP32/bridge state.

    Live firmware state is authoritative: this function only normalizes it and
    never runs the dashboard's separate demo alert engine.
    """
    state = raw_state if isinstance(raw_state, dict) else {}
    device_raw = state.get("device") if isinstance(state.get("device"), dict) else {}
    freshness = str(state.get("freshness") or device_raw.get("status") or "UNKNOWN").upper()
    connected_raw = device_raw.get("connected")
    connected = connected_raw if isinstance(connected_raw, bool) else None
    age_raw = state.get("age_seconds")
    age_s = round(float(age_raw), 1) if _is_finite_number(age_raw) and float(age_raw) >= 0 else None
    age_label = f"{age_s:.0f}s ago" if age_s is not None else "unknown"

    finger = state.get("finger") if isinstance(state.get("finger"), bool) else None
    imu_ok = state.get("imu_ok") if isinstance(state.get("imu_ok"), bool) else None
    hr_source = str(state.get("hr_source") or "UNAVAILABLE").upper()
    bpm_status = str(state.get("bpm_display_status") or "UNAVAILABLE").upper()
    bpm_raw = state.get("bpm")
    hr_raw = state.get("hr")
    candidate = bpm_raw if bpm_raw is not None else hr_raw
    bpm = float(candidate) if _is_finite_number(candidate) and 20 <= float(candidate) <= 250 else None
    if freshness != "LIVE" or hr_source not in {"LIVE", "SIMULATED"}:
        bpm = None
    if bpm_status in {"UNAVAILABLE", "UNVERIFIED", "HOLD_LAST", "NO_FINGER"} and hr_source != "SIMULATED":
        bpm = None
    no_finger = finger is False or bpm_status == "NO_FINGER"
    if no_finger and freshness == "LIVE":
        hr_display, hr_note = "000 BPM", "NO FINGER — no pulse measurement"
        bpm = None
    elif bpm is not None:
        hr_display = f"{bpm:.0f} BPM"
        hr_note = "SIMULATED TEST DATA" if hr_source == "SIMULATED" else bpm_status
    else:
        hr_display = "-- BPM"
        hr_note = "TELEMETRY STALE" if freshness == "STALE" else (
            "DEVICE OFFLINE" if freshness == "OFFLINE" else "SIGNAL UNAVAILABLE"
        )

    motion_raw = state.get("motion")
    motion_value = (
        round(float(motion_raw), 2)
        if freshness == "LIVE" and imu_ok is True and _is_finite_number(motion_raw) and float(motion_raw) >= 0
        else None
    )
    motion_active = state.get("motion_active") if freshness == "LIVE" and imu_ok is True and isinstance(state.get("motion_active"), bool) else None
    event_state = str(state.get("event_state") or "UNKNOWN").upper()
    if freshness in {"OFFLINE", "STALE"}:
        alert_state = "OFFLINE"
    elif event_state in {"MOVING"}:
        alert_state = "MOVEMENT"
    elif event_state in {"SIM_HR_ALERT", "SIM_ACK_PENDING"}:
        alert_state = "PENDING_ACK"
    elif event_state == "SIM_ESCALATED":
        alert_state = "MESSAGE_REQUESTED"
    elif event_state == "SIM_HR_ACKED":
        alert_state = "ACKNOWLEDGED"
    elif event_state == "CALL_COOLDOWN":
        alert_state = "REPEAT_WINDOW"
    elif event_state == "CALL_READY":
        alert_state = "REPEAT_READY"
    elif event_state == "SENSOR_FAULT" or imu_ok is False:
        alert_state = "SENSOR_FAULT"
    elif event_state == "IDLE":
        alert_state = "STABLE"
    else:
        alert_state = "UNKNOWN"

    repeat_remaining_ms = state.get("sim_repeat_remaining_ms")
    repeat_remaining_s = (
        max(0.0, float(repeat_remaining_ms) / 1000.0)
        if freshness == "LIVE" and _is_finite_number(repeat_remaining_ms)
        else None
    )
    ack_pending_raw = state.get("sim_ack_pending")
    ack_pending = (
        ack_pending_raw
        if isinstance(ack_pending_raw, bool)
        else event_state in {"SIM_HR_ALERT", "SIM_ACK_PENDING"}
    )
    if freshness != "LIVE":
        ack_pending = False
    ack_remaining_ms = state.get("sim_ack_remaining_ms")
    ack_seconds_left = (
        max(0.0, float(ack_remaining_ms) / 1000.0)
        if freshness == "LIVE" and ack_pending and _is_finite_number(ack_remaining_ms)
        else None
    )
    if event_state == "CALL_COOLDOWN" and _is_finite_number(repeat_remaining_ms) and repeat_remaining_ms > 0:
        reason = f"Repeat message window active · {int(float(repeat_remaining_ms) / 1000)} seconds remaining."
    elif event_state == "CALL_READY":
        reason = "Repeat message window ready."
    elif alert_state == "PENDING_ACK":
        reason = "ESP32 acknowledgement window active; countdown is shown on the device LCD."
    elif alert_state == "MESSAGE_REQUESTED":
        reason = "The ESP32 requested a caregiver message. Check the Telegram status below."
    elif alert_state == "SENSOR_FAULT":
        reason = "IMU unavailable; movement data is not available."
    elif freshness == "STALE":
        reason = "ESP32 telemetry is stale; no current sensor values are shown."
    elif alert_state == "OFFLINE":
        reason = "ESP32 telemetry is offline; no current sensor values are shown."
    else:
        reason = f"ESP32 event state: {event_state}."

    notification_row = notification if isinstance(notification, dict) else {}
    notification_status = str(notification_row.get("status") or "NONE").upper()
    if notification_status in {"REQUEST_ACCEPTED", "REQUESTED"}:
        message_status = "REQUESTED"
    elif notification_status == "FAILED":
        message_status = "FAILED"
    elif notification_status in {"DISABLED", "NOT_CONFIGURED"}:
        message_status = "NOT_CONFIGURED"
    else:
        message_status = "NONE"

    return {
        "ts": float(now if now is not None else time.time()),
        "patient_id": str(state.get("patient_id") or "PulseGuard Demo"),
        "mode": "LIVE" if freshness == "LIVE" else "OFFLINE",
        "device": {
            "connected": connected,
            "age_s": age_s,
            "conn_label": "CONNECTED" if connected else ("DEVICE OFFLINE" if connected is False else "unknown"),
            "age_label": age_label,
            "freshness": freshness,
            "port": device_raw.get("port"),
        },
        "hr": {
            "value": bpm,
            "display": hr_display,
            "status_note": hr_note,
            "source": hr_source if bpm is not None else "UNAVAILABLE",
            "quality": "SIMULATED" if hr_source == "SIMULATED" and bpm is not None else bpm_status,
            "baseline": None,
            "recovered": bpm is not None,
        },
        "motion": {
            "value": motion_value,
            "active": motion_active,
            "display": "unknown" if motion_active is None else (f"ACTIVE ({motion_value:.2f})" if motion_active and motion_value is not None else ("ACTIVE" if motion_active else f"QUIET ({motion_value:.2f})" if motion_value is not None else "QUIET")),
            "source": "LIVE" if motion_value is not None else "UNAVAILABLE",
        },
        "alert": {
            "state": alert_state,
            "tier": "HIGH" if alert_state in {"PENDING_ACK", "MESSAGE_REQUESTED"} else ("OFFLINE" if alert_state == "OFFLINE" else "NONE"),
            "reason": reason,
        },
        "ack": {
            "required": freshness == "LIVE" and (bool(ack_pending) or event_state == "SIM_ESCALATED"),
            "seconds_left": ack_seconds_left,
            "acknowledged_by": "Device" if event_state == "SIM_HR_ACKED" else None,
        },
        "escalation": {
            "message": message_status,
            "call": "NONE",
            "message_label": format_escalation_label("message", message_status),
            "call_label": "NONE",
        },
        "actions": [],
        "events": [],
        "live_bridge": True,
        "event_state": event_state,
        "repeat_remaining_s": repeat_remaining_s,
        "finger": finger,
        "imu_ok": imu_ok,
        "notification": notification_row,
        "notification_mode": str(state.get("notification_mode") or "UNKNOWN").upper(),
    }


def detect_live_feed_row(
    feed_path: Path | None = None,
    last_line_count: int = 0,
    max_age_s: float = 5.0,
) -> tuple[bool, dict[str, Any] | None, int]:
    """Detect whether an external non-serial `live_feed.jsonl` file is active."""
    path = feed_path or (Path(__file__).resolve().parent / "live_feed.jsonl")
    if not path.exists() or not path.is_file():
        return False, None, 0

    try:
        stat = path.stat()
        age = time.time() - stat.st_mtime
        if age > max_age_s:
            return True, None, last_line_count

        lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return True, None, 0
        if len(lines) <= last_line_count:
            return True, None, len(lines)

        raw = json.loads(lines[-1])
        if isinstance(raw, dict):
            raw.setdefault("source", "LIVE")
        return True, raw, len(lines)
    except Exception:
        return True, {"_malformed_feed": True, "source": "LIVE"}, last_line_count


def fetch_bridge_state(
    base_url: str = DEFAULT_BRIDGE_URL,
    timeout: float = 0.15,
) -> tuple[bool, dict[str, Any] | None]:
    """Poll the upstream `pulseguard_bridge.py` HTTP API (`GET /api/v1/state`).

    Strictly connects to loopback `127.0.0.1`; never accesses serial ports directly.
    Returns `(bridge_reachable, state_dict_or_none)`.
    """
    url = f"{base_url.rstrip('/')}/api/v1/state"
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, None
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict):
            return True, payload
        return True, None
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False, None


def fetch_bridge_events(
    base_url: str = DEFAULT_BRIDGE_URL,
    after: int = 0,
    limit: int = 100,
    timeout: float = 0.5,
) -> dict[str, Any] | None:
    """Poll `GET /api/v1/events?after=...&limit=...` from `pulseguard_bridge.py`."""
    url = f"{base_url.rstrip('/')}/api/v1/events?after={max(0, int(after))}&limit={max(1, int(limit))}"
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None


def send_bridge_command(
    command: str,
    base_url: str = DEFAULT_BRIDGE_URL,
    timeout: float = 1.0,
) -> tuple[int | None, str]:
    """Send a supported device command through the loopback bridge API."""
    if command not in {"ACK", "SIM_EVENT"}:
        return 400, "Unsupported bridge command."
    url = f"{base_url.rstrip('/')}/api/v1/commands"
    body = json.dumps({"command": command}).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return exc.code, exc.reason or "HTTP error"
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        return None, str(exc)


def send_bridge_ack(
    base_url: str = DEFAULT_BRIDGE_URL,
    timeout: float = 1.0,
) -> tuple[int | None, str]:
    """Send caregiver ACK command to `POST /api/v1/commands` (no Origin header)."""
    return send_bridge_command("ACK", base_url=base_url, timeout=timeout)
