/* CKD-AGENT-LOOP Interactive Working Model Demo — Team Vector | Raghu Engineering College */
"use strict";

let BUNDLE = null;
let CURRENT_PRESET = null;

// Member 1 verified Phase 9/10 pooled OOF results (21,000 rows, 7,000 synthetic patients, threshold 0.50)
const M1_BENCHMARKS = [
  { name: "Dummy Prior", role: "Baseline", auroc: 0.4998, auprc: 0.2525, f1: 0.0000, brier: 0.1888, ece: 0.0000, tn: 15695, fp: 0, fn: 5305, tp: 0, spec: 1.0000, rec: 0.0000 },
  { name: "eGFR-only LR", role: "Baseline", auroc: 0.7521, auprc: 0.4766, f1: 0.5264, brier: 0.2037, ece: 0.2004, tn: 10853, fp: 4842, fn: 1680, tp: 3625, spec: 0.6915, rec: 0.6833 },
  { name: "Logistic Regression", role: "Primary", auroc: 0.7913, auprc: 0.5503, f1: 0.5565, brier: 0.1865, ece: 0.1838, tn: 11452, fp: 4243, fn: 1624, tp: 3681, spec: 0.7297, rec: 0.6939 },
  { name: "Random Forest", role: "Primary", auroc: 0.7998, auprc: 0.5580, f1: 0.5455, brier: 0.1881, ece: 0.1891, tn: 9559, fp: 6136, fn: 1014, tp: 4291, spec: 0.6090, rec: 0.8089 },
  { name: "XGBoost", role: "Primary ★", auroc: 0.8216, auprc: 0.5828, f1: 0.5781, brier: 0.1556, ece: 0.1056, tn: 12665, fp: 3030, fn: 1916, tp: 3389, spec: 0.8069, rec: 0.6388 },
];

const FEATURE_LABELS = {
  age_years: "Age (yrs)",
  sex_male: "Sex (Male)",
  bun_mg_dl: "BUN (mg/dL)",
  serum_albumin_g_dl: "Serum Albumin",
  bmi_kg_m2: "BMI (kg/m²)",
  hba1c_pct: "HbA1c (%)",
  glucose_mg_dl: "Glucose (mg/dL)",
  potassium_mmol_l: "Potassium",
  sodium_mmol_l: "Sodium",
  uric_acid_mg_dl: "Uric Acid",
  systolic_bp_mmhg: "Systolic BP",
  diastolic_bp_mmhg: "Diastolic BP",
  hypertension_history: "Hypertension Hx",
  diabetes_history: "Diabetes Hx",
  serum_creatinine_mg_dl: "Serum Creatinine",
  urine_albumin_ug_ml: "Urine Albumin",
  urine_creatinine_mg_dl: "Urine Creatinine",
  egfr_ml_min_1_73m2: "eGFR (CKD-EPI 2021)",
  uacr_mg_g: "UACR (mg/g)",
  kidney_marker_abnormal: "Abnormal Marker Flag",
  month: "Visit Month",
  egfr_change_from_baseline: "Δ eGFR from Baseline",
  egfr_decline_pct: "eGFR Decline (%)",
};

// ---------- Exact CKD-EPI 2021 Creatinine Equation ----------
function computeEgfr2021(scr, age, sex) {
  const isFemale = sex === "female";
  const kappa = isFemale ? 0.7 : 0.9;
  const alpha = isFemale ? -0.241 : -0.302;
  const sexFactor = isFemale ? 1.012 : 1.0;
  const ratio = Math.max(0.05, scr) / kappa;
  return 142 * Math.pow(Math.min(ratio, 1), alpha) * Math.pow(Math.max(ratio, 1), -1.200) * Math.pow(0.9938, age) * sexFactor;
}

function sigmoid(z) {
  const c = Math.max(-35, Math.min(35, z));
  return 1 / (1 + Math.exp(-c));
}

function evalTree(node, row) {
  let cur = node;
  while (typeof cur === "object" && cur !== null) {
    cur = row[cur.f] <= cur.t ? cur.l : cur.r;
  }
  return cur;
}

function getInputVector() {
  const val = (id) => parseFloat(document.getElementById(id).value) || 0;
  const sex = document.getElementById("f-sex").value;
  const age = val("f-age_years");
  const scr = Math.max(0.2, val("f-serum_creatinine_mg_dl"));
  const uAlb = Math.max(0.1, val("f-urine_albumin_ug_ml"));
  const uCr = Math.max(1, val("f-urine_creatinine_mg_dl"));
  const month = parseInt(document.getElementById("f-month").value, 10) || 0;
  const egfrDelta = month === 0 ? 0 : val("f-egfr_change_from_baseline");

  const egfr = computeEgfr2021(scr, age, sex);
  const uacr = (uAlb / uCr) * 100.0; // ug/mL divided by mg/dL * 100 = mg/g
  const abnormal = egfr < 60 || uacr >= 30 ? 1 : 0;
  const baselineEgfr = Math.max(1, egfr - egfrDelta);
  const declinePct = month === 0 ? 0 : ((baselineEgfr - egfr) / baselineEgfr) * 100.0;

  // Update derived display strip
  document.getElementById("d-egfr").textContent = egfr.toFixed(1);
  document.getElementById("d-uacr").textContent = uacr.toFixed(1);
  const flagEl = document.getElementById("d-flag");
  flagEl.textContent = abnormal ? "ABNORMAL (1)" : "Normal (0)";
  flagEl.style.color = abnormal ? "#dc2626" : "#059669";

  const map = {
    age_years: age,
    sex_male: sex === "male" ? 1 : 0,
    bun_mg_dl: val("f-bun_mg_dl"),
    serum_albumin_g_dl: val("f-serum_albumin_g_dl"),
    bmi_kg_m2: val("f-bmi_kg_m2"),
    hba1c_pct: val("f-hba1c_pct"),
    glucose_mg_dl: val("f-glucose_mg_dl"),
    potassium_mmol_l: val("f-potassium_mmol_l"),
    sodium_mmol_l: val("f-sodium_mmol_l"),
    uric_acid_mg_dl: val("f-uric_acid_mg_dl"),
    systolic_bp_mmhg: val("f-systolic_bp_mmhg"),
    diastolic_bp_mmhg: val("f-diastolic_bp_mmhg"),
    hypertension_history: parseInt(document.getElementById("f-hypertension_history").value, 10) || 0,
    diabetes_history: parseInt(document.getElementById("f-diabetes_history").value, 10) || 0,
    serum_creatinine_mg_dl: scr,
    urine_albumin_ug_ml: uAlb,
    urine_creatinine_mg_dl: uCr,
    egfr_ml_min_1_73m2: egfr,
    uacr_mg_g: uacr,
    kidney_marker_abnormal: abnormal,
    month,
    egfr_change_from_baseline: egfrDelta,
    egfr_decline_pct: declinePct,
  };
  return BUNDLE.features.map((f) => map[f]);
}

function updatePrediction() {
  if (!BUNDLE) return;
  const row = getInputVector();
  const thr = parseFloat(document.getElementById("thr-slider").value);
  document.getElementById("thr-val").textContent = thr.toFixed(2);

  // Logistic Regression + exact per-feature log-odds contributions
  const lr = BUNDLE.logistic_regression;
  let z = lr.intercept;
  const contribs = [];
  for (let i = 0; i < row.length; i++) {
    const c = lr.coef[i] * ((row[i] - lr.mean[i]) / lr.scale[i]);
    z += c;
    contribs.push({ feature: BUNDLE.features[i], contrib: c });
  }
  const lrProb = sigmoid(z);

  // Gradient Boosting ensemble
  const gb = BUNDLE.gradient_boosting;
  let gScore = gb.init_log_odds;
  for (let t = 0; t < gb.trees.length; t++) {
    gScore += gb.learning_rate * evalTree(gb.trees[t], row);
  }
  const gbProb = sigmoid(gScore);

  // Update Gauge
  const arcLen = 408.4;
  const arc = document.getElementById("gauge-arc");
  arc.setAttribute("stroke-dashoffset", String(arcLen * (1 - gbProb)));
  const color = gbProb >= thr ? (gbProb >= 0.7 ? "#dc2626" : "#d97706") : "#059669";
  arc.setAttribute("stroke", color);
  document.getElementById("gauge-pct").textContent = (gbProb * 100).toFixed(1) + "%";

  const badge = document.getElementById("risk-badge");
  if (gbProb >= 0.70) {
    badge.className = "badge b-red"; badge.textContent = "High Simulated Risk";
  } else if (gbProb >= thr) {
    badge.className = "badge b-amber"; badge.textContent = "Elevated Simulated Risk";
  } else {
    badge.className = "badge b-green"; badge.textContent = "Low Simulated Risk";
  }

  document.getElementById("gb-prob").textContent = (gbProb * 100).toFixed(1) + "%";
  document.getElementById("gb-class").textContent = gbProb >= thr ? "Class: 1 (Decline Flag)" : "Class: 0 (Stable)";
  document.getElementById("lr-prob").textContent = (lrProb * 100).toFixed(1) + "%";
  document.getElementById("lr-class").textContent = lrProb >= thr ? "Class: 1 (Decline Flag)" : "Class: 0 (Stable)";

  // Render Top 7 Feature Contributions
  contribs.sort((a, b) => Math.abs(b.contrib) - Math.abs(a.contrib));
  const top = contribs.slice(0, 7);
  const maxAbs = Math.max(0.05, ...top.map((d) => Math.abs(d.contrib)));
  document.getElementById("contrib-list").innerHTML = top
    .map((d) => {
      const pct = Math.min(100, (Math.abs(d.contrib) / maxAbs) * 100).toFixed(1);
      const cls = d.contrib >= 0 ? "pos" : "neg";
      const sign = d.contrib >= 0 ? "+" : "";
      return `<div class="contrib-row">
        <span>${FEATURE_LABELS[d.feature] || d.feature}</span>
        <div class="contrib-track"><div class="contrib-fill ${cls}" style="width:${pct}%;"></div></div>
        <span class="num mono" style="color:${d.contrib >= 0 ? "#dc2626" : "#059669"};font-weight:700;">${sign}${d.contrib.toFixed(2)}</span>
      </div>`;
    })
    .join("");
}

function loadPreset(preset, btnEl) {
  CURRENT_PRESET = preset;
  document.querySelectorAll("#preset-bar .btn").forEach((b) => b.classList.remove("active-preset"));
  if (btnEl) btnEl.classList.add("active-preset");
  document.getElementById("active-preset-tag").textContent = `Test Patient: ${preset.patient_id}`;
  const v = preset.values;
  Object.keys(v).forEach((k) => {
    const el = document.getElementById("f-" + k);
    if (el) el.value = v[k];
  });
  const truth = document.getElementById("preset-truth");
  truth.style.display = "block";
  truth.className = "result-box " + (preset.actual_simulated_label ? "result-bad" : "result-ok");
  truth.innerHTML = `<strong>Held-out <code>test.csv</code> Ground Truth (<code>${preset.patient_id}</code>):</strong> Simulated 12m ≥5% decline = <strong>${preset.actual_simulated_label ? "1 (Positive)" : "0 (Negative)"}</strong>`;
  updatePrediction();
}

// ---------- TAB 2: AUTONOMOUS AGENT LOOP SIMULATOR ----------
const AGENT_SCRIPT = [
  { trial: "B0", model: "dummy_prior", params: "strategy=prior", auroc: 0.4998, verdict: "BASELINE_RECORDED", action: "CONTINUE", cls: "b-gray", log: "[BASELINE] Dummy prior recorded (AUROC 0.4998). Excluded from champion pool." },
  { trial: "T1", model: "logistic_regression", params: "C=0.1, l2", auroc: 0.7884, verdict: "PASS_DEV_CHECK", action: "REGISTER_TRIAL", cls: "b-green", log: "[T1] sig=a91f3c.. | SQLite TX committed | AUROC=0.7884 | best=0.7884" },
  { trial: "T2", model: "logistic_regression", params: "C=1.0, l2", auroc: 0.7913, verdict: "PASS_DEV_CHECK", action: "UPDATE_BEST", cls: "b-green", log: "[T2] sig=4e7b12.. | New best LR candidate (0.7913)." },
  { trial: "T3", model: "random_forest", params: "depth=8, n=200", auroc: 0.7962, verdict: "PASS_DEV_CHECK", action: "UPDATE_BEST", cls: "b-green", log: "[T3] sig=8c01fa.. | RF beat LR (+0.0049)." },
  { trial: "T4", model: "random_forest", params: "depth=8, n=200", auroc: null, verdict: "DUPLICATE_SIGNATURE", action: "REJECT_NO_FIT", cls: "b-amber", log: "[T4] DUP BLOCKED! Canonical signature 8c01fa.. already exists. 0 fit consumed." },
  { trial: "T5", model: "xgboost", params: "lr=0.1, d=3, n=120", auroc: 0.8168, verdict: "PASS_DEV_CHECK", action: "UPDATE_BEST", cls: "b-green", log: "[T5] sig=1b44dd.. | XGBoost surge! AUROC=0.8168 (+0.0206)." },
  { trial: "T6", model: "xgboost", params: "lr=0.05, d=4, n=180", auroc: 0.8216, verdict: "PASS_DEV_CHECK", action: "UPDATE_BEST", cls: "b-green", log: "[T6] sig=90cc5a.. | NEW BEST AUROC=0.8216 | Sidecar audit OK." },
  { trial: "T7", model: "xgboost", params: "lr=0.2, d=6, n=200", auroc: null, verdict: "TRANSIENT_TIMEOUT", action: "RETRY_ALLOWED", cls: "b-amber", log: "[T7] Worker timeout (1/2 retries used). FeedbackPolicy level-4 -> RETRY." },
  { trial: "T8", model: "xgboost", params: "lr=0.08, d=3, n=160", auroc: 0.8194, verdict: "PASS_DEV_CHECK", action: "REGISTER_TRIAL", cls: "b-green", log: "[T8] Retry succeeded. AUROC=0.8194. Best remains T6 (0.8216)." },
  { trial: "T9", model: "random_forest", params: "depth=12, n=300", auroc: 0.7998, verdict: "PASS_DEV_CHECK", action: "REGISTER_TRIAL", cls: "b-green", log: "[T9] sig=72be19.. | AUROC=0.7998 | MLflow mock run synced." },
  { trial: "T10", model: "xgboost", params: "lr=0.03, d=3, n=200", auroc: 0.8205, verdict: "PASS_DEV_CHECK", action: "REGISTER_TRIAL", cls: "b-green", log: "[T10] Plateau detected (within 0.0011 of best)." },
  { trial: "T11", model: "logistic_regression", params: "C=10.0, l2", auroc: 0.7911, verdict: "PASS_DEV_CHECK", action: "FREEZE_CANDIDATE", cls: "b-purple", log: "[T11] Budget approaching cap. Champion candidate T6 (0.8216) queued for immutable freeze." },
  { trial: "T12", model: "FINAL_FREEZE", params: "T6 xgboost (sha256)", auroc: 0.8216, verdict: "DEVELOPMENT_EVIDENCE_READY", action: "EXIT_0", cls: "b-blue", log: "[DONE] FrozenChampion persisted (read-only). Atomic holdout NOT invoked (Gate B). Exit code = 0." },
];
let agIdx = 0;
let agCalls = 0;
let agBest = 0;
let agTimer = null;

function agentStep() {
  if (agIdx >= AGENT_SCRIPT.length) {
    if (agTimer) { clearInterval(agTimer); agTimer = null; document.getElementById("ag-play").textContent = "▶ Auto-Play Campaign"; }
    return;
  }
  const s = AGENT_SCRIPT[agIdx];
  const tbody = document.getElementById("ag-table-body");
  if (agIdx === 0) tbody.innerHTML = "";
  if (s.action !== "REJECT_NO_FIT" && s.action !== "EXIT_0") agCalls++;
  if (s.auroc && s.auroc > agBest) agBest = s.auroc;

  const tr = document.createElement("tr");
  if (s.trial === "T6" || s.trial === "T12") tr.className = "highlight";
  tr.innerHTML = `<td><strong>${s.trial}</strong></td><td class="mono">${s.model}</td><td class="mono">${s.params}</td>
    <td class="num">${s.auroc !== null ? s.auroc.toFixed(4) : "—"}</td>
    <td><span class="badge ${s.cls}">${s.verdict}</span></td><td class="mono">${s.action}</td>`;
  tbody.appendChild(tr);

  const log = document.getElementById("ag-log");
  const cls = s.action === "REJECT_NO_FIT" || s.action === "RETRY_ALLOWED" ? "log-warn" : s.action === "EXIT_0" ? "log-info" : "log-ok";
  log.innerHTML += `<div class="${cls}">${s.log}</div>`;
  log.scrollTop = log.scrollHeight;

  agIdx++;
  const logical = Math.max(0, Math.min(12, agIdx - 1));
  document.getElementById("ag-trials").textContent = `${logical} / 12`;
  document.getElementById("ag-calls").textContent = `${Math.min(15, agCalls)} / 15`;
  document.getElementById("ag-best").textContent = agBest ? agBest.toFixed(4) : "—";
  document.getElementById("ag-state").textContent = agIdx >= AGENT_SCRIPT.length ? "FROZEN (EXIT 0)" : "RUNNING";
  document.getElementById("ag-progress").style.width = `${(agIdx / AGENT_SCRIPT.length) * 100}%`;

  if (agIdx >= AGENT_SCRIPT.length) {
    const sum = document.getElementById("ag-summary");
    sum.style.display = "block";
    sum.innerHTML = `<strong>TERMINAL_COMPLETED (Exit Code 0):</strong> Campaign frozen cleanly with <strong>XGBoost T6 (0.8216 AUROC)</strong> — illustrative simulation mirroring Phase 10 verified metrics. Final holdout remains locked behind Gate B.`;
    if (agTimer) { clearInterval(agTimer); agTimer = null; document.getElementById("ag-play").textContent = "▶ Auto-Play Campaign"; }
  }
}

function agentReset() {
  if (agTimer) { clearInterval(agTimer); agTimer = null; }
  agIdx = 0; agCalls = 0; agBest = 0;
  document.getElementById("ag-play").textContent = "▶ Auto-Play Campaign";
  document.getElementById("ag-trials").textContent = "0 / 12";
  document.getElementById("ag-calls").textContent = "0 / 15";
  document.getElementById("ag-best").textContent = "—";
  document.getElementById("ag-state").textContent = "READY";
  document.getElementById("ag-progress").style.width = "0%";
  document.getElementById("ag-summary").style.display = "none";
  document.getElementById("ag-table-body").innerHTML = `<tr><td colspan="6" class="center sub" style="padding:20px;">Click <strong>Auto-Play Campaign</strong> or <strong>Step Next Trial</strong> to run the simulated loop.</td></tr>`;
  document.getElementById("ag-log").innerHTML = `<div class="log-info">[INIT] Loaded configs/agent_config.yaml (execution_mode="mock", sequential_only=true)</div><div class="log-info">[INIT] SQLite CampaignRegistry &amp; TrackingSidecar ready.</div>`;
}

// ---------- TAB 3: INDEPENDENT JUDGE VERIFIER ----------
const RESERVED_WIN = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;

function validateJudgePath(raw) {
  const out = document.getElementById("j-path-out");
  const reasons = [];
  if (!raw || typeof raw !== "string") reasons.push("Empty path.");
  if (/[^\x20-\x7E]/.test(raw)) reasons.push("Contains non-ASCII or control characters.");
  if (raw.includes(":")) reasons.push("Contains ':' (blocks Windows ADS / drive letters / URI schemes).");
  if (raw.includes("%")) reasons.push("Contains '%' (blocks percent-encoded traversal).");
  if (raw.startsWith("/") || raw.startsWith("\\")) reasons.push("Absolute or rooted path rejected.");
  if (raw.includes("\\")) reasons.push("Backslash rejected; canonical POSIX '/' separators required.");
  const parts = raw.split("/");
  if (parts.some((p) => p === "" || p === "." || p === "..")) reasons.push("Empty, '.', or '..' segment rejected (traversal guard).");
  if (parts.some((p) => RESERVED_WIN.test(p))) reasons.push("Windows reserved device name (CON/PRN/AUX/NUL/COM/LPT) rejected.");
  if (reasons.length === 0) {
    out.className = "result-box result-ok";
    out.innerHTML = `<strong>✅ ALLOWED (Canonical Safe Path):</strong> <code>${raw}</code> passed all M3-A17.1 ASCII, ADS, traversal, and reserved-name checks.`;
  } else {
    out.className = "result-box result-bad";
    out.innerHTML = `<strong>⛔ REJECTED (FoundationInputError):</strong><br>• ${reasons.join("<br>• ")}`;
  }
}

async function computeSha256(text) {
  const data = new TextEncoder().encode(text);
  const hashBuf = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(hashBuf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function verifySha(fill = false) {
  const txt = document.getElementById("j-sha-text").value;
  const expEl = document.getElementById("j-sha-expected");
  const out = document.getElementById("j-sha-out");
  const digest = await computeSha256(txt);
  if (fill) expEl.value = digest;
  const exp = expEl.value.trim();
  if (!exp) {
    out.className = "result-box result-ok mono";
    out.innerHTML = `Computed SHA-256:<br><strong>${digest}</strong>`;
    return;
  }
  if (!/^[a-f0-9]{64}$/.test(exp)) {
    out.className = "result-box result-bad mono";
    out.innerHTML = `⛔ INVALID_SHA256_FORMAT: Expected value fails strict \\A[a-f0-9]{64}\\Z check.`;
    return;
  }
  if (exp === digest) {
    out.className = "result-box result-ok mono";
    out.innerHTML = `✅ INTEGRITY VERIFIED<br>Digest: <strong>${digest}</strong>`;
  } else {
    out.className = "result-box result-bad mono";
    out.innerHTML = `⛔ SHA256_MISMATCH<br>Actual:   ${digest}<br>Expected: ${exp}`;
  }
}

const PRIVACY_ALLOWLIST = {
  candidate_id: (v) => typeof v === "string" && v.length <= 80,
  verdict: (v) => ["PASS_SYNTHETIC_GATE", "FAIL_SYNTHETIC_GATE", "RECONCILIATION_REQUIRED"].includes(v),
  auroc: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  auprc: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  accuracy: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  balanced_accuracy: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  precision: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  recall: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  specificity: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  f1_score: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  brier_score: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  brier_skill_score: (v) => typeof v === "number" && Number.isFinite(v) && v <= 1.0,
  ece: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1,
  synthetic_only: (v) => typeof v === "boolean",
};

function runPrivacySanitizer() {
  const sum = document.getElementById("j-priv-summary");
  const outEl = document.getElementById("j-priv-out");
  let parsed;
  try {
    parsed = JSON.parse(document.getElementById("j-priv-in").value);
  } catch (e) {
    sum.className = "result-box result-bad";
    sum.textContent = "⛔ Invalid JSON syntax: " + e.message;
    outEl.value = "";
    return;
  }
  const safe = {};
  const blocked = [];
  for (const [k, v] of Object.entries(parsed)) {
    if (Object.prototype.hasOwnProperty.call(PRIVACY_ALLOWLIST, k) && PRIVACY_ALLOWLIST[k](v)) {
      safe[k] = v;
    } else {
      blocked.push(k);
    }
  }
  outEl.value = JSON.stringify(safe, null, 2);
  sum.className = blocked.length ? "result-box result-ok" : "result-box result-ok";
  sum.innerHTML = `<strong>✅ Sanitized:</strong> Kept <strong>${Object.keys(safe).length}</strong> allowlisted fields | Blocked/redacted <strong>${blocked.length}</strong> fields: <code>${blocked.join(", ") || "none"}</code>`;
}

// ---------- TAB 4: BENCHMARKS ----------
function renderBenchmarks() {
  document.getElementById("m1-table").innerHTML = M1_BENCHMARKS.map((m, i) => `
    <tr class="${i === 4 ? "highlight" : ""}">
      <td>${m.name}</td>
      <td><span class="badge ${m.role.includes("Primary") ? "b-blue" : "b-gray"}">${m.role}</span></td>
      <td class="num">${m.auroc.toFixed(4)}</td>
      <td class="num">${m.auprc.toFixed(4)}</td>
      <td class="num">${m.f1.toFixed(4)}</td>
      <td class="num">${m.brier.toFixed(4)}</td>
      <td class="num">${m.ece.toFixed(4)}</td>
    </tr>`).join("");

  updateConfusionMatrix();

  if (BUNDLE) {
    const top = BUNDLE.gradient_boosting.feature_importances.slice(0, 8);
    const mx = Math.max(0.01, ...top.map((d) => d.importance));
    document.getElementById("feat-imp-list").innerHTML = top.map((d) => `
      <div class="contrib-row">
        <span>${FEATURE_LABELS[d.feature] || d.feature}</span>
        <div class="contrib-track"><div class="contrib-fill imp" style="width:${(d.importance / mx) * 100}%;"></div></div>
        <span class="num mono">${(d.importance * 100).toFixed(1)}%</span>
      </div>`).join("");
  }
}

function updateConfusionMatrix() {
  const key = document.getElementById("cm-model-sel").value;
  let m;
  if (key === "live_gb" && BUNDLE) {
    m = BUNDLE.gradient_boosting.test_metrics;
  } else if (key === "live_lr" && BUNDLE) {
    m = BUNDLE.logistic_regression.test_metrics;
  } else {
    m = M1_BENCHMARKS[parseInt(key, 10) || 4];
  }
  document.getElementById("cm-tn").textContent = m.tn.toLocaleString();
  document.getElementById("cm-fp").textContent = m.fp.toLocaleString();
  document.getElementById("cm-fn").textContent = m.fn.toLocaleString();
  document.getElementById("cm-tp").textContent = m.tp.toLocaleString();
  document.getElementById("cm-extra").innerHTML =
    `AUROC: <strong>${m.auroc.toFixed(4)}</strong> &bull; AUPRC: <strong>${m.auprc.toFixed(4)}</strong> &bull; ` +
    `Recall: <strong>${(m.rec ?? m.recall).toFixed(4)}</strong> &bull; Specificity: <strong>${(m.spec ?? m.specificity).toFixed(4)}</strong> &bull; Brier: <strong>${m.brier.toFixed(4)}</strong>`;
}

// ---------- BOOTSTRAP ----------
async function init() {
  // Tab switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    });
  });

  // Load real trained JSON model bundle
  const res = await fetch("model_bundle.json");
  BUNDLE = await res.json();

  // Build preset buttons
  const pbar = document.getElementById("preset-bar");
  BUNDLE.presets.forEach((p, idx) => {
    const b = document.createElement("button");
    b.className = "btn sm";
    b.textContent = p.label;
    b.addEventListener("click", () => loadPreset(p, b));
    pbar.appendChild(b);
    if (idx === 2) loadPreset(p, b); // default to Elevated Risk for impactful first impression
  });

  // Wire all clinical inputs & threshold slider
  document.querySelectorAll("#tab-lab input, #tab-lab select").forEach((el) => {
    el.addEventListener("input", () => {
      if (el.id !== "thr-slider" && CURRENT_PRESET) {
        document.getElementById("active-preset-tag").textContent = "Custom patient inputs (live)";
      }
      updatePrediction();
    });
  });

  // Agent controls
  document.getElementById("ag-step").addEventListener("click", agentStep);
  document.getElementById("ag-reset").addEventListener("click", agentReset);
  document.getElementById("ag-play").addEventListener("click", () => {
    if (agTimer) {
      clearInterval(agTimer); agTimer = null;
      document.getElementById("ag-play").textContent = "▶ Auto-Play Campaign";
      return;
    }
    if (agIdx >= AGENT_SCRIPT.length) agentReset();
    document.getElementById("ag-play").textContent = "⏸ Pause";
    agentStep();
    agTimer = setInterval(agentStep, 650);
  });

  // Judge controls
  document.querySelectorAll("[data-path]").forEach((b) => {
    b.addEventListener("click", () => {
      document.getElementById("j-path-input").value = b.dataset.path;
      validateJudgePath(b.dataset.path);
    });
  });
  document.getElementById("j-path-btn").addEventListener("click", () => validateJudgePath(document.getElementById("j-path-input").value));
  document.getElementById("j-sha-btn").addEventListener("click", () => verifySha(false));
  document.getElementById("j-sha-fill").addEventListener("click", () => verifySha(true));
  document.getElementById("j-priv-btn").addEventListener("click", runPrivacySanitizer);
  validateJudgePath(document.getElementById("j-path-input").value);
  verifySha(false);
  runPrivacySanitizer();

  // Benchmarks & meta
  renderBenchmarks();
  document.getElementById("cm-model-sel").addEventListener("change", updateConfusionMatrix);
  document.getElementById("bundle-meta").innerHTML = `
    <strong>Target:</strong> <code>${BUNDLE.meta.target}</code> &bull;
    <strong>Splits:</strong> Train <code>${BUNDLE.meta.train_rows.toLocaleString()}</code> / Val <code>${BUNDLE.meta.validation_rows.toLocaleString()}</code> / Test <code>${BUNDLE.meta.test_rows.toLocaleString()}</code> &bull;
    <strong>Train positive rate:</strong> <code>${(BUNDLE.meta.train_positive_rate * 100).toFixed(2)}%</code><br>
    <strong>Live Demo GBDT:</strong> <code>${BUNDLE.gradient_boosting.n_estimators}</code> trees (depth <code>${BUNDLE.gradient_boosting.max_depth}</code>), Val AUROC <code>${BUNDLE.gradient_boosting.val_metrics.auroc}</code>, Test AUROC <code>${BUNDLE.gradient_boosting.test_metrics.auroc}</code><br>
    <strong>Live Demo Logistic Regression:</strong> Val AUROC <code>${BUNDLE.logistic_regression.val_metrics.auroc}</code>, Test AUROC <code>${BUNDLE.logistic_regression.test_metrics.auroc}</code><br>
    <span style="color:#991b1b;">${BUNDLE.meta.disclaimer}</span>`;
}

init().catch((err) => {
  console.error(err);
  document.body.insertAdjacentHTML("afterbegin", `<div style="background:#fef2f2;color:#991b1b;padding:12px;text-align:center;font-weight:700;">Failed to load model_bundle.json — serve via HTTP (e.g. python -m http.server 8080) or GitHub Pages. Error: ${err.message}</div>`);
});
