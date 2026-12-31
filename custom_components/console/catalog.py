"""Everything this house can be connected to, for the screen that shows it (www/console-add.js).

Home Assistant knows well over a thousand services and brands. Here they become something to browse: what it
already found on the network first, then a few shelves of what homes really have, then all of it by name. For
each, one plain fact: whether it runs at home or online, or needs a key from its maker first.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration_descriptions

from . import connect, extras, music_setup, wording

# What homes have, in the order they tend to have it. A shelf shows only what this Home Assistant knows.
SHELVES = {
    "lights": ("hue", "lutron_caseta", "wiz", "lifx", "nanoleaf", "govee_light_local", "tplink", "shelly", "yeelight", "leviton_decora_smart_wifi", "homeworks", "elgato"),
    "music": ("sonos", "cast", "apple_tv", "samsungtv", "webostv", "roku", "androidtv_remote", "spotify", "music_assistant", "plex", "bose", "heos", "denonavr", "vizio", "braviatv"),
    "watch": ("ring", "reolink", "nest", "unifiprotect", "blink", "arlo", "tapo_control", "foscam", "doorbird", "amcrest", "onvif"),
    "comfort": ("ecobee", "nest", "honeywell", "lyric", "sensibo", "tado", "netatmo", "airthings", "dyson_local", "daikin", "mill", "switchbot_cloud"),
    "doors": ("august", "yale", "schlage", "switchbot", "nuki", "aladdin_connect", "ismartgate", "gogogate2", "somfy_mylink", "motion_blinds", "hunterdouglas_powerview"),
    "chores": ("roborock", "roomba", "ecovacs", "sharkiq", "home_connect", "lg_thinq", "smartthings", "miele", "husqvarna_automower", "litterrobot", "whirlpool", "rachio"),
    "all_in_one": ("matter", "homekit_controller", "smartthings", "tuya", "zha", "mqtt", "esphome", "homekit", "alexa_devices", "ikea_dirigera"),
    "energy": ("tesla_fleet", "teslemetry", "enphase_envoy", "solaredge", "powerwall", "opower", "emporia_vue", "wallbox", "easee", "volvo", "sense", "tesla_wall_connector"),
    "every_day": ("google", "todoist", "caldav", "google_drive", "google_sheets", "waze_travel_time", "google_travel_time", "bring", "mealie", "ipp", "steam_online", "strava", "withings", "oura"),
}
# Pieces of Home Assistant itself, and its makers' own test pieces: nothing a person connects.
NOT_SHOWN = frozenset({"helper", "system", "entity", "hardware"})
NOT_THINGS = frozenset({"demo", "kitchen_sink", "sunrise", "console"})
# Add-ons that volunteers make (extras.py), for what people ask for and Home Assistant doesn't come with. The rest are found by name.
EXTRAS = (
    "alexa_media", "wyzeapi", "tapo_control", "bambu_lab", "dreame_vacuum", "localthings", "mail_and_packages", "kia_uvo", "fordpass",
    "tesla_custom", "icloud3", "garmin_connect", "sonoff", "meross_lan", "anker_solix", "midea_ac_lan", "smartthinq_sensors", "xiaomi_home",
    "waste_collection_schedule",
)


async def listing(hass: HomeAssistant) -> dict[str, Any]:
    descriptions = await async_get_integration_descriptions(hass)
    keys = await connect.needing_keys(hass)
    have = {entry.domain for entry in hass.config_entries.async_entries() if entry.source != "ignore"}
    rows: dict[str, dict[str, Any]] = {}

    def add(domain: str, meta: dict[str, Any]) -> None:
        if "integrations" in meta:
            for inner, inner_meta in meta["integrations"].items():
                add(inner, inner_meta)
            return
        kind, by = meta.get("integration_type"), meta.get("supported_by")
        if kind in NOT_SHOWN or domain in NOT_THINGS or (kind == "virtual" and not by):
            return
        name = meta.get("name") or domain.replace("_", " ").title()
        if by:  # another brand's maker runs it (Fire TV, by Android TV): its own name and logo, their setup
            rows[domain] = {"domain": domain, "name": name, "how": "home", "with": by} | ({"have": True} if by in have else {})
            return
        if not meta.get("config_flow"):
            how = "hand"
        elif domain in keys:
            how = "key"
        else:
            how = "online" if str(meta.get("iot_class") or "").startswith("cloud") else "home"
        rows[domain] = {"domain": domain, "name": name, "how": how} | ({"have": True} if domain in have else {})

    for half in ("core", "custom"):
        for domain, meta in (descriptions.get(half) or {}).get("integration", {}).items():
            add(domain, meta)
    # --- the house's own music (music_spotify.py): there, Spotify is a sign-in and wants no key registered first ---
    from . import music_spotify  # noqa: PLC0415 (it reads the installer)

    gives = wording.CONNECT_GIVES | music_spotify.in_catalog(hass, rows)
    shelves = [
        # What takes one tap comes first; what needs a key from its maker goes to the end of its shelf.
        {"name": wording.SHELVES[key], "domains": sorted((d for d in domains if d in rows and rows[d]["how"] != "hand"), key=lambda d: rows[d]["how"] == "key")}
        for key, domains in SHELVES.items()
    ]
    more = [extra.row() for extra in await extras.listing(hass) if extra.domain not in rows]
    rows |= {row["domain"]: row for row in more}
    shelves.append({"name": wording.EXTRA_SHELF, "domains": [domain for domain in EXTRAS if "extra" in rows.get(domain, {})]})
    return {"found": _found(hass, rows), "shelves": [s for s in shelves if s["domains"]],
            "all": sorted(rows.values(), key=lambda r: r["name"].lower()), "how": wording.HOW, "leads": wording.HOW_LEAD, "look_again": wording.SETUP_LOOK_AGAIN, "gives": gives}


async def found(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The same for the chat (guide.py), which needs no shelves around it."""
    return _found(hass, {service.domain: {"name": service.name} for service in await connect.services(hass)})


def _found(hass: HomeAssistant, rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What Home Assistant already found in this house and nobody added yet."""
    out = []
    for flow in hass.config_entries.flow.async_progress():
        context = flow.get("context") or {}
        if context.get("source") in (SOURCE_USER, "reauth", "reconfigure", "import"):
            continue
        if music_setup.finds_own(hass, flow):  # the music this box came with: Console links it, and nobody is asked to
            continue
        name = rows.get(flow["handler"], {}).get("name") or flow["handler"].replace("_", " ").title()
        device = str((context.get("title_placeholders") or {}).get("name") or "")
        out.append({"domain": flow["handler"], "flow_id": flow["flow_id"], "name": name, "device": device if device.lower() != name.lower() else ""})
    return out
