function badgeClass(status) {
  if (status === "LIVE_EXECUTION_PASSED" || status === "PASS") return "badge-pass";
  if (status === "RECORDED_SYNTHETIC_EXECUTION_EVIDENCE" || status === "VERIFIED_RECORDED_EVIDENCE") return "badge-recorded";
  if (status === "LIVE_EXECUTION_FAILED") return "badge-warn";
  return "badge-info";
}

function fmt(v, d = 4) { return v === null || v === undefined ? "N/A" : Number(v).toFixed(d); }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function setToast(msg, ok = true) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.color = ok ? "var(--emerald)" : "var(--rose)";
}

function renderOverview(state) {
  const { ml, agent, judge } = state.components;
  const cards = [
    ["Member 1 — ML Pipeline", ml.status, ml.execution_mode, "21,000 rows · 7,000 synthetic patients · XGBoost AUROC 0.8216 · Ledger 106/106 CLOSED"],
    ["Member 2 — Autonomous Agent", agent.status, agent.execution_mode, "External authorized evidence-only package required (not redistributed in GitHub)"],
    ["Member 3 — Independent Judge", judge.status, judge.execution_mode, "External authorized read-only evidence package required (not redistributed in GitHub)"],
  ];
  document.getElementById("overview-cards").innerHTML = cards.map(([t, st, mode, desc]) => `
    <div class="card">
      <h3>${esc(t)}</h3>
      <div style="margin:8px 0 10px;"><span class="badge ${badgeClass(st)}">${esc(st)}</span></div>
      <p class="muted" style="margin-bottom:6px;">Mode: <code>${esc(mode)}</code></p>
      <p style="font-size:13px;margin:0;">${esc(desc)}</p>
    </div>`).join("");
  document.getElementById("gov-chips").innerHTML = Object.entries(state.governance || {})
    .map(([k, v]) => `<div class="chip"><strong>${esc(k.toUpperCase())}:</strong> ${esc(v)}</div>`).join("");
}

function renderML(ml) {
  document.getElementById("ml-kpis").innerHTML = [
    ["Development Rows", "21,000", "7,000 synthetic patients"],
    ["Features", "37 → 42", "Train-only preprocessing"],
    ["Best Dev AUROC", "0.8216", "XGBoost (≠ accuracy)"],
    ["Artifacts / MLflow", "18 / 25", "Excluded from Git clone"],
  ].map(([l, v, s]) => `<div class="kpi"><div class="kpi-label">${esc(l)}</div><div class="kpi-value">${esc(v)}</div><div class="kpi-sub">${esc(s)}</div></div>`).join("");

  const metrics = ml.metrics || [];
  const w = 520, h = 225, padL = 112, padR = 54, barH = 14, gap = 42;
  const maxW = w - padL - padR;
  const bars = metrics.map((m, i) => {
    const y = 22 + i * gap;
    return `
      <text x="${padL - 8}" y="${y + 15}" text-anchor="end" fill="#cbd5e1" font-size="11.5">${esc(m.display_label)}</text>
      <rect x="${padL}" y="${y}" width="${Math.max(0, m.auroc) * maxW}" height="${barH}" rx="4" fill="#22d3ee"/>
      <text x="${padL + Math.max(0, m.auroc) * maxW + 6}" y="${y + 11}" fill="#67e8f9" font-size="10.5">${m.auroc.toFixed(4)}</text>
      <rect x="${padL}" y="${y + 17}" width="${Math.max(0, m.auprc) * maxW}" height="${barH - 2}" rx="4" fill="#34d399"/>
      <text x="${padL + Math.max(0, m.auprc) * maxW + 6}" y="${y + 27}" fill="#6ee7b7" font-size="10">${m.auprc.toFixed(4)}</text>
    `;
  }).join("");
  document.getElementById("ml-chart").innerHTML = `<div style="display:flex;gap:14px;font-size:11px;margin-bottom:6px;color:#94a3b8;"><span><b style="color:#22d3ee;">■</b> Pooled AUROC</span><span><b style="color:#34d399;">■</b> Avg. Precision (AUPRC)</span></div><svg viewBox="0 0 ${w} ${h}" width="100%">${bars}</svg>`;

  const sel = document.getElementById("cm-select");
  const prev = sel.value || "xgboost";
  sel.innerHTML = metrics.map((m) => `<option value="${esc(m.model_type)}">${esc(m.display_label)}</option>`).join("");
  sel.value = metrics.some((m) => m.model_type === prev) ? prev : (metrics[0]?.model_type || "");
  const drawCM = () => {
    const m = metrics.find((x) => x.model_type === sel.value) || metrics[0];
    if (!m) return;
    document.getElementById("cm-grid").innerHTML = `
      <div class="cm-cell cm-good"><div class="cm-lbl">TN</div><div class="cm-val">${m.tn.toLocaleString()}</div></div>
      <div class="cm-cell cm-bad"><div class="cm-lbl">FP</div><div class="cm-val">${m.fp.toLocaleString()}</div></div>
      <div class="cm-cell cm-bad"><div class="cm-lbl">FN</div><div class="cm-val">${m.fn.toLocaleString()}</div></div>
      <div class="cm-cell cm-good"><div class="cm-lbl">TP</div><div class="cm-val">${m.tp.toLocaleString()}</div></div>`;
    document.getElementById("cm-meta").textContent = `Precision: ${fmt(m.precision)} · Recall: ${fmt(m.recall)} · F1: ${fmt(m.f1)} · Specificity: ${fmt(m.specificity)} · Brier: ${fmt(m.brier)}`;
  };
  sel.onchange = drawCM;
  drawCM();

  document.getElementById("ml-table").innerHTML =
    `<thead><tr><th>Model</th><th>Role</th><th>AUROC</th><th>AP</th><th>Prec</th><th>Recall</th><th>F1</th><th>Spec</th><th>Bal.Acc</th><th>Acc</th><th>Brier</th></tr></thead><tbody>` +
    metrics.map((m) => `<tr class="${m.model_type === "xgboost" ? "highlight" : ""}"><td><strong>${esc(m.display_label)}</strong></td><td>${esc(m.role)}</td><td>${fmt(m.auroc)}</td><td>${fmt(m.auprc)}</td><td>${fmt(m.precision)}</td><td>${fmt(m.recall)}</td><td>${fmt(m.f1)}</td><td>${fmt(m.specificity)}</td><td>${fmt(m.balanced_accuracy)}</td><td>${fmt(m.accuracy)}</td><td>${fmt(m.brier)}</td></tr>`).join("") +
    `</tbody>`;

  const lr = ml.last_run;
  document.getElementById("ml-stdout").textContent = lr ? (lr.stdout || lr.stderr || "") : "Not executed yet.";
  document.getElementById("ml-run-meta").textContent = lr ? `Exit ${lr.exit_code ?? "N/A"} · ${lr.elapsed_seconds}s · ${lr.status}` : "";
}

function renderExternal(idPrefix, comp, emptyMsg) {
  const lr = comp.last_run || {};
  document.getElementById(`${idPrefix}-subtitle`).innerHTML = `Status: <span class="badge ${badgeClass(comp.status)}">${esc(comp.status)}</span>`;
  const box = document.getElementById(`${idPrefix}-body`);
  if (comp.status === "COMPONENT_PACKAGE_REQUIRED" || comp.status === "AUTHORIZATION_REQUIRED") {
    box.innerHTML = `<p style="margin:0;font-size:13.5px;">${esc(lr.note || lr.stderr || emptyMsg)}</p>`;
    return;
  }
  const payload = comp.evidence || lr.evidence || lr.output || lr;
  box.innerHTML = `<pre class="terminal">${esc(JSON.stringify(payload, null, 2))}</pre>`;
}

function renderAll(state) {
  renderOverview(state);
  renderML(state.components.ml);
  renderExternal("agent", state.components.agent, "No local authorized Agent evidence package configured.");
  renderExternal("judge", state.components.judge, "No local authorized Judge evidence package configured.");
}

async function fetchState() {
  const r = await fetch("/api/state", { cache: "no-store" });
  renderAll(await r.json());
}

async function trigger(ep, label) {
  setToast(`Running ${label}…`);
  try {
    const r = await fetch(ep, { method: "POST" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    await fetchState();
    setToast(`${label} complete`);
  } catch (e) {
    setToast(`${label} failed: ${e.message}`, false);
  }
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

document.getElementById("btn-run-all").addEventListener("click", () => trigger("/api/run/all", "Available demos"));
document.getElementById("btn-ov-ml").addEventListener("click", () => trigger("/api/run/ml", "ML demo"));
document.getElementById("btn-run-ml").addEventListener("click", () => trigger("/api/run/ml", "ML demo"));
document.getElementById("btn-ov-agent").addEventListener("click", () => trigger("/api/run/agent", "Agent check"));
document.getElementById("btn-run-agent").addEventListener("click", () => trigger("/api/run/agent", "Agent check"));
document.getElementById("btn-ov-judge").addEventListener("click", () => trigger("/api/run/judge", "Judge check"));
document.getElementById("btn-run-judge").addEventListener("click", () => trigger("/api/run/judge", "Judge check"));

fetchState();
