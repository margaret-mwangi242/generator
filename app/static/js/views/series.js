import { api, characters, environments, esc, modal, SPECIES_EMOJI, toast } from "../api.js";

export async function mount(el) {
  const [list, chars, envs] = await Promise.all([api("/api/series"), characters(), environments()]);
  const charById = Object.fromEntries(chars.map((c) => [c.id, c]));
  el.innerHTML = `
  <div class="page-head"><div><h1>Series</h1><p>Save a cast once and make new episodes - songs or stories - with the same characters, voices and worlds.</p></div>
    <button class="btn primary" id="newSeries">＋ New series</button></div>
  ${list.length ? `<div class="grid g2">${list.map((s) => `
    <div class="card">
      <div class="card-head"><h3>📺 ${esc(s.name)}</h3><button class="btn sm danger" data-del="${s.id}" title="Delete the series record (episodes are kept)">🗑</button></div>
      <div class="row">${s.characters.map((c) => charById[c]?.preview ? `<img src="${charById[c].preview}" style="width:54px;height:54px;border-radius:12px;object-fit:cover" title="${esc(charById[c].name)}">` : `<span style="font-size:30px">${SPECIES_EMOJI[charById[c]?.species] || "⭐"}</span>`).join("")}</div>
      <p class="muted small">${esc(s.description || "")} · worlds: ${s.environments.map((e) => esc(envs.find((x) => x.id === e)?.name || e)).join(", ")}</p>
      <div class="list">${s.episode_list.map((e, i) => `<div class="item"><b>#${i + 1}</b><div class="grow"><div class="t">${esc(e.title)}</div><div class="muted small">${e.mode === "story" ? "📖 story" : "🎵 song"} · ${esc(e.status)} · ${e.outputs} video(s)</div></div>
        <a class="btn sm" href="#/${e.mode === "story" ? "story" : "create"}/${e.id}">Open</a></div>`).join("") || `<div class="muted small">No episodes yet.</div>`}</div>
      <hr class="sep">
      <div class="row"><select data-mode="${s.id}" style="width:auto"><option value="story">📖 Story episode</option><option value="song">🎵 Song episode</option></select>
        <select data-min="${s.id}" style="width:auto"><option value="3">3 min</option><option value="5">5 min</option><option value="10">10 min</option><option value="1">1 min</option></select></div>
      <input type="text" data-idea="${s.id}" placeholder="Episode idea, e.g. the friends build a snowman" style="margin-top:8px">
      <button class="btn cool" data-ep="${s.id}" style="margin-top:8px">＋ New episode</button>
    </div>`).join("")}</div>`
    : `<div class="card empty"><div class="big">📺</div>No series yet. A series keeps the same characters and voices across many videos.</div>`}`;

  el.querySelector("#newSeries").onclick = () => modal(`<h2>New series</h2>
    <label class="f">Series name</label><input type="text" id="sn" placeholder="e.g. Benny and Friends">
    <label class="f">Description</label><input type="text" id="sd" placeholder="Animal friends learn and explore together">
    <label class="f">Cast (first = main character, up to 4)</label>
    <div class="pick-grid" id="sc">${chars.map((c) => `<div class="pick" data-c="${c.id}">${c.preview ? `<img src="${c.preview}">` : `<div class="ph">${SPECIES_EMOJI[c.species] || "⭐"}</div>`}<div>${esc(c.name.split(" ")[0])}</div></div>`).join("")}</div>
    <label class="f">Worlds the episodes visit (in order)</label>
    <div class="chips" id="se">${envs.map((e) => `<span class="chip" data-e="${e.id}">${esc(e.name)}</span>`).join("")}</div>
    <button class="btn primary" id="sok" style="margin-top:14px">💾 Create series</button>`, (box) => {
    const cast = [], worlds = [];
    box.querySelectorAll("[data-c]").forEach((p) => p.onclick = () => {
      const i = cast.indexOf(p.dataset.c);
      if (i >= 0) cast.splice(i, 1); else if (cast.length < 4) cast.push(p.dataset.c);
      box.querySelectorAll("[data-c]").forEach((x) => x.classList.toggle("on", cast.includes(x.dataset.c)));
    });
    box.querySelectorAll("[data-e]").forEach((p) => p.onclick = () => {
      const i = worlds.indexOf(p.dataset.e);
      if (i >= 0) worlds.splice(i, 1); else worlds.push(p.dataset.e);
      p.classList.toggle("on", i < 0);
    });
    box.querySelector("#sok").onclick = async () => {
      try {
        await api("/api/series", { body: { name: box.querySelector("#sn").value, description: box.querySelector("#sd").value, characters: cast, environments: worlds } });
        document.getElementById("modal").hidden = true;
        toast("Series created", "ok"); mount(el);
      } catch (e) { toast(e.message, "err"); }
    };
  });
  el.querySelectorAll("[data-ep]").forEach((b) => b.onclick = async () => {
    const sid = b.dataset.ep;
    const mode = el.querySelector(`[data-mode="${sid}"]`).value;
    try {
      const p = await api(`/api/series/${sid}/episodes`, { body: { mode, idea: el.querySelector(`[data-idea="${sid}"]`).value, minutes: Number(el.querySelector(`[data-min="${sid}"]`).value) } });
      location.hash = `#/${mode === "story" ? "story" : "create"}/${p.id}`;
    } catch (e) { toast(e.message, "err"); }
  });
  el.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (!confirm("Delete this series? Its episode projects and videos are kept.")) return;
    await api(`/api/series/${b.dataset.del}`, { method: "DELETE" });
    mount(el);
  });
}
