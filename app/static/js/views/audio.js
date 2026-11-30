import { api, esc, fmtDur, options, toast, watchJob } from "../api.js";

export async function mount(el, [pid]) {
  const [plist, voices, sfx, opts] = await Promise.all([api("/api/projects"), api("/api/audio/voices"), api("/api/audio/sfx"), options()]);
  pid = pid || plist[0]?.id;
  const proj = pid ? await api(`/api/projects/${pid}`).catch(() => null) : null;
  const s = proj?.settings || {};
  const tl = proj?.timeline;
  el.innerHTML = `
  <div class="page-head"><div><h1>Audio Studio</h1><p>Original music composed note-by-note on your computer, offline narration and procedural sound effects.</p></div>
    ${plist.length ? `<div class="row"><span class="muted small">Project</span><select id="proj" style="width:280px">${plist.map((p) => `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${esc(p.title)}</option>`).join("")}</select></div>` : ""}</div>
  <div class="grid g2">
    <div class="card">
      <div class="card-head"><h3>🎼 Music &amp; mix</h3></div>
      ${proj ? `
      <div class="two"><div><label class="f">Music style</label><select data-k="music_style"><option value="auto">✨ Auto</option>${Object.entries(opts.music_styles).map(([k, v]) => `<option value="${k}" ${s.music_style === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
      <div><label class="f">Key</label><select data-k="music_key"><option value="auto">Auto</option>${opts.keys.map((k) => `<option ${s.music_key === k ? "selected" : ""}>${k}</option>`).join("")}</select></div></div>
      <label class="f">Vocal style</label><select data-k="vocal_mode">${Object.entries(opts.vocal_modes).map(([k, v]) => `<option value="${k}" ${(s.vocal_mode || "spoken") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
      <label class="f">Vocal pitch (semitones) <span id="v_vocal_shift">${s.vocal_shift || 0}</span></label><input type="range" min="-5" max="5" step="1" data-k="vocal_shift" value="${s.vocal_shift || 0}">
      <label class="f">Music volume <span id="v_music_volume">${s.music_volume}</span></label><input type="range" min="0" max="1.2" step="0.05" data-k="music_volume" value="${s.music_volume}">
      <label class="f">Voice volume <span id="v_voice_volume">${s.voice_volume}</span></label><input type="range" min="0" max="1.5" step="0.05" data-k="voice_volume" value="${s.voice_volume}">
      <label class="f">Sound effects volume <span id="v_sfx_volume">${s.sfx_volume}</span></label><input type="range" min="0" max="1.2" step="0.05" data-k="sfx_volume" value="${s.sfx_volume}">
      <div class="two"><label class="toggle"><input type="checkbox" data-k="melody" ${s.melody ? "checked" : ""}> Sing-along melody</label>
      <label class="toggle"><input type="checkbox" data-k="sfx" ${s.sfx ? "checked" : ""}> Sound effects</label>
      <label class="toggle"><input type="checkbox" data-k="narration" ${s.narration ? "checked" : ""}> Narration</label></div>
      <div class="row" style="margin-top:10px"><button class="btn primary" id="preview">🎧 Generate audio preview</button><button class="btn sm" id="save">💾 Save settings</button></div>
      <div id="audioOut" style="margin-top:12px"></div>
      <p class="muted small">The preview composes the full soundtrack (music + narration + effects) in a few seconds, with no video rendering.</p>`
      : `<div class="empty">Create a project first.<br><a class="btn primary" href="#/create" style="margin-top:10px">✨ Create</a></div>`}
    </div>

    <div class="card">
      <div class="card-head"><h3>🗣️ Narration voices</h3><span class="muted small">Offline · installed on Windows</span></div>
      <textarea id="vtext" rows="2">Hello friends! Let's sing a happy song together!</textarea>
      <div class="list" style="margin-top:10px">${voices.map((v) => `
        <div class="item"><div class="grow"><div class="t">${esc(v.name)}</div><div class="muted small">${esc(v.language)} · ${esc(v.gender)} · ${esc(v.backend)}</div><div class="small" style="color:#9A6400">⚖️ ${esc(v.license || "")}</div></div>
        <button class="btn sm" data-voice="${esc(v.id)}" data-style="bright">▶ Bright</button><button class="btn sm" data-voice="${esc(v.id)}" data-style="natural">▶ Natural</button></div>`).join("") || `<div class="notice err">No Windows voices found (Settings › Time &amp; language › Speech).</div>`}
      </div>
      <p class="muted small">Want more natural voices? Optional Piper voices can be added later (see README). Text-to-speech speaks rather than sings.</p>
    </div>

    <div class="card">
      <div class="card-head"><h3>✨ Sound effects</h3><span class="muted small">Procedurally generated · royalty-free</span></div>
      <div class="grid g2">${sfx.map((x) => `<div class="item"><div class="grow"><div class="t">${esc(x.id)}</div><div class="muted small">${esc(x.label)}</div></div><button class="btn sm" data-sfx="${esc(x.url)}">▶</button></div>`).join("")}</div>
      <p class="muted small">Effects are placed automatically: whooshes on scene changes, boings on jumps, dings on educational pop-ups, a fanfare at the end.</p>
    </div>

    <div class="card">
      <div class="card-head"><h3>⏱️ Lyrics &amp; timing</h3>${tl ? `<span class="muted small">${tl.bpm} BPM · ${fmtDur(tl.total)}${tl.estimated ? " · estimated" : ""}</span>` : ""}</div>
      ${tl ? `<table class="t"><thead><tr><th>Start</th><th>Line</th><th>Bars</th><th>Voice</th></tr></thead><tbody>
        ${tl.lines.map((l) => `<tr><td class="small">${l.start.toFixed(1)}s</td><td>${esc(l.text)}</td><td>${l.bars}</td><td class="small">${l.speech.toFixed(1)}s</td></tr>`).join("")}</tbody></table>
        <p class="muted small">Every line starts on a bar line; scenes, lip-sync and karaoke subtitles follow these times.</p>`
      : `<div class="empty">Build a storyboard or generate an audio preview to see the timing.</div>`}
    </div>
  </div>`;

  el.querySelector("#proj")?.addEventListener("change", (e) => (location.hash = `#/audio/${e.target.value}`));
  el.querySelectorAll("[data-sfx]").forEach((b) => b.onclick = () => new Audio(b.dataset.sfx).play());
  el.querySelectorAll("[data-voice]").forEach((b) => b.onclick = async () => {
    const old = b.textContent;
    b.innerHTML = `<span class="spin dark"></span>`;
    try {
      const r = await api("/api/audio/voice-test", { body: { voice: b.dataset.voice, style: b.dataset.style, text: el.querySelector("#vtext").value } });
      new Audio(r.audio).play();
    } catch (e) { toast(e.message, "err"); }
    b.textContent = old;
  });
  if (!proj) return;
  const settings = {};
  el.querySelectorAll("[data-k]").forEach((inp) => inp.addEventListener("input", () => {
    const k = inp.dataset.k;
    settings[k] = inp.type === "checkbox" ? inp.checked : inp.type === "range" ? Number(inp.value) : inp.value;
    const lab = el.querySelector(`#v_${k}`);
    if (lab) lab.textContent = inp.value;
  }));
  const save = async () => api(`/api/projects/${pid}`, { method: "PUT", body: { settings } });
  el.querySelector("#save").onclick = async () => { try { await save(); toast("Audio settings saved", "ok"); } catch (e) { toast(e.message, "err"); } };
  el.querySelector("#preview").onclick = async (e) => {
    const out = el.querySelector("#audioOut");
    try {
      await save();
      const job = await api(`/api/projects/${pid}/audio-preview`, { body: { voice: true } });
      watchJob(job.id, (j) => {
        if (j.status === "succeeded") {
          out.innerHTML = `<audio controls autoplay src="${j.result.audio}"></audio><div class="muted small">${esc(j.result.style)} · ${j.result.bpm} BPM · ${fmtDur(j.result.duration)} · vocals: ${j.result.vocal_mode === "singing_style" ? "singing-style (pitch-controlled speech, not genuine singing)" : "spoken narration"}</div>`;
        } else if (["failed", "cancelled"].includes(j.status)) out.innerHTML = `<div class="notice err">${esc(j.error || j.status)}</div>`;
        else out.innerHTML = `<div class="notice info"><span class="spin dark"></span> ${esc(j.message)}</div>`;
      });
    } catch (err) { toast(err.message, "err"); }
  };
}
