// Resource panel (Jobs & Logs): what is running, the laptop's live readings, and why anything is waiting. Read-only.
import { api, elapsed, esc, pct, stagesHtml } from "./api.js";

const gb = (v) => (v == null ? "–" : v.toFixed(1) + " GB");

function tile(label, value, sub, alert, fill) {
  const level = alert?.level || "";
  return `<div class="res-tile ${level}"><div class="stat-lbl">${label}</div><div class="res-val">${value}</div>
    ${fill == null ? "" : `<div class="bar cool"><i style="width:${Math.max(0, Math.min(100, fill))}%"></i></div>`}
    <div class="small muted">${sub}</div></div>`;
}

function tiles(s, a) {
  const slowed = s.cpu_pct >= 70 && s.cpu_speed_pct != null && s.cpu_speed_pct < 90;
  const speed = s.cpu_speed_pct == null ? "speed not measurable"
    : `speed ${s.cpu_speed_pct}% of base${slowed ? " - slowing itself down" : ""}`;
  return tile("Processor", s.cpu_pct == null ? "–" : s.cpu_pct + "%", speed, slowed ? { level: "warn" } : null, s.cpu_pct)
    + tile("Free memory", gb(s.free_ram_gb), `of ${gb(s.total_ram_gb)} · ${gb(s.commit_free_gb)} with page file`, a.ram || a.commit)
    + tile("Free disk", gb(s.free_disk_gb), "on GENERATOR's drive", a.disk)
    + tile("Temperature", s.temperature_c == null ? "–" : Math.round(s.temperature_c) + " °C", s.temperature_c == null ? "not measurable" : "whole laptop, approximate", a.temp)
    + tile("Power", s.on_mains ? "Plugged in" : "On battery", s.battery_pct == null ? "no battery reading" : `battery ${s.battery_pct}%`, a.power);
}

function slotHtml(d) {
  const sl = d.slot;
  if (!sl.busy) return `<span class="badge ok">Free</span> Nothing demanding is running.`;
  if (sl.orphans.length) return `<span class="badge running">In use</span> Still running from a closed process: ${esc(sl.orphans.join(", "))}. It is not stopped.`;
  const where = sl.this_app ? "" : " · started outside this GENERATOR window";
  return `<span class="badge running">In use</span> <b>${esc(sl.title)}</b>${sl.stage ? ` · step: ${esc(sl.stage)}` : ""} · ${elapsed(sl)}${where}`;
}

function jobHtml(j) {
  const done = j.stages.filter((s) => ["done", "skipped"].includes(s.status)).length;
  const head = `<div class="row between"><b>${esc(j.title)}</b><span class="badge ${j.status}">${j.waiting ? "waiting" : esc(j.status)}</span></div>`;
  const why = j.waiting ? `<div class="notice" style="margin-top:8px">${esc(j.waiting)}</div>` : "";
  if (j.status === "queued") return `<div class="res-job">${head}${why}</div>`;
  return `<div class="res-job">${head}${why}
    <div class="bar ${j.progress == null ? "indet" : ""}" style="margin-top:10px"><i style="width:${(j.progress || 0) * 100}%"></i></div>
    <div class="small muted">${done} of ${j.stages.length} steps finished, ${j.stages.length - done} remaining${j.progress == null ? "" : ` · ${pct(j.progress)} overall`} · ${elapsed(j)}</div>
    ${stagesHtml(j)}</div>`;
}

// Draws into `el` and keeps it current until the returned function is called.
export function mountResources(el) {
  let timer = null, stopped = false;
  el.innerHTML = `<div class="card res-panel"><div class="card-head"><h3>What the laptop is doing</h3><span class="small muted" data-r="at"></span></div>
    <div data-r="slot" class="res-slot">Reading…</div><div data-r="tiles" class="res-tiles"></div><div data-r="alerts"></div><div data-r="jobs"></div></div>`;
  const part = (k) => el.querySelector(`[data-r=${k}]`);

  function draw(d) {
    part("at").textContent = `updated ${d.readings.at || ""}`;
    part("slot").innerHTML = slotHtml(d);
    part("tiles").innerHTML = tiles(d.readings, d.alerts);
    part("alerts").innerHTML = Object.values(d.alerts).map((a) => `<div class="notice ${a.level === "pause" ? "err" : ""}" style="margin-top:10px">${esc(a.text)}</div>`).join("");
    const closed = part("jobs").querySelector("details:not([open])");     // keep the scene list closed if the user closed it
    part("jobs").innerHTML = d.jobs.map(jobHtml).join("");
    if (closed) part("jobs").querySelectorAll("details").forEach((x) => (x.open = false));
  }
  async function tick() {
    if (!document.hidden) {
      try {
        const d = await api("/api/resources");
        if (stopped) return;
        draw(d);
      } catch (e) {
        if (stopped) return;
        part("at").textContent = "not updating - GENERATOR is not responding";
      }
    }
    timer = setTimeout(tick, 3000);
  }
  tick();
  return () => { stopped = true; clearTimeout(timer); };
}
