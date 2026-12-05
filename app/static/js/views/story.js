import { api, characters, elapsed, ENV_EMOJI, environments, esc, fmtDur, modal, options, pct, SPECIES_EMOJI, stagesHtml, toast, watchJob } from "../api.js";

const ACTIONS_QUICK = ["idle", "talk", "walk", "run", "enter", "wave", "jump", "cheer", "dance", "clap", "laugh", "point",
  "hug", "look_around", "turn", "sit", "sleep"];
const EMOTIONS = ["happy", "excited", "surprised", "curious", "sad", "sleepy", "love"];
const MOODS = ["happy", "adventure", "tense", "calm", "celebrate", "sleepy"];

let S = null;
let unwatch = null;
export function unmount() { if (unwatch) unwatch(); unwatch = null; }

export async function mount(el, [pid]) {
  const [opts, chars, envs, voices] = await Promise.all([options(), characters(), environments(), api("/api/audio/voices").catch(() => [])]);
  S = { el, opts, chars, envs, voices, pid: pid || null, project: null, story: null, voicesMap: {}, labels: {}, tab: "scenes",
        settings: { topic: "", title: "", story_minutes: 3, age_group: "3-5", plot: "", characters: [], environment: "auto",
                    quality: "draft", aspect: "16:9", mode: "story", subtitles: true } };
  if (pid) {
    const p = await api(`/api/projects/${pid}`);
    S.project = p;
    Object.assign(S.settings, p.settings, { mode: "story" });
    if (p.story) {
      const r = await api(`/api/projects/${pid}/story`, { body: {} });
      take(r);
    }
  } else {
    const t = sessionStorage.getItem("generator.story_template");
    sessionStorage.removeItem("generator.story_template");
    if (t) S.settings.topic = t;
  }
  render();
  if (S.project?.active_job) attach(S.project.active_job);
  else if (S.project?.outputs?.length) showResult(S.project.outputs[S.project.outputs.length - 1]);
  if (S.pid) refreshEstimate();
}

function take(r) {
  S.story = r.story; S.voicesMap = r.voices || {}; S.labels = r.voice_labels || {};
  S.text = r.text; S.safety = r.safety;
}

function sel(name, map, value, attrs = "") {
  const entries = Array.isArray(map) ? map.map((v) => [v, v]) : Object.entries(map);
  return `<select data-k="${name}" ${attrs}>${entries.map(([k, v]) => `<option value="${esc(k)}" ${String(k) === String(value) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
}

function render() {
  const s = S.settings;
  const st = S.story;
  S.el.innerHTML = `
  <div class="page-head">
    <div><h1>${st ? esc(st.title) : "Create an animated story"}</h1>
      <p>${S.project ? `Story project · <span class="badge ${S.project.status}">${esc(S.project.status)}</span>` : "Original story, narrator + character voices, 3D acting, music and subtitles."}</p></div>
    <div class="row"><a class="btn ghost" href="#/create">🎵 Song mode</a>${S.pid ? `<a class="btn ghost" href="#/video/${S.pid}">🎬 Video Studio</a><a class="btn ghost" href="#/story">＋ New story</a>` : ""}</div>
  </div>
  <div class="cols">
    <div class="grid">
      <div class="card">
        <div class="card-head"><h3><span class="step">1</span>Story idea</h3></div>
        <textarea data-k="topic" rows="3" placeholder="e.g. A little rabbit gets lost in the forest and meets animals who help him find his way home.">${esc(s.topic)}</textarea>
        <label class="f">Title <span class="muted">(optional)</span></label><input type="text" data-k="title" value="${esc(s.title || "")}">
        <div class="three">
          <div><label class="f">Length</label>${sel("story_minutes", Object.fromEntries(S.opts.story_durations.map((m) => [m, m + " min"])), s.story_minutes)}</div>
          <div><label class="f">Age</label>${sel("age_group", S.opts.age_groups, s.age_group)}</div>
          <div><label class="f">Story type</label>${sel("plot", { "": "✨ From idea", ...S.opts.plots }, s.plot || "")}</div>
        </div>
        <label class="f">Main character first, then friends <span class="muted">(optional)</span></label>
        <div class="pick-grid">${S.chars.map((c) => { const i = s.characters.indexOf(c.id); return `<div class="pick ${i >= 0 ? "on" : ""}" data-char="${c.id}" title="${esc(c.name)}">${c.preview ? `<img src="${c.preview}">` : `<div class="ph">${SPECIES_EMOJI[c.species] || "⭐"}</div>`}<div>${esc(c.name.split(" ")[0])}${i === 0 ? " ⭐" : ""}</div></div>`; }).join("")}</div>
        <label class="f">Starting place</label>${sel("environment", { auto: "✨ From idea", ...Object.fromEntries(S.envs.map((e) => [e.id, e.name])) }, s.environment || "auto")}
        <button class="btn cool" id="write" style="margin-top:12px">✨ ${st ? "Write a new version" : "Write the story"}</button>
      </div>
      <div class="card">
        <div class="card-head"><h3><span class="step">2</span>Voices</h3><span class="muted small">Offline Windows voices</span></div>
        <div id="voices">${st ? voicesHtml() : `<div class="muted small">Voices are assigned when the story is written.</div>`}</div>
        <p class="muted small" style="margin-top:8px">Only two voices are installed (Zira, David). Characters are distinguished by <b>pitch and speed</b> - they are the same two voices altered, not separate actors. Licence: Microsoft's terms don't clearly cover monetized use (see Settings › Licences).</p>
      </div>
      <div class="card">
        <div class="card-head"><h3><span class="step">3</span>Output</h3></div>
        <div class="two"><div><label class="f">Quality</label>${sel("quality", S.opts.quality, s.quality)}</div>
        <div><label class="f">Aspect</label>${sel("aspect", S.opts.aspects, s.aspect)}</div></div>
        <div id="cinemaopts" class="small" style="margin-top:8px;${s.quality === "cinema1080" ? "" : "display:none"}">
          <label><input type="checkbox" data-kb="combine_final" ${s.combine_final !== false ? "checked" : ""}> Combine all scenes into one finished MP4</label><br>
          <label><input type="checkbox" data-kb="export_parts" ${s.export_parts !== false ? "checked" : ""}> Export 30-60 s parts for CapCut (with audio, no burned-in subtitles) + full WAV, SRT and parts.csv</label>
        </div>
        <div id="estimate" style="margin-top:10px"></div>
      </div>
    </div>
    <div class="grid">
      <div class="card">
        <div class="card-head"><h3>📖 Script &amp; storyboard</h3>
          <div class="row">${st ? `<div class="tabs"><button data-tab="scenes" class="${S.tab === "scenes" ? "on" : ""}">Scenes</button><button data-tab="text" class="${S.tab === "text" ? "on" : ""}">Script text</button></div>
          <button class="btn sm primary" id="save">💾 Save</button>` : ""}</div></div>
        ${st ? `<div class="notice info small" style="margin-bottom:10px"><b>${esc(st.title)}</b> · ${st.scenes.length} scenes · ~${fmtDur(st.estimated_seconds || 0)} · Lesson: ${esc(st.moral || "")}</div>` : ""}
        <div id="safety"></div>
        <div id="script">${st ? "" : `<div class="empty"><div class="big">📖</div>Type an idea and press ✨ Write the story.<br><span class="small">Everything stays editable: lines, speakers, emotions, actions, places, scenes.</span></div>`}</div>
      </div>
      <div class="card">
        <button class="btn-generate btn" id="generate">▶ GENERATE STORY VIDEO</button>
        <div id="progress"></div><div id="result"></div>
      </div>
    </div>
  </div>`;
  bind();
  if (st) renderScript();
  if (S.safety) renderSafety();
}

function voicesHtml() {
  const speakers = [{ id: "narrator", name: "Narrator" }, ...S.story.cast];
  const vopts = S.voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name.replace("Microsoft ", "").replace(" Desktop", ""))}</option>`).join("");
  return `<table class="t"><thead><tr><th>Who</th><th>Voice</th><th>Pitch</th><th>Speed</th><th></th></tr></thead><tbody>${speakers.map((sp) => {
    const v = S.voicesMap[sp.id] || {};
    return `<tr data-voice="${sp.id}"><td><b>${esc(sp.name)}</b><div class="muted small" data-label>${esc(S.labels[sp.id] || "")}</div></td>
      <td><select data-vf="voice" style="min-width:92px;padding:6px">${vopts.replace(`value="${esc(v.voice)}"`, `value="${esc(v.voice)}" selected`)}</select></td>
      <td><input type="range" min="0.7" max="1.6" step="0.02" value="${v.pitch || 1}" data-vf="pitch" title="pitch"></td>
      <td><input type="range" min="-3" max="3" step="1" value="${v.rate || 0}" data-vf="rate" title="speed"></td>
      <td><button class="btn sm" data-test="${sp.id}" title="Hear this voice">▶</button></td></tr>`;
  }).join("")}</tbody></table>`;
}

function renderSafety() {
  const box = S.el.querySelector("#safety");
  const sf = S.safety;
  if (!box || !sf) return;
  box.innerHTML = !sf.ok ? `<div class="notice err">⛔ ${sf.issues.map(esc).join("<br>")}</div>` :
    sf.warnings.length ? `<div class="notice">⚠️ ${sf.warnings.map(esc).join("<br>")}</div>` : "";
}

function renderScript() {
  const box = S.el.querySelector("#script");
  if (S.tab === "text") {
    box.innerHTML = `<textarea class="lyrics" id="scriptText" style="min-height:520px;font-size:13.5px">${esc(S.text || "")}</textarea>
      <p class="muted small">Format: <code>## Scene N | Title | place: forest | mood: happy</code>, then lines like <code>BENNY (sad) [walk]: Oh no!</code> - emotion in ( ), action in [ ].</p>`;
    return;
  }
  const names = Object.fromEntries([["narrator", "Narrator"], ...S.story.cast.map((c) => [c.id, c.name])]);
  const speakerOpts = Object.entries(names);
  box.innerHTML = `<div class="scenes">${S.story.scenes.map((sc, i) => `
    <div class="scene" style="grid-template-columns:1fr" data-si="${i}">
      <div class="row between"><div class="row"><span class="badge">${sc.index}</span><input type="text" data-sf="title" value="${esc(sc.title || "")}" style="width:220px;padding:6px 10px">
        <select data-sf="environment" style="width:auto;padding:6px">${S.envs.map((e) => `<option value="${e.id}" ${e.id === sc.environment ? "selected" : ""}>${ENV_EMOJI[e.id] || ""} ${esc(e.name)}</option>`).join("")}</select>
        <select data-sf="mood" style="width:auto;padding:6px">${MOODS.map((m) => `<option ${m === sc.mood ? "selected" : ""}>${m}</option>`).join("")}</select></div>
        <div class="row">${S.pid ? `<button class="btn sm" data-preview="${sc.index}" title="Render only this scene (draft)">▶ Preview</button>` : ""}
          <button class="btn sm" data-regen="${sc.index}" title="Rewrite this scene's dialogue">↻</button>
          <button class="btn sm" data-up="${i}" title="Move up">↑</button><button class="btn sm" data-add="${i}" title="Add a scene after this one">＋</button>
          <button class="btn sm danger" data-del="${i}" title="Delete scene">🗑</button></div></div>
      <div class="list" style="margin-top:8px">${sc.lines.map((l, k) => `
        <div class="item" data-li="${k}" style="padding:6px 8px;gap:6px;flex-wrap:wrap">
          <select data-lf="speaker" style="width:110px;padding:5px" title="Who speaks">${speakerOpts.map(([id, n]) => `<option value="${id}" ${id === l.speaker ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>
          <select data-lf="emotion" style="width:100px;padding:5px" title="Emotion (face)">${EMOTIONS.map((e) => `<option ${e === l.emotion ? "selected" : ""}>${e}</option>`).join("")}</select>
          <select data-lf="action" style="width:115px;padding:5px" title="What the character does">${["", ...ACTIONS_QUICK].map((a) => `<option value="${a}" ${a === (l.action || "") ? "selected" : ""}>${a || "(auto)"}</option>`).join("")}</select>
          <button class="btn sm danger" data-dl="${k}" title="Delete line" style="margin-left:auto">✕</button>
          <input type="text" data-lf="text" value="${esc(l.text)}" style="flex-basis:100%;padding:6px 10px"></div>`).join("")}
        <button class="btn sm ghost" data-al="${i}" style="width:fit-content">＋ Add line</button>
      </div>
      <div class="scene-out" id="prev_${sc.index}"></div>
    </div>`).join("")}</div>`;
  bindScript();
}

function bindScript() {
  const box = S.el.querySelector("#script");
  box.querySelectorAll("[data-si]").forEach((row) => {
    const sc = S.story.scenes[Number(row.dataset.si)];
    row.querySelectorAll("[data-sf]").forEach((inp) => inp.onchange = () => { sc[inp.dataset.sf] = inp.value; S.dirty = true; });
    row.querySelectorAll("[data-li]").forEach((li) => {
      const l = sc.lines[Number(li.dataset.li)];
      li.querySelectorAll("[data-lf]").forEach((inp) => inp.onchange = () => { l[inp.dataset.lf] = inp.value; S.dirty = true; });
    });
  });
  box.querySelectorAll("[data-dl]").forEach((b) => b.onclick = () => {
    const sc = S.story.scenes[Number(b.closest("[data-si]").dataset.si)];
    if (sc.lines.length <= 1) return toast("A scene needs at least one line - delete the scene instead", "err");
    sc.lines.splice(Number(b.dataset.dl), 1); S.dirty = true; renderScript();
  });
  box.querySelectorAll("[data-al]").forEach((b) => b.onclick = () => {
    S.story.scenes[Number(b.dataset.al)].lines.push({ speaker: "narrator", text: "And then...", emotion: "happy", action: "" });
    S.dirty = true; renderScript();
  });
  box.querySelectorAll("[data-del]").forEach((b) => b.onclick = () => {
    if (S.story.scenes.length <= 1) return;
    if (!confirm("Delete this scene?")) return;
    S.story.scenes.splice(Number(b.dataset.del), 1); renumber(); renderScript();
  });
  box.querySelectorAll("[data-add]").forEach((b) => b.onclick = () => {
    const i = Number(b.dataset.add);
    const base = S.story.scenes[i];
    S.story.scenes.splice(i + 1, 0, { title: "New scene", environment: base.environment, mood: base.mood, beat: "adventure",
      cast: [...base.cast], props: [], sfx: [], camera: { shot: "auto", move: "auto" }, transition: "auto",
      lines: [{ speaker: "narrator", text: "Something new happened.", emotion: "curious", action: "look_around" }] });
    renumber(); renderScript();
  });
  box.querySelectorAll("[data-up]").forEach((b) => b.onclick = () => {
    const i = Number(b.dataset.up);
    if (i === 0) return;
    [S.story.scenes[i - 1], S.story.scenes[i]] = [S.story.scenes[i], S.story.scenes[i - 1]];
    renumber(); renderScript();
  });
  box.querySelectorAll("[data-regen]").forEach((b) => b.onclick = async () => {
    try { await saveStory(); take(await api(`/api/projects/${S.pid}/story/scenes/${b.dataset.regen}/regenerate`, { method: "POST" })); renderScript(); toast("Scene rewritten", "ok"); }
    catch (e) { toast(e.message, "err"); }
  });
  box.querySelectorAll("[data-preview]").forEach((b) => b.onclick = () => previewScene(Number(b.dataset.preview)));
}

function renumber() {
  S.story.scenes.forEach((s, i) => { s.index = i + 1; s.id = `scene_${String(i + 1).padStart(2, "0")}`; });
  S.dirty = true;
}

function readVoices() {
  S.el.querySelectorAll("[data-voice]").forEach((row) => {
    const v = S.voicesMap[row.dataset.voice] = S.voicesMap[row.dataset.voice] || {};
    v.voice = row.querySelector('[data-vf="voice"]').value;
    v.pitch = Number(row.querySelector('[data-vf="pitch"]').value);
    v.rate = Number(row.querySelector('[data-vf="rate"]').value);
  });
}

function bind() {
  const el = S.el;
  el.querySelectorAll("[data-k]").forEach((inp) => inp.addEventListener("change", () => {
    const k = inp.dataset.k;
    S.settings[k] = k === "story_minutes" ? Number(inp.value) : inp.value;
    if ((k === "quality" || k === "aspect") && S.pid) saveSettings().then(refreshEstimate);
    if (k === "quality") el.querySelector("#cinemaopts").style.display = inp.value === "cinema1080" ? "" : "none";
  }));
  el.querySelectorAll("[data-kb]").forEach((inp) => inp.addEventListener("change", () => {
    S.settings[inp.dataset.kb] = inp.checked;
    if (S.pid) saveSettings();
  }));
  el.querySelectorAll("[data-char]").forEach((c) => c.onclick = () => {
    const list = S.settings.characters, id = c.dataset.char, i = list.indexOf(id);
    if (i >= 0) list.splice(i, 1); else if (list.length < 4) list.push(id); else return toast("Choose up to 4", "err");
    el.querySelectorAll("[data-char]").forEach((x) => { const j = list.indexOf(x.dataset.char); x.classList.toggle("on", j >= 0); x.lastElementChild.textContent = S.chars.find((cc) => cc.id === x.dataset.char).name.split(" ")[0] + (j === 0 ? " ⭐" : ""); });
  });
  el.querySelectorAll("[data-tab]").forEach((b) => b.onclick = async () => {
    if (S.tab === "text" && b.dataset.tab === "scenes") await saveStory();
    else if (S.tab === "scenes" && b.dataset.tab === "text" && S.dirty) await saveStory();
    S.tab = b.dataset.tab;
    el.querySelectorAll("[data-tab]").forEach((x) => x.classList.toggle("on", x === b));
    renderScript();
  });
  el.querySelector("#write").onclick = writeStory;
  el.querySelector("#save")?.addEventListener("click", async () => { try { await saveStory(); toast("Story saved", "ok"); } catch (e) { toast(e.message, "err"); } });
  el.querySelector("#generate").onclick = generate;
  el.querySelectorAll("[data-test]").forEach((b) => b.onclick = async () => {
    readVoices();
    const v = S.voicesMap[b.dataset.test];
    const name = b.dataset.test === "narrator" ? "Once upon a time, in a land far away..." : "Hello! Nice to meet you, my friend!";
    b.innerHTML = `<span class="spin dark"></span>`;
    try { const r = await api("/api/audio/voice-test", { body: { voice: v.voice, pitch: v.pitch, rate: v.rate, style: "natural", text: name } }); new Audio(r.audio).play(); }
    catch (e) { toast(e.message, "err"); }
    b.textContent = "▶";
  });
}

async function ensureProject() {
  if (S.pid) return S.pid;
  const p = await api("/api/projects", { body: { settings: { ...S.settings, mode: "story" } } });
  S.pid = p.id; S.project = p;
  history.replaceState(null, "", `#/story/${p.id}`);
  return p.id;
}

async function saveSettings() {
  const pid = await ensureProject();
  await api(`/api/projects/${pid}`, { method: "PUT", body: { settings: { ...S.settings, mode: "story" } } });
}

async function saveStory() {
  await saveSettings();
  if (!S.story) return;
  if (S.el.querySelector("#voices table")) readVoices();
  const body = { voices: S.voicesMap };
  if (S.tab === "text" && S.el.querySelector("#scriptText")) body.text = S.el.querySelector("#scriptText").value;
  else body.story = S.story;
  take(await api(`/api/projects/${S.pid}/story`, { method: "PUT", body }));
  S.dirty = false;
  S.el.querySelector("#voices").innerHTML = voicesHtml();
  bind();
  renderSafety();
  refreshEstimate();
}

async function writeStory(e) {
  const b = e.currentTarget;
  if (!S.settings.topic.trim()) return toast("Type a story idea first", "err");
  b.disabled = true; b.innerHTML = `<span class="spin"></span> Writing…`;
  try {
    await saveSettings();
    take(await api(`/api/projects/${S.pid}/story`, { body: { regenerate: !!S.story } }));
    render();
    refreshEstimate();
    toast("Story written ✨", "ok");
  } catch (err) { toast(err.message, "err"); b.disabled = false; b.textContent = "✨ Write the story"; }
}

async function refreshEstimate() {
  const box = S.el.querySelector("#estimate");
  if (!box || !S.pid) return;
  try {
    const est = await api(`/api/projects/${S.pid}/estimate`);
    const q = est[S.settings.quality] || est.draft;
    box.innerHTML = `<div class="notice ${q.warning ? "" : "info"} small"><b>Estimate for this laptop:</b> ~${fmtDur(est.duration)} video ·
      render about <b>${q.render_minutes >= 120 ? (q.render_minutes / 60).toFixed(1) + " hours" : q.render_minutes + " min"}</b> ·
      file ~${q.output_mb} MB (temp ~${q.temp_mb} MB) · ${q.width}×${q.height} ${q.fps} fps
      ${q.calibrated ? "· calibrated from your past renders" : ""}${q.warning ? `<br>⚠️ ${esc(q.warning)}` : ""}</div>`;
  } catch { box.innerHTML = ""; }
}

async function generate() {
  if (!S.settings.topic.trim() && !S.story) return toast("Type a story idea first", "err");
  try {
    await saveStory();
    if (!S.story) take(await api(`/api/projects/${S.pid}/story`, { body: {} }));
    const est = await api(`/api/projects/${S.pid}/estimate`);
    const q = est[S.settings.quality] || est.draft;
    if (q.render_minutes > 45 && !confirm(`This ${fmtDur(est.duration)} story will take about ${q.render_minutes >= 120 ? (q.render_minutes / 60).toFixed(1) + " hours" : q.render_minutes + " minutes"} to render on this laptop.\n\nYou can keep using GENERATOR, cancel at any time, and Retry resumes where it stopped.\n\nStart now?`)) return;
    attach(await api(`/api/projects/${S.pid}/generate`, { body: { quality: S.settings.quality } }));
  } catch (e) { toast(e.message, "err"); }
}

async function previewScene(n) {
  try {
    await saveStory();
    const job = await api(`/api/projects/${S.pid}/generate`, { body: { quality: "draft", only_scene: n } });
    const out = S.el.querySelector(`#prev_${n}`);
    watchJob(job.id, (j) => {
      if (!out) return;
      if (j.status === "succeeded" && j.result?.preview) out.innerHTML = `<video class="player" style="margin-top:8px" src="${j.result.preview}" controls autoplay></video>`;
      else if (["failed", "cancelled"].includes(j.status)) out.innerHTML = `<div class="notice err">${esc(j.error || j.status)}</div>`;
      else out.innerHTML = `<div class="notice info small" style="margin-top:8px"><span class="spin dark"></span> ${esc(j.message)} ${pct(j.progress)}</div>`;
    });
  } catch (e) { toast(e.message, "err"); }
}

function attach(job) {
  if (unwatch) unwatch();
  const btn = S.el.querySelector("#generate");
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span> GENERATING…`;
  const draw = (j) => {
    const box = S.el.querySelector("#progress");
    if (!box) return;
    const running = ["running", "queued"].includes(j.status);
    box.innerHTML = `<hr class="sep"><div class="row between"><b>${running ? "⚙️ " + esc(j.message) : j.status === "succeeded" ? "✅ Story video finished!" : j.status === "stopped" ? "⏸ Stopped safely - finished work is kept" : j.status === "interrupted" ? "⏸ Interrupted - finished work is kept" : "❌ " + esc(j.status)}</b><span class="muted small">${elapsed(j)}</span></div>
      ${running ? `<div class="bar ${j.progress == null ? "indet" : ""}" style="margin:10px 0"><i style="width:${(j.progress || 0) * 100}%"></i></div><div class="small muted">${pct(j.progress)} overall (stage-weighted, measured)</div>` : ""}
      ${stagesHtml(j)}${j.error ? `<div class="notice err">${esc(j.error)}</div>` : ""}
      <div class="row">${running ? `<button class="btn sm" id="ss" title="Stops at the next safe point. Finished work is kept; press Resume later.">⏸ Stop safely</button> <button class="btn sm danger" id="cx" title="Stops immediately; unfinished work of the current step is discarded">⏹ Stop now</button>` : ""}
      ${["stopped", "interrupted"].includes(j.status) ? `<button class="btn sm primary" id="rt">▶ Resume</button>` : ""}
      ${["failed", "cancelled"].includes(j.status) ? `<button class="btn sm primary" id="rt">↻ Retry (resumes)</button>` : ""}</div>`;
    box.querySelector("#ss")?.addEventListener("click", () => api(`/api/jobs/${j.id}/stop-safely`, { method: "POST" }));
    box.querySelector("#cx")?.addEventListener("click", () => api(`/api/jobs/${j.id}/cancel`, { method: "POST" }));
    box.querySelector("#rt")?.addEventListener("click", async () => attach(await api(`/api/jobs/${j.id}/retry`, { method: "POST" })));
    if (!running) {
      btn.disabled = false; btn.innerHTML = "▶ GENERATE STORY VIDEO";
      if (j.status === "succeeded" && (j.result?.video || j.result?.capcut)) showResult(j.result);
    }
  };
  draw(job);
  unwatch = watchJob(job.id, draw);
}

function showResult(o) {
  const box = S.el.querySelector("#result");
  if (!box || (!o.video && !o.capcut)) return;
  const cap = o.capcut ? `<div class="notice info small" style="margin-top:10px"><b>CapCut parts (${o.capcut.parts.length}):</b> ${o.capcut.parts.map((p) => `<a href="${esc(o.capcut.url + "/" + p.file)}" download>${esc(p.file)}</a> (${p.start}–${p.end})`).join(" · ")}<br>Folder: ${esc(o.capcut.folder)} · <a href="${esc(o.capcut.url + "/full_audio.wav")}" download>full_audio.wav</a> · <a href="${esc(o.capcut.url + "/full_subtitles.srt")}" download>full_subtitles.srt</a> · <a href="${esc(o.capcut.url + "/parts.csv")}" download>parts.csv</a></div>` : "";
  if (!o.video) { box.innerHTML = `<hr class="sep">${cap}`; return; }
  box.innerHTML = `${cap}<hr class="sep"><video class="player" src="${esc(o.video)}" poster="${esc(o.thumbnail || "")}" controls></video>
    <div class="row" style="margin-top:10px"><span class="badge ok">${fmtDur(o.duration)} · ${o.width}×${o.height}</span>
    <a class="btn sm" href="${esc(o.video)}" download>⬇ MP4</a><a class="btn sm" href="#/video/${S.pid}">🎬 Video Studio &amp; YouTube</a></div>
    ${o.qc ? qcHtml(o.qc) : ""}`;
}

export function qcHtml(qc) {
  return `<div class="card" style="margin-top:12px;padding:12px 14px"><b>${qc.passed ? "✅ Quality check passed" : "⚠️ Quality check found problems"}</b>
    <table class="t" style="margin-top:6px">${qc.checks.map((c) => `<tr><td>${c.status === "pass" ? "✅" : c.status === "warn" ? "⚠️" : "❌"}</td><td>${esc(c.name)}</td><td class="small">${esc(c.detail)}${c.fix ? `<div class="muted">Fix: ${esc(c.fix)}</div>` : ""}</td></tr>`).join("")}</table></div>`;
}
