# PulseGuard Dashboard — UI Review

**Updated:** 2026-12-12
**Scope:** Streamlit prototype dashboard in this workspace

## Changes made

- Replaced the alarming initial “DEVICE OFFLINE” message with “Awaiting sensor.”
- Added a first-run setup card that explains the ESP32, local bridge, and guided demo, with expandable connection steps.
- Aligned the page title and sidebar around PulseGuard as a wearable prototype.
- Kept the empty state free of a large blank chart; the chart appears after readings begin.
- Changed baseline wording to “reference” rather than “normal,” so prototype readings are not presented as health judgments.
- Redesigned the movement plot as a filled intensity signal: quiet movement is muted and active bursts are orange peaks. Heart rate remains a line plot in its own panel.
- Added an explanation that both panels share the same time axis but use separate scales because BPM and movement intensity are different units.
- Split status, chart, and recent activity into independent fragments. Live chart updates redraw only the chart panel, while status and activity refresh separately.
- Gave the live Plotly chart a stable Streamlit key and fixed Plotly `uirevision`, so chart updates reuse the same identity and preserve its view state.
- Replaced machine-specific README links with portable relative links.

## Browser inspection

- Confirmed the setup guidance renders in three columns at desktop width and stacks at mobile width.
- Started the movement scenario and confirmed the pulse and motion traces align in time, movement bursts are visually distinct, and pulse gaps remain visible during motion.
- Confirmed demo readings are marked `SIMULATED`, the chart renders, no browser console errors appear, and mobile has no horizontal overflow.

## Remaining hardware check

The ESP32 and serial bridge were not connected during this review. The connection instructions and live hardware feed still need an on-device check with the serial port assigned to the ESP32.
