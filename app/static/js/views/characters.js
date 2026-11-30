import { api, characters, esc, modal, options, SPECIES_EMOJI, toast, watchJob } from "../api.js";

export async function mount(el) {
  const [chars, opts] = await Promise.all([characters(true), options()]);
  const missing = chars.filter((c) => !c.preview).length;
  el.innerHTML = `
  <div class="page-head"><div><h1>Character Studio</h1><p>Original, reusable 3D cartoon characters built procedurally in Blender. Every action works with every character.</p></div>
    <div class="row"><button class="btn" id="renderAll">🖼️ ${missing ? `Render ${missing} missing previews` : "Re-render all previews"}</button>
    <button class="btn primary" id="newChar">＋ Create character</button></div></div>
  <div id="jobBox"></div>
  <div class="grid g4">${chars.map((c) => `
    <div class="media-card char-card">
      <div class="thumb" data-open="${c.id}">${c.preview ? `<img src="${c.preview}" alt="">` : `<span>${SPECIES_EMOJI[c.species] || "⭐"}</span>`}</div>
      <div class="body"><div class="row between"><div class="title">${esc(c.name)}</div>${c.builtin ? "" : `<span class="badge">custom</span>`}</div>
        <div class="muted small">${esc(c.species)} · ${esc(c.accessory || "no accessory")}</div>
        <div>${Object.values(c.colors).slice(0, 4).map((h) => `<span class="swatch" style="background:${h}"></span>`).join("")}</div>
        <div class="row"><button class="btn sm" data-open="${c.id}">▶ Animate</button>
        ${c.builtin ? "" : `<button class="btn sm danger" data-del="${c.id}">🗑</button>`}</div></div></div>`).join("")}
  </div>`;

  el.querySelector("#renderAll").onclick = async () => {
    const ids = missing ? chars.filter((c) => !c.preview).map((c) => c.id) : null;
    const job = await api("/api/library/previews", { body: { kind: "characters", ids } });
    trackJob(el, job, "Rendering character previews", () => mount(el));
  };
  el.querySelector("#newChar").onclick = () => editor(el, opts);
  el.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => animator(chars.find((c) => c.id === b.dataset.open), opts));
  el.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (!confirm("Delete this custom character?")) return;
    await api(`/api/library/characters/${b.dataset.del}`, { method: "DELETE" });
    toast("Character deleted", "ok");
    mount(el);
  });
}

export function trackJob(el, job, label, done) {
  const box = el.querySelector("#jobBox");
  const draw = (j) => {
    const run = ["running", "queued"].includes(j.status);
    box.innerHTML = `<div class="card" style="margin-bottom:16px"><div class="row between"><b>${run ? `<span class="spin dark"></span> ${esc(label)}…` : j.status === "succeeded" ? "✅ " + esc(label) + " - done" : "❌ " + esc(j.error || j.status)}</b>
      ${run ? `<button class="btn sm danger" id="cx">Cancel</button>` : ""}</div>
      ${run ? `<div class="bar indet" style="margin-top:10px"><i></i></div><p class="muted small">Blender is working in the background - you can keep using GENERATOR.</p>` : ""}</div>`;
    box.querySelector("#cx")?.addEventListener("click", () => api(`/api/jobs/${j.id}/cancel`, { method: "POST" }));
    if (j.status === "succeeded" && done) setTimeout(done, 600);
  };
  draw(job);
  watchJob(job.id, draw);
}

function animator(c, opts) {
  modal(`<div class="row between"><h2>${esc(c.name)}</h2></div>
    <div class="grid g2">
      <div>${c.preview ? `<img src="${c.preview}" style="width:100%;border-radius:16px">` : `<div class="empty"><div class="big">${SPECIES_EMOJI[c.species]}</div>Preview not rendered yet</div>`}
        <div class="kv" style="margin-top:12px"><div>Species</div><div>${esc(c.species)}</div><div>Accessory</div><div>${esc(c.accessory)}</div>
        <div>Colours</div><div>${Object.entries(c.colors).map(([k, h]) => `<span class="swatch" style="background:${h}" title="${k}"></span>`).join(" ")}</div>
        <div>Signature move</div><div>${esc(opts.actions[c.signature_action] || "-")}</div></div></div>
      <div><label class="f">Animation</label>
        <select id="act">${Object.entries(opts.actions).map(([k, v]) => `<option value="${k}" ${k === "dance" ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
        <button class="btn primary" id="go" style="margin-top:10px">▶ Render 3-second animation</button>
        <p class="muted small">Each action also includes blinking, lip-sync and expressions. Takes about 30-60 s.</p>
        <div id="animOut"></div></div></div>`, (box) => {
    box.querySelector("#go").onclick = async () => {
      const out = box.querySelector("#animOut");
      out.innerHTML = `<div class="notice info"><span class="spin dark"></span> Rendering in Blender…</div>`;
      const job = await api("/api/library/animate", { body: { character: c.id, action: box.querySelector("#act").value } });
      watchJob(job.id, (j) => {
        if (j.status === "succeeded") out.innerHTML = `<video class="player" src="${j.result.video}" controls autoplay loop></video>`;
        else if (["failed", "cancelled"].includes(j.status)) out.innerHTML = `<div class="notice err">${esc(j.error || j.status)}</div>`;
        else out.innerHTML = `<div class="notice info"><span class="spin dark"></span> ${esc(j.message)}</div>`;
      });
    };
  });
}

function editor(el, opts) {
  modal(`<h2>Create an original character</h2>
    <div class="grid g2"><div>
      <label class="f">Name</label><input type="text" id="cn" placeholder="e.g. Rosie Rabbit" maxlength="40">
      <label class="f">Body type</label><select id="cs">${opts.species.map((s) => `<option value="${s}">${SPECIES_EMOJI[s] || ""} ${s}</option>`).join("")}</select>
      <label class="f">Accessory</label><select id="ca">${opts.accessories.map((a) => `<option value="${a}">${a}</option>`).join("")}</select>
    </div><div>
      <label class="f">Colours</label>
      <div class="kv"><div>Body / skin</div><div><input type="color" id="c_body" value="#FFB3D9"></div>
      <div>Belly / outfit</div><div><input type="color" id="c_belly" value="#FFFFFF"></div>
      <div>Accent / hair</div><div><input type="color" id="c_accent" value="#7C5CFF"></div>
      <div>Detail / shoes</div><div><input type="color" id="c_detail" value="#FFB13B"></div></div>
      <p class="muted small">Characters are generated from shapes - always original, never copies of existing cartoons.</p>
    </div></div>
    <button class="btn primary" id="save" style="margin-top:10px">💾 Save &amp; render preview</button>`, (box) => {
    box.querySelector("#save").onclick = async () => {
      const body = { name: box.querySelector("#cn").value, species: box.querySelector("#cs").value, accessory: box.querySelector("#ca").value,
        colors: { body: box.querySelector("#c_body").value, belly: box.querySelector("#c_belly").value, accent: box.querySelector("#c_accent").value, detail: box.querySelector("#c_detail").value } };
      try {
        const r = await api("/api/library/characters", { body });
        toast(`${r.character.name} created - rendering preview…`, "ok");
        document.getElementById("modal").hidden = true;
        mount(el);
        trackJob(el, { id: r.job, status: "running", stages: [] }, `Rendering ${r.character.name}`, () => mount(el));
      } catch (e) { toast(e.message, "err"); }
    };
  });
}
