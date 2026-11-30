import { api, esc } from "./api.js";
import * as home from "./views/home.js";
import * as create from "./views/create.js";
import * as projects from "./views/projects.js";
import * as characters from "./views/characters.js";
import * as environments from "./views/environments.js";
import * as audio from "./views/audio.js";
import * as video from "./views/video.js";
import * as jobs from "./views/jobs.js";
import * as settings from "./views/settings.js";
import * as story from "./views/story.js";
import * as series from "./views/series.js";

const routes = { home, create, story, series, projects, characters, environments, audio, video, jobs, settings };
let current = null;

async function route() {
  const hash = location.hash || "#/home";
  const [, name = "home", ...rest] = hash.split("/");
  const view = routes[name] || home;
  document.querySelectorAll(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === name));
  if (current && current.unmount) current.unmount();
  current = view;
  const el = document.getElementById("view");
  el.innerHTML = `<div class="empty"><span class="spin dark"></span></div>`;
  try {
    await view.mount(el, rest.map(decodeURIComponent));
  } catch (e) {
    console.error(e);
    el.innerHTML = `<div class="notice err">Could not load this page: ${esc(e.message)}</div>`;
  }
  el.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", route);
route();

async function badge() {
  try {
    const s = await api("/api/status");
    const eng = s.engine ? s.engine.replace("BLENDER_", "") : "not tested";
    const ok = s.tools.blender && s.tools.ffmpeg;
    document.getElementById("engineBadge").innerHTML =
      `${ok ? "🟢" : "🔴"} <b>${ok ? "Studio ready" : "Setup needed"}</b><br>Render engine: ${esc(eng)}<br>100% offline · no paid APIs`;
  } catch {
    document.getElementById("engineBadge").textContent = "Server offline";
  }
}
badge();
