import { api, esc, fmtDate, toast } from "../api.js";

export async function mount(el) {
  const list = await api("/api/projects");
  el.innerHTML = `
  <div class="page-head"><div><h1>Projects</h1><p>Every project keeps its lyrics, storyboard, audio, Blender scenes and videos for later editing.</p></div>
    <div class="row"><button class="btn ghost" id="openFolder">📂 Open projects folder</button><a class="btn primary" href="#/create">✨ New project</a></div></div>
  <div class="card">
    ${list.length ? `<table class="t"><thead><tr><th></th><th>Title</th><th>Type</th><th>Status</th><th>Videos</th><th>Updated</th><th></th></tr></thead><tbody>
    ${list.map((p) => `<tr>
      <td style="width:96px">${p.latest_output?.thumbnail ? `<img src="${esc(p.latest_output.thumbnail)}" style="width:86px;border-radius:8px;display:block">` : `<div style="width:86px;height:48px;border-radius:8px;background:linear-gradient(135deg,#FFE3EE,#E3EEFF);display:flex;align-items:center;justify-content:center">🎵</div>`}</td>
      <td><b>${esc(p.title)}</b><div class="muted small">${esc(p.id)}</div></td>
      <td class="small">${p.mode === "story" ? "📖 story" : "🎵 " + esc((p.category || "auto").replace("_", " "))}</td>
      <td><span class="badge ${p.status}">${esc(p.status)}</span></td>
      <td>${p.outputs}</td>
      <td class="small">${fmtDate(p.updated)}</td>
      <td style="text-align:right;white-space:nowrap">
        <a class="btn sm" href="#/${p.mode === "story" ? "story" : "create"}/${p.id}">✏️ Open</a>
        <a class="btn sm" href="#/video/${p.id}">🎬</a>
        <button class="btn sm" data-dup="${p.id}" title="Duplicate">⧉</button>
        <button class="btn sm danger" data-del="${p.id}" data-title="${esc(p.title)}" title="Delete">🗑</button></td></tr>`).join("")}
    </tbody></table>` : `<div class="empty"><div class="big">📁</div>No projects yet.<br><a class="btn primary" href="#/create" style="margin-top:12px">✨ Create your first video</a></div>`}
  </div>`;
  el.querySelector("#openFolder").onclick = () => api("/api/open-folder", { body: { kind: "projects" } });
  el.querySelectorAll("[data-dup]").forEach((b) => b.onclick = async () => {
    const p = await api(`/api/projects/${b.dataset.dup}/duplicate`, { method: "POST" });
    toast("Project duplicated", "ok");
    location.hash = `#/create/${p.id}`;
  });
  el.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (!confirm(`Delete project "${b.dataset.title}"?\n\nIts lyrics, storyboard, audio and Blender scenes are removed. Finished videos in the output folder are KEPT.`)) return;
    const alsoVideos = confirm("Also delete this project's finished videos?\n\nOK = delete videos too, Cancel = keep the videos.");
    try {
      await api(`/api/projects/${b.dataset.del}?delete_videos=${alsoVideos}`, { method: "DELETE" });
      toast("Project deleted", "ok");
      mount(el);
    } catch (e) { toast(e.message, "err"); }
  });
}
