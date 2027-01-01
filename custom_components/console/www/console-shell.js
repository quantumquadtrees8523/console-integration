// Console's own look, on every page of the house (owner, 2026-12-30: "the point is that they should be ours").
//
// Home Assistant loads this with each page (frontend.add_extra_js_url). It changes three things, each through a
// setting or an event Home Assistant has for it, and never by reaching into its pages:
//   - the sidebar is hidden: the `hass-dock-sidebar` event with "always_hidden", which is what "Always hide the
//     sidebar" in a person's own profile sends. Once per browser, so someone who turns it back on there keeps it.
//   - the sidebar lists Console's pages only (Home, and a page Home has no tab for: dashboard.point): the person's own "sidebar" setting (frontend/set_user_data), which is
//     what "Edit sidebar" saves. Once per person, for the same reason.
//   - the tab says Console.
// Home Assistant's own screens are still there for someone who manages the house: Console settings, General,
// Advanced. This file adds nothing to click and draws nothing.
const NAME = "Console";
const OWN = ["console-home", "console", "console-music"]; // Home, Console settings, Music: dashboard.py, const.py, music_app.py
const DONE = "consoleShell"; // in this browser's storage, and the name of the person's own setting
const THEIRS = /\s+[–-]\s+Home Assistant$/;

export function named(title, path) {
  const page = String(title || "").replace(THEIRS, "").replace(/^Home Assistant$/, "").trim();
  const own = OWN.some((url) => path === `/${url}` || path.startsWith(`/${url}/`));
  return own || !page || page === NAME ? NAME : page.endsWith(` – ${NAME}`) ? page : `${page} – ${NAME}`;
}

function retitle() {
  const want = named(document.title, location.pathname);
  if (document.title !== want) document.title = want;
}

// The person's own sidebar setting: Console's pages first, and the rest not listed. What they had hidden stays hidden.
export function sidebar(panels, had) {
  const listed = Object.values(panels || {}).filter((panel) => panel.title && panel.url_path).map((panel) => panel.url_path);
  const before = had || {};
  return {
    panelOrder: [...OWN.filter((url) => listed.includes(url)), ...(before.panelOrder || []).filter((url) => !OWN.includes(url))],
    hiddenPanels: [...new Set([...(before.hiddenPanels || []), ...listed.filter((url) => !OWN.includes(url))])],
  };
}

async function settle(root) {
  const hass = root.hass;
  let first = true;
  try { first = !localStorage.getItem(DONE); localStorage.setItem(DONE, "1"); } catch (e) { /* a browser that keeps nothing hides it again next time */ }
  if (first && hass.dockedSidebar !== "always_hidden") root.dispatchEvent(new CustomEvent("hass-dock-sidebar", { detail: { dock: "always_hidden" } }));
  try {
    const ask = (message) => hass.connection.sendMessagePromise(message);
    if ((await ask({ type: "frontend/get_user_data", key: DONE })).value) return;
    const had = (await ask({ type: "frontend/get_user_data", key: "sidebar" })).value;
    await ask({ type: "frontend/set_user_data", key: "sidebar", value: sidebar(hass.panels, had) });
    await ask({ type: "frontend/set_user_data", key: DONE, value: { v: 1 } });
  } catch (e) { /* an older Home Assistant without this setting: the sidebar is hidden all the same */ }
}

function start() {
  const head = document.querySelector("title");
  if (head) new MutationObserver(retitle).observe(head, { childList: true, characterData: true, subtree: true });
  retitle();
  for (const moved of ["location-changed", "popstate"]) window.addEventListener(moved, () => setTimeout(retitle, 0));
  let tries = 0;
  const wait = setInterval(() => {
    const root = document.querySelector("home-assistant");
    tries += 1;
    if (root && root.hass && root.hass.user && root.hass.panels) { clearInterval(wait); settle(root); } else if (tries > 300) clearInterval(wait);
  }, 200);
}

if (typeof document !== "undefined" && !window.__consoleShell) { window.__consoleShell = true; start(); }
