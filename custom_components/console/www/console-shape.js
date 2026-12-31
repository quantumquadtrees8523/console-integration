// What an app's own record says of its entities (adapters.py on the box): which are a device's main controls,
// which come after, and which are noise that Console doesn't show. Home Assistant's own pages show them as ever.
let roles = {};
let seen = null;

// The roles as last heard, by entity id: "main", "more" or "hide". Asked for again when the house's entities
// change; `changed` is called when the answer differs from what was drawn.
export function shape(hass, changed) {
  if (hass && hass.callWS && hass.entities !== seen) {
    seen = hass.entities;
    Promise.resolve(hass.callWS({ type: "console/adapters/shape" })).then((got) => {
      const next = (got && got.roles) || {};
      const differs = JSON.stringify(next) !== JSON.stringify(roles);
      roles = next;
      if (differs && changed) changed();
    }).catch(() => {});
  }
  return roles;
}

// Whether Console shows an entity among a device's controls.
export const shown = (id, by) => by[id] !== "hide";

// The one thing that says most about a device: what its app calls a main control, else the first kind in `first`
// (a light before a sensor), and what its app calls "more" only when there is nothing else.
export function mainOf(ids, by, first) {
  const rank = (id) => {
    if (by[id] === "main") return -1;
    if (by[id] === "more") return first.length + 1;
    const at = first.indexOf(id.split(".")[0]);
    return at < 0 ? first.length : at;
  };
  return ids.filter((id) => shown(id, by)).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))[0];
}

// A device's main control on the Devices card: the one its person chose on its screen (screens.py) when Console
// still shows it, else what `mainOf` says.
export function mainFor(ids, by, first, chosen) {
  const mine = ids.filter((id) => shown(id, by));
  return mine.includes(chosen) ? chosen : mainOf(mine, by, first);
}
