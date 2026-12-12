"""PulseGuard prototype dashboard theme tokens.

Palette uses a calm, high-contrast prototype dashboard style:
- Background: #F8FAFC, Lowest surface (cards): #FFFFFF, Low surface: #F1F5F9
- Borders: #E2E8F0, Primary ink: #102A43, Secondary ink: #475569
- Primary teal: #1D6A63 (container #CCFBF1 / #045C56)
- Semantic status: Success #15803D (#DCFCE7/#14532D), Warning #B45309 (#FEF3C7/#78350F),
  Error #B91C1C (#FEE2E2/#7F1D1D), Info #0369A1 (#E0F2FE/#0C4A6E)
- Offline-safe: zero external CDNs; crisp system sans & tabular monospace.
"""

from __future__ import annotations

STATE_THEME: dict[str, dict[str, str]] = {
    "STABLE": {
        "accent": "#15803D",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #F0FDF4 100%)",
        "border": "#86EFAC",
        "badge_bg": "#DCFCE7",
        "badge_fg": "#14532D",
        "icon": "●",
        "label": "Quiet Rest (Stable)",
    },
    "MOVEMENT": {
        "accent": "#B45309",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FFFBEB 100%)",
        "border": "#FCD34D",
        "badge_bg": "#FEF3C7",
        "badge_fg": "#78350F",
        "icon": "▲",
        "label": "Movement Detected",
    },
    "RECOVERY_WAIT": {
        "accent": "#0369A1",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #F0F9FF 100%)",
        "border": "#7DD3FC",
        "badge_bg": "#E0F2FE",
        "badge_fg": "#0C4A6E",
        "icon": "◷",
        "label": "Checking Pulse After Movement",
    },
    "PENDING_ACK": {
        "accent": "#B45309",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FEF3C7 100%)",
        "border": "#F59E0B",
        "badge_bg": "#FEF3C7",
        "badge_fg": "#78350F",
        "icon": "◆",
        "label": "Check-In Needed — PRESS ACK",
    },
    "MESSAGE_REQUESTED": {
        "accent": "#B91C1C",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FEF2F2 100%)",
        "border": "#FCA5A5",
        "badge_bg": "#FEE2E2",
        "badge_fg": "#7F1D1D",
        "icon": "✉",
        "label": "Mock Text Alert Queued",
    },
    "CALL_REQUESTED": {
        "accent": "#B91C1C",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FEE2E2 100%)",
        "border": "#EF4444",
        "badge_bg": "#FEE2E2",
        "badge_fg": "#7F1D1D",
        "icon": "☎",
        "label": "Priority Mock Call Queued",
    },
    "ACKNOWLEDGED": {
        "accent": "#1D6A63",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #CCFBF1 45%)",
        "border": "#5EEAD4",
        "badge_bg": "#CCFBF1",
        "badge_fg": "#045C56",
        "icon": "✓",
        "label": "Caregiver Checked In",
    },
    "OFFLINE": {
        "accent": "#B91C1C",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FEF2F2 100%)",
        "border": "#FCA5A5",
        "badge_bg": "#FEE2E2",
        "badge_fg": "#7F1D1D",
        "icon": "✕",
        "label": "DEVICE OFFLINE",
    },
    "SENSOR_FAULT": {
        "accent": "#B45309",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #FFFBEB 100%)",
        "border": "#FCD34D",
        "badge_bg": "#FEF3C7",
        "badge_fg": "#78350F",
        "icon": "!",
        "label": "SENSOR FAULT",
    },
    "REPEAT_WINDOW": {
        "accent": "#0369A1",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #F0F9FF 100%)",
        "border": "#7DD3FC",
        "badge_bg": "#E0F2FE",
        "badge_fg": "#0C4A6E",
        "icon": "◷",
        "label": "Repeat-Message Window",
    },
    "REPEAT_READY": {
        "accent": "#1D6A63",
        "bg": "linear-gradient(90deg, #FFFFFF 0%, #CCFBF1 45%)",
        "border": "#5EEAD4",
        "badge_bg": "#CCFBF1",
        "badge_fg": "#045C56",
        "icon": "✓",
        "label": "Repeat Test Ready",
    },
}

DEFAULT_STATE_THEME: dict[str, str] = {
    "accent": "#475569",
    "bg": "#FFFFFF",
    "border": "#E2E8F0",
    "badge_bg": "#F1F5F9",
    "badge_fg": "#1E293B",
    "icon": "?",
    "label": "Status Unknown",
}


def get_state_theme(alert_state: str) -> dict[str, str]:
    return STATE_THEME.get(alert_state.upper(), DEFAULT_STATE_THEME)


def get_source_badge_style(source: str) -> tuple[str, str, str]:
    """Return (icon, bg_color, text_color) for signal/mode source badges."""
    src = (source or "UNKNOWN").upper()
    if src == "LIVE":
        return "●", "#CCFBF1", "#045C56"
    if src == "SIMULATED":
        return "◇", "#F1F5F9", "#334155"
    if src == "REPLAY":
        return "↺", "#E0F2FE", "#0C4A6E"
    if src == "OFFLINE":
        return "✕", "#FEE2E2", "#7F1D1D"
    if src == "UNAVAILABLE":
        return "⊘", "#F1F5F9", "#475569"
    return "?", "#F1F5F9", "#475569"


GLOBAL_CSS = """
<style>
:root {
    --co-bg: #F8FAFC;
    --co-surface: #FFFFFF;
    --co-surface-low: #F1F5F9;
    --co-border: #E2E8F0;
    --co-ink: #102A43;
    --co-ink-muted: #475569;
    --co-primary: #1D6A63;
    --co-primary-container: #CCFBF1;
    --co-primary-on-container: #045C56;
}

.stApp {
    background-color: var(--co-bg);
    color: var(--co-ink);
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
}

section[data-testid="stSidebar"] {
    background-color: var(--co-surface);
    border-right: 1px solid var(--co-border);
}

.block-container {
    padding-top: 1.0rem;
    padding-bottom: 2.25rem;
    max-width: 1320px;
}

.pg-mono {
    font-family: ui-monospace, "Cascadia Mono", "Consolas", monospace;
    font-variant-numeric: tabular-nums;
}

.pg-topbar {
    background: var(--co-surface);
    border: 1px solid var(--co-border);
    border-radius: 12px;
    padding: 0.85rem 1.2rem;
    margin-bottom: 1rem;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
}

.pg-banner {
    border-radius: 12px;
    padding: 1.15rem 1.35rem;
    margin-bottom: 1rem;
    border: 1px solid var(--co-border);
    transition: border-color 120ms ease-out, background 120ms ease-out;
}

.pg-kpi-card {
    background: var(--co-surface);
    border: 1px solid var(--co-border);
    border-radius: 12px;
    padding: 1rem 1.15rem;
    min-height: 138px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    transition: border-color 120ms ease-out;
}

.pg-kpi-card:hover {
    border-color: rgba(29, 106, 99, 0.45);
}

.pg-card {
    background: var(--co-surface);
    border: 1px solid var(--co-border);
    border-radius: 12px;
    padding: 1.1rem 1.25rem;
}

.pg-setup-card {
    padding: 1.35rem 1.5rem;
}

.pg-setup-heading {
    margin-bottom: 1rem;
    color: var(--co-ink);
    font-size: 1.1rem;
    font-weight: 700;
}

.pg-setup-steps {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1rem;
}

.pg-setup-step {
    display: flex;
    align-items: flex-start;
    gap: 0.7rem;
    color: var(--co-ink);
    font-size: 0.92rem;
    line-height: 1.5;
}

.pg-setup-step span:not(.pg-setup-number) {
    color: var(--co-ink-muted);
}

.pg-setup-number {
    display: inline-flex;
    flex: 0 0 1.75rem;
    width: 1.75rem;
    height: 1.75rem;
    align-items: center;
    justify-content: center;
    border-radius: 9999px;
    background: var(--co-primary-container);
    color: var(--co-primary-on-container);
    font-weight: 700;
}

@media (max-width: 900px) {
    .pg-setup-steps {
        grid-template-columns: 1fr;
        gap: 0.8rem;
    }
}

.pg-icon-box {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 15px;
    font-weight: 700;
}

.pg-kpi-value {
    font-size: 2.25rem;
    font-weight: 700;
    line-height: 1.1;
    color: var(--co-ink);
    letter-spacing: -0.02em;
}

.pg-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.22rem 0.62rem;
    border-radius: 9999px;
    font-size: 0.78rem;
    font-weight: 600;
    line-height: 1.3;
    white-space: nowrap;
}

.pg-prototype-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    background: #F1F5F9;
    border: 1px solid #CBD5E1;
    color: #102A43;
    padding: 0.28rem 0.72rem;
    border-radius: 9999px;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.02em;
}

.pg-avatar {
    width: 34px;
    height: 34px;
    border-radius: 9999px;
    background: #1D6A63;
    color: #FFFFFF;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 0.82rem;
    font-weight: 700;
}

.pg-shift-card {
    background: #F1F5F9;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 0.85rem 0.95rem;
    margin-top: 0.5rem;
}

.pg-timeline-row {
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 0.65rem 0.85rem;
    margin-bottom: 0.45rem;
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
}

.stButton > button {
    border-radius: 8px;
    font-weight: 600;
    min-height: 2.5rem;
    transition: opacity 120ms ease-out, background-color 120ms ease-out;
}
</style>
"""
