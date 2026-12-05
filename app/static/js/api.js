// Shared helpers: API calls, formatting, toasts, modal, job tracking.

export async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
    if (!opts.method) init.method = "POST";
  }
  const res = await fetch(path, init);
  const type = res.headers.get("content-type") || "";
  const data = type.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = (data && (data.detail || data.error)) || res.statusText;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.data = data;
    throw err;
  }
  return data;
}

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return (n / 1024 ** i).toFixed(i > 1 ? 1 : 0) + " " + u[i];
}
export function fmtDur(s) {
  if (s == null) return "–";
  s = Math.round(s);
  const m = Math.floor(s / 60);
  return m ? `${m}:${String(s % 60).padStart(2, "0")}` : `${s}s`;
}
export function fmtDate(v) {
  if (!v) return "";
  const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
export function pct(p) { return p == null ? "" : Math.round(p * 100) + "%"; }

export function toast(msg, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = msg;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "err" ? 7000 : 3800);
}

export function modal(html, onMount) {
  const m = document.getElementById("modal");
  document.getElementById("modalBody").innerHTML = html;
  m.hidden = false;
  if (onMount) onMount(document.getElementById("modalBody"));
}
export function closeModal() {
  const m = document.getElementById("modal");
  m.hidden = true;
  document.getElementById("modalBody").innerHTML = "";
}
document.addEventListener("click", (e) => {
  if (e.target.id === "modal" || e.target.id === "modalClose") closeModal();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

export function playVideo(url, title = "") {
  modal(`<h2>${esc(title)}</h2><video class="player" src="${esc(url)}" controls autoplay></video>`);
}

// ---- cached reference data
let _opts = null, _chars = null, _envs = null;
export async function options() { return _opts || (_opts = await api("/api/options")); }
export async function characters(force = false) { if (force || !_chars) _chars = await api("/api/library/characters"); return _chars; }
export async function environments(force = false) { if (force || !_envs) _envs = await api("/api/library/environments"); return _envs; }

export const SPECIES_EMOJI = { bunny: "🐰", bear: "🧸", cat: "🐱", dog: "🐶", duck: "🐥", elephant: "🐘", monkey: "🐵", lion: "🦁", giraffe: "🦒", frog: "🐸", panda: "🐼", girl: "👧", boy: "👦" };
export const ENV_EMOJI = { forest: "🌲", garden: "🌷", farm: "🚜", underwater: "🐠", playground: "🛝", bedroom: "🛏️", candy: "🍭", jungle: "🌴", space: "🚀", beach: "🏖️" };

// ---- job tracking: components subscribe to job updates
const watchers = new Map(); // jobId -> Set(callback)
let pollTimer = null;
export let activeJobs = [];

export function watchJob(id, cb) {
  if (!watchers.has(id)) watchers.set(id, new Set());
  watchers.get(id).add(cb);
  schedulePoll(200);
  return () => watchers.get(id)?.delete(cb);
}

function schedulePoll(ms = 2000) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, ms);
}

async function poll() {
  try {
    const jobs = await api("/api/jobs?limit=40");
    activeJobs = jobs.filter((j) => j.status === "running" || j.status === "queued");
    for (const [id, cbs] of watchers) {
      const j = jobs.find((x) => x.id === id) || (cbs.size ? await api(`/api/jobs/${id}`).catch(() => null) : null);
      if (!j) continue;
      cbs.forEach((cb) => { try { cb(j); } catch (e) { console.error(e); } });
      if (!["running", "queued"].includes(j.status)) watchers.delete(id);
    }
    renderDock(activeJobs);
  } catch (e) { /* server restarting */ }
  schedulePoll(activeJobs.length || watchers.size ? 1500 : 6000);
}

function renderDock(jobs) {
  const dock = document.getElementById("dock");
  const onCreate = location.hash.startsWith("#/create") || location.hash.startsWith("#/video");
  dock.innerHTML = jobs.slice(0, 3).map((j) => {
    if (onCreate && j.kind === "generate") return "";
    const p = j.progress;
    return `<div class="dj" data-job="${j.id}">
      <div class="t">${j.status === "queued" ? "⏳" : "⚙️"} ${esc(j.title)}</div>
      <div class="bar ${p == null ? "indet" : ""}"><i style="width:${p == null ? 0 : p * 100}%"></i></div>
      <div class="m"><span>${esc(j.message || "")}</span><b>${pct(p)}</b></div></div>`;
  }).join("");
  dock.querySelectorAll(".dj").forEach((el) => el.onclick = () => (location.hash = "#/jobs"));
}
schedulePoll(500);

export function stagesHtml(job) {
  const icon = { done: "✓", running: "●", failed: "✕", cancelled: "✕", stopped: "⏸", skipped: "–", pending: "" };
  return `<div class="stages">${job.stages.map((s, i) => `
    <div class="stage ${s.status}">
      <div class="dot">${icon[s.status] ?? ""}${s.status === "pending" ? i + 1 : ""}</div>
      <div class="lbl"><b>${esc(s.label)}</b><span>${esc(s.detail || "")}</span>
        ${s.status === "running" ? `<div class="bar ${s.progress == null ? "indet" : ""}" style="margin-top:5px;height:6px"><i style="width:${(s.progress || 0) * 100}%"></i></div>` : ""}
      </div>
      <div class="pct">${s.status === "running" && s.progress != null ? pct(s.progress) : s.status === "done" ? "✓" : ""}</div>
    </div>`).join("")}</div>${scenesHtml(job)}`;
}

// per-scene render status (Cinema 1080p: every scene renders on its own and is kept when finished)
export function scenesHtml(job) {
  if (!job.scenes?.length) return "";
  const ic = (st) => st.startsWith("done") ? "✓" : st === "rendering" || st === "encoding" ? "●" : "·";
  const n = job.scenes.filter((r) => r.status.startsWith("done")).length;
  return `<details class="small" style="margin-top:8px" ${job.status === "running" ? "open" : ""}><summary><b>Scenes: ${n}/${job.scenes.length} finished</b> (finished scenes are kept; Retry continues from the next one)</summary>
    <table class="small" style="width:100%;margin-top:6px">${job.scenes.map((r) => `<tr><td>${ic(r.status)}</td><td>${r.n}</td><td>${esc(r.id)}</td><td>${r.frames} frames</td><td>${esc(r.status)}</td><td>${r.seconds != null ? Math.round(r.seconds / 60) + " min" : ""}</td></tr>`).join("")}</table></details>`;
}

export function elapsed(job) {
  if (!job.started) return "";
  const end = job.finished || Date.now() / 1000;
  return fmtDur(end - job.started);
}
