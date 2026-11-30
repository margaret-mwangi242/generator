import { qcHtml } from "./story.js";
import { api, elapsed, ENV_EMOJI, esc, fmtBytes, fmtDate, fmtDur, options, pct, stagesHtml, toast, watchJob } from "../api.js";

let unwatch = null;
export function unmount() { if (unwatch) unwatch(); unwatch = null; }

export async function mount(el, [pid]) {
  const [plist, opts] = await Promise.all([api("/api/projects"), options()]);
  pid = pid || plist.find((p) => p.outputs)?.id || plist[0]?.id;
  if (!pid) {
    el.innerHTML = `<div class="page-head"><div><h1>Video Studio</h1></div></div><div class="card empty"><div class="big">🎬</div>No projects yet.<br><a class="btn primary" href="#/create" style="margin-top:10px">✨ Create a video</a></div>`;
    return;
  }
  const proj = await api(`/api/projects/${pid}`);
  const outs = (proj.outputs || []).slice().reverse();
  const latest = outs[0];
  const isStory = proj.mode === "story";
  const sb = isStory && proj.story ? {
    scenes: proj.story.scenes.map((s) => ({ ...s, kind: "lyrics", section: s.mood, text: s.lines.map((l) => l.text).join(" ").slice(0, 160),
      description: `${s.lines.length} lines · ${s.environment}`, camera: { shot: "auto", move: "cuts" }, transition: s.transition || "auto" })),
    total: proj.timeline?.total } : proj.storyboard;
  el.innerHTML = `
  <div class="page-head"><div><h1>Video Studio</h1><p>Preview, final render, scene list, exports and YouTube preparation.</p></div>
    <div class="row"><select id="proj" style="width:300px">${plist.map((p) => `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${esc(p.title)}</option>`).join("")}</select>
    <a class="btn ghost" href="#/${isStory ? "story" : "create"}/${pid}">✏️ Edit project</a></div></div>
  <div class="cols" style="grid-template-columns:1fr 400px">
    <div class="grid">
      <div class="card">
        ${latest ? `<video class="player" id="player" src="${esc(latest.video)}" poster="${esc(latest.thumbnail || "")}" controls></video>
          <div class="row" style="margin-top:12px"><b>${esc(proj.title)}</b><span class="badge ok">${fmtDur(latest.duration)} · ${latest.width}×${latest.height} · ${latest.fps} fps · ${esc(latest.quality)}</span>
          <span class="spacer"></span><a class="btn sm" href="${esc(latest.video)}" download>⬇ MP4</a>
          ${latest.thumbnail ? `<a class="btn sm" href="${esc(latest.thumbnail)}" download>🖼 Thumbnail</a>` : ""}
          <button class="btn sm" id="openOut">📂 Output folder</button></div>${latest.qc ? qcHtml(latest.qc) : `<div class="muted small" style="margin-top:8px">No quality report (made before QC existed).</div>`}`
        : `<div class="empty"><div class="big">🎬</div>No video rendered for this project yet.</div>`}
      </div>
      <div class="card">
        <div class="card-head"><h3>🎞️ Scenes</h3><span class="muted small">${sb ? `${sb.scenes.length} scenes · ${fmtDur(sb.total)}` : ""}</span></div>
        ${sb ? `<div class="scenes">${sb.scenes.map((s) => `
          <div class="scene" style="grid-template-columns:150px 1fr"><div class="sthumb">${s.thumb ? `<img src="${s.thumb}" alt="">` : ENV_EMOJI[s.environment] || "🎞️"}<span class="num">${s.index}</span></div>
          <div><div class="row between"><b>${esc(s.kind === "lyrics" ? s.section : s.kind)}</b><span class="muted small">${s.start != null ? s.start.toFixed(1) + "s" : ""} · ${fmtDur(s.duration)}</span></div>
          <div class="stext" style="margin-top:4px">${esc(s.kind === "intro" ? "Title card" : s.text)}</div>
          <div class="muted small">${esc(s.description)} · camera ${esc(s.camera.shot)} / ${esc(s.camera.move)} · ${esc(s.transition)}</div>
          ${s.thumb ? "" : ""}</div></div>`).join("")}</div>`
        : `<div class="empty">No storyboard yet - generate or build it on the Create page.</div>`}
      </div>
    </div>
    <div class="grid sticky">
      <div class="card">
        <div class="card-head"><h3>🎥 Render</h3></div>
        <div class="two"><div><label class="f">Quality</label><select id="q">${Object.entries(opts.quality).map(([k, v]) => `<option value="${k}" ${k === (proj.settings.quality === "draft" ? "standard" : proj.settings.quality) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div><label class="f">Aspect</label><select id="a">${Object.entries(opts.aspects).map(([k, v]) => `<option value="${k}" ${k === proj.settings.aspect ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div></div>
        <div class="row" style="margin-top:12px"><button class="btn" id="prev">⚡ Render preview</button><button class="btn primary" id="final">✨ Final render</button></div>
        <p class="muted small">Scenes already rendered at the same quality are reused. Every render is saved as a new file - nothing is overwritten.</p>
        <div id="prog"></div>
      </div>
      <div class="card">
        <div class="card-head"><h3>📼 Versions</h3></div>
        ${outs.length ? `<div class="list">${outs.map((o) => `<div class="item"><div class="grow"><div class="t">${esc(o.quality)} · ${o.width}×${o.height}</div>
          <div class="muted small">${fmtDate(o.created)} · ${fmtDur(o.duration)} · ${fmtBytes(o.size)}${o.exists === false ? " · file missing" : ""}</div></div>
          <button class="btn sm" data-src="${esc(o.video)}">▶</button></div>`).join("")}</div>` : `<div class="muted small">No versions yet.</div>`}
      </div>
      <div class="card" id="yt"><div class="card-head"><h3>📺 YouTube</h3></div><div class="muted small">Loading…</div></div>
    </div>
  </div>`;

  el.querySelector("#proj").onchange = (e) => (location.hash = `#/video/${e.target.value}`);
  el.querySelector("#openOut")?.addEventListener("click", () => api("/api/open-folder", { body: { kind: "output", project_id: pid } }));
  el.querySelectorAll("[data-src]").forEach((b) => b.onclick = () => { const p = el.querySelector("#player"); if (p) { p.src = b.dataset.src; p.play(); } });
  const run = async (quality) => {
    try {
      const aspect = el.querySelector("#a").value;
      if (aspect !== proj.settings.aspect) await api(`/api/projects/${pid}`, { method: "PUT", body: { settings: { aspect } } });
      const job = await api(`/api/projects/${pid}/generate`, { body: { quality } });
      track(el, job, pid);
    } catch (e) { toast(e.message, "err"); }
  };
  el.querySelector("#prev").onclick = () => run("draft");
  el.querySelector("#final").onclick = () => run(el.querySelector("#q").value);
  if (proj.active_job) track(el, proj.active_job, pid);
  youtubePanel(el, pid);
}

function track(el, job, pid) {
  if (unwatch) unwatch();
  const draw = (j) => {
    const box = el.querySelector("#prog");
    if (!box) return;
    const running = ["running", "queued"].includes(j.status);
    box.innerHTML = `<hr class="sep"><div class="row between"><b>${running ? esc(j.message) : j.status === "succeeded" ? "✅ Finished" : "❌ " + esc(j.status)}</b><span class="muted small">${elapsed(j)}</span></div>
      ${running ? `<div class="bar ${j.progress == null ? "indet" : ""}" style="margin:8px 0"><i style="width:${(j.progress || 0) * 100}%"></i></div><div class="small muted">${pct(j.progress)} overall</div>` : ""}
      ${stagesHtml(j)}${j.error ? `<div class="notice err">${esc(j.error)}</div>` : ""}
      ${running ? `<button class="btn sm danger" id="cx">⏹ Cancel</button>` : ""}`;
    box.querySelector("#cx")?.addEventListener("click", () => api(`/api/jobs/${j.id}/cancel`, { method: "POST" }));
    if (j.status === "succeeded") setTimeout(() => mount(el, [pid]), 800);
  };
  draw(job);
  unwatch = watchJob(job.id, draw);
}

async function youtubePanel(el, pid) {
  const box = el.querySelector("#yt");
  const r = await api(`/api/projects/${pid}/youtube`);
  if (!r.metadata) { box.innerHTML = `<div class="card-head"><h3>📺 YouTube</h3></div><div class="muted small">Render a video to prepare YouTube metadata.</div>`; return; }
  const m = r.metadata;
  const st = r.status;
  box.innerHTML = `<div class="card-head"><h3>📺 YouTube</h3>${m.is_short ? `<span class="badge">Shorts</span>` : ""}</div>
    <label class="f">Title</label><input type="text" id="ytt" maxlength="100" value="${esc(m.title)}">
    <label class="f">Description</label><textarea id="ytd" rows="6">${esc(m.description)}</textarea>
    <label class="f">Tags</label><textarea id="ytg" rows="2">${esc(m.tags.join(", "))}</textarea>
    <div class="kv" style="margin-top:8px"><div>Category</div><div>${m.category_id === "27" ? "Education" : "Film &amp; Animation"}</div>
      <div>Made for kids</div><div>Yes (required for children's content)</div>
      <div>Playlist</div><div>${esc(m.suggested_playlist || "-")}</div><div>Keywords</div><div class="small">${esc(m.suggested_keywords.join(", "))}</div></div>
    <div class="row" style="margin-top:10px"><button class="btn sm" id="yts">💾 Save</button><button class="btn sm" id="ytc">📋 Copy all</button>
      <button class="btn sm cool" id="ytu" ${st.ready ? "" : "disabled"} title="${st.ready ? "Upload as a PRIVATE video" : "Not configured"}">⬆ Upload (private)</button></div>
    ${st.ready ? "" : `<div class="notice info" style="margin-top:10px">Uploading is optional and switched off. To enable it you need your own free Google API credentials - see <b>documentation/YOUTUBE.md</b>. You can always upload the MP4 manually in YouTube Studio.</div>`}`;
  const body = () => ({ title: box.querySelector("#ytt").value, description: box.querySelector("#ytd").value, tags: box.querySelector("#ytg").value.split(",").map((t) => t.trim()).filter(Boolean) });
  box.querySelector("#yts").onclick = async () => { await api(`/api/projects/${pid}/youtube`, { method: "PUT", body: body() }); toast("YouTube details saved", "ok"); };
  box.querySelector("#ytc").onclick = async () => { const b = body(); await navigator.clipboard.writeText(`${b.title}\n\n${b.description}\n\nTags: ${b.tags.join(", ")}`); toast("Copied to clipboard", "ok"); };
  box.querySelector("#ytu").onclick = async () => {
    if (!confirm("Upload this video to YouTube as PRIVATE? You can publish it later in YouTube Studio.")) return;
    try { await api(`/api/projects/${pid}/youtube`, { method: "PUT", body: body() }); await api(`/api/projects/${pid}/youtube/upload`, { method: "POST" }); toast("Upload started - see Jobs", "ok"); }
    catch (e) { toast(e.message, "err"); }
  };
}
