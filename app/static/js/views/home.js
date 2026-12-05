import { api, esc, fmtBytes, fmtDate, fmtDur, options, playVideo, toast } from "../api.js";

export async function mount(el) {
  const [stats, storage, plist, jobs, opts] = await Promise.all([
    api("/api/stats"), api("/api/storage"), api("/api/projects"), api("/api/jobs?limit=60"), options(),
  ]);
  const failed = jobs.filter((j) => j.kind === "generate" && ["failed", "interrupted", "stopped"].includes(j.status)).slice(0, 5);
  const used = storage.output + storage.projects + storage.cache + storage.assets;
  const seg = (v, c) => `<i style="width:${(v / storage.disk_total) * 100}%;background:${c}"></i>`;
  el.innerHTML = `
  <section class="hero">
    <div>
      <h1>Make songs &amp; animated stories ✨</h1>
      <p>Type an idea, press <b>GENERATE VIDEO</b> and GENERATOR writes an original song, composes the music,
      animates 3D characters and delivers a finished MP4, all on this computer.</p>
      <div class="row">
        <a class="btn white" href="#/create">🎵 Create a song</a>
        <a class="btn white" href="#/story">📖 Create a story</a>
        <a class="btn" style="background:rgba(255,255,255,.18);color:#fff" href="#/projects">📁 Open a project</a>
      </div>
    </div>
    <div class="hero-art">🐰🎵🐸</div>
  </section>

  <div class="grid g4" style="margin-top:20px">
    ${stat("🎬", "#FFE3EE", stats.videos, "Finished videos")}
    ${stat("📁", "#E3EEFF", stats.projects, "Projects")}
    ${stat("⏱️", "#FFF2D9", stats.video_minutes + " min", "Video produced")}
    ${stat(stats.failed ? "⚠️" : "✅", stats.failed ? "#FFE6E4" : "#E2F8E8", stats.failed, "Failed jobs")}
  </div>

  <div class="card" style="margin-top:20px">
    <div class="card-head"><h3>🚀 Quick-start templates</h3><span class="muted small">One click fills in the Create form</span></div>
    <div class="grid g4" id="tpls">
      ${opts.templates.map((t) => `<div class="tpl" data-t="${t.id}"><span class="em">${t.emoji}</span><div>${esc(t.label)}<div class="muted small">${esc(opts.categories[t.category] || "")}</div></div></div>`).join("")}
    </div>
  </div>

  <div class="card" style="margin-top:20px">
    <div class="card-head"><h3>📖 Story ideas</h3><span class="muted small">Opens the Story Creator</span></div>
    <div class="grid g4">${STORY_IDEAS.map(([em, label, idea]) => `<div class="tpl" data-st="${esc(idea)}"><span class="em">${em}</span><div>${esc(label)}</div></div>`).join("")}</div>
  </div>

  <div class="grid g2" style="margin-top:20px">
    <div class="card">
      <div class="card-head"><h3>🎞️ Completed videos</h3><a href="#/video" class="small">Video Studio →</a></div>
      ${stats.recent_videos.length ? `<div class="grid g2">${stats.recent_videos.slice(0, 4).map(videoCard).join("")}</div>`
        : `<div class="empty"><div class="big">🎬</div>No videos yet - create your first one!</div>`}
    </div>
    <div class="card">
      <div class="card-head"><h3>🕘 Recent projects</h3><a href="#/projects" class="small">All projects →</a></div>
      ${plist.length ? `<div class="list">${plist.slice(0, 6).map((p) => `
        <div class="item"><div class="grow"><div class="t">${esc(p.title)}</div>
          <div class="muted small">${fmtDate(p.updated)} · ${p.outputs} video${p.outputs === 1 ? "" : "s"}</div></div>
          <span class="badge ${p.status}">${esc(p.status)}</span>
          <a class="btn sm" href="#/create/${p.id}">Open</a></div>`).join("")}</div>`
        : `<div class="empty"><div class="big">📁</div>Your projects will appear here.</div>`}
    </div>
  </div>

  <div class="grid g2" style="margin-top:20px">
    <div class="card">
      <div class="card-head"><h3>⚠️ Failed or stopped jobs</h3><a href="#/jobs" class="small">Jobs &amp; logs →</a></div>
      ${failed.length ? `<div class="list">${failed.map((j) => `
        <div class="item"><div class="grow"><div class="t">${esc(j.title)}</div><div class="muted small">${esc(j.error || j.message || "")}</div></div>
        <button class="btn sm" data-retry="${j.id}">${["stopped", "interrupted"].includes(j.status) ? "▶ Resume" : "↻ Retry"}</button></div>`).join("")}</div>`
        : `<div class="empty">No failed jobs. 🎉</div>`}
    </div>
    <div class="card">
      <div class="card-head"><h3>💾 Storage</h3><a href="#/settings" class="small">Clean up →</a></div>
      <div class="storage-bar">${seg(storage.output, "#FF5C8A")}${seg(storage.projects, "#8A4DE8")}${seg(storage.cache, "#FFB13B")}${seg(storage.assets, "#3EA6F7")}${seg(storage.disk_total - storage.disk_free - used, "#D9D4EA")}</div>
      <div class="legend">
        <span style="--c:#FF5C8A">Videos ${fmtBytes(storage.output)}</span>
        <span style="--c:#8A4DE8">Projects ${fmtBytes(storage.projects)}</span>
        <span style="--c:#FFB13B">Temp/cache ${fmtBytes(storage.cache)}</span>
        <span style="--c:#3EA6F7">Assets ${fmtBytes(storage.assets)}</span>
        <span style="--c:#D9D4EA">Other files</span>
      </div>
      <p class="muted small" style="margin-top:10px">${fmtBytes(storage.disk_free)} free of ${fmtBytes(storage.disk_total)} on this drive.</p>
    </div>
  </div>`;

  el.querySelectorAll("[data-st]").forEach((c) => c.onclick = () => {
    sessionStorage.setItem("generator.story_template", c.dataset.st);
    location.hash = "#/story";
  });
  el.querySelectorAll("[data-t]").forEach((c) => c.onclick = () => {
    sessionStorage.setItem("generator.template", c.dataset.t);
    location.hash = "#/create";
  });
  el.querySelectorAll("[data-play]").forEach((c) => c.onclick = () => playVideo(c.dataset.play, c.dataset.title));
  el.querySelectorAll("[data-retry]").forEach((b) => b.onclick = async () => {
    try { await api(`/api/jobs/${b.dataset.retry}/retry`, { method: "POST" }); toast("Retry started - finished work is reused", "ok"); location.hash = "#/jobs"; }
    catch (e) { toast(e.message, "err"); }
  });
}

const STORY_IDEAS = [
  ["🐰", "The Little Rabbit Who Found His Way Home", "A little rabbit gets lost in the forest and meets different animals who help him find his way home."],
  ["🐶", "The Lost Red Ball", "A puppy named Max lost his red ball and his friends help him search the village."],
  ["🐼", "Brave in the Dark", "A little panda is scared of the dark night until her friends show her the stars."],
  ["🎂", "The Big Surprise", "Friends plan a birthday surprise party for a kind elephant."],
];

function stat(ico, bg, val, lbl) {
  return `<div class="card stat"><div class="stat-ico" style="background:${bg}">${ico}</div>
    <div><div class="stat-val">${esc(val)}</div><div class="stat-lbl">${esc(lbl)}</div></div></div>`;
}

export function videoCard(v) {
  return `<div class="media-card">
    <div class="thumb" data-play="${esc(v.video)}" data-title="${esc(v.title)}">
      ${v.thumbnail ? `<img src="${esc(v.thumbnail)}" alt="" loading="lazy">` : "🎬"}<span class="play">▶</span></div>
    <div class="body"><div class="title">${esc(v.title)}</div>
      <div class="muted small">${fmtDur(v.duration)} · ${v.width}×${v.height} · ${esc(v.quality)} · ${fmtDate(v.created)}</div>
      <div class="row"><a class="btn sm" href="#/video/${v.project_id}">Open in Video Studio</a></div></div></div>`;
}
