"""Plotly dual-panel trend chart for PulseGuard's light dashboard surface.

- White chart canvas (#FFFFFF), subtle #E2E8F0 dashed gridlines, #102A43/#475569 text
- Teal heart-rate trace with a soft baseline reference band
- Visible gaps (`connectgaps=False`) whenever pulse is unavailable (never drops to 0)
- Distinct pastel status bands across both panels so state transitions are effortless to read
- Synchronized movement activity bars underneath (#B45309 amber when active, #CBD5E1 when quiet)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots

OCCASION_BAND_STYLE: dict[str, tuple[str, str, str]] = {
    "MOVEMENT": ("rgba(254, 243, 199, 0.72)", "#78350F", "Movement"),
    "RECOVERY_WAIT": ("rgba(224, 242, 254, 0.72)", "#0C4A6E", "Checking Pulse"),
    "PENDING_ACK": ("rgba(253, 230, 138, 0.55)", "#92400E", "Check-In Needed"),
    "MESSAGE_REQUESTED": ("rgba(254, 226, 226, 0.70)", "#7F1D1D", "Text Alert"),
    "CALL_REQUESTED": ("rgba(254, 202, 202, 0.75)", "#7F1D1D", "Priority Call"),
    "ACKNOWLEDGED": ("rgba(204, 251, 241, 0.60)", "#045C56", "Checked In"),
    "OFFLINE": ("rgba(254, 226, 226, 0.60)", "#7F1D1D", "Offline"),
}


def format_ts_label(ts: float | None) -> str:
    """Format epoch seconds to crisp local HH:MM:SS time."""
    if ts is None:
        return "Not yet connected"
    try:
        val = float(ts)
        if val <= 0:
            return "--:--:--"
        return datetime.fromtimestamp(val, tz=timezone.utc).astimezone().strftime("%H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "--:--:--"


def _to_local_dt(ts: float | None, fallback_idx: int = 0) -> datetime:
    try:
        if ts is None or float(ts) <= 0:
            return datetime.now().astimezone() + timedelta(seconds=fallback_idx)
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone()
    except (OSError, OverflowError, ValueError):
        return datetime.now().astimezone() + timedelta(seconds=fallback_idx)


def _extract_occasion_spans(
    history: list[dict[str, Any]],
) -> list[tuple[int, int, str]]:
    """Group consecutive history points sharing the same alert_state into (start_idx, end_idx, state)."""
    spans: list[tuple[int, int, str]] = []
    if not history:
        return spans

    cur_state = str(history[0].get("alert_state") or "STABLE").upper()
    start_idx = 0
    for idx in range(1, len(history)):
        st = str(history[idx].get("alert_state") or "STABLE").upper()
        if st != cur_state:
            spans.append((start_idx, idx - 1, cur_state))
            cur_state = st
            start_idx = idx
    spans.append((start_idx, len(history) - 1, cur_state))
    return spans


def build_trend_figure(
    history: list[dict[str, Any]],
    current_baseline: float | None = 72.0,
    current_hr: float | None = None,
    hr_source: str = "SIMULATED",
) -> go.Figure:
    """Build synchronized Heart Rate + Movement Plotly figure on a clean white card."""
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.11,
        row_heights=[0.66, 0.34],
        subplot_titles=(
            "Heart Rate (BPM) & Baseline Reference Band",
            "Movement Intensity (0–1 scale)",
        ),
    )

    if not history:
        fig.add_trace(
            go.Scatter(x=[], y=[], mode="lines", name="Heart Rate", showlegend=False),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Bar(x=[], y=[], name="Movement", showlegend=False),
            row=2,
            col=1,
        )
        fig.add_annotation(
            text="No readings yet — connect a device or click Start Guided Demo above",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.68,
            showarrow=False,
            font=dict(size=14, color="#475569"),
        )
        valid_baselines: list[float] = []
        numeric_hrs: list[float] = []
    else:
        x_vals = [_to_local_dt(pt.get("ts"), idx) for idx, pt in enumerate(history)]
        hr_vals = [
            float(pt["hr"]) if pt.get("hr") is not None and float(pt["hr"]) > 0 else None
            for pt in history
        ]
        baseline_vals = [
            float(pt["baseline"])
            if pt.get("baseline") is not None
            else (float(current_baseline) if current_baseline is not None else None)
            for pt in history
        ]
        motion_vals = [
            float(pt["motion"]) if pt.get("motion") is not None else None
            for pt in history
        ]
        motion_active_flags = [bool(pt.get("motion_active", False)) for pt in history]

        valid_baselines = [b for b in baseline_vals if b is not None]
        if valid_baselines:
            upper_band = [b + 8.0 if b is not None else None for b in baseline_vals]
            lower_band = [max(25.0, b - 8.0) if b is not None else None for b in baseline_vals]

            fig.add_trace(
                go.Scatter(
                    x=x_vals,
                    y=upper_band,
                    mode="lines",
                    line=dict(width=0),
                    showlegend=False,
                    hoverinfo="skip",
                ),
                row=1,
                col=1,
            )
            fig.add_trace(
                go.Scatter(
                    x=x_vals,
                    y=lower_band,
                    mode="lines",
                    line=dict(width=0),
                    fill="tonexty",
                    fillcolor="rgba(29, 106, 99, 0.10)",
                    name="Baseline Reference Band",
                    hoverinfo="skip",
                ),
                row=1,
                col=1,
            )
            fig.add_trace(
                go.Scatter(
                    x=x_vals,
                    y=baseline_vals,
                    mode="lines",
                    line=dict(color="rgba(29, 106, 99, 0.55)", width=1.5, dash="dash"),
                    name="Resting Baseline",
                    connectgaps=True,
                    hovertemplate="Baseline: %{y:.0f} BPM<extra></extra>",
                ),
                row=1,
                col=1,
            )

        line_color = "#0369A1" if hr_source == "LIVE" else "#1D6A63"
        src_label = "Live" if hr_source == "LIVE" else ("Replay" if hr_source == "REPLAY" else "Demo")
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=hr_vals,
                mode="lines+markers",
                line=dict(color=line_color, width=2.8),
                marker=dict(size=6, color="#FFFFFF", line=dict(color=line_color, width=2.2)),
                connectgaps=False,
                name=f"Heart Rate ({src_label})",
                hovertemplate="Time: %{x|%H:%M:%S}<br>Heart Rate: %{y:.0f} BPM<extra></extra>",
            ),
            row=1,
            col=1,
        )

        if current_hr is not None and current_hr > 0 and x_vals:
            last_valid_idx = None
            for idx in range(len(hr_vals) - 1, -1, -1):
                if hr_vals[idx] is not None:
                    last_valid_idx = idx
                    break
            if last_valid_idx is not None:
                fig.add_trace(
                    go.Scatter(
                        x=[x_vals[last_valid_idx]],
                        y=[hr_vals[last_valid_idx]],
                        mode="markers+text",
                        text=[f"{hr_vals[last_valid_idx]:.0f} BPM"],
                        textposition="top center",
                        textfont=dict(color="#102A43", size=12),
                        marker=dict(
                            size=12,
                            color=line_color,
                            line=dict(color="#FFFFFF", width=2),
                        ),
                        showlegend=False,
                        hovertemplate="Latest: %{y:.0f} BPM<extra></extra>",
                    ),
                    row=1,
                    col=1,
                )

        quiet_motion = [
            value if value is not None and not active else None
            for value, active in zip(motion_vals, motion_active_flags)
        ]
        active_motion = [
            value if value is not None and active else None
            for value, active in zip(motion_vals, motion_active_flags)
        ]
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=quiet_motion,
                mode="lines",
                line=dict(color="#94A3B8", width=2),
                fill="tozeroy",
                fillcolor="rgba(148, 163, 184, 0.18)",
                connectgaps=False,
                name="Quiet movement",
                hovertemplate="Time: %{x|%H:%M:%S}<br>Movement intensity: %{y:.2f}<extra></extra>",
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=active_motion,
                mode="lines+markers",
                line=dict(color="#D97706", width=3.5),
                marker=dict(size=6, color="#F59E0B", line=dict(color="#FFFFFF", width=1.5)),
                fill="tozeroy",
                fillcolor="rgba(245, 158, 11, 0.28)",
                connectgaps=False,
                name="Movement burst",
                hovertemplate="Time: %{x|%H:%M:%S}<br>Movement intensity: %{y:.2f}<extra></extra>",
            ),
            row=2,
            col=1,
        )

        for start_idx, end_idx, state in _extract_occasion_spans(history):
            if state not in OCCASION_BAND_STYLE:
                continue
            fillcolor, textcolor, short_label = OCCASION_BAND_STYLE[state]
            x0 = x_vals[start_idx] - timedelta(milliseconds=450)
            x1 = x_vals[end_idx] + timedelta(milliseconds=450)
            span_len = end_idx - start_idx + 1
            vrect_kwargs: dict[str, Any] = dict(
                x0=x0,
                x1=x1,
                fillcolor=fillcolor,
                line_width=0,
                layer="below",
            )
            if span_len >= 3:
                fig.add_vrect(
                    **vrect_kwargs,
                    annotation_text=short_label,
                    annotation_position="top left",
                    annotation_font=dict(size=12, color=textcolor),
                    row=1,
                    col=1,
                )
            else:
                fig.add_vrect(**vrect_kwargs, row=1, col=1)
            fig.add_vrect(**vrect_kwargs, row=2, col=1)

        numeric_hrs = [v for v in hr_vals if v is not None] + valid_baselines

    if numeric_hrs:
        y_min = max(30, min(numeric_hrs) - 15)
        y_max = min(220, max(numeric_hrs) + 22)
    else:
        y_min, y_max = 45, 130

    fig.update_layout(
        height=410,
        uirevision="pulseguard-live-trends",
        margin=dict(l=52, r=20, t=58, b=36),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color="#102A43", family='"Segoe UI", system-ui, sans-serif', size=12),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.08,
            xanchor="left",
            x=0.0,
            bgcolor="rgba(248, 250, 252, 0.9)",
            bordercolor="#E2E8F0",
            borderwidth=1,
            font=dict(size=12, color="#475569"),
        ),
        hovermode="x unified",
        bargap=0.25,
    )

    for ann in fig.layout.annotations:
        if ann.text and ("Heart Rate" in ann.text or "Movement Intensity" in ann.text):
            ann.font.size = 13
            ann.font.color = "#102A43"
            ann.xanchor = "left"
            ann.x = 0.0

    fig.update_yaxes(
        title_text="BPM",
        range=[y_min, y_max],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor="#CBD5E1",
        title_font=dict(color="#475569", size=12),
        tickfont=dict(color="#475569", size=12),
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="Activity",
        range=[0.0, 1.25],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor="#CBD5E1",
        title_font=dict(color="#475569", size=12),
        tickfont=dict(color="#475569", size=12),
        row=2,
        col=1,
    )
    fig.update_xaxes(
        gridcolor="#F1F5F9",
        tickfont=dict(color="#475569", size=12),
        tickformat="%H:%M:%S",
        row=1,
        col=1,
    )
    fig.update_xaxes(
        title_text="Local Time",
        title_font=dict(color="#475569", size=12),
        gridcolor="#F1F5F9",
        tickfont=dict(color="#475569", size=12),
        tickformat="%H:%M:%S",
        row=2,
        col=1,
    )
    return fig
