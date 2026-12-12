"""PulseGuard wearable prototype and caregiver dashboard.

Educational prototype for displaying ESP32 sensor/demo data and caregiver
message status. NOT a medical device. Never diagnoses, treats, predicts, or
prevents any condition, and never contacts emergency services.
"""

from __future__ import annotations

import html
import time
from typing import Any

import streamlit as st
from streamlit.components.v1 import iframe as st_iframe

from adapter import (
    adapt_bridge_state,
    adapt_engine_record,
    detect_live_feed_row,
    fetch_bridge_events,
    fetch_bridge_state,
    load_engine_backend,
    send_bridge_command,
)
from charts import format_ts_label
from live_chart_component import publish_live_trend_data
from mock_states import build_mock_history_for_state, get_mock_state_records
from simulator import SCENARIO_DEFINITIONS, ScenarioRunner, step_engine_with_row
from styles import GLOBAL_CSS, get_source_badge_style, get_state_theme

MAX_HISTORY_POINTS = 75
MAX_TIMELINE_EVENTS = 60

QUALITY_LABELS: dict[str, str] = {
    "GOOD": "Clear",
    "SIMULATED": "Synthetic demo data",
    "MOTION_ARTIFACT": "Paused (movement)",
    "RECOVERING": "Settling",
    "POOR": "Weak signal",
    "UNAVAILABLE": "Unavailable",
    "UNKNOWN": "Unknown",
    "NO_FINGER": "No finger contact",
}

EVENT_TYPE_LABELS: dict[str, str] = {
    "ENGINE_INIT": "Started",
    "STATE_STABLE": "Quiet Rest",
    "STATE_MOVEMENT": "Movement",
    "STATE_RECOVERY_WAIT": "Checking Pulse",
    "STATE_PENDING_ACK": "Check-In Needed",
    "STATE_MESSAGE_REQUESTED": "Mock Text Queued",
    "STATE_CALL_REQUESTED": "Priority Mock Call",
    "STATE_ACKNOWLEDGED": "Checked In",
    "STATE_OFFLINE": "Device Offline",
    "DEVICE_DETECTED": "Device Connected",
    "DEVICE_LOST": "Device Disconnected",
    "DEVICE_RECONNECTED": "Device Reconnected",
    "ACTION_QUEUED_MESSAGE": "Mock Text Alert",
    "ACTION_QUEUED_CALL": "Mock Call Alert",
    "MOCK_MESSAGE_REQUEST": "Mock Text Alert",
    "MOCK_CALL_REQUEST": "Mock Call Alert",
    "SIM_NOTIFY_MESSAGE_SENT": "Simulated Text Sent",
    "SIM_NOTIFY_MESSAGE_FAILED": "Simulated Text Failed",
    "SIM_NOTIFY_CALL_SENT": "Simulated Call Sent",
    "SIM_NOTIFY_CALL_FAILED": "Simulated Call Failed",
    "ACK": "Caregiver Checked In",
    "ADAPTER_WARNING": "Data Warning",
    "BRIDGE_CONNECTED": "Bridge Connected",
    "BRIDGE_DISCONNECTED": "Bridge Disconnected",
    "BRIDGE_SENSOR_FAULT": "Motion Sensor Fault",
    "BRIDGE_NOTIFICATION": "Bridge Notification",
    "BRIDGE_ACK_QUEUED": "Check-In Sent to Device",
    "SIM_EVENT_QUEUED": "Repeat Test Sent to Device",
    "BRIDGE_PATIENT_ACK": "Device Confirmed Check-In",
    "DEVICE_MESSAGE_REQUESTED": "Caregiver Message Requested",
    "DEVICE_MOVEMENT_EVENT_STARTED": "Movement Event Started",
    "DEVICE_MOVEMENT_EVENT_CALMED": "Movement Event Calmed",
    "DEVICE_SIMULATED_HR_ALERT_STARTED": "High-BPM Demo Event Started",
    "DEVICE_SIMULATED_HR_ALERT_CALMED": "High-BPM Demo Event Calmed",
    "DEVICE_WIFI_CONNECTED": "Device Wi-Fi Connected",
    "DEVICE_WIFI_DISCONNECTED": "Device Wi-Fi Disconnected",
    "TELEGRAM_REQUEST_ACCEPTED": "Telegram Accepted Request",
    "TELEGRAM_FAILED": "Telegram Request Failed",
    "TELEGRAM_DISABLED": "Telegram Notifications Disabled",
    "TELEGRAM_NOT_CONFIGURED": "Telegram Not Configured",
}


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _html(markup: str) -> None:
    """Render raw HTML without 4-space indentation triggering Markdown code blocks."""
    cleaned = "\n".join(line.lstrip() for line in markup.strip().splitlines() if line.strip())
    st.markdown(cleaned, unsafe_allow_html=True)


def _badge_html(label: str, icon: str, bg: str, fg: str) -> str:
    return (
        f'<span class="pg-badge" style="background:{bg};color:{fg};">'
        f'<span aria-hidden="true">{_esc(icon)}</span> {_esc(label)}'
        f"</span>"
    )


def _source_badge(source: str) -> str:
    icon, bg, fg = get_source_badge_style(source)
    return _badge_html(source, icon, bg, fg)


def _initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "CG"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _create_engine_and_reset(
    demo_timers: bool,
    scenario_id: str,
    simulation_enabled: bool = False,
) -> None:
    """Recreate the engine with selected timer Config and reset chart/session state."""
    EngineCls, ConfigCls, using_stub = load_engine_backend()
    cfg = ConfigCls.demo() if demo_timers else ConfigCls()
    now = time.time()

    runner = ScenarioRunner()
    runner.reset(scenario_id)

    engine = EngineCls(config=cfg, patient_id="PG-SYNTH-001")
    st.session_state["engine"] = engine
    st.session_state["engine_config"] = cfg
    st.session_state["using_stub"] = using_stub
    st.session_state["runner"] = runner
    st.session_state["scenario_id"] = scenario_id
    st.session_state["demo_timers"] = demo_timers
    st.session_state["simulation_enabled"] = simulation_enabled
    st.session_state["sim_ts"] = now
    st.session_state["history"] = []
    st.session_state["timeline_extra"] = []
    st.session_state["bridge_timeline"] = []
    st.session_state["mock_preview"] = "Live / Device Feed"
    st.session_state["paused"] = False
    st.session_state["live_feed_active"] = False
    st.session_state["live_feed_lines"] = 0
    st.session_state["bridge_active"] = False
    st.session_state["bridge_instance_id"] = None
    st.session_state["bridge_after_seq"] = 0
    st.session_state["bridge_ack_pending"] = False
    st.session_state["live_bridge_state"] = None
    st.session_state["bridge_notification"] = None

    if simulation_enabled:
        _advance_one_tick()
    else:
        st.session_state["last_record"] = engine.update(now, None, None)


def _init_session_state() -> None:
    if "engine" not in st.session_state:
        _create_engine_and_reset(
            demo_timers=False,
            scenario_id="auto_cycle",
            simulation_enabled=False,
        )
    if "caregiver_name" not in st.session_state:
        st.session_state["caregiver_name"] = "Caregiver On-Duty"


def _append_timeline_entry(ts: float, ev_type: str, detail: str) -> None:
    extra: list[dict[str, Any]] = st.session_state.setdefault("timeline_extra", [])
    extra.append({"ts": ts, "type": ev_type, "detail": detail})
    if len(extra) > MAX_TIMELINE_EVENTS:
        st.session_state["timeline_extra"] = extra[-MAX_TIMELINE_EVENTS:]


def _append_bridge_timeline_entry(ts: float, ev_type: str, detail: str) -> None:
    entries: list[dict[str, Any]] = st.session_state.setdefault("bridge_timeline", [])
    entries.append({"ts": ts, "type": ev_type, "detail": detail})
    if len(entries) > MAX_TIMELINE_EVENTS:
        st.session_state["bridge_timeline"] = entries[-MAX_TIMELINE_EVENTS:]


def _poll_bridge_events_to_timeline(now: float) -> None:
    """Copy device and Telegram events into the live dashboard timeline."""
    after_seq = int(st.session_state.get("bridge_after_seq", 0))
    ev_resp = fetch_bridge_events(after=after_seq, limit=150)
    if not ev_resp:
        return

    inst_id = ev_resp.get("bridge_instance_id")
    prev_inst = st.session_state.get("bridge_instance_id")
    if prev_inst is not None and inst_id != prev_inst:
        st.session_state["bridge_timeline"] = []
        st.session_state["bridge_notification"] = None
    if (prev_inst is not None and inst_id != prev_inst) or ev_resp.get("cursor_ahead") is True:
        st.session_state["bridge_after_seq"] = 0
        ev_resp = fetch_bridge_events(after=0, limit=150) or ev_resp
    st.session_state["bridge_instance_id"] = inst_id
    st.session_state["bridge_after_seq"] = int(ev_resp.get("next_after", after_seq))

    for ev in ev_resp.get("events", []):
        if not isinstance(ev, dict):
            continue
        ev_type = ev.get("event_type")
        if ev_type == "telemetry":
            continue
        if ev_type == "action":
            action = str(ev.get("action") or "")
            if action == "PATIENT_ACK":
                st.session_state["bridge_ack_pending"] = False
                _append_bridge_timeline_entry(now, "BRIDGE_PATIENT_ACK", "ESP32 confirmed caregiver check-in (PATIENT_ACK).")
            elif action == "CAREGIVER_SENSOR_FAULT_REQUEST":
                _append_bridge_timeline_entry(now, "BRIDGE_SENSOR_FAULT", "Movement sensor lost during active event (CAREGIVER_SENSOR_FAULT_REQUEST).")
            elif action in {"CAREGIVER_MESSAGE_REQUEST", "CAREGIVER_CALL_REQUEST"}:
                st.session_state["bridge_notification"] = {
                    "action": action,
                    "status": "REQUESTED",
                    "provider": None,
                    "detail": "The ESP32 requested a caregiver message; waiting for the provider result.",
                    "simulated": ev.get("simulated") is True,
                }
                _append_bridge_timeline_entry(now, "DEVICE_MESSAGE_REQUESTED", f"ESP32 action: {action}")
            elif action:
                simulated = "synthetic " if ev.get("simulated") is True else ""
                _append_bridge_timeline_entry(now, f"DEVICE_{action}", f"{simulated}ESP32 action: {action}")
        elif ev_type == "notification":
            action = str(ev.get("action") or "")
            status = str(ev.get("status") or "")
            detail = str(ev.get("detail") or f"{action}: {status}")
            notification = dict(ev)
            notification["status"] = status.upper()
            st.session_state["bridge_notification"] = notification
            status_key = status.upper().replace(" ", "_") or "UNKNOWN"
            _append_bridge_timeline_entry(now, f"TELEGRAM_{status_key}", f"{detail} ({status})")
        elif ev_type == "connection":
            st_txt = str(ev.get("status") or "")
            _append_bridge_timeline_entry(now, "DEVICE_DETECTED" if st_txt == "CONNECTED" else "DEVICE_LOST", f"Serial device {st_txt.lower()} ({ev.get('port') or 'COM'}).")
        elif ev_type == "data_quality":
            _append_bridge_timeline_entry(now, "ADAPTER_WARNING" if ev.get("status") in {"STALE", "OFFLINE"} else "DEVICE_RECONNECTED", str(ev.get("detail") or ev.get("status")))
        elif ev_type in {"parse_error", "connection_error"}:
            _append_bridge_timeline_entry(now, "ADAPTER_WARNING", str(ev.get("detail") or ev_type))


def _advance_one_tick(custom_raw_row: Any = None, inject_custom: bool = False) -> None:
    """Poll live bridge state or advance the non-live dashboard simulator."""
    engine = st.session_state["engine"]
    runner: ScenarioRunner = st.session_state["runner"]
    scenario_id: str = st.session_state["scenario_id"]
    now = float(st.session_state["sim_ts"]) + 1.0
    st.session_state["sim_ts"] = now
    live_snapshot: dict[str, Any] | None = None

    if inject_custom:
        raw_row = custom_raw_row
        default_source = "SIMULATED"
        should_plot = True
    else:
        # 1. Auto-detect upstream pulseguard_bridge.py HTTP API (127.0.0.1:8765)
        bridge_ok, bridge_state = fetch_bridge_state()
        was_bridge = bool(st.session_state.get("bridge_active", False))
        st.session_state["bridge_active"] = bridge_ok

        if bridge_ok and bridge_state is not None:
            if not was_bridge:
                _append_bridge_timeline_entry(now, "BRIDGE_CONNECTED", "Connected to local pulseguard_bridge.py (127.0.0.1:8765).")
            _poll_bridge_events_to_timeline(now)
            st.session_state["live_feed_active"] = True
            live_snapshot = bridge_state
            raw_row = bridge_state
            default_source = "LIVE"
            is_fresh = str(bridge_state.get("freshness") or "").upper() == "LIVE"
            should_plot = is_fresh or (len(st.session_state.get("history", [])) > 0)
        else:
            if was_bridge:
                _append_bridge_timeline_entry(now, "BRIDGE_DISCONNECTED", "Bridge API (127.0.0.1:8765) stopped responding.")
            # 2. Fall back to optional local live_feed.jsonl
            prev_lines = int(st.session_state.get("live_feed_lines", 0))
            live_detected, live_row, new_lines = detect_live_feed_row(last_line_count=prev_lines)
            was_live = bool(st.session_state.get("live_feed_active", False)) and not was_bridge
            st.session_state["live_feed_active"] = live_detected
            st.session_state["live_feed_lines"] = new_lines

            if live_detected:
                if not was_live:
                    _append_timeline_entry(now, "DEVICE_DETECTED", "Device feed connected; plotting live data.")
                raw_row = live_row
                default_source = "LIVE"
                should_plot = (live_row is not None) or (len(st.session_state.get("history", [])) > 0)
            elif st.session_state.get("simulation_enabled", False):
                if was_live:
                    _append_timeline_entry(now, "DEVICE_LOST", "Live feed disconnected.")
                raw_row = runner.next_raw_row()
                default_source = SCENARIO_DEFINITIONS.get(scenario_id, {}).get("source", "SIMULATED")
                should_plot = True
            else:
                if was_live:
                    _append_timeline_entry(now, "DEVICE_LOST", "Live feed disconnected.")
                raw_row = None
                default_source = "OFFLINE"
                should_plot = False

    if live_snapshot is not None:
        # The firmware already makes alert decisions. Do not run the demo
        # engine on live telemetry or generate duplicate mock escalations.
        st.session_state["live_bridge_state"] = live_snapshot
        live_view = adapt_bridge_state(
            live_snapshot,
            notification=st.session_state.get("bridge_notification"),
            now=time.time(),
        )
        history: list[dict[str, Any]] = st.session_state.setdefault("history", [])
        history.append(
            {
                "ts": live_view["ts"],
                "hr": live_view["hr"]["value"],
                "baseline": None,
                "motion": live_view["motion"]["value"],
                "motion_active": live_view["motion"]["active"],
                "alert_state": live_view["alert"]["state"],
            }
        )
        if len(history) > MAX_HISTORY_POINTS:
            st.session_state["history"] = history[-MAX_HISTORY_POINTS:]
        return

    st.session_state["live_bridge_state"] = None
    record, issues, actions = step_engine_with_row(
        engine, now, raw_row, default_source=default_source
    )
    st.session_state["last_record"] = record

    for issue in issues:
        _append_timeline_entry(now, "ADAPTER_WARNING", issue)

    for act in actions:
        ch = str(act.get("channel", "alert")).upper()
        _append_timeline_entry(
            now,
            f"MOCK_{ch}_REQUEST",
            f"Mock {ch.lower()} alert queued — no real emergency service contacted.",
        )

    if should_plot:
        adapted = adapt_engine_record(record)
        history: list[dict[str, Any]] = st.session_state.setdefault("history", [])
        history.append(
            {
                "ts": adapted["ts"],
                "hr": adapted["hr"]["value"],
                "baseline": adapted["hr"]["baseline"],
                "motion": adapted["motion"]["value"],
                "motion_active": adapted["motion"]["active"],
                "alert_state": adapted["alert"]["state"],
            }
        )
        if len(history) > MAX_HISTORY_POINTS:
            st.session_state["history"] = history[-MAX_HISTORY_POINTS:]


def _is_initial_waiting(view: dict[str, Any], history: list[dict[str, Any]], is_preview: bool) -> bool:
    return (
        not is_preview
        and len(history) == 0
        and view["device"]["age_s"] is None
        and not st.session_state.get("live_feed_active", False)
        and not st.session_state.get("simulation_enabled", False)
    )


def _render_topbar(view: dict[str, Any], is_waiting: bool) -> None:
    dev = view["device"]
    if is_waiting:
        status_pill = _badge_html("Awaiting sensor", "◷", "#F1F5F9", "#334155")
        age_text = "No readings yet"
    elif view.get("live_bridge") and dev.get("freshness") == "STALE":
        status_pill = _badge_html("TELEMETRY STALE", "!", "#FEE2E2", "#7F1D1D")
        age_text = f"Last reading {dev['age_label']}"
    elif view.get("live_bridge") and dev.get("freshness") == "UNKNOWN":
        status_pill = _badge_html("Waiting for ESP32 data", "◷", "#F1F5F9", "#334155")
        age_text = "Bridge is running"
    elif dev["connected"] is True:
        status_pill = _badge_html(f"CONNECTED • {view['mode']}", "●", "#CCFBF1", "#045C56")
        age_text = f"Updated {dev['age_label']}"
    elif dev["connected"] is False:
        status_pill = _badge_html(f"{dev['conn_label']} • {view['mode']}", "✕", "#FEE2E2", "#7F1D1D")
        age_text = f"Last seen {dev['age_label']}"
    else:
        status_pill = _badge_html("Status unknown", "?", "#F1F5F9", "#475569")
        age_text = "Last update unknown"

    caregiver = st.session_state.get("caregiver_name", "Caregiver On-Duty") or "Caregiver On-Duty"
    avatar_initials = _initials(caregiver)

    _html(
        f"""
        <div class="pg-topbar" role="banner">
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.65rem;">
                <span class="pg-badge pg-mono" style="background:#F1F5F9;color:#102A43;border:1px solid #E2E8F0;">
                    Patient: {_esc(view["patient_id"])}
                </span>
                {status_pill}
                <span class="pg-mono" style="font-size:0.82rem;color:#475569;">{_esc(age_text)}</span>
            </div>
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.75rem;">
                <span class="pg-prototype-pill">ⓘ PROTOTYPE — NOT MEDICAL</span>
                <div style="display:flex;align-items:center;gap:0.5rem;padding-left:0.65rem;border-left:1px solid #E2E8F0;">
                    <span class="pg-avatar">{_esc(avatar_initials)}</span>
                    <div style="line-height:1.2;">
                        <div style="font-size:0.84rem;font-weight:700;color:#102A43;">{_esc(caregiver)}</div>
                        <div style="font-size:0.74rem;color:#475569;">Prototype Dashboard</div>
                    </div>
                </div>
            </div>
        </div>
        """
    )


def _next_step_text(view: dict[str, Any]) -> str:
    state = view["alert"]["state"]
    if view.get("live_bridge"):
        if state == "STABLE":
            return "Showing ESP32 telemetry and its event state."
        if state == "MOVEMENT":
            return "The ESP32 reports active movement."
        if state == "PENDING_ACK":
            return "The ESP32 acknowledgement window is active; countdown is shown on the LCD."
        if state == "MESSAGE_REQUESTED":
            return "The ESP32 requested a caregiver message; Telegram status appears below."
        if state == "ACKNOWLEDGED":
            return "The ESP32 reports that the event was acknowledged."
        if state == "REPEAT_WINDOW":
            return "The ESP32 repeat-message window is counting down."
        if state == "REPEAT_READY":
            return "The ESP32 reports that the repeat-message window is ready."
        if state == "SENSOR_FAULT":
            return "Check the IMU connection; movement data is unavailable."
        if state == "OFFLINE":
            return "Telemetry is stale or offline; no current sensor values are shown."
        return f"ESP32 event state: {view.get('event_state', 'UNKNOWN')}."
    if state == "STABLE":
        return "Everything looks calm. No action needed."
    if state == "MOVEMENT":
        return "Movement in progress — heart rate is paused until movement stops."
    if state == "RECOVERY_WAIT":
        return "Movement stopped — checking for a steady pulse (up to 6 seconds)."
    if state == "PENDING_ACK":
        return "Click Confirm Check-In before the timer reaches 0s."
    if state == "MESSAGE_REQUESTED":
        return "Mock text alert queued. Click Confirm Check-In to clear."
    if state == "CALL_REQUESTED":
        return "Repeated activity detected — priority mock call queued. Click Confirm Check-In to clear."
    if state == "ACKNOWLEDGED":
        who = view["ack"]["acknowledged_by"] or "Caregiver"
        return f"Checked in by {who}. Escalation stopped."
    if state == "OFFLINE":
        return "Connection lost — old readings are never shown as current."
    return "Checking status."


def _tier_label(tier: str) -> str:
    mapping = {
        "LOW": "Activity Notice",
        "MODERATE": "Checking Signal",
        "HIGH": "Attention Needed",
        "CRITICAL": "Urgent Check",
        "OFFLINE": "Connection Lost",
    }
    return mapping.get(tier.upper(), "")


def _live_notification_summary(view: dict[str, Any]) -> tuple[str, str, str, str, str]:
    notification = view.get("notification") if isinstance(view.get("notification"), dict) else {}
    status = str(notification.get("status") or "NONE").upper()
    mode = str(view.get("notification_mode") or "UNKNOWN").upper()
    provider = str(notification.get("provider") or "notification provider")
    provider_label = {
        "TELEGRAM": "Telegram",
        "EXOTEL_SMS": "Exotel SMS",
        "EXOTEL_VOICE": "Exotel voice",
    }.get(provider.upper(), provider)

    if status == "REQUEST_ACCEPTED":
        return (
            f"Accepted by {provider_label}",
            "Request accepted",
            str(notification.get("detail") or f"{provider_label} accepted the request; recipient delivery is not confirmed."),
            "#DCFCE7",
            "#14532D",
        )
    if status == "REQUESTED":
        return ("Sending to Telegram", "Request pending", str(notification.get("detail") or "Waiting for Telegram response."), "#FEF3C7", "#78350F")
    if status == "FAILED":
        return (f"{provider_label} request failed", "Failed", str(notification.get("detail") or "The notification provider rejected or did not accept the request."), "#FEE2E2", "#7F1D1D")
    if status in {"DISABLED", "NOT_CONFIGURED"} or mode == "DISABLED":
        return ("Telegram notifications disabled", "Disabled", str(notification.get("detail") or "Configure Telegram credentials and start the bridge with --enable-notifications."), "#F1F5F9", "#475569")
    if mode == "ENABLED":
        return ("No message requested", "Notifications enabled", "Bridge notification requests are enabled; provider credentials are checked when an alert is requested.", "#E0F2FE", "#0C4A6E")
    return ("Notification status unavailable", "Unknown", "Start the local bridge to read notification status.", "#F1F5F9", "#475569")


def _render_command_banner(
    view: dict[str, Any],
    demo_timers: bool,
    is_preview: bool,
    is_waiting: bool,
) -> None:
    if is_waiting:
        col_info, col_cta = st.columns([2.6, 1.0])
        with col_info:
            _html(
                """
                <div class="pg-banner" style="background:linear-gradient(90deg, #FFFFFF 0%, rgba(204, 251, 241, 0.35) 100%);margin-bottom:0;">
                    <div style="display:flex;align-items:center;gap:0.6rem;flex-wrap:wrap;margin-bottom:0.35rem;">
                        <span style="font-size:1.35rem;font-weight:700;color:#102A43;">PulseGuard</span>
                        <span class="pg-badge" style="background:#F1F5F9;color:#334155;">◷ Ready to monitor</span>
                    </div>
                    <div style="font-size:0.92rem;color:#475569;line-height:1.5;">
                        Connect your ESP32 and start the PulseGuard bridge to view sensor readings, or start the guided demo to explore clearly labeled sample data.
                    </div>
                </div>
                """
            )
        with col_cta:
            _html('<div style="height:0.9rem;"></div>')
            if st.button("▶ Start Guided Demo", type="primary", width="stretch", key="btn_main_start_demo"):
                _create_engine_and_reset(
                    demo_timers=demo_timers,
                    scenario_id=st.session_state.get("scenario_id", "auto_cycle"),
                    simulation_enabled=True,
                )
                st.rerun()
        return

    alert = view["alert"]
    ack = view["ack"]
    state = alert["state"]
    theme = get_state_theme(state)

    ack_needed = bool(ack["required"] or state in {"PENDING_ACK", "MESSAGE_REQUESTED", "CALL_REQUESTED"})
    state_label = theme["label"]
    if view.get("live_bridge") and state == "MESSAGE_REQUESTED":
        state_label = "Caregiver Message Requested"
    state_badge = _badge_html(state_label, theme["icon"], theme["badge_bg"], theme["badge_fg"])
    tier_txt = _tier_label(alert["tier"])
    tier_badge = _badge_html(tier_txt, "⚑", "#F1F5F9", "#334155") if tier_txt else ""

    secs = ack["seconds_left"]
    countdown_txt = f"{secs:.0f}s left" if (ack_needed and secs is not None) else ""
    if view.get("live_bridge"):
        timer_speed = "ESP32 timers: 6s ACK / 3m repeat window"
    else:
        timer_speed = "Fast Demo (20s / 30s)" if demo_timers else "Standard (5m / 5m)"

    col_banner, col_btn = st.columns([2.6, 1.0])
    with col_banner:
        countdown_html = (
            f'<span class="pg-mono" style="font-size:1.25rem;font-weight:700;color:#B45309;">⏱ {countdown_txt}</span>'
            if countdown_txt
            else ""
        )
        _html(
            f"""
            <div class="pg-banner" style="background:{theme['bg']};border:1.5px solid {theme['border']};margin-bottom:0;">
                <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0.5rem;margin-bottom:0.4rem;">
                    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.5rem;">
                        <span style="font-size:1.25rem;font-weight:700;color:#102A43;">PulseGuard</span>
                        {state_badge}
                        {tier_badge}
                    </div>
                    {countdown_html}
                </div>
                <div style="font-size:1.0rem;font-weight:600;color:#102A43;line-height:1.4;margin-bottom:0.25rem;">
                    {_esc(alert['reason'])}
                </div>
                <div style="font-size:0.86rem;color:#475569;">
                    <strong>Next step:</strong> {_esc(_next_step_text(view))} &bull; Response speed: {_esc(timer_speed)}
                </div>
            </div>
            """
        )

    with col_btn:
        _html('<div style="height:0.6rem;"></div>')
        repeat_ready = view.get("live_bridge") and state == "REPEAT_READY"
        can_start_repeat = repeat_ready and view.get("finger") is True
        btn_type = "primary" if (ack_needed or can_start_repeat) else "secondary"
        btn_label = (
            "▶ Start Repeat Test Event" if repeat_ready
            else ("✓ Confirm Check-In (PRESS ACK)" if ack_needed else "✓ No Check-In Needed")
        )
        if st.button(
            btn_label,
            type=btn_type,
            width="stretch",
            disabled=(is_preview or (not can_start_repeat if repeat_ready else not ack_needed)),
            key="repeat_event_button" if repeat_ready else "ack_button",
        ):
            now = float(st.session_state["sim_ts"])
            who = st.session_state.get("caregiver_name", "Caregiver On-Duty")
            if st.session_state.get("bridge_active", False):
                command = "SIM_EVENT" if repeat_ready else "ACK"
                code, msg = send_bridge_command(command)
                if code == 202 and command == "ACK":
                    st.session_state["bridge_ack_pending"] = True
                    _append_bridge_timeline_entry(now, "BRIDGE_ACK_QUEUED", "ACK queued to bridge (202); awaiting PATIENT_ACK from device.")
                elif code == 202:
                    _append_bridge_timeline_entry(now, "SIM_EVENT_QUEUED", "Repeat test event command queued; firmware will start it only if its cooldown and finger checks pass.")
                else:
                    _append_bridge_timeline_entry(now, "ADAPTER_WARNING", f"Bridge {command} returned {code or 'error'}: {msg}")
            else:
                st.session_state["last_record"] = st.session_state["engine"].acknowledge(now, who or "Caregiver")
            st.rerun()
        if repeat_ready:
            st.caption("Starts the repeat synthetic test only when the ESP32 confirms the three-minute window and finger contact.")
        if not ack_needed and ack["acknowledged_by"]:
            st.caption(f"Checked in by: {ack['acknowledged_by']}")


def _render_kpi_row(view: dict[str, Any], demo_timers: bool, is_waiting: bool) -> None:
    hr = view["hr"]
    mot = view["motion"]
    ack = view["ack"]
    esc = view["escalation"]

    k1, k2, k3, k4 = st.columns(4)

    # KPI 1: Heart Rate
    with k1:
        quality_plain = QUALITY_LABELS.get(hr["quality"], "Unknown")
        baseline_str = f"{hr['baseline']:.0f} BPM" if (not is_waiting and hr["baseline"] is not None) else "Not yet set"
        if view.get("live_bridge"):
            hr_sub = hr["status_note"]
        else:
            hr_sub = (
                f"{hr['status_note']} · Baseline: {baseline_str}"
                if (not is_waiting and hr["value"] is None and hr["status_note"] in {"SIGNAL UNAVAILABLE", "DEVICE OFFLINE"})
                else f"Baseline: {baseline_str} · {quality_plain}"
            )
        _html(
            f"""
            <div class="pg-kpi-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="pg-metric-label">Heart rate</span>
                    <span class="pg-icon-box" style="background:#CCFBF1;color:#045C56;">♥</span>
                </div>
                <div style="display:flex;align-items:baseline;gap:0.55rem;flex-wrap:wrap;margin:0.35rem 0;">
                    <span class="pg-kpi-value pg-mono">{_esc(hr["display"])}</span>
                    {_source_badge(hr["source"])}
                </div>
                <div style="font-size:0.82rem;color:#475569;">{_esc(hr_sub)}</div>
            </div>
            """
        )

    # KPI 2: Movement & Pulse Check
    with k2:
        if is_waiting:
            mot_val = "Waiting"
            mot_pill = _badge_html("Awaiting sensor", "◷", "#F1F5F9", "#334155")
            mot_sub = "No movement readings yet"
            icon_bg, icon_fg = "#F1F5F9", "#475569"
        else:
            mot_val = "Moving" if mot["active"] else ("Quiet" if mot["active"] is False else "Unknown")
            if view.get("live_bridge"):
                if view.get("imu_ok") is True:
                    mot_pill = _badge_html("IMU online", "✓", "#DCFCE7", "#14532D")
                elif view.get("imu_ok") is False:
                    mot_pill = _badge_html("IMU offline", "!", "#FEE2E2", "#7F1D1D")
                else:
                    mot_pill = _badge_html("IMU status unknown", "?", "#F1F5F9", "#475569")
                finger_label = "finger detected" if view.get("finger") is True else ("no finger" if view.get("finger") is False else "finger unknown")
                mot_sub = f"{finger_label} · movement source: {mot['source']} · {format_ts_label(view['ts'])}"
            else:
                mot_pill = (
                    _badge_html("Pulse steady", "✓", "#DCFCE7", "#14532D")
                    if hr["recovered"]
                    else _badge_html("Pulse settling", "◷", "#FEF3C7", "#78350F")
                )
                mot_sub = f"Source: {mot['source']} · {format_ts_label(view['ts'])}"
            icon_bg, icon_fg = ("#FEF3C7", "#78350F") if mot["active"] else ("#E0F2FE", "#0C4A6E")

        _html(
            f"""
            <div class="pg-kpi-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="pg-metric-label">Movement sensor</span>
                    <span class="pg-icon-box" style="background:{icon_bg};color:{icon_fg};">∿</span>
                </div>
                <div style="display:flex;align-items:baseline;gap:0.55rem;flex-wrap:wrap;margin:0.35rem 0;">
                    <span class="pg-kpi-value" style="font-size:1.95rem;">{_esc(mot_val)}</span>
                    {mot_pill}
                </div>
                <div style="font-size:0.82rem;color:#475569;">{_esc(mot_sub)}</div>
            </div>
            """
        )

    # KPI 3: Response Timer
    with k3:
        ack_needed = bool(ack["required"] or view["alert"]["state"] in {"PENDING_ACK", "MESSAGE_REQUESTED", "CALL_REQUESTED"})
        secs = ack["seconds_left"]
        if view.get("live_bridge"):
            repeat_s = view.get("repeat_remaining_s")
            timer_val = (
                f"{secs:.0f}s" if ack_needed and secs is not None
                else "ACK" if ack_needed
                else f"{int(repeat_s // 60):02d}:{int(repeat_s % 60):02d}" if repeat_s and repeat_s > 0
                else "READY" if view.get("event_state") == "CALL_READY"
                else "--"
            )
            speed_pill = _badge_html("ESP32: 6s / 3m", "◷", "#E0F2FE", "#0C4A6E")
            timer_sub = (
                "ACK countdown shown on device LCD" if ack_needed
                else "Repeat-message window" if repeat_s and repeat_s > 0
                else "Repeat-message window ready" if view.get("event_state") == "CALL_READY"
                else "No active device timer"
            )
        else:
            timer_val = f"{secs:.0f}s" if (ack_needed and secs is not None) else ("Done" if ack["acknowledged_by"] else "--")
            speed_pill = _badge_html("Fast Demo (20s)" if demo_timers else "Standard (5m)", "◷", "#E0F2FE", "#0C4A6E")
            timer_sub = "Confirm Check-In needed" if ack_needed else ("Checked in" if ack["acknowledged_by"] else "No active countdown")
        _html(
            f"""
            <div class="pg-kpi-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="pg-metric-label">Response timer</span>
                    <span class="pg-icon-box" style="background:#E0F2FE;color:#0C4A6E;">◷</span>
                </div>
                <div style="display:flex;align-items:baseline;gap:0.55rem;flex-wrap:wrap;margin:0.35rem 0;">
                    <span class="pg-kpi-value pg-mono">{_esc(timer_val)}</span>
                    {speed_pill}
                </div>
                <div style="font-size:0.82rem;color:#475569;">{_esc(timer_sub)}</div>
            </div>
            """
        )

    # KPI 4: Live Telegram status or simulator mock alerts
    with k4:
        if view.get("live_bridge"):
            title, value, detail, box_bg, box_fg = _live_notification_summary(view)
            esc_pill = _badge_html(str((view.get("notification") or {}).get("provider") or "ROUTE"), "✉", box_bg, box_fg)
            icon = "✉"
        else:
            title = "Mock alerts"
            active_alerts = int(esc["message"] != "NONE") + int(esc["call"] != "NONE")
            value = str(active_alerts)
            detail = "Mock only — no 911 contacted"
            if esc["call"] != "NONE":
                esc_pill = _badge_html(esc["call_label"], "☎", "#FEE2E2", "#7F1D1D")
                box_bg, box_fg = "#FEE2E2", "#7F1D1D"
            elif esc["message"] != "NONE":
                esc_pill = _badge_html(esc["message_label"], "✉", "#FEF3C7", "#78350F")
                box_bg, box_fg = "#FEF3C7", "#78350F"
            else:
                esc_pill = _badge_html("No alerts sent", "✓", "#DCFCE7", "#14532D")
                box_bg, box_fg = "#F1F5F9", "#475569"
            icon = "⚑"

        _html(
            f"""
            <div class="pg-kpi-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="pg-metric-label">{_esc(title)}</span>
                    <span class="pg-icon-box" style="background:{box_bg};color:{box_fg};">{icon}</span>
                </div>
                <div style="display:flex;align-items:baseline;gap:0.55rem;flex-wrap:wrap;margin:0.35rem 0;">
                    <span class="pg-kpi-value pg-mono" style="font-size:1.05rem;">{_esc(value)}</span>
                    {esc_pill}
                </div>
                <div style="font-size:0.82rem;color:#475569;">{_esc(detail)}</div>
            </div>
            """
        )


def _render_trend_panel(
    view: dict[str, Any],
    history: list[dict[str, Any]],
    is_waiting: bool,
) -> None:
    _html('<div style="height:0.65rem;"></div>')
    if is_waiting:
        _html(
            """
            <div class="pg-card pg-setup-card">
                <div class="pg-setup-heading">Get started with PulseGuard</div>
                <div class="pg-setup-steps">
                    <div class="pg-setup-step"><span class="pg-setup-number">1</span><div><strong>Connect the wearable</strong><br><span>Plug your ESP32 into this computer.</span></div></div>
                    <div class="pg-setup-step"><span class="pg-setup-number">2</span><div><strong>Start the hardware bridge</strong><br><span>It sends readings from the device to this dashboard.</span></div></div>
                    <div class="pg-setup-step"><span class="pg-setup-number">3</span><div><strong>Explore the dashboard</strong><br><span>Or choose Start Demo to view sample readings marked SIMULATED.</span></div></div>
                </div>
            </div>
            """
        )
        with st.expander("Hardware connection instructions"):
            st.markdown(
                """
                1. Start the bridge from the folder containing `pulseguard_bridge.py`:
                   `python .\\pulseguard_bridge.py --port COM5`
                2. Replace `COM5` with the serial port assigned to your ESP32.
                3. Keep the bridge running while this dashboard is open. It connects locally at `127.0.0.1:8765`.

                If you do not have the wearable connected, select **Start Guided Demo**. Demo readings are synthetic and are not patient data.
                """
            )
        return

    hr = view["hr"]
    _html(
        """
        <div class="pg-card" style="padding-bottom:0.4rem;">
            <div style="font-size:1.1rem;font-weight:700;color:#102A43;">Heart rate &amp; movement flow</div>
            <div style="font-size:0.84rem;color:#475569;">Two signals share time, with separate scales for BPM and movement intensity.</div>
        </div>
        """
    )
    st_iframe("app/static/live_chart.html", height=430, scrolling=False)


def _render_activity_panel(view: dict[str, Any], is_preview: bool, is_waiting: bool) -> None:
    if is_waiting:
        _html(
            '<div class="pg-card" style="margin-top:0.65rem;color:#475569;">Sensor activity and alert history will appear here when readings arrive.</div>'
        )
        return

    esc = view["escalation"]
    if view.get("live_bridge"):
        title, value, detail, box_bg, box_fg = _live_notification_summary(view)
        provider = str((view.get("notification") or {}).get("provider") or "ROUTE")
        _html(
            f"""
            <div class="pg-card" style="margin-top:0.65rem;margin-bottom:0.85rem;">
                <div style="font-size:1.05rem;font-weight:700;color:#102A43;">Caregiver message status</div>
                <div style="font-size:0.82rem;color:#475569;margin:0.25rem 0 0.75rem;">Device event and notification provider status</div>
                <div style="background:#F8FAFC;padding:0.7rem;border-radius:10px;border:1px solid #E2E8F0;">
                    {_badge_html(value, "✉", box_bg, box_fg)}
                    <div style="font-size:0.9rem;font-weight:650;color:#102A43;margin-top:0.45rem;">{_esc(provider)} · {_esc(title)}</div>
                    <div style="font-size:0.82rem;color:#475569;margin-top:0.25rem;">{_esc(detail)}</div>
                </div>
            </div>
            """
        )
    else:
        msg_icon, msg_bg, msg_fg = get_source_badge_style(
            "SIMULATED" if esc["message"] in {"NONE", "NOT_CONFIGURED"} else ("LIVE" if esc["message"] == "SENT" else "OFFLINE")
        )
        call_icon, call_bg, call_fg = get_source_badge_style(
            "SIMULATED" if esc["call"] in {"NONE", "NOT_CONFIGURED"} else ("LIVE" if esc["call"] == "SENT" else "OFFLINE")
        )
        _html(
            f"""
            <div class="pg-card" style="margin-top:0.65rem;margin-bottom:0.85rem;">
                <div style="font-size:1.05rem;font-weight:700;color:#102A43;">Mock caregiver escalation</div>
                <div style="font-size:0.82rem;color:#475569;margin-bottom:0.75rem;">Simulated alert channel status (prototype only)</div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:0.6rem;">
                    <div style="background:#F8FAFC;padding:0.6rem 0.7rem;border-radius:10px;border:1px solid #E2E8F0;">
                        <div style="font-size:0.78rem;color:#475569;margin-bottom:0.25rem;">Text alert</div>
                        {_badge_html(esc['message_label'], msg_icon, msg_bg, msg_fg)}
                    </div>
                    <div style="background:#F8FAFC;padding:0.6rem 0.7rem;border-radius:10px;border:1px solid #E2E8F0;">
                        <div style="font-size:0.78rem;color:#475569;margin-bottom:0.25rem;">Phone call</div>
                        {_badge_html(esc['call_label'], call_icon, call_bg, call_fg)}
                    </div>
                </div>
            </div>
            """
        )

    events = list(view["events"])
    if not is_preview:
        extra_key = "bridge_timeline" if view.get("live_bridge") else "timeline_extra"
        events.extend(st.session_state.get(extra_key, []))
    events.sort(key=lambda e: e["ts"] if e["ts"] is not None else -1.0, reverse=True)
    rows_html: list[str] = []
    for ev in events[:5]:
        raw_type = ev["type"]
        friendly_label = EVENT_TYPE_LABELS.get(raw_type, raw_type.replace("_", " ").title())
        if "CALL" in raw_type or "OFFLINE" in raw_type or "FAIL" in raw_type:
            bg, fg, icon = "#FEE2E2", "#7F1D1D", "!"
        elif "ACK" in raw_type or "STABLE" in raw_type or "RECONNECTED" in raw_type or "DETECTED" in raw_type:
            bg, fg, icon = "#DCFCE7", "#14532D", "✓"
        elif "MOVEMENT" in raw_type or "RECOVERY" in raw_type or "PENDING" in raw_type or "WARNING" in raw_type:
            bg, fg, icon = "#FEF3C7", "#78350F", "▲"
        else:
            bg, fg, icon = "#F1F5F9", "#334155", "•"
        rows_html.append(
            f'<div class="pg-timeline-row">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">'
            f'{_badge_html(friendly_label, icon, bg, fg)}'
            f'<span class="pg-mono" style="font-size:0.78rem;color:#475569;">{_esc(format_ts_label(ev["ts"]))}</span>'
            f'</div>'
            f'<div style="font-size:0.84rem;color:#102A43;">{_esc(ev["detail"])}</div>'
            f'</div>'
        )
    body_html = "".join(rows_html) if rows_html else '<div style="font-size:0.86rem;color:#475569;">No activity yet.</div>'
    _html(
        f"""
        <div class="pg-card">
            <div style="font-size:1.05rem;font-weight:700;color:#102A43;margin-bottom:0.15rem;">Recent activity</div>
            <div style="font-size:0.82rem;color:#475569;margin-bottom:0.7rem;">Timestamped readings, alerts, and check-ins</div>
            {body_html}
        </div>
        """
    )


def _render_sidebar() -> None:
    with st.sidebar:
        _html(
            """
            <div style="display:flex;align-items:center;gap:0.65rem;padding-bottom:0.75rem;border-bottom:1px solid #E2E8F0;margin-bottom:0.85rem;">
                <div style="width:36px;height:36px;border-radius:10px;background:#1D6A63;color:#FFFFFF;display:flex;align-items:center;justify-content:center;font-size:18px;font-weight:700;">
                    ∿
                </div>
                <div>
                    <div style="font-size:1.05rem;font-weight:700;color:#102A43;line-height:1.15;">PulseGuard</div>
                    <div style="font-size:0.78rem;color:#475569;">Wearable Prototype</div>
                </div>
            </div>
            """
        )

        live_active = bool(st.session_state.get("live_feed_active", False))
        sim_active = bool(st.session_state.get("simulation_enabled", False))
        demo_val = bool(st.session_state.get("demo_timers", False))

        st.text_input(
            "Caregiver name",
            key="caregiver_name",
            placeholder="e.g., Hannah Lin, RN",
        )

        demo_toggle = st.toggle(
            "Demo timers (compressed)",
            value=demo_val,
            key="demo_timers_toggle",
            help="Off: 5 min response window. On: 20s fast demo response window.",
        )
        if demo_toggle != demo_val:
            _create_engine_and_reset(
                demo_timers=demo_toggle,
                scenario_id=st.session_state.get("scenario_id", "auto_cycle"),
                simulation_enabled=sim_active,
            )
            st.rerun()

        st.markdown("---")
        scen_ids = list(SCENARIO_DEFINITIONS.keys())
        cur_scen = st.session_state.get("scenario_id", "auto_cycle")
        selected_scen = st.selectbox(
            "Walkthrough scenario",
            options=scen_ids,
            index=scen_ids.index(cur_scen) if cur_scen in scen_ids else 0,
            format_func=lambda k: SCENARIO_DEFINITIONS[k]["label"],
            key="scenario_select",
        )
        st.caption(SCENARIO_DEFINITIONS[selected_scen]["description"])

        if selected_scen != cur_scen:
            _create_engine_and_reset(
                demo_timers=demo_toggle,
                scenario_id=selected_scen,
                simulation_enabled=sim_active,
            )
            st.rerun()

        c_start, c_stop = st.columns(2)
        with c_start:
            if st.button("▶ Start Simulation", type="primary", width="stretch", key="btn_start_sim"):
                _create_engine_and_reset(
                    demo_timers=demo_toggle,
                    scenario_id=selected_scen,
                    simulation_enabled=True,
                )
                st.rerun()
        with c_stop:
            if st.button("⏹ Clear Chart", width="stretch", key="btn_clear_chart"):
                _create_engine_and_reset(
                    demo_timers=demo_toggle,
                    scenario_id=selected_scen,
                    simulation_enabled=False,
                )
                st.rerun()

        # Prototype status card
        bridge_active = bool(st.session_state.get("bridge_active", False))
        if bridge_active:
            st_pill_bg, st_pill_fg, st_pill_txt, pct = "#DCFCE7", "#14532D", "Bridge 8765", 100
        elif live_active:
            st_pill_bg, st_pill_fg, st_pill_txt, pct = "#DCFCE7", "#14532D", "Live feed", 100
        elif sim_active:
            st_pill_bg, st_pill_fg, st_pill_txt, pct = "#CCFBF1", "#045C56", "Demo active", 65
        else:
            st_pill_bg, st_pill_fg, st_pill_txt, pct = "#F1F5F9", "#334155", "Waiting", 15

        timer_txt = "Fast Demo · 20s / 30s" if demo_toggle else "Standard · 5m / 5m"
        _html(
            f"""
            <div class="pg-shift-card">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">
                    <span style="font-size:0.78rem;color:#475569;">Monitor status</span>
                    <span class="pg-badge" style="background:{st_pill_bg};color:{st_pill_fg};font-size:0.74rem;">{_esc(st_pill_txt)}</span>
                </div>
                <div style="font-size:0.86rem;font-weight:700;color:#102A43;margin-bottom:0.45rem;">{_esc(timer_txt)}</div>
                <div style="width:100%;height:6px;border-radius:9999px;background:#CBD5E1;overflow:hidden;margin-bottom:0.35rem;">
                    <div style="height:100%;width:{pct}%;border-radius:9999px;background:#1D6A63;"></div>
                </div>
                <div class="pg-mono" style="font-size:0.74rem;color:#475569;">Synthetic patient · No 911</div>
            </div>
            """
        )

        st.write("")
        with st.expander("Developer & QA Tools"):
            if st.session_state.get("using_stub", True):
                st.caption("Backend: Built-in demo stub (`mock_engine.py`, awaiting `engine.py`).")
            else:
                st.caption("Backend: `engine.py` active.")

            c_pause, c_step = st.columns(2)
            with c_pause:
                paused = st.session_state.get("paused", False)
                if st.button("▶ Resume" if paused else "⏸ Pause", width="stretch", key="btn_pause"):
                    st.session_state["paused"] = not paused
                    st.rerun()
            with c_step:
                if st.button("Step +1s", width="stretch", key="btn_step"):
                    st.session_state["mock_preview"] = "Live / Device Feed"
                    st.session_state["simulation_enabled"] = True
                    _advance_one_tick()
                    st.rerun()

            if st.button("Inject Malformed Row", width="stretch", key="btn_malformed"):
                st.session_state["mock_preview"] = "Live / Device Feed"
                _advance_one_tick(
                    custom_raw_row={"bpm": "bad_value", "motionactive": "maybe"},
                    inject_custom=True,
                )
                st.rerun()

            preview_options = ["Live / Device Feed"] + list(get_mock_state_records().keys())
            cur_prev = st.session_state.get("mock_preview", "Live / Device Feed")
            selected_preview = st.selectbox(
                "Preview Alert State",
                options=preview_options,
                index=preview_options.index(cur_prev) if cur_prev in preview_options else 0,
                key="mock_preview_select",
            )
            st.session_state["mock_preview"] = selected_preview

            st.caption("Simulate provider delivery response:")
            is_prev = selected_preview != "Live / Device Feed"
            b1, b2 = st.columns(2)
            with b1:
                if st.button("Text Sent", width="stretch", disabled=is_prev, key="sim_msg_ok"):
                    st.session_state["last_record"] = st.session_state["engine"].notify_result(
                        float(st.session_state["sim_ts"]), "message", True
                    )
                    st.rerun()
                if st.button("Call Sent", width="stretch", disabled=is_prev, key="sim_call_ok"):
                    st.session_state["last_record"] = st.session_state["engine"].notify_result(
                        float(st.session_state["sim_ts"]), "call", True
                    )
                    st.rerun()
            with b2:
                if st.button("Text Failed", width="stretch", disabled=is_prev, key="sim_msg_fail"):
                    st.session_state["last_record"] = st.session_state["engine"].notify_result(
                        float(st.session_state["sim_ts"]), "message", False
                    )
                    st.rerun()
                if st.button("Call Failed", width="stretch", disabled=is_prev, key="sim_call_fail"):
                    st.session_state["last_record"] = st.session_state["engine"].notify_result(
                        float(st.session_state["sim_ts"]), "call", False
                    )
                    st.rerun()


def _get_dashboard_snapshot(advance: bool = False) -> tuple[Any, list[dict[str, Any]], bool]:
    preview_key = st.session_state.get("mock_preview", "Live / Device Feed")
    is_preview = preview_key != "Live / Device Feed"

    if is_preview:
        mock_records = get_mock_state_records(base_ts=float(st.session_state["sim_ts"]))
        raw_record = mock_records[preview_key]
        history = build_mock_history_for_state(preview_key, base_ts=float(st.session_state["sim_ts"]))
        view = adapt_engine_record(raw_record)
    else:
        if advance and not st.session_state.get("paused", False):
            _advance_one_tick()
        history = st.session_state.get("history", [])
        live_state = st.session_state.get("live_bridge_state")
        if st.session_state.get("bridge_active") and isinstance(live_state, dict):
            view = adapt_bridge_state(
                live_state,
                notification=st.session_state.get("bridge_notification"),
                now=time.time(),
            )
        else:
            view = adapt_engine_record(st.session_state.get("last_record", {}))

    return view, history, is_preview


@st.fragment(run_every=1)
def _render_live_dashboard() -> None:
    view, history, is_preview = _get_dashboard_snapshot(advance=True)
    is_waiting = _is_initial_waiting(view, history, is_preview)
    demo_timers = bool(st.session_state.get("demo_timers", False))

    _render_topbar(view, is_waiting=is_waiting)
    _render_command_banner(view, demo_timers=demo_timers, is_preview=is_preview, is_waiting=is_waiting)
    _html('<div style="height:0.65rem;"></div>')
    _render_kpi_row(view, demo_timers=demo_timers, is_waiting=is_waiting)
    publish_live_trend_data(
        history,
        current_baseline=None if is_waiting else view["hr"]["baseline"],
        current_hr=view["hr"]["value"],
        hr_source=view["hr"]["source"],
    )


@st.fragment(run_every=2)
def _render_live_activity_panel() -> None:
    view, history, is_preview = _get_dashboard_snapshot()
    is_waiting = _is_initial_waiting(view, history, is_preview)
    _render_activity_panel(view, is_preview=is_preview, is_waiting=is_waiting)


def _render_live_workspace() -> None:
    view, history, is_preview = _get_dashboard_snapshot()
    is_waiting = _is_initial_waiting(view, history, is_preview)
    col_chart, col_side = st.columns([1.65, 1.0])
    with col_chart:
        _render_trend_panel(view, history, is_waiting=is_waiting)
    with col_side:
        _render_live_activity_panel()


def main() -> None:
    st.set_page_config(
        page_title="PulseGuard — Wearable Prototype",
        page_icon="📟",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _html(GLOBAL_CSS)
    _init_session_state()
    _render_sidebar()
    _render_live_dashboard()
    _render_live_workspace()


if __name__ == "__main__":
    main()
