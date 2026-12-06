/* Estate Manager front-end: vanilla ES6, no build step. */
"use strict";

const POLL_MS = 2500;
const MAX_RECORD_SECONDS = 120;

const state = {
  profiles: [],
  presets: [],            // demo presets from the server, each tied to one profile phone
  active: null,           // active profile phone
  lastId: 0,              // last rendered message id for the active chat
  lastDay: null,
  file: null,
  sending: false,
  traceTickets: [],
  traceSelected: null,    // ticket id pinned in the trace tab (null = latest)
  ledgerSnapshot: {},
  tab: "ledger",
  seen: JSON.parse(localStorage.getItem("em_seen") || "{}"),
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html !== undefined) n.innerHTML = html;
  return n;
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = (n) => (n === null || n === undefined || n === "") ? "—" : "₹" + Number(n).toLocaleString("en-IN");
const initials = (name) => String(name || "?").replace(/^\+/, "").split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const roleLabel = { OWNER: "Owner", PLUMBER: "Plumber", ELECTRICIAN: "Electrician", TENANT: "Tenant", UNKNOWN: "Test sender" };

function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), 3800);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* non-JSON */ }
  if (!res.ok) {
    let detail = data && (data.detail || data.error);
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join("; ");
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return data;
}

/* ====================================================== status */
async function loadStatus() {
  try {
    const s = await api("/api/status");
    const pill = $("#siePill");
    pill.classList.toggle("live", s.mode === "LIVE");
    pill.classList.toggle("mock", s.mode !== "LIVE");
    $("#siePillText").textContent = s.mode === "LIVE" ? "Live SIE · api.superlinked.com" : "Mock SIE (no API key)";
    pill.title = Object.entries(s.models).map(([k, v]) => `${k}: ${v}`).join("\n");
    state.presets = s.presets || [];
    renderPresets();
  } catch (e) {
    $("#siePillText").textContent = "Server unreachable";
  }
}

/* ====================================================== profiles */
async function loadProfiles() {
  const { profiles } = await api("/api/profiles");
  state.profiles = profiles;
  if (!state.active) {
    const owner = profiles.find((p) => p.role === "OWNER");
    state.active = (owner || profiles[0]).phone;
    updateHeader();
  }
  renderProfiles();
}

function renderProfiles() {
  const list = $("#profileList");
  list.innerHTML = "";
  const groups = [
    ["Owner", (p) => p.role === "OWNER"],
    ["Vendors", (p) => p.role === "PLUMBER" || p.role === "ELECTRICIAN"],
    ["Tenants", (p) => p.role === "TENANT"],
  ];
  for (const [label, fn] of groups) {
    const items = state.profiles.filter(fn);
    if (!items.length) continue;
    list.appendChild(el("div", "group-label", esc(label)));
    for (const p of items) {
      const lm = p.last_message;
      const unread = lm && lm.sender === "ESTATE_MANAGER" && lm.id > (state.seen[p.phone] || 0) && p.phone !== state.active;
      const preview = lm ? (lm.sender === "USER" ? "You: " : "") + (lm.text || (lm.attachment_type ? `[${lm.attachment_type}]` : "")) : p.phone;
      const meta = p.role === "TENANT" ? `<span class="badge TENANT">${esc(p.flat_number)}</span><span class="badge">${esc(p.preferred_language)}</span>`
        : `<span class="badge ${p.role}">${esc(roleLabel[p.role])}</span>`;
      const row = el("div", "profile" + (p.phone === state.active ? " active" : ""), `
        <div class="avatar ${p.role}">${esc(p.role === "UNKNOWN" ? "?" : initials(p.name))}</div>
        <div class="p-main">
          <div class="p-name">${esc(p.name)}</div>
          <div class="p-meta">${meta}</div>
          <div class="p-preview">${esc(preview.split("\n")[0])}</div>
        </div>
        ${unread ? '<span class="unread" title="New message"></span>' : ""}`);
      row.addEventListener("click", () => switchProfile(p.phone));
      list.appendChild(row);
    }
  }
}

function activeProfile() {
  return state.profiles.find((p) => p.phone === state.active) || { name: state.active, role: "UNKNOWN", phone: state.active };
}

function updateHeader() {
  const p = activeProfile();
  const flat = p.flat_number ? ` · ${p.flat_number}` : "";
  $("#chatSub").textContent = `Viewing as: ${p.name} (${roleLabel[p.role] || p.role}${flat}) ↔ Estate Manager · ${p.phone}`;
  renderPresets();
}

/* ====================================================== demo presets (per profile) */
function renderPresets() {
  const bar = $("#presets");
  const mine = state.presets.filter((p) => p.phone === state.active);
  bar.classList.toggle("hidden", !mine.length);
  bar.innerHTML = mine.length ? '<span class="presets-label">Demo</span>' : "";
  for (const p of mine) {
    const kind = p.kind === "audio" ? "voice" : p.kind === "image" ? "photo" : p.kind === "pdf" ? "pdf" : "";
    const btn = el("button", "preset", `${esc(p.title)}${kind ? ` <span class="muted">(${kind})</span>` : ""}`);
    btn.disabled = state.sending;
    btn.addEventListener("click", () => {
      const fd = new FormData();
      fd.append("preset_id", p.id);
      if (p.title.toLowerCase().includes("motor")) showTab("iot");
      sendMessage(fd, p.busy || "Estate Manager is reading the message…");
    });
    bar.appendChild(btn);
  }
}

async function switchProfile(phone) {
  if (phone === state.active) return;
  stopRecording(true);
  state.active = phone;
  state.lastId = 0;
  state.lastDay = null;
  $("#messages").innerHTML = "";
  updateHeader();
  renderProfiles();
  await loadMessages(true);
}

/* ====================================================== messages */
async function loadMessages(full = false) {
  const phone = state.active;
  if (!phone) return;
  const after = full ? 0 : state.lastId;
  const { messages } = await api(`/api/messages?phone=${encodeURIComponent(phone)}&after_id=${after}`);
  if (phone !== state.active) return;            // switched while loading
  const box = $("#messages");
  if (full) { box.innerHTML = ""; state.lastDay = null; state.lastId = 0; }
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 140;
  for (const m of messages) {
    if (m.id <= state.lastId) continue;
    box.appendChild(renderMessage(m));
    state.lastId = m.id;
  }
  if (!box.children.length) box.appendChild(el("div", "empty-chat", "No messages yet."));
  if (messages.length && (full || nearBottom)) box.scrollTop = box.scrollHeight;
  if (state.lastId) {
    state.seen[phone] = state.lastId;
    localStorage.setItem("em_seen", JSON.stringify(state.seen));
  }
}

async function refreshActionMessages() {
  // re-render owner messages whose ticket state may have changed (buttons -> status)
  if (activeProfile().role !== "OWNER") return;
  await loadMessages(true);
}

function renderMessage(m) {
  const frag = document.createDocumentFragment();
  const day = (m.created_at || "").slice(0, 10);
  if (day && day !== state.lastDay) {
    state.lastDay = day;
    const d = new Date(day + "T00:00:00");
    const label = day === new Date().toISOString().slice(0, 10) ? "Today" : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
    frag.appendChild(el("div", "day-sep", `<span>${esc(label)}</span>`));
  }
  const out = m.sender === "USER";
  const row = el("div", "msg-row " + (out ? "out" : "in"));
  const b = el("div", "bubble");
  if (!out) b.appendChild(el("div", "sender-tag", "Estate Manager"));
  if (m.attachment_url) b.appendChild(renderAttachment(m));
  if (m.text) b.appendChild(el("div", "text", esc(m.text)));
  if (m.ticket && !out) {
    const t = m.ticket;
    const conf = t.confidence_score !== null && t.confidence_score !== undefined ? ` · conf ${Number(t.confidence_score).toFixed(2)}` : "";
    const chip = el("span", "ticket-chip", `#${t.id} · ${esc((t.category || "").replace(/_/g, " "))}${t.sub_category ? " / " + esc(t.sub_category) : ""} · <span class="st ${esc(t.status)}">${esc((t.status || "").replace(/_/g, " "))}</span>${conf}`);
    chip.style.cursor = "pointer";
    chip.title = "Open in Live SIE Trace";
    chip.addEventListener("click", () => { state.traceSelected = t.id; showTab("trace"); loadTrace(); });
    b.appendChild(chip);
  }
  if (m.actions && m.actions.length) {
    const bar = el("div", "actions");
    for (const a of m.actions) {
      const btn = el("button", "btn " + (a.style || "primary"), esc(a.label));
      btn.addEventListener("click", () => doAction(m.ticket.id, a.action, bar));
      bar.appendChild(btn);
    }
    b.appendChild(bar);
  }
  const time = (m.created_at || "").slice(11, 16);
  b.appendChild(el("div", "meta", `${esc(time)}${out ? ' <span class="ticks">✓✓</span>' : ""}`));
  row.appendChild(b);
  frag.appendChild(row);
  return frag;
}

function renderAttachment(m) {
  const url = esc(m.attachment_url);
  if (m.attachment_type === "image") {
    const img = el("img", "thumb");
    img.src = m.attachment_url;
    img.alt = "attachment";
    img.addEventListener("click", () => { $("#lightboxImg").src = m.attachment_url; $("#lightbox").classList.remove("hidden"); });
    return img;
  }
  if (m.attachment_type === "audio") {
    const a = el("audio");
    a.controls = true;
    a.preload = "none";
    a.src = m.attachment_url;
    return a;
  }
  return el("a", "pdf", `<span class="badge" style="font-size:11px;padding:6px 7px">PDF</span><span>${esc(m.attachment_url.split("/").pop())}<br><small class="muted">PDF · open</small></span>`);
}

/* ====================================================== sending */
function setSending(on, label) {
  state.sending = on;
  $("#sendBtn").disabled = on;
  $("#micBtn").disabled = on;
  document.querySelectorAll(".preset").forEach((b) => (b.disabled = on));
  $("#typing").classList.toggle("hidden", !on);
  if (label) $("#typingText").textContent = label;
}

async function sendMessage(formData, label) {
  if (state.sending) return;
  setSending(true, label || "Estate Manager is reading your message… (SIE pipeline running)");
  const poll = setInterval(() => loadMessages().catch(() => {}), 1200);
  try {
    const res = await api("/api/messages", { method: "POST", body: formData });
    await loadMessages();
    await Promise.all([loadProfiles(), loadLedger(), loadTrace(), loadIoT()]);
    if (res.tickets && res.tickets.length > 1) {
      state.traceSelected = null;
      toast(`${res.tickets.length} tickets from one message: ` + res.tickets.map((t) => `#${t.ticket_id} ${t.category.replace(/_/g, " ")}`).join(", "));
    } else if (res.ticket_id) {
      state.traceSelected = null;
      toast(`Ticket #${res.ticket_id}: ${String(res.category || "").replace(/_/g, " ")} → ${String(res.status || "").replace(/_/g, " ")}`);
    }
  } catch (e) {
    toast("Send failed: " + e.message, true);
  } finally {
    clearInterval(poll);
    setSending(false);
  }
}

$("#composer").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const text = $("#textInput").value.trim();
  if (!text && !state.file) { toast("Type a message or attach a file"); return; }
  const fd = new FormData();
  fd.append("phone", state.active);
  fd.append("text", text);
  if (state.file) fd.append("file", state.file);
  $("#textInput").value = "";
  clearFile();
  sendMessage(fd);
});

$("#fileInput").addEventListener("change", (ev) => {
  const f = ev.target.files[0];
  if (!f) return;
  if (f.size > 15 * 1024 * 1024) { toast("File too large (max 15 MB)", true); ev.target.value = ""; return; }
  state.file = f;
  $("#fileChipName").textContent = `${f.name} (${Math.ceil(f.size / 1024)} KB). You can send it without text.`;
  $("#fileChip").classList.remove("hidden");
});
function clearFile() {
  state.file = null;
  $("#fileInput").value = "";
  $("#fileChip").classList.add("hidden");
}
$("#fileChipClear").addEventListener("click", clearFile);

/* ====================================================== voice notes (browser recording) */
const rec = { stream: null, recorder: null, chunks: [], start: 0, timer: null, cancelled: false };

async function startRecording() {
  if (state.sending) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
    toast("This browser cannot record audio. Use Chrome, Edge or Firefox on http://localhost.", true);
    return;
  }
  try {
    rec.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    toast("Microphone access was blocked. Allow it in the browser address bar and try again.", true);
    return;
  }
  rec.chunks = [];
  rec.cancelled = false;
  rec.recorder = new MediaRecorder(rec.stream);
  rec.recorder.ondataavailable = (e) => { if (e.data && e.data.size) rec.chunks.push(e.data); };
  rec.recorder.onstop = onRecordingStop;
  rec.recorder.start(250);
  rec.start = Date.now();
  $("#recordingBar").classList.remove("hidden");
  $("#micBtn").classList.add("active");
  const tickTimer = () => {
    const s = Math.floor((Date.now() - rec.start) / 1000);
    $("#recTime").textContent = `Recording ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (s >= MAX_RECORD_SECONDS) stopRecording(false);
  };
  tickTimer();
  rec.timer = setInterval(tickTimer, 250);
}

function stopRecording(cancel) {
  if (!rec.recorder || rec.recorder.state === "inactive") return;
  rec.cancelled = cancel;
  clearInterval(rec.timer);
  rec.recorder.stop();
  rec.stream.getTracks().forEach((t) => t.stop());
  $("#recordingBar").classList.add("hidden");
  $("#micBtn").classList.remove("active");
}

async function onRecordingStop() {
  const seconds = (Date.now() - rec.start) / 1000;
  if (rec.cancelled || !rec.chunks.length) return;
  if (seconds < 1) { toast("Recording too short. Hold on for at least a second."); return; }
  const blob = new Blob(rec.chunks, { type: rec.recorder.mimeType || "audio/webm" });
  let wav;
  try {
    wav = await toWav16k(blob);  // WAV works with every speech model; browser formats (webm/ogg) may not
  } catch (e) {
    toast("Could not process the recording: " + e.message, true);
    return;
  }
  const fd = new FormData();
  fd.append("phone", state.active);
  fd.append("text", $("#textInput").value.trim());
  fd.append("file", new File([wav], `voice_note_${Date.now()}.wav`, { type: "audio/wav" }));
  $("#textInput").value = "";
  sendMessage(fd, `Transcribing your ${Math.round(seconds)}s voice note with SIE Whisper…`);
}

async function toWav16k(blob) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  ctx.close();
  const rate = 16000;
  const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * rate)), rate);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);  // a mono destination downmixes stereo input
  src.start();
  const samples = (await offline.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0, o = 44; i < samples.length; i++, o += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

$("#micBtn").addEventListener("click", () => {
  if (rec.recorder && rec.recorder.state === "recording") stopRecording(false);
  else startRecording();
});
$("#recStop").addEventListener("click", () => stopRecording(false));
$("#recCancel").addEventListener("click", () => stopRecording(true));

/* ====================================================== reset */
$("#resetBtn").addEventListener("click", async () => {
  if (!confirm("Reset the demo? This deletes all chats, tickets, added tenants, ledger changes, uploaded files and IoT history, and starts fresh with the 5 original profiles.")) return;
  try {
    await api("/api/reset", { method: "POST" });
    localStorage.removeItem("em_seen");
    location.reload();
  } catch (e) {
    toast("Reset failed: " + e.message, true);
  }
});

/* ====================================================== owner actions */
async function doAction(ticketId, action, bar) {
  bar.querySelectorAll("button").forEach((b) => (b.disabled = true));
  try {
    const res = await api(`/api/tickets/${ticketId}/action`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }),
    });
    toast(`Ticket #${ticketId} → ${res.status.replace(/_/g, " ")}`);
    await Promise.all([refreshActionMessages(), loadProfiles(), loadLedger(), loadTrace()]);
  } catch (e) {
    toast(e.message, true);
    bar.querySelectorAll("button").forEach((b) => (b.disabled = false));
  }
}

/* ====================================================== ledger */
async function loadLedger() {
  const { tenants, summary } = await api("/api/ledger");
  $("#ledgerStats").innerHTML = `
    <div class="stat"><div class="k">Monthly rent roll</div><div class="v">${inr(summary.total_rent)}</div></div>
    <div class="stat"><div class="k">Outstanding</div><div class="v ${summary.outstanding ? "red" : ""}">${inr(summary.outstanding)}</div></div>
    <div class="stat"><div class="k">Paid / Pending</div><div class="v">${summary.paid} / ${summary.pending}</div></div>
    <div class="stat"><div class="k">Overdue</div><div class="v ${summary.overdue ? "red" : ""}">${summary.overdue}</div></div>`;
  const body = $("#ledgerBody");
  body.innerHTML = "";
  for (const t of tenants) {
    const key = `${t.rent_status}|${t.arrears_amount}`;
    const changed = state.ledgerSnapshot[t.id] && state.ledgerSnapshot[t.id] !== key;
    state.ledgerSnapshot[t.id] = key;
    const tr = el("tr", changed ? "flash" : "", `
      <td><b>${esc(t.flat_number)}</b></td><td>${esc(t.name)}</td>
      <td class="num">${inr(t.monthly_rent)}</td><td class="num">${inr(t.arrears_amount)}</td>
      <td><span class="rs ${esc(t.rent_status)}">${esc(t.rent_status)}</span></td>`);
    tr.style.cursor = "pointer";
    tr.title = "Open this tenant's WhatsApp";
    tr.addEventListener("click", () => switchProfile(t.phone));
    body.appendChild(tr);
  }
}

/* ====================================================== add tenant */
$("#addTenantForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = ev.target;
  const msg = $("#addTenantMsg");
  const data = Object.fromEntries(new FormData(form).entries());
  data.monthly_rent = parseInt(data.monthly_rent, 10) || 0;
  data.security_deposit = parseInt(data.security_deposit, 10) || 0;
  msg.className = "form-msg";
  msg.textContent = "Saving…";
  try {
    const res = await api("/api/profiles", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
    });
    msg.className = "form-msg ok";
    msg.textContent = `${res.profile.name} (${res.profile.flat_number}) added. Their WhatsApp profile is now in the left sidebar.`;
    form.reset();
    await Promise.all([loadProfiles(), loadLedger()]);
  } catch (e) {
    msg.className = "form-msg err";
    msg.textContent = "Could not add tenant: " + e.message;
  }
});

/* ====================================================== trace */
async function loadTrace() {
  const data = await api("/api/tickets/latest-trace?limit=20");
  state.traceTickets = data.tickets;
  $("#traceMode").textContent = data.sie.mode === "LIVE" ? "SIE: LIVE" : "SIE: MOCK";
  const sel = $("#traceSelect");
  const current = state.traceSelected;
  sel.innerHTML = data.tickets.map((t) =>
    `<option value="${t.id}">#${t.id} · ${esc(t.category.replace(/_/g, " "))} · ${esc(t.tenant ? t.tenant.flat_number : "flat ?")} · ${esc(t.status.replace(/_/g, " "))}</option>`).join("")
    || "<option>No tickets yet</option>";
  const chosen = data.tickets.find((t) => t.id === current) || data.tickets[0];
  if (chosen) sel.value = String(chosen.id);
  renderTrace(chosen);
}
$("#traceSelect").addEventListener("change", (ev) => {
  state.traceSelected = Number(ev.target.value);
  renderTrace(state.traceTickets.find((t) => t.id === state.traceSelected));
});

function renderTrace(t) {
  const box = $("#traceBody");
  if (!t) { box.innerHTML = '<p class="muted">Send a message from a tenant to see the SIE pipeline here.</p>'; return; }
  const ex = t.extracted_json || {};
  const conf = Number(t.confidence_score || 0);
  const color = conf >= 0.75 ? "#16a34a" : conf >= 0.5 ? "#f59e0b" : "#dc2626";
  const match = ex.match || {};
  const cands = (match.candidates || []).map((c) => `
      <div class="cand"><b>${esc(c.flat_number)}</b><div class="bar"><span style="width:${Math.round(c.score * 100)}%"></span></div><span>${Number(c.score).toFixed(3)}</span></div>`).join("");
  const rulesHtml = (ex.rules || []).map((r) => `<div class="rule"><b>${esc(r.rule)}</b> → ${esc(typeof r.result === "object" ? JSON.stringify(r.result) : r.result)}
      <span class="muted">${esc(Object.entries(r).filter(([k]) => !["rule", "result"].includes(k)).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · "))}</span></div>`).join("");
  const steps = (t.sie_trace_json || []).map((s) => {
    const body = [];
    if (s.input) body.push(`<div><span class="muted">input:</span> ${esc(s.input)}</div>`);
    if (s.error) body.push(`<div class="s-err">${esc(s.error)}</div>`);
    if (s.output !== null && s.output !== undefined) body.push(`<pre class="json">${esc(typeof s.output === "string" ? s.output : JSON.stringify(s.output, null, 2))}</pre>`);
    return `<details class="step"><summary><span class="mode ${esc(s.mode)}">${esc(s.mode)}</span><span class="s-name">${esc(s.step)}</span>
      <span class="s-model">${esc(s.model)}</span><span class="s-ms">${s.latency_ms ? s.latency_ms + " ms" : ""}</span></summary>
      <div class="s-body">${body.join("")}</div></details>`;
  }).join("");
  const structured = {
    category: t.category, sub_category: t.sub_category, intent: ex.intent, status: t.status,
    flat_number: match.flat_number, tenant: match.tenant_name, amount: ex.amount, utr_id: ex.utr_id, date: ex.date,
    person: ex.person, issue_type: ex.issue_type, emergency: ex.emergency, vendor: t.vendor,
    payment_check: ex.payment_check, vacate: ex.vacate, language: t.reply_language,
  };
  Object.keys(structured).forEach((k) => (structured[k] === undefined || structured[k] === null) && delete structured[k]);
  const liveCalls = (t.sie_trace_json || []).filter((s) => s.mode === "live").length;
  box.innerHTML = `
    <div class="card">
      <h4>Ticket #${t.id} · ${esc(t.created_at)}</h4>
      <div class="kv">
        <span class="k">Category</span><span class="v"><b>${esc(t.category)}</b>${t.sub_category ? " / " + esc(t.sub_category) : ""}</span>
        <span class="k">Status</span><span class="v"><span class="st ${esc(t.status)}">${esc(t.status)}</span></span>
        <span class="k">Sender</span><span class="v">${esc(t.sender_phone)}</span>
        <span class="k">Matched flat</span><span class="v">${esc(match.flat_number || "— (not guessed)")} ${match.tenant_name ? "· " + esc(match.tenant_name) : ""}</span>
        <span class="k">Routing</span><span class="v">${esc((ex.routing || {}).decided_by || "")}</span>
        <span class="k">Guardrail</span><span class="v"><span class="guard ${esc(t.guardrail_status)}">SIE Guard: ${esc(t.guardrail_status)}</span></span>
        <span class="k">SIE calls</span><span class="v">${liveCalls} live call(s)</span>
      </div>
      <div class="conf-bar"><span style="width:${Math.round(conf * 100)}%;background:${color}"></span><i class="thr"></i></div>
      <div class="conf-legend"><span>Confidence <b>${conf.toFixed(2)}</b> · ${esc((match.method || "").replace(/_/g, " "))}</span><span>threshold 0.75</span></div>
    </div>
    ${cands ? `<div class="card"><h4>SIE reranker · tenant candidates</h4>${cands}</div>` : ""}
    ${rulesHtml ? `<div class="card"><h4>Deterministic rules</h4>${rulesHtml}</div>` : ""}
    <div class="card"><h4>Structured output</h4><pre class="json">${esc(JSON.stringify(structured, null, 2))}</pre></div>
    <div class="card"><h4>Pipeline steps (click to expand raw output)</h4>${steps || '<p class="muted">No steps</p>'}</div>
    ${ex.transcript ? `<div class="card"><h4>Voice transcript (SIE STT)</h4><div style="font-size:13px">${esc(ex.transcript)}</div></div>` : ""}
    ${ex.ocr_text ? `<div class="card"><h4>OCR text (SIE OCR)</h4><pre class="json">${esc(ex.ocr_text)}</pre></div>` : ""}
    <div class="card"><h4>Full extracted_json</h4><pre class="json">${esc(JSON.stringify(ex, null, 2))}</pre></div>`;
}

/* ====================================================== tabs + panel */
function showTab(name) {
  state.tab = name;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  ["ledger", "add", "trace", "iot"].forEach((n) => $("#tab-" + n).classList.toggle("hidden", n !== name));
  $("#app").classList.remove("panel-collapsed");
}
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  showTab(b.dataset.tab);
  if (b.dataset.tab === "trace") loadTrace().catch(() => {});
  if (b.dataset.tab === "iot") loadIoT().catch(() => {});
}));

/* ====================================================== IoT water system */
async function loadIoT() {
  const data = await api("/api/iot/state");
  renderIoT(data);
  return data;
}

function renderIoT({ state: s, events }) {
  state.iot = s;
  const power = $("#powerBadge");
  power.textContent = `Power: ${s.electricity_on ? "ON" : "OFF"}`;
  power.className = "iot-badge " + (s.electricity_on ? "on" : "off");
  const motor = $("#motorBadge");
  motor.innerHTML = `<span class="motor-dot"></span>Motor: ${s.motor_on ? "RUNNING" : "OFF"}`;
  motor.className = "iot-badge" + (s.motor_on ? " running" : "");
  for (const [key, id] of [["overhead_level", "overhead"], ["sump_level", "sump"]]) {
    const v = s[key];
    const fill = $(`#${id}Fill`);
    fill.style.height = v + "%";
    fill.classList.toggle("low", id === "sump" ? v <= 25 : v === 0);
    $(`#${id}Pct`).textContent = v + "%";
  }
  $("#togglePower").textContent = s.electricity_on ? "Turn electricity OFF" : "Turn electricity ON";
  $("#iotEvents").innerHTML = (events || []).map((e) =>
    `<div><time>${esc((e.created_at || "").slice(11, 19))}</time>${esc(e.event)}</div>`).join("") || '<p class="muted">No events yet.</p>';
}

async function updateIoT(changes) {
  try {
    const data = await api("/api/iot/state", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
    });
    renderIoT(data);
  } catch (e) {
    toast(e.message, true);
  }
}

$("#togglePower").addEventListener("click", () => {
  if (state.iot) updateIoT({ electricity_on: !state.iot.electricity_on });
});
document.querySelectorAll("[data-iot]").forEach((b) => b.addEventListener("click", () => {
  if (!state.iot) return;
  const key = b.dataset.iot;
  const next = Math.max(0, Math.min(100, state.iot[key] + Number(b.dataset.step)));
  if (next !== state.iot[key]) updateIoT({ [key]: next });
}));
$("#togglePanel").addEventListener("click", () => $("#app").classList.toggle("panel-collapsed"));
$("#lightbox").addEventListener("click", () => $("#lightbox").classList.add("hidden"));

/* ====================================================== polling */
async function tick() {
  try {
    await Promise.all([loadProfiles(), state.sending ? null : loadMessages(), loadLedger()]);
    if (state.tab === "iot") await loadIoT();
    if (state.tab === "trace" && !state.sending) {
      const open = [...document.querySelectorAll("#traceBody details[open]")].length;
      if (!open) await loadTrace();
    }
  } catch (_) { /* server restarting: try again next tick */ }
}

(async function init() {
  await loadStatus();
  await loadProfiles();
  updateHeader();
  await Promise.all([loadMessages(true), loadLedger(), loadTrace(), loadIoT()]);
  setInterval(tick, POLL_MS);
})();
