"""Publish the latest trend data for the persistent browser-side chart."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


DATA_PATH = Path(__file__).parent / "static" / "live_chart_data.json"


def _number_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return numeric if math.isfinite(numeric) else None


def publish_live_trend_data(
    history: list[dict[str, Any]],
    current_baseline: float | None,
    current_hr: float | None,
    hr_source: str,
) -> None:
    """Publish chart data without asking Streamlit to redraw the chart."""
    payload = {
        "history": [
            {
                "ts": _number_or_none(point.get("ts")),
                "hr": _number_or_none(point.get("hr")),
                "baseline": _number_or_none(point.get("baseline")),
                "motion": _number_or_none(point.get("motion")),
                "motion_active": bool(point.get("motion_active", False)),
                "alert_state": str(point.get("alert_state") or "STABLE"),
            }
            for point in history
        ],
        "current_baseline": _number_or_none(current_baseline),
        "current_hr": _number_or_none(current_hr),
        "hr_source": str(hr_source or "UNKNOWN").upper(),
    }
    DATA_PATH.parent.mkdir(exist_ok=True)
    DATA_PATH.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
