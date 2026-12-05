import { qcHtml } from "./story.js";
import { api, characters, environments, elapsed, ENV_EMOJI, esc, fmtDur, options, pct, SPECIES_EMOJI, stagesHtml, toast, watchJob } from "../api.js";

const DEFAULTS = {
  title: "", topic: "", description: "", category: "auto", language: "en", age_group: "3-5", duration: 45,
  animation_style: "bouncy", characters: [], environment: "auto", music_style: "auto", music_key: "auto", voice: "",
  voice_style: "bright", voice_rate: 0, vocal_mode: "singing_style", vocal_shift: 0, narration: true, melody: true, subtitles: true, sfx: true, quality: "draft",
  aspect: "16:9", fps: null, music_volume: 0.8, voice_volume: 1.0, sfx_volume: 0.6,
};

let S = null; // page state
let unwatch = null;

export function unmount() { if (unwatch) unwatch(); unwatch = null; }

export async function mount(el, [pid]) {
  const [opts, chars, envs, voices] = await Promise.all([options(), characters(), environments(), api("/api/audio/voices").catch(() => [])]);
  S = { el, opts, chars, envs, voices, pid: pid || null, project: null, settings: { ...DEFAULTS }, lyricsDirty: false, sbDirty: false, storyboard: null, timeline: null };
  if (pid) {
    const p = await api(`/api/projects/${pid}`);
    S.project = p;
    S.settings = { ...DEFAULTS, ...p.settings };
    S.storyboard = p.storyboard;
    S.timeline = p.timeline;
  } else {
    const tpl = sessionStorage.getItem("generator.template");
    sessionStorage.removeItem("generator.template");
    const t = opts.templates.find((x) => x.id === tpl);
    if (t) Object.assign(S.settings, { topic: t.topic, category: t.category, characters: t.characters, environment: t.environment });
    if (voices.length && !S.settings.voice) S.settings.voice = (voices.find((v) => /female/i.test(v.gender)) || voices[0]).id;
  }
  render();
  if (S.project && S.project.active_job) attachJob(S.project.active_job);
  else if (S.project && S.project.outputs && S.project.outputs.length) showResult(S.project.outputs[S.project.outputs.length - 1]);
}

function sel(name, map, value) {
  const entries = Array.isArray(map) ? map.map((v) => [v, v]) : Object.entries(map);
  return `<select data-k="${name}">${entries.map(([k, v]) => `<option value="${esc(k)}" ${String(k) === String(value) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
}

function render() {
  const { opts, settings: s } = S;
  const p = S.project;
  S.el.innerHTML = `
  <div class="page-head">
    <div><h1>${p ? esc(p.title) : "Create a new video"}</h1>
      <p>${p ? `Project <code>${esc(p.id)}</code> · <span class="badge ${p.status}">${esc(p.status)}</span>` : "Describe your idea - everything else is automatic."}</p></div>
    <div class="row">${p ? `<a class="btn ghost" href="#/video/${p.id}">🎬 Video Studio</a><a class="btn ghost" href="#/create">＋ New project</a>` : `<a class="btn cool" href="#/story">📖 Switch to Animated Story mode</a>`}</div>
  </div>
  <div class="cols">
    <div class="grid">
      <div class="card">
        <div class="card-head"><h3><span class="step">1</span>Your idea</h3></div>
        <label class="f">Nursery-rhyme topic</label>
        <input type="text" data-k="topic" value="${esc(s.topic)}" placeholder="e.g. a happy bunny hopping in the garden">
        <label class="f">Video title <span class="muted">(optional - generated if empty)</span></label>
        <input type="text" data-k="title" value="${esc(s.title)}" placeholder="The Happy Little Bunny">
        <label class="f">Story description <span class="muted">(optional)</span></label>
        <textarea data-k="description" rows="2" placeholder="What happens in the video?">${esc(s.description)}</textarea>
        <label class="f">Song type</label>
        ${sel("category", { auto: "✨ Auto-detect from topic", ...opts.categories }, s.category)}
        <div class="three">
          <div><label class="f">Language</label>${sel("language", opts.languages, s.language)}</div>
          <div><label class="f">Age group</label>${sel("age_group", opts.age_groups, s.age_group)}</div>
          <div><label class="f">Duration</label>${sel("duration", Object.fromEntries(opts.durations.map((d) => [d, fmtDur(d)])), s.duration)}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3><span class="step">2</span>Characters &amp; world</h3><a href="#/characters" class="small">Character Studio →</a></div>
        <label class="f">Characters <span class="muted">(up to 4 - first one is the star; none = auto)</span></label>
        <div class="pick-grid" id="charPick">${S.chars.map((c) => {
          const i = s.characters.indexOf(c.id);
          return `<div class="pick ${i >= 0 ? "on" : ""}" data-char="${c.id}" title="${esc(c.name)}">
            ${c.preview ? `<img src="${c.preview}" alt="">` : `<div class="ph">${SPECIES_EMOJI[c.species] || "⭐"}</div>`}
            <div>${esc(c.name.split(" ")[0])}${i === 0 ? " ⭐" : ""}</div></div>`;
        }).join("")}</div>
        <label class="f">Environment</label>
        <div class="pick-grid env" id="envPick">
          <div class="pick env ${s.environment === "auto" ? "on" : ""}" data-env="auto"><div class="ph">✨</div><div>Auto</div></div>
          ${S.envs.map((e) => `<div class="pick env ${s.environment === e.id ? "on" : ""}" data-env="${e.id}">
            ${e.preview ? `<img src="${e.preview}" alt="">` : `<div class="ph">${ENV_EMOJI[e.id] || "🌍"}</div>`}<div>${esc(e.name)}</div></div>`).join("")}
        </div>
        <label class="f">Animation style</label>${sel("animation_style", opts.animation_styles, s.animation_style)}
      </div>

      <div class="card">
        <div class="card-head"><h3><span class="step">3</span>Music &amp; voice</h3><a href="#/audio${S.pid ? "/" + S.pid : ""}" class="small">Audio Studio →</a></div>
        <div class="two">
          <div><label class="f">Music style</label>${sel("music_style", { auto: "✨ Auto (matches the song)", ...opts.music_styles }, s.music_style)}</div>
          <div><label class="f">Key</label>${sel("music_key", { auto: "Auto", ...Object.fromEntries(opts.keys.map((k) => [k, k + " major"])) }, s.music_key)}</div>
        </div>
        <label class="f">Narration voice</label>
        <div class="row" style="flex-wrap:nowrap">${sel("voice", Object.fromEntries(S.voices.map((v) => [v.id, `${v.name} (${v.gender || v.backend})`])), s.voice)}
          <button class="btn sm" id="testVoice" title="Hear this voice">▶</button></div>
        <label class="f">Vocal style</label>${sel("vocal_mode", opts.vocal_modes, s.vocal_mode || "spoken")}
        <div class="two">
          <div><label class="f">Vocal pitch (semitones)</label>${sel("vocal_shift", Object.fromEntries([-5,-4,-3,-2,-1,0,1,2,3,4,5].map((v) => [v, (v > 0 ? "+" : "") + v])), s.vocal_shift ?? 0)}</div>
          <div class="small muted" style="padding-top:28px" title="Genuine singing needs the optional OpenUtau add-on (not installed)">Singing-style re-pitches the voice onto the melody. It is <b>not</b> genuine singing.</div>
        </div>
        <div class="two">
          <div><label class="f">Voice character</label>${sel("voice_style", { bright: "Bright & friendly", natural: "Natural" }, s.voice_style)}</div>
          <div><label class="f">Speed (${s.voice_rate})</label><input type="range" min="-4" max="3" step="1" data-k="voice_rate" value="${s.voice_rate}"></div>
        </div>
        <div class="two" style="margin-top:6px">
          <label class="toggle"><input type="checkbox" data-k="narration" ${s.narration ? "checked" : ""}> Narration</label>
          <label class="toggle"><input type="checkbox" data-k="melody" ${s.melody ? "checked" : ""}> Sing-along melody</label>
          <label class="toggle"><input type="checkbox" data-k="sfx" ${s.sfx ? "checked" : ""}> Sound effects</label>
          <label class="toggle"><input type="checkbox" data-k="subtitles" ${s.subtitles ? "checked" : ""}> Karaoke subtitles</label>
        </div>
        <p class="muted small">Offline Windows voices. <b>Spoken</b> = rhythmic narration; <b>Singing-style</b> = speech pitch-corrected onto the melody. Genuine sung vocals need the optional OpenUtau add-on (not installed).</p>
      </div>

      <div class="card">
        <div class="card-head"><h3><span class="step">4</span>Output</h3></div>
        <div class="two">
          <div><label class="f">Quality</label>${sel("quality", opts.quality, s.quality)}</div>
          <div><label class="f">Aspect ratio</label>${sel("aspect", opts.aspects, s.aspect)}</div>
        </div>
        <label class="f">Frame rate</label>${sel("fps", { "": "Preset default", 12: "12 fps (fastest)", 24: "24 fps", 30: "30 fps" }, s.fps ?? "")}
        <p class="muted small" id="resInfo"></p>
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <div class="card-head"><h3>📝 Lyrics</h3>
          <div class="row"><button class="btn sm cool" id="writeLyrics">✨ ${S.project?.lyrics ? "Write a new version" : "Write lyrics"}</button>
          <button class="btn sm" id="saveLyrics">💾 Save</button></div></div>
        <textarea class="lyrics" id="lyrics" placeholder="Press ✨ Write lyrics, or type your own song here.&#10;&#10;[Verse 1]&#10;...&#10;&#10;[Chorus]&#10;...">${esc(S.project?.lyrics_text || "")}</textarea>
        <div id="safety" style="margin-top:8px"></div>
        <p class="muted small" style="margin:8px 0 0">Original lyrics come from GENERATOR's offline rule-based rhyme engine (no AI service or language model needed). Edit anything you like - use [Verse] and [Chorus] headers.</p>
      </div>

      <div class="card">
        <div class="card-head"><h3>🎬 Storyboard</h3>
          <div class="row"><span class="muted small" id="sbInfo"></span><button class="btn sm cool" id="buildSb">🎬 Build storyboard</button>
          <button class="btn sm" id="saveSb" ${S.storyboard ? "" : "disabled"}>💾 Save edits</button></div></div>
        <div id="sb">${S.storyboard ? "" : `<div class="empty"><div class="big">🎞️</div>Build a storyboard to review and edit every scene before rendering.<br><span class="small">Optional - GENERATE VIDEO builds one automatically.</span></div>`}</div>
      </div>

      <div class="card" id="prodCard">
        <button class="btn-generate btn" id="generate">▶ GENERATE VIDEO</button>
        <div class="row" style="margin-top:10px;justify-content:center">
          <button class="btn sm" id="quickPreview">⚡ Quick preview (360p, 12 fps)</button>
          <span class="muted small">Renders on this laptop - a 45 s draft takes about 10 minutes.</span>
        </div>
        <div id="progress"></div>
        <div id="result"></div>
      </div>
    </div>
  </div>`;
  bind();
  updateResInfo();
  if (S.storyboard) renderStoryboard();
  if (S.project?.safety) renderSafety(S.project.safety);
}

function updateResInfo() {
  const q = S.settings.quality, a = S.settings.aspect;
  const short = { draft: 360, standard: 540, hd: 720, fullhd: 1080, cinema1080: 1080 }[q];
  const [rw, rh] = a.split(":").map(Number);
  const w = rw >= rh ? Math.round(short * rw / rh) : short, h = rw >= rh ? short : Math.round(short * rh / rw);
  const fps = S.settings.fps || { draft: 12, standard: 24, hd: 24, fullhd: 30, cinema1080: 24 }[q];
  const el = S.el.querySelector("#resInfo");
  if (el) el.textContent = `Output: ${w - (w % 2)}×${h - (h % 2)} at ${q === "draft" ? 12 : fps} fps · H.264 MP4. Higher settings take much longer on integrated graphics.`;
}

function readInput(inp) {
  const k = inp.dataset.k;
  let v = inp.type === "checkbox" ? inp.checked : inp.value;
  if (["duration", "voice_rate", "vocal_shift"].includes(k)) v = Number(v);
  if (k === "fps") v = v ? Number(v) : null;
  S.settings[k] = v;
}

function bind() {
  const el = S.el;
  el.querySelectorAll("[data-k]").forEach((inp) => {
    inp.addEventListener("change", () => { readInput(inp); updateResInfo(); if (inp.dataset.k === "voice_rate") inp.previousElementSibling.textContent = `Speed (${inp.value})`; });
    inp.addEventListener("input", () => readInput(inp));
  });
  el.querySelectorAll("[data-char]").forEach((c) => c.onclick = () => {
    const id = c.dataset.char;
    const list = S.settings.characters;
    const i = list.indexOf(id);
    if (i >= 0) list.splice(i, 1);
    else if (list.length >= 4) return toast("Up to 4 characters per video", "err");
    else list.push(id);
    el.querySelectorAll("[data-char]").forEach((x) => {
      const j = list.indexOf(x.dataset.char);
      x.classList.toggle("on", j >= 0);
      const name = S.chars.find((cc) => cc.id === x.dataset.char).name.split(" ")[0];
      x.lastElementChild.textContent = name + (j === 0 ? " ⭐" : "");
    });
  });
  el.querySelectorAll("[data-env]").forEach((c) => c.onclick = () => {
    S.settings.environment = c.dataset.env;
    el.querySelectorAll("[data-env]").forEach((x) => x.classList.toggle("on", x === c));
  });
  const ta = el.querySelector("#lyrics");
  ta.addEventListener("input", () => { S.lyricsDirty = true; });
  el.querySelector("#writeLyrics").onclick = writeLyrics;
  el.querySelector("#saveLyrics").onclick = async () => { await saveAll(true); toast("Lyrics saved", "ok"); };
  el.querySelector("#buildSb").onclick = buildStoryboard;
  el.querySelector("#saveSb").onclick = async () => { await saveAll(true); toast("Storyboard saved", "ok"); };
  el.querySelector("#generate").onclick = () => generate(S.settings.quality);
  el.querySelector("#quickPreview").onclick = () => generate("draft");
  el.querySelector("#testVoice").onclick = async (e) => {
    const b = e.currentTarget;
    b.innerHTML = `<span class="spin dark"></span>`;
    try {
      const r = await api("/api/audio/voice-test", { body: { voice: S.settings.voice, rate: S.settings.voice_rate, style: S.settings.voice_style, text: "Hello friends! Let's sing a happy song together!" } });
      new Audio(r.audio).play();
    } catch (err) { toast(err.message, "err"); }
    b.textContent = "▶";
  };
}

async function ensureProject() {
  if (S.pid) return S.pid;
  const body = { settings: S.settings };
  const text = S.el.querySelector("#lyrics").value;
  if (text.trim()) body.lyrics_text = text;
  const p = await api("/api/projects", { body });
  S.pid = p.id;
  S.project = p;
  S.lyricsDirty = false;
  history.replaceState(null, "", `#/create/${p.id}`);
  return p.id;
}

async function saveAll(force = false) {
  const pid = await ensureProject();
  const body = { settings: S.settings };
  if (S.lyricsDirty || force) body.lyrics_text = S.el.querySelector("#lyrics").value;
  if (S.settings.title) body.title = S.settings.title;
  let p = await api(`/api/projects/${pid}`, { method: "PUT", body });
  S.lyricsDirty = false;
  if (S.sbDirty && S.storyboard && p.storyboard !== null) {
    p = await api(`/api/projects/${pid}`, { method: "PUT", body: { storyboard: S.storyboard } });
    S.sbDirty = false;
  } else if (p.storyboard === null && S.storyboard) {
    // lyrics changed -> storyboard needs rebuilding
    S.storyboard = null;
    S.el.querySelector("#sb").innerHTML = `<div class="notice">Lyrics changed - the storyboard will be rebuilt (press 🎬 Build storyboard to review it).</div>`;
    S.el.querySelector("#saveSb").disabled = true;
  }
  S.project = { ...S.project, ...p };
  if (p.safety) renderSafety(p.safety);
  return p;
}

async function writeLyrics(e) {
  const b = e.currentTarget;
  if (!S.settings.topic && !S.settings.title) return toast("Type a topic first (e.g. 'a happy bunny in the garden')", "err");
  b.disabled = true; b.innerHTML = `<span class="spin"></span> Writing…`;
  try {
    const pid = await ensureProject();
    await api(`/api/projects/${pid}`, { method: "PUT", body: { settings: S.settings } });
    const regenerate = !!S.el.querySelector("#lyrics").value.trim();
    const r = await api(`/api/projects/${pid}/lyrics`, { body: { regenerate } });
    S.el.querySelector("#lyrics").value = r.text;
    S.lyricsDirty = false;
    S.storyboard = null;
    S.el.querySelector("#sb").innerHTML = `<div class="empty">New lyrics - press 🎬 Build storyboard to see the scenes.</div>`;
    S.el.querySelector("h1").textContent = r.title;
    renderSafety(r.safety);
    toast("Original lyrics written ✨", "ok");
  } catch (err) { toast(err.message, "err"); }
  b.disabled = false; b.textContent = "✨ Write a new version";
}

function renderSafety(sf) {
  const box = S.el.querySelector("#safety");
  if (!box || !sf) return;
  if (!sf.ok) box.innerHTML = `<div class="notice err">⛔ ${sf.issues.map(esc).join("<br>")}</div>`;
  else if (sf.warnings.length) box.innerHTML = `<div class="notice">⚠️ ${sf.warnings.map(esc).join("<br>")}</div>`;
  else box.innerHTML = `<div class="notice ok">✅ Child-friendly and original - content check passed.</div>`;
}

async function buildStoryboard(e) {
  const b = e.currentTarget;
  b.disabled = true; b.innerHTML = `<span class="spin"></span> Building…`;
  try {
    await saveAll(true);
    const r = await api(`/api/projects/${S.pid}/storyboard`, { body: { rebuild: true } });
    S.storyboard = r.storyboard; S.timeline = r.timeline; S.sbDirty = false;
    renderStoryboard();
    S.el.querySelector("#saveSb").disabled = false;
    toast(`Storyboard ready: ${r.storyboard.scenes.length} scenes`, "ok");
  } catch (err) { toast(err.message, "err"); }
  b.disabled = false; b.textContent = "🎬 Rebuild storyboard";
}

function renderStoryboard() {
  const { opts } = S;
  const sb = S.storyboard;
  const info = S.el.querySelector("#sbInfo");
  if (info) info.textContent = `${sb.scenes.length} scenes · ~${fmtDur(sb.total)}${S.timeline?.estimated ? " (estimated)" : ""}`;
  const names = Object.fromEntries(S.chars.map((c) => [c.id, c.name]));
  S.el.querySelector("#sb").innerHTML = `<div class="scenes">${sb.scenes.map((s, i) => {
    const thumb = s.thumb ? `<img src="${s.thumb}" alt="">` : (s.kind === "intro" ? "🎬" : s.kind === "outro" ? "👋" : ENV_EMOJI[s.environment] || "🎞️");
    const action = s.characters[0]?.action || "idle";
    const expr = s.characters[0]?.expression || "happy";
    return `<div class="scene" data-i="${i}">
      <div><div class="sthumb">${thumb}<span class="num">${s.index}</span></div>
        <div class="muted small" style="margin-top:6px">${s.kind === "lyrics" ? esc(s.section) : esc(s.kind)} · ${fmtDur(s.duration)}</div></div>
      <div>
        <div class="stext">${esc(s.kind === "intro" ? "Title: " + s.text : s.text)}</div>
        <div class="muted small" style="margin-bottom:8px">${esc(s.description)} <b>${esc(s.characters.map((c) => names[c.id] || c.id).join(", "))}</b></div>
        <div class="controls">
          <div><label>Action</label>${miniSel("action", opts.actions, action)}</div>
          <div><label>Expression</label>${miniSel("expression", Object.fromEntries(opts.expressions.map((x) => [x, x])), expr)}</div>
          <div><label>Camera</label>${miniSel("shot", opts.shots, s.camera.shot)}</div>
          <div><label>Movement</label>${miniSel("move", opts.moves, s.camera.move)}</div>
          <div><label>Transition in</label>${miniSel("transition", opts.transitions, s.transition)}</div>
          <div style="grid-column:span 3"><label>Props</label><div class="chips">${["butterflies", "balloons", "stars", "bubbles", "hearts", "music_notes", "flowers", "rainbow", "ball", "fish"].map((p) =>
            `<span class="chip ${s.props.some((x) => x.type === p) ? "on" : ""}" data-prop="${p}" style="padding:3px 9px;font-size:11.5px">${p.replace("_", " ")}</span>`).join("")}</div></div>
        </div>
      </div></div>`;
  }).join("")}</div>`;
  S.el.querySelectorAll(".scene").forEach((row) => {
    const s = sb.scenes[Number(row.dataset.i)];
    row.querySelectorAll("select[data-f]").forEach((sel) => sel.onchange = () => {
      const f = sel.dataset.f;
      if (f === "action" || f === "expression") s.characters.forEach((c) => (c[f] = sel.value));
      else if (f === "shot" || f === "move") s.camera[f] = sel.value;
      else s[f] = sel.value;
      S.sbDirty = true;
    });
    row.querySelectorAll("[data-prop]").forEach((chip) => chip.onclick = () => {
      const t = chip.dataset.prop;
      const i = s.props.findIndex((x) => x.type === t);
      if (i >= 0) s.props.splice(i, 1); else s.props.push({ type: t });
      chip.classList.toggle("on", i < 0);
      S.sbDirty = true;
    });
  });
}

function miniSel(f, map, v) {
  return `<select data-f="${f}">${Object.entries(map).map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
}

async function generate(quality) {
  const btn = S.el.querySelector("#generate");
  if (!S.settings.topic && !S.settings.title && !S.el.querySelector("#lyrics").value.trim())
    return toast("Type a topic (or paste your own lyrics) first", "err");
  btn.disabled = true;
  try {
    await saveAll();
    const job = await api(`/api/projects/${S.pid}/generate`, { body: { quality } });
    attachJob(job);
  } catch (err) {
    toast(err.message, "err");
    btn.disabled = false;
  }
}

function attachJob(job) {
  if (unwatch) unwatch();
  S.el.querySelector("#result").innerHTML = "";
  const btn = S.el.querySelector("#generate");
  btn.disabled = true;
  btn.innerHTML = `<span class="spin"></span> GENERATING…`;
  const draw = (j) => {
    const box = S.el.querySelector("#progress");
    if (!box) return;
    const running = ["running", "queued"].includes(j.status);
    box.innerHTML = `<hr class="sep">
      <div class="row between"><b>${running ? (j.status === "queued" ? "⏳ Waiting for the render worker…" : "⚙️ " + esc(j.message)) : j.status === "succeeded" ? "✅ Video finished!" : j.status === "cancelled" ? "⏹ Cancelled" : j.status === "stopped" ? "⏸ Stopped safely - finished work is kept" : j.status === "interrupted" ? "⏸ Interrupted - finished work is kept" : "❌ Failed"}</b>
        <span class="muted small">${elapsed(j)} elapsed</span></div>
      ${running ? `<div style="margin:10px 0"><div class="bar ${j.progress == null ? "indet" : ""}"><i style="width:${(j.progress || 0) * 100}%"></i></div>
        <div class="row between small muted" style="margin-top:4px"><span>Overall (stage-weighted, from measured work)</span><b>${pct(j.progress)}</b></div></div>` : ""}
      ${stagesHtml(j)}
      ${j.error ? `<div class="notice err">${esc(j.error)}</div>` : ""}
      <div class="row" style="margin-top:8px">
        ${running ? `<button class="btn sm" id="stopSafeJob" title="Stops at the next safe point. Finished work is kept; press Resume later.">⏸ Stop safely</button> <button class="btn sm danger" id="cancelJob" title="Stops immediately; unfinished work of the current step is discarded">⏹ Stop now</button>` : ""}
        ${["stopped", "interrupted"].includes(j.status) ? `<button class="btn sm primary" id="retryJob">▶ Resume (reuses finished work)</button>` : ""}
        ${["failed", "cancelled"].includes(j.status) ? `<button class="btn sm primary" id="retryJob">↻ Retry (reuses finished work)</button>` : ""}
        <button class="btn sm ghost" id="viewLog">📜 View log</button></div>`;
    box.querySelector("#cancelJob")?.addEventListener("click", async () => { await api(`/api/jobs/${j.id}/cancel`, { method: "POST" }); toast("Cancelling…"); });
    box.querySelector("#stopSafeJob")?.addEventListener("click", async () => { await api(`/api/jobs/${j.id}/stop-safely`, { method: "POST" }); toast("Stopping safely at the next safe point…"); });
    box.querySelector("#retryJob")?.addEventListener("click", async () => { const nj = await api(`/api/jobs/${j.id}/retry`, { method: "POST" }); attachJob(nj); });
    box.querySelector("#viewLog").onclick = async () => {
      const t = await api(`/api/jobs/${j.id}/log`);
      import("../api.js").then(({ modal }) => modal(`<h2>Job log</h2><pre class="log">${esc(t)}</pre>`));
    };
    if (!running) {
      btn.disabled = false;
      btn.innerHTML = "▶ GENERATE VIDEO";
      if (j.status === "succeeded" && j.result?.video) {
        showResult(j.result);
        api(`/api/projects/${S.pid}`).then((p) => { S.project = p; if (p.storyboard) { S.storyboard = p.storyboard; renderStoryboard(); } });
        toast("Your video is ready! 🎉", "ok");
      }
    }
  };
  draw(job);
  unwatch = watchJob(job.id, draw);
}

function showResult(o) {
  const box = S.el.querySelector("#result");
  if (!box) return;
  box.innerHTML = `<hr class="sep"><h3>🎉 Finished video</h3>
    <video class="player" src="${esc(o.video)}" controls poster="${esc(o.thumbnail || "")}"></video>
    <div class="row" style="margin-top:10px">
      <span class="badge ok">${fmtDur(o.duration)} · ${o.width}×${o.height} · ${o.fps} fps</span>
      <a class="btn sm" href="${esc(o.video)}" download>⬇ Download MP4</a>
      <button class="btn sm" id="openOut">📂 Open output folder</button>
      <a class="btn sm" href="#/video/${S.pid}">🎬 Video Studio &amp; YouTube</a>
      ${o.quality === "draft" ? `<button class="btn sm primary" id="finalRender">✨ Render final quality</button>` : ""}
    </div>${o.qc ? qcHtml(o.qc) : ""}`;
  box.querySelector("#openOut").onclick = () => api("/api/open-folder", { body: { kind: "output", project_id: S.pid } });
  box.querySelector("#finalRender")?.addEventListener("click", () => {
    const q = S.settings.quality === "draft" ? "standard" : S.settings.quality;
    generate(q);
  });
}
