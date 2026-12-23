/* CareCompanion web interface - plain JavaScript, no build step. */
"use strict";

/* A date a number of days from now, as YYYY-MM-DD in local time */
const dayFromNow = (days) => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const ASSISTANTS = {
  carecompanion: {
    name: "CareCompanion", line: "blue",
    welcome: "How can I help today?",
    intro: "I answer questions about visiting hours, billing and discharge using Northfield General's own policy documents, and I show which policy each answer came from. I can't give medical advice.",
    placeholder: "Ask about visiting hours, billing or discharge…",
    suggestions: [
      "Can my brother visit me in the ICU at 9 pm tonight?",
      "How do I set up a payment plan for my bill?",
      "What happens on the day I'm discharged?",
    ],
  },
  scheduling: {
    name: "Scheduling", line: "green",
    welcome: "Let's sort out appointments.",
    intro: "I look patients up in the hospital registry, check what's already booked, book new visits and register new patients. Every answer comes from the records, never from guesswork.",
    placeholder: "Ask about a patient's appointments…",
    suggestions: [
      "Does Maria Rivera have any appointments coming up?",
      `Book James Okafor into Physical Therapy on ${dayFromNow(14)}.`,
      "Register a new patient: Asha Verma, born 1990-05-17.",
      "What is Linh Tran booked for?",
    ],
  },
  coordinator: {
    name: "Care coordinator", line: "violet",
    welcome: "Give me the whole request.",
    intro: "I break a request into steps and hand each one to a specialist agent: the Records Specialist finds the patient, the Scheduling Specialist checks and books. You get one complete answer.",
    placeholder: "Describe what needs to happen for a patient…",
    suggestions: [
      "Maria Rivera was discharged on July 15 after a cardiac procedure and needs a cardiology follow-up within two weeks. Check whether she has one; if not, book cardiology for 2026-07-28.",
      "Make sure Linh Tran has a lab draw before her primary care visit.",
    ],
  },
  docs: {
    name: "Azure docs helper", line: "slate",
    welcome: "Ask about Azure or Foundry.",
    intro: "For the hospital IT team. I search Microsoft Learn live through its MCP server and name the page each answer comes from.",
    placeholder: "Ask an Azure or Microsoft Foundry question…",
    suggestions: [
      "What is a Foundry project endpoint, and where do I find it in the portal?",
      "How do I give an App Service managed identity access to Microsoft Foundry?",
    ],
  },
};

const VIEWS = {
  ask: { title: (a) => ASSISTANTS[a].name },
  patients: { title: () => "Patients & appointments", line: "teal" },
  discharge: { title: () => "Discharge summaries", line: "amber" },
};

const state = {
  view: "ask",
  assistant: "carecompanion",
  threads: {},            // assistant -> [{role, html|text, ...}]
  conversations: {},      // assistant -> conversation id
  emergencies: {},        // assistant -> banner text, when that conversation raised one
  busy: false,
  patients: [],
  selectedPatient: null,
  configured: true,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/* ------------------------------------------------------------------ */
/* Storage that never throws (private mode, blocked storage, previews) */
/* ------------------------------------------------------------------ */
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } },
};

/* ------------------------------------------------------------------ */
/* API                                                                 */
/* ------------------------------------------------------------------ */
async function api(path, options = {}) {
  const opts = { ...options, headers: { ...(options.headers || {}) } };
  if (opts.body && !(opts.body instanceof FormData)) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new Error("Can't reach the CareCompanion server. Check that it is running.");
  }
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON */ }
  if (!res.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
    throw new Error(msg || `Request failed (${res.status}).`);
  }
  return data;
}

/* ------------------------------------------------------------------ */
/* Safe Markdown -> HTML (escape first, then a small set of rules)     */
/* ------------------------------------------------------------------ */
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https:\/\/[^)\s]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}

function markdown(src) {
  const lines = escapeHtml(src).replace(/\r/g, "").split("\n");
  const out = [];
  let list = null; let para = []; let table = null;
  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`); list = null; } };
  const flushTable = () => {
    if (!table) return;
    const rows = table.filter((r) => !/^\s*\|?\s*:?-{2,}/.test(r));
    const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
    const [head, ...body] = rows;
    out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${
      body.map((r) => `<tr>${cells(r).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
    table = null;
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    let m;
    if (/^\s*\|.*\|\s*$/.test(line)) { flushPara(); flushList(); (table ||= []).push(line); continue; }
    flushTable();
    if (!line.trim()) { flushPara(); flushList(); continue; }
    if ((m = line.match(/^#{1,6}\s+(.*)/))) { flushPara(); flushList(); out.push(`<h4>${inline(m[1])}</h4>`); continue; }
    if ((m = line.match(/^\s*[-*•]\s+(.*)/))) {
      flushPara(); if (!list || list.tag !== "ul") { flushList(); list = { tag: "ul", items: [] }; }
      list.items.push(m[1]); continue;
    }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) {
      flushPara(); if (!list || list.tag !== "ol") { flushList(); list = { tag: "ol", items: [] }; }
      list.items.push(m[1]); continue;
    }
    if (list && /^\s{2,}\S/.test(raw)) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
    flushList(); para.push(line.trim());
  }
  flushPara(); flushList(); flushTable();
  return out.join("");
}

/* ------------------------------------------------------------------ */
/* Navigation                                                          */
/* ------------------------------------------------------------------ */
function go(view, assistant) {
  state.view = view;
  if (assistant) state.assistant = assistant;
  const line = view === "ask" ? ASSISTANTS[state.assistant].line : VIEWS[view].line;
  document.body.dataset.line = line;
  $("#view-title").textContent = VIEWS[view].title(state.assistant);
  document.title = `${$("#view-title").textContent} | CareCompanion`;

  $$(".route").forEach((r) => {
    const active = r.dataset.view === view && (view !== "ask" || r.dataset.assistant === state.assistant);
    if (active) r.setAttribute("aria-current", "page"); else r.removeAttribute("aria-current");
  });
  $$(".view").forEach((v) => { v.hidden = v.id !== `view-${view}`; });

  if (view === "ask") renderThread();
  if (view === "patients") loadPatients();
  location.hash = view === "ask" ? state.assistant : view;
}

function routeFromHash() {
  const h = location.hash.replace("#", "");
  if (ASSISTANTS[h]) return go("ask", h);
  if (VIEWS[h] && h !== "ask") return go(h);
  return go("ask", "carecompanion");
}

/* ------------------------------------------------------------------ */
/* Ask                                                                 */
/* ------------------------------------------------------------------ */
function thread() { return (state.threads[state.assistant] ||= []); }

function renderThread() {
  const a = ASSISTANTS[state.assistant];
  const box = $("#thread");
  box.textContent = "";
  const alertText = state.emergencies[state.assistant];
  $("#emergency").hidden = !alertText;
  if (alertText) $("#emergency-text").textContent = alertText;
  $("#message").placeholder = a.placeholder;
  if (!thread().length) {
    const w = document.createElement("div");
    w.className = "welcome";
    w.innerHTML = `<h2>${escapeHtml(a.welcome)}</h2><p>${escapeHtml(a.intro)}</p><div class="suggestions"></div>`;
    a.suggestions.forEach((s) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "suggestion"; b.textContent = s;
      b.addEventListener("click", () => send(s));
      $(".suggestions", w).append(b);
    });
    box.append(w);
  }
  thread().forEach((m) => box.append(messageEl(m)));
}

function messageEl(m) {
  const el = document.createElement("div");
  if (m.role === "user") {
    el.className = "msg user"; el.textContent = m.text; return el;
  }
  el.className = `msg bot${m.error ? " error" : ""}`;
  const who = document.createElement("p");
  who.className = "msg-who";
  who.textContent = m.error ? "Couldn't answer" : ASSISTANTS[m.assistant].name;
  el.append(who);
  if (m.pending) {
    const t = document.createElement("div");
    t.className = "typing"; t.setAttribute("aria-label", "Working on it");
    t.innerHTML = "<span></span><span></span><span></span>";
    el.append(t); return el;
  }
  const body = document.createElement("div");
  body.className = "prose";
  if (m.error) body.textContent = m.text; else body.innerHTML = markdown(m.text);
  el.append(body);

  if (m.steps && m.steps.length) {
    const trail = document.createElement("ol");
    trail.className = "trail"; trail.setAttribute("aria-label", "What the assistant did");
    m.steps.forEach((s) => {
      const li = document.createElement("li");
      li.innerHTML = `<span class="dot"></span>${escapeHtml(s.label)}`;
      trail.append(li);
    });
    el.append(trail);
  }
  if (m.citations && m.citations.length) {
    const p = document.createElement("p");
    p.className = "sources";
    p.innerHTML = `Source${m.citations.length > 1 ? "s" : ""}: ${
      m.citations.map((c) => `<strong>${escapeHtml(c.title)}</strong>`).join(", ")}`;
    el.append(p);
  }
  return el;
}

async function send(text) {
  const message = (text ?? $("#message").value).trim();
  if (!message || state.busy) return;
  const assistant = state.assistant;
  const list = thread();
  list.push({ role: "user", text: message });
  const pending = { role: "bot", assistant, pending: true };
  list.push(pending);
  $("#message").value = ""; autoGrow();
  state.busy = true; $("#send").disabled = true;
  renderThread(); scrollToEnd();

  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: { message, assistant, conversation_id: state.conversations[assistant] || null },
    });
    state.conversations[assistant] = data.conversation_id;
    Object.assign(pending, { pending: false, text: data.reply || "(No answer returned.)",
      steps: data.steps, citations: data.citations });
    if (data.emergency) state.emergencies[assistant] = data.emergency_message;
    if (data.data_changed) { state.patients = []; toast("Records updated. See Patients & appointments."); }
  } catch (err) {
    Object.assign(pending, { pending: false, error: true, text: err.message });
  } finally {
    state.busy = false; $("#send").disabled = false;
    if (state.view === "ask" && state.assistant === assistant) { renderThread(); scrollToEnd(); }
    $("#message").focus();
  }
}

function scrollToEnd() {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top: document.body.scrollHeight, behavior: reduce ? "auto" : "smooth" });
}

function autoGrow() {
  const t = $("#message");
  t.style.height = "auto";
  t.style.height = `${Math.min(t.scrollHeight, 200)}px`;
}

/* ------------------------------------------------------------------ */
/* Patients                                                            */
/* ------------------------------------------------------------------ */
const fmtDate = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return { day: iso, time: "" };
  return {
    day: d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }),
    time: d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }),
  };
};

async function loadPatients() {
  if (!state.patients.length) {
    try { state.patients = await api("/api/patients"); } catch (e) { toast(e.message); return; }
  }
  renderPatientList();
  if (state.selectedPatient) selectPatient(state.selectedPatient, false);
}

function renderPatientList() {
  const q = $("#patient-filter").value.trim().toLowerCase();
  const ul = $("#patient-items");
  ul.textContent = "";
  state.patients
    .filter((p) => !q || p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q))
    .forEach((p) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button"; b.className = "patient-item"; b.setAttribute("role", "option");
      b.setAttribute("aria-selected", String(p.id === state.selectedPatient));
      const next = p.nextAppointment ? `Next: ${p.nextAppointment.department}, ${fmtDate(p.nextAppointment.datetime).day}` : "No upcoming appointments";
      b.innerHTML = `<span class="pi-name">${escapeHtml(p.name)}</span>
        <span class="pi-meta">${escapeHtml(p.id)}, born ${escapeHtml(p.birthDate)}</span>
        <span class="pi-meta">${escapeHtml(next)}</span>`;
      b.addEventListener("click", () => selectPatient(p.id));
      li.append(b); ul.append(li);
    });
  if (!ul.children.length) ul.innerHTML = '<li class="pi-meta">No patients match that filter.</li>';
}

async function selectPatient(id, highlightNewest = false, freshId = null) {
  state.selectedPatient = id;
  renderPatientList();
  const p = state.patients.find((x) => x.id === id);
  if (!p) return;
  const box = $("#patient-detail");
  box.textContent = "";
  box.append($("#tpl-patient-detail").content.cloneNode(true));
  $(".pd-name", box).textContent = p.name;
  $(".pd-meta", box).textContent = `${p.id}, born ${p.birthDate}. Primary care: ${p.primaryCareProvider}. Phone ${p.phone}.`;
  $(".pd-note", box).textContent = p.notes || "";

  const tl = $(".timeline", box);
  tl.innerHTML = "<li><span>Loading…</span></li>";
  try {
    const appts = await api(`/api/patients/${encodeURIComponent(id)}/appointments`);
    tl.textContent = "";
    if (!appts.length) tl.innerHTML = "<li><span>No appointments yet.</span></li>";
    appts.forEach((a) => {
      const { day, time } = fmtDate(a.datetime);
      const li = document.createElement("li");
      if (a.appointmentId === freshId) li.className = "fresh";
      li.innerHTML = `<span class="tl-date">${escapeHtml(day)}<small>${escapeHtml(a.status === "booked" ? "Time to be confirmed" : time)}</small></span>
        <span class="tl-what"><strong>${escapeHtml(a.department)}</strong><br>
        <span class="tl-where">${escapeHtml(a.provider)}, ${escapeHtml(a.location)}</span></span>
        <span class="badge ${escapeHtml(a.status)}">${escapeHtml(a.status)}</span>`;
      tl.append(li);
    });
  } catch (e) { tl.innerHTML = `<li><span>${escapeHtml(e.message)}</span></li>`; }

  const form = $(".book", box);
  form.date.min = dayFromNow(0);
  form.addEventListener("submit", (ev) => book(ev, id));
  if (highlightNewest) $(".book button", box).focus();
}

function showAddPatient() {
  state.selectedPatient = null;
  if (state.patients.length) renderPatientList();
  const box = $("#patient-detail");
  box.textContent = "";
  box.append($("#tpl-add-patient").content.cloneNode(true));
  const form = $("#patient-form", box);
  form.birth_date.max = dayFromNow(0);
  form.addEventListener("submit", addPatient);
  form.elements.name.focus();
}

async function addPatient(ev) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const err = $(".form-error", form);
  const body = Object.fromEntries(new FormData(form));
  err.textContent = "";
  if (!body.name.trim()) { err.textContent = "Enter the patient's full name."; form.elements.name.focus(); return; }
  if (!body.birth_date) { err.textContent = "Choose the date of birth."; form.birth_date.focus(); return; }
  const btn = $("button[type=submit]", form);
  btn.disabled = true; btn.textContent = "Saving…";
  try {
    const p = await api("/api/patients", { method: "POST", body });
    toast(`${p.name} added as ${p.id}`);
    state.patients = [];
    $("#patient-filter").value = "";
    state.selectedPatient = p.id;
    await loadPatients();
  } catch (e) {
    err.textContent = e.message;
    btn.disabled = false; btn.textContent = "Save patient";
  }
}

async function book(ev, patientId) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const err = $(".form-error", form);
  const department = form.department.value;
  const date = form.date.value;
  err.textContent = "";
  if (!date) { err.textContent = "Choose a date for the appointment."; form.date.focus(); return; }
  const btn = $("button[type=submit]", form);
  btn.disabled = true; btn.textContent = "Booking…";
  try {
    const r = await api("/api/appointments", { method: "POST", body: { patient_id: patientId, department, date } });
    toast(`Appointment booked. Confirmation ${r.confirmationCode}`);
    state.patients = [];
    await loadPatients();
    await selectPatient(patientId, false, r.appointmentId);
  } catch (e) {
    err.textContent = e.message;
    btn.disabled = false; btn.textContent = "Book appointment";
  }
}

/* ------------------------------------------------------------------ */
/* Discharge                                                           */
/* ------------------------------------------------------------------ */
function setStep(step, status) {
  const li = $(`#pipeline li[data-step="${step}"]`);
  li.classList.remove("running", "done", "failed");
  if (status) li.classList.add(status);
}

async function runDischarge(ev) {
  ev.preventDefault();
  const useSample = $("input[name=source]:checked").value === "sample";
  const file = $("#discharge-file").files[0];
  if (!useSample && !file) { $("#discharge-file").click(); return; }

  const btn = $("#discharge-run");
  btn.disabled = true; btn.textContent = "Preparing…";
  ["extract", "structure", "summary"].forEach((s) => setStep(s, null));
  $("#discharge-results").hidden = true;

  let step = "extract";
  try {
    setStep("extract", "running");
    const fd = new FormData();
    if (useSample) fd.append("use_sample", "true"); else fd.append("file", file);
    const ex = await api("/api/discharge/extract", { method: "POST", body: fd });
    setStep("extract", "done");
    $("#raw-markdown").textContent = ex.markdown;

    step = "structure";
    setStep("structure", "running");
    setStep("summary", "running");
    step = "structure+summary";
    const [st, su] = await Promise.allSettled([
      api("/api/discharge/structure", { method: "POST", body: { markdown: ex.markdown } }),
      api("/api/discharge/summary", { method: "POST", body: { markdown: ex.markdown } }),
    ]);
    $("#discharge-results").hidden = false;

    if (st.status === "fulfilled") { setStep("structure", "done"); renderFacts(st.value.record); }
    else { setStep("structure", "failed"); $("#facts").innerHTML = `<h2>Key facts</h2><p class="fact-sub">${escapeHtml(st.reason.message)}</p>`; }

    if (su.status === "fulfilled") { setStep("summary", "done"); $("#summary-text").innerHTML = markdown(su.value.summary); }
    else { setStep("summary", "failed"); $("#summary-text").textContent = su.reason.message; }
    toast(st.status === "fulfilled" && su.status === "fulfilled" ? "Summary ready." : "Finished with problems. See the red steps.");
  } catch (e) {
    setStep(step === "extract" ? "extract" : "structure", "failed");
    toast(e.message);
  } finally {
    btn.disabled = false; btn.textContent = "Prepare summary";
  }
}

function renderFacts(r) {
  const meds = (r.medications || []).map((m) =>
    `<tr><td>${escapeHtml(m.name)}</td><td>${escapeHtml(m.dose)}</td><td>${escapeHtml(m.schedule)}</td></tr>`).join("");
  const warn = (r.warning_signs || []).map((w) => `<li>${escapeHtml(w)}</li>`).join("");
  const fu = r.follow_up || {};
  $("#facts").innerHTML = `
    <h2>${escapeHtml(r.patient_name || "Patient")}</h2>
    <p class="fact-sub">Discharged ${escapeHtml(r.discharge_date || "date not stated")}</p>
    <dl>
      <div><dt>Diagnosis</dt><dd>${escapeHtml(r.diagnosis || "Not stated")}</dd></div>
      <div><dt>Medications</dt><dd>${meds ? `<table><thead><tr><th>Medicine</th><th>Dose</th><th>When</th></tr></thead><tbody>${meds}</tbody></table>` : "None listed"}</dd></div>
      <div><dt>Follow-up</dt><dd>${escapeHtml([fu.department, fu.timeframe].filter(Boolean).join(", ") || "None listed")}</dd></div>
      <div><dt>Warning signs</dt><dd>${warn ? `<ul class="warn-list">${warn}</ul>` : "None listed"}</dd></div>
    </dl>`;
}

/* ------------------------------------------------------------------ */
/* Misc                                                                */
/* ------------------------------------------------------------------ */
let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 4200);
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  store.set("cc-theme", theme);
}

async function loadStatus() {
  try {
    const s = await api("/api/status");
    state.configured = s.configured;
    $("#st-env").textContent = s.environment;
    $("#st-model").textContent = s.model;
    $("#st-agent").textContent = s.agent;
    $("#st-storage").textContent = s.storage;
    $("#st-monitor").textContent = s.monitoring ? "On" : "Off";
    $("#st-monitor").className = s.monitoring ? "on" : "";
    $("#config-notice").hidden = s.configured;
    if (s.user) { $("#who").textContent = `Signed in as ${s.user}`; $("#who").hidden = false; }
  } catch {
    $("#st-env").textContent = "Unavailable";
  }
}

function init() {
  const saved = store.get("cc-theme");
  applyTheme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  $("#theme-toggle").addEventListener("click", () =>
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));

  $$(".route").forEach((r) => r.addEventListener("click", () => go(r.dataset.view, r.dataset.assistant)));
  window.addEventListener("hashchange", () => {
    const h = location.hash.replace("#", "");
    const current = state.view === "ask" ? state.assistant : state.view;
    if (h !== current) routeFromHash();
  });

  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
  $("#message").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  $("#message").addEventListener("input", autoGrow);
  $("#new-chat").addEventListener("click", () => {
    state.threads[state.assistant] = [];
    delete state.conversations[state.assistant];
    delete state.emergencies[state.assistant];
    renderThread(); $("#message").focus();
  });
  $("#emergency-close").addEventListener("click", () => {
    delete state.emergencies[state.assistant];
    $("#emergency").hidden = true;
  });

  $("#patient-filter").addEventListener("input", renderPatientList);
  $("#add-patient").addEventListener("click", showAddPatient);

  $("#discharge-form").addEventListener("submit", runDischarge);
  $$("input[name=source]").forEach((r) => r.addEventListener("change", () => {
    if (r.value === "upload" && r.checked) $("#discharge-file").click();
  }));
  $("#discharge-file").addEventListener("change", (e) => {
    const f = e.target.files[0];
    if (f) $("input[value=upload]").nextElementSibling.querySelector("strong").textContent = f.name;
  });
  $("#copy-summary").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#summary-text").innerText); toast("Summary copied."); }
    catch { toast("Copy isn't available here. Select the text instead."); }
  });
  $("#print-summary").addEventListener("click", () => window.print());

  loadStatus();
  routeFromHash();
}

document.addEventListener("DOMContentLoaded", init);
