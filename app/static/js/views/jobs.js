import { api, esc, fmtDate, modal, pct, stagesHtml, toast } from "../api.js";

let timer = null;
export function unmount() { clearTimeout(timer); }

export async function mount(el) {
  const jobs = await api("/api/jobs?limit=80");
  el.innerHTML = `
  <div class="page-head"><div><h1>Jobs &amp; Logs</h1><p>Rendering runs in the background - one video at a time so the laptop stays responsive.</p></div>
    <button class="btn ghost" id="refresh">↻ Refresh</button></div>
  <div class="card">${jobs.length ? `<table class="t"><thead><tr><th>Job</th><th>Status</th><th>Progress</th><th>Started</th><th></th></tr></thead><tbody>
  ${jobs.map((j) => `<tr>
    <td><b>${esc(j.title)}</b><div class="muted small">${esc(j.kind)} · ${esc(j.message || "")}</div>${j.error ? `<div class="small" style="color:var(--red)">${esc(j.error)}</div>` : ""}</td>
    <td><span class="badge ${j.status}">${esc(j.status)}</span></td>
    <td style="width:170px">${["running", "queued"].includes(j.status) ? `<div class="bar ${j.progress == null ? "indet" : ""}"><i style="width:${(j.progress || 0) * 100}%"></i></div><span class="small muted">${pct(j.progress)}</span>` : ""}</td>
    <td class="small">${fmtDate(j.started || j.created)}</td>
    <td style="text-align:right;white-space:nowrap">
      ${["running", "queued"].includes(j.status) ? `<button class="btn sm danger" data-cancel="${j.id}">⏹ Cancel</button>` : ""}
      ${["failed", "cancelled", "interrupted"].includes(j.status) ? `<button class="btn sm primary" data-retry="${j.id}">↻ Retry</button>` : ""}
      ${j.project_id ? `<a class="btn sm" href="#/create/${j.project_id}">Open</a>` : ""}
      <button class="btn sm ghost" data-log="${j.id}">📜 Log</button></td></tr>`).join("")}
  </tbody></table>` : `<div class="empty"><div class="big">⚙️</div>No jobs yet.</div>`}</div>`;
  el.querySelector("#refresh").onclick = () => mount(el);
  el.querySelectorAll("[data-cancel]").forEach((b) => b.onclick = async () => { await api(`/api/jobs/${b.dataset.cancel}/cancel`, { method: "POST" }); toast("Cancelling…"); setTimeout(() => mount(el), 800); });
  el.querySelectorAll("[data-retry]").forEach((b) => b.onclick = async () => {
    try { await api(`/api/jobs/${b.dataset.retry}/retry`, { method: "POST" }); toast("Retry started", "ok"); mount(el); } catch (e) { toast(e.message, "err"); }
  });
  el.querySelectorAll("[data-log]").forEach((b) => b.onclick = async () => {
    const j = jobs.find((x) => x.id === b.dataset.log);
    const t = await api(`/api/jobs/${b.dataset.log}/log`);
    modal(`<h2>${esc(j.title)}</h2>${j.stages?.length ? stagesHtml(j) : ""}<pre class="log">${esc(t || "(empty log)")}</pre>`);
  });
  clearTimeout(timer);
  if (jobs.some((j) => ["running", "queued"].includes(j.status))) timer = setTimeout(() => { if (location.hash.startsWith("#/jobs") && document.getElementById("modal").hidden) mount(el); }, 3000);
}
