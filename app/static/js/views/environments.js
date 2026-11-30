import { api, ENV_EMOJI, environments, esc, modal } from "../api.js";
import { trackJob } from "./characters.js";

export async function mount(el) {
  const envs = await environments(true);
  const missing = envs.filter((e) => !e.preview).length;
  el.innerHTML = `
  <div class="page-head"><div><h1>Environment Studio</h1><p>Ten reusable procedural 3D worlds, with animated details like butterflies, fish, fireflies and swings.</p></div>
    <div class="row"><button class="btn" id="renderAll">🖼️ ${missing ? `Render ${missing} missing previews` : "Re-render previews"}</button></div></div>
  <div id="jobBox"></div>
  <div class="grid g3">${envs.map((e) => `
    <div class="media-card env-card">
      <div class="thumb" data-open="${e.id}">${e.preview ? `<img src="${e.preview}" alt="">` : `<span>${ENV_EMOJI[e.id] || "🌍"}</span>`}</div>
      <div class="body"><div class="title">${ENV_EMOJI[e.id] || ""} ${esc(e.name)}</div>
        <div class="muted small">${e.tags.map(esc).join(" · ")} · ${esc(e.time_of_day)}</div>
        <div><span class="swatch" style="background:${e.sky_top}"></span><span class="swatch" style="background:${e.sky_horizon}"></span><span class="swatch" style="background:${e.ground}"></span><span class="swatch" style="background:${e.accent}"></span></div>
        <div class="muted small">Picked automatically for topics like: ${e.keywords.slice(0, 5).map(esc).join(", ")}</div></div></div>`).join("")}
  </div>`;
  el.querySelector("#renderAll").onclick = async () => {
    const ids = missing ? envs.filter((e) => !e.preview).map((e) => e.id) : null;
    const job = await api("/api/library/previews", { body: { kind: "environments", ids } });
    trackJob(el, job, "Rendering environment previews", () => mount(el));
  };
  el.querySelectorAll("[data-open]").forEach((t) => t.onclick = () => {
    const e = envs.find((x) => x.id === t.dataset.open);
    if (e.preview) modal(`<h2>${esc(e.name)}</h2><img src="${e.preview}" style="width:100%;border-radius:16px">`);
  });
}
