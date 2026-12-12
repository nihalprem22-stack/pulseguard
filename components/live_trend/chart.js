
    function renderChart({ data, parentElement = document }) {
      const root = parentElement.querySelector(".pg-live-chart");
      if (!root || !data) return;

      const W = 880, H = 420;
      const left = 70, right = 860;
      const topTop = 70, topBottom = 225;
      const motionTop = 295, motionBottom = 365;
      const history = Array.isArray(data.history) ? data.history : [];
      const validNumber = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
      const points = history.map((p, i) => ({
        ts: validNumber(p.ts) ? Number(p.ts) : i,
        hr: validNumber(p.hr) && Number(p.hr) > 0 ? Number(p.hr) : null,
        baseline: validNumber(p.baseline) ? Number(p.baseline) : null,
        motion: validNumber(p.motion) ? Number(p.motion) : null,
        active: Boolean(p.motion_active),
        state: String(p.alert_state || "STABLE").toUpperCase(),
      }));

      let tMin = points.length ? points[0].ts : 0;
      let tMax = points.length ? points[points.length - 1].ts : 1;
      if (tMax <= tMin) { tMin -= 1; tMax += 1; }
      const x = (t) => left + ((t - tMin) / (tMax - tMin)) * (right - left);

      const hrValues = points.flatMap(p => [p.hr, p.baseline]).filter(v => v !== null);
      if (data.current_hr != null && Number(data.current_hr) > 0) hrValues.push(Number(data.current_hr));
      const yMin = hrValues.length ? Math.max(30, Math.floor((Math.min(...hrValues) - 15) / 5) * 5) : 45;
      const yMax = hrValues.length ? Math.min(220, Math.ceil((Math.max(...hrValues) + 18) / 5) * 5) : 130;
      const yHr = (v) => topBottom - ((v - yMin) / Math.max(1, yMax - yMin)) * (topBottom - topTop);
      const yMotion = (v) => motionBottom - (Math.max(0, Math.min(1.25, v)) / 1.25) * (motionBottom - motionTop);

      const esc = (s) => String(s).replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
      const linePath = (key, yFn) => {
        let d = "", open = false;
        for (const p of points) {
          const value = p[key];
          if (value == null) { open = false; continue; }
          d += `${open ? "L" : "M"}${x(p.ts).toFixed(1)},${yFn(value).toFixed(1)} `;
          open = true;
        }
        return d;
      };
      const areaPath = (predicate) => {
        let segments = [], segment = [];
        for (const p of points) {
          if (p.motion != null && predicate(p)) segment.push(p);
          else if (segment.length) { segments.push(segment); segment = []; }
        }
        if (segment.length) segments.push(segment);
        return segments.map(seg => {
          const first = seg[0], last = seg[seg.length - 1];
          const top = seg.map((p, i) => `${i ? "L" : "M"}${x(p.ts).toFixed(1)},${yMotion(p.motion).toFixed(1)}`).join(" ");
          return `${top} L${x(last.ts).toFixed(1)},${motionBottom} L${x(first.ts).toFixed(1)},${motionBottom} Z`;
        }).join(" ");
      };

      const stateColors = {
        MOVEMENT: ["rgba(254,243,199,.72)", "Movement"],
        RECOVERY_WAIT: ["rgba(224,242,254,.72)", "Checking Pulse"],
        PENDING_ACK: ["rgba(253,230,138,.55)", "Check-In Needed"],
        MESSAGE_REQUESTED: ["rgba(254,226,226,.70)", "Text Alert"],
        CALL_REQUESTED: ["rgba(254,202,202,.75)", "Priority Call"],
        ACKNOWLEDGED: ["rgba(204,251,241,.60)", "Checked In"],
        OFFLINE: ["rgba(254,226,226,.60)", "Offline"],
      };
      let spans = [];
      for (let i = 0; i < points.length; i++) {
        const state = points[i].state;
        const prev = spans[spans.length - 1];
        if (prev && prev.state === state) prev.end = i;
        else spans.push({ state, start: i, end: i });
      }
      const bands = spans.filter(s => stateColors[s.state]).map(s => {
        const x0 = Math.max(left, x(points[s.start].ts) - 3);
        const x1 = Math.min(right, x(points[s.end].ts) + 3);
        const [fill, label] = stateColors[s.state];
        const labelText = s.end - s.start >= 2 ? `<text x="${x0 + 4}" y="${topTop - 8}" fill="#78350F" font-size="11">${label}</text>` : "";
        return `<rect x="${x0}" y="${topTop}" width="${Math.max(2, x1 - x0)}" height="${motionBottom - topTop}" fill="${fill}"/>${labelText}`;
      }).join("");

      const baselinePoints = points.filter(p => p.baseline != null);
      let baselineBand = "";
      if (baselinePoints.length) {
        const upper = baselinePoints.map(p => `${x(p.ts).toFixed(1)},${yHr(p.baseline + 8).toFixed(1)}`).join(" ");
        const lower = baselinePoints.slice().reverse().map(p => `${x(p.ts).toFixed(1)},${yHr(Math.max(25, p.baseline - 8)).toFixed(1)}`).join(" ");
        baselineBand = `<polygon points="${upper} ${lower}" fill="rgba(29,106,99,.10)"/>`;
      }

      const ticks = [];
      const step = yMax - yMin > 65 ? 20 : 10;
      for (let v = Math.ceil(yMin / step) * step; v <= yMax; v += step) {
        const yy = yHr(v);
        ticks.push(`<line x1="${left}" y1="${yy}" x2="${right}" y2="${yy}" stroke="#E2E8F0" stroke-dasharray="2 5"/><text x="${left - 10}" y="${yy + 4}" text-anchor="end" fill="#475569" font-size="12">${v}</text>`);
      }
      for (let i = 0; i <= 4; i++) {
        const xx = left + ((right - left) * i / 4);
        const t = tMin + ((tMax - tMin) * i / 4);
        const label = points.length ? new Date(t * 1000).toLocaleTimeString([], {hour12:false, hour:"2-digit", minute:"2-digit", second:"2-digit"}) : "--:--:--";
        ticks.push(`<line x1="${xx}" y1="${topTop}" x2="${xx}" y2="${topBottom}" stroke="#F1F5F9"/><text x="${xx}" y="${motionBottom + 22}" text-anchor="middle" fill="#475569" font-size="11">${label}</text>`);
      }
      const motionTicks = [0, .5, 1].map(v => {
        const yy = yMotion(v);
        return `<line x1="${left}" y1="${yy}" x2="${right}" y2="${yy}" stroke="#E2E8F0" stroke-dasharray="2 5"/><text x="${left - 10}" y="${yy + 4}" text-anchor="end" fill="#475569" font-size="12">${v}</text>`;
      }).join("");

      const hrColor = data.hr_source === "LIVE" ? "#0369A1" : "#1D6A63";
      const hrDots = points.filter(p => p.hr != null).map(p => `<circle cx="${x(p.ts)}" cy="${yHr(p.hr)}" r="3.2" fill="#fff" stroke="${hrColor}" stroke-width="2"/>`).join("");
      const motionDots = points.filter(p => p.motion != null && p.active).map(p => `<circle cx="${x(p.ts)}" cy="${yMotion(p.motion)}" r="3.2" fill="#F59E0B" stroke="#fff" stroke-width="1.4"/>`).join("");
      const current = [...points].reverse().find(p => p.hr != null);
      const currentMarker = current ? `<circle cx="${x(current.ts)}" cy="${yHr(current.hr)}" r="6" fill="${hrColor}" stroke="#fff" stroke-width="2"/><text x="${Math.max(left + 48, x(current.ts) - 8)}" y="${yHr(current.hr) - 14}" text-anchor="end" fill="#102A43" font-size="12">${Math.round(current.hr)} BPM</text>` : "";
      const sourceName = data.hr_source === "LIVE" ? "Live" : data.hr_source === "REPLAY" ? "Replay" : "Demo";

      const svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Pulse and movement trends over time">
        <rect width="${W}" height="${H}" fill="#fff"/>
        <g font-size="11" fill="#475569">
          <line x1="80" y1="24" x2="105" y2="24" stroke="#D97706" stroke-width="3"/><text x="111" y="28">Movement burst</text>
          <line x1="250" y1="24" x2="275" y2="24" stroke="#94A3B8" stroke-width="2"/><text x="281" y="28">Quiet movement</text>
          <line x1="430" y1="24" x2="455" y2="24" stroke="${hrColor}" stroke-width="3"/><text x="461" y="28">Heart Rate (${sourceName})</text>
          <line x1="80" y1="45" x2="105" y2="45" stroke="#1D6A63" stroke-dasharray="5 4"/><text x="111" y="49">Resting Baseline</text>
          <rect x="250" y="38" width="25" height="10" fill="rgba(29,106,99,.10)"/><text x="281" y="48">Baseline Reference Band</text>
        </g>
        <g>${bands}${baselineBand}${ticks.join("")}${motionTicks}</g>
        <path d="${linePath("baseline", yHr)}" fill="none" stroke="rgba(29,106,99,.6)" stroke-width="1.6" stroke-dasharray="6 5"/>
        <path d="${linePath("hr", yHr)}" fill="none" stroke="${hrColor}" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round"/>
        ${hrDots}${currentMarker}
        <path d="${areaPath(p => !p.active)}" fill="rgba(148,163,184,.18)" stroke="#94A3B8" stroke-width="1.7" stroke-linejoin="round"/>
        <path d="${areaPath(p => p.active)}" fill="rgba(245,158,11,.28)" stroke="#D97706" stroke-width="3" stroke-linejoin="round"/>
        ${motionDots}
        <g fill="#102A43" font-size="12">
          <text x="${left}" y="60" font-size="13">Heart Rate (BPM) &amp; Baseline Reference Band</text>
          <text x="${left}" y="278" font-size="13">Movement Intensity (0–1 scale)</text>
          <text x="18" y="154" transform="rotate(-90 18 154)" text-anchor="middle" fill="#475569">BPM</text>
          <text x="18" y="333" transform="rotate(-90 18 333)" text-anchor="middle" fill="#475569">Activity</text>
          <text x="${(left + right) / 2}" y="${H - 7}" text-anchor="middle" fill="#475569">Local Time</text>
        </g>
      </svg>`;

      // Replace the SVG as one DOM update inside a persistent component root.
      // This avoids Streamlit removing and remounting a Plotly iframe every tick.
      if (root.innerHTML !== svg) root.innerHTML = svg;
    }


window.addEventListener("message", (event) => {
  const message = event.data;
  if (message && message.type === "streamlit:render") {
    renderChart({ data: message.args || {}, parentElement: document });
  }
});

window.parent.postMessage(
  { isStreamlitMessage: true, type: "streamlit:componentReady", apiVersion: 1 },
  "*"
);
window.parent.postMessage(
  { isStreamlitMessage: true, type: "streamlit:setFrameHeight", height: 420 },
  "*"
);
