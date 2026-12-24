"""Console's own facts, read live, for an agent that is asked about Console (the `about` tool, and the
Console half of Sunrise's self-knowledge skill). Product facts that can't be read are written here once."""

from __future__ import annotations

from typing import Any

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant

from . import features, music, preferences, wording
from .const import DOMAIN, MODEL_NAMES, VERSION
from .credits import credits
from .state import next_reset


async def facts(hass: HomeAssistant) -> dict[str, Any]:
    data = hass.data[DOMAIN]
    sunrise = hass.data.get("integrations", {}).get("sunrise")
    plan = data.plan
    quick, strong, spare = (MODEL_NAMES[model] for model in (*preferences.models(data), preferences.spare(data)))
    return {
        "what_console_is": (
            "Console is the opinionated layer on Home Assistant and Sunrise: this chat's agent, the Home "
            "dashboard, Console settings in the sidebar (plan and usage, what the house knows about you, AI "
            "features, how the box is doing, general), and the "
            "link to Console's relay, which lets the household open the house away from home and connect Claude."
        ),
        "versions": {"console": VERSION, "sunrise": str(sunrise.version) if sunrise and sunrise.version else None, "home_assistant": HA_VERSION},
        "plan": {
            "name": plan.get("tier_name"),
            "credits_a_month": credits(data.cap_usd),
            "credits_used": credits(data.spend_usd),
            "percent_used": int(data.used * 100),
            "starts_again": next_reset(data.now()).date().isoformat(),
            "one_credit_is": "one US cent of AI use by Console's cloud agent",
            "next_plan": plan.get("next"),
            "to_change_plan": f"contact {plan.get('contact')}",
        },
        "cloud_agent": data.cloud_state(),
        "off_switches": {
            "AI in this house": {"on": data.switch("ai"), "off_means": "no AI agent can use this house's tools; plain commands still work"},
            "Cloud access": {"on": data.switch("cloud"), "off_means": "the house is off Console's relay: no access from outside, no Claude through the connector, no cloud agent; it can only be turned back on from inside the house"},
            "where": "Home dashboard tiles, or Console settings > General",
        },
        "ai_features": {
            "what": "each use of Console's cloud agent has its own switch, with what it tends to cost and what it used this month",
            "now": {wording.FEATURES[row.key]["name"]: "on" if data.feature(row.key) else "off" for row in features.FEATURES},
            "where": "Console settings > AI features, or an administrator asks this chat (settings tool); the chat's own switch is only on that page",
        },
        "whose_models": {"now": preferences.family(data), "choices": wording.SETTINGS["models"]["choices"], "to_change": "an administrator asks this chat"},
        "how_hard_it_thinks": {"now": preferences.level(data), "choices": wording.SETTINGS["thinking"]["choices"], "to_change": "an administrator asks this chat"},
        "chat_suggestions": (
            "The chat always shows three suggestions to tap, made on this box with no AI from what's on and how the "
            "house is used; a tap runs one at home. Tapped 3 times on 2 different days, one becomes a quick action "
            "under the chat. Seen 4 times and never tapped, it's put away for 30 days."
        ),
        "your_voice": (
            "Anyone here can teach Console their voice, and then talking to it on their account only works for them: other "
            "people and the television are left alone, checked on this box. Only the person can do it, for themselves: give "
            "them this link: [Teach Console my voice](/console#voice). It takes half a minute, and Forget my voice is in the "
            "same place. A speaker nobody is signed in to can't tell who is talking."
        ),
        "support_mode": {"on": data.support.on(), "until": data.data["support"].get("until")},
        "relay_site": data.data.get("site"),
        "this_box": await data.box.facts(),
        "how_a_request_is_answered": [
            "1. Home Assistant's own agent, at home: built-in sentences and sentences this house learned.",
            f"2. {quick} with thinking off, for a plain command.",
            f"3. {quick} with a little thinking, for everything else.",
            f"4. {strong}, when the first model fails or asks for help, or when the house asked for the most thinking.",
            f"5. {spare}, only when neither of those can be reached.",
        ],
        "music": {"music_assistant": music.entry_id(hass) is not None, "speakers": [p["name"] for p in music.players(hass)]},
        "this_chat_can": [
            "switch and set anything exposed to Assist, with a read-back",
            "answer questions about the house",
            "search and play music, playlists and radio on a room's speaker; queue, move, pause, skip, volume",
            "make and change routines, rename things and rooms, add devices Home Assistant found",
            "make, change and remove dashboards, including maps, graphs and conditional cards (undoable)",
            "diagnose unreachable devices and the network, and undo its own changes",
            "run Sunrise's skills (list_skills), including welcome for first-time setup",
            "change itself when an administrator asks: how hard it thinks, quiet hours, its optional AI features (settings)",
            "keep house rules: what an administrator says only administrators may do here is refused to everyone else (house_rules)",
            "make routines for anyone signed in, from the things they can switch by asking; only an administrator can make any other",
            "start connecting a service or a phone: it gives a sign-in button and sends it to the person's own phone (connect)",
        ],
        "this_chat_cannot": [
            "use a web browser, open the router's pages, or sign in for anyone: the person signs in on the maker's page",
            "run commands on the box or install software",
            "see or handle passwords, keys or tokens",
            "turn the off switches, its own switch or support mode on or off",
        ],
        "when_it_cannot": "call console_handoff: the person gets steps and a block to paste into Claude Code",
        "what_is_kept": (
            "Chats are kept on this box only, per signed-in person, as threads with the steps behind each reply, "
            "and are deletable in the chat card's list and in Console settings under What the house knows about "
            "you. A saved voice is 512 numbers on this box, never the sound. Monthly totals (counts by kind and route, and "
            "credits used) go to Console's relay, and so do counts of what kind of thing each request was, as "
            "labels from a fixed list such as lights.on_off, which the relay adds to one total for all houses "
            "and does not keep for this house; no message, device name or room does. Usage details (how often each "
            "feature, tool, skill and screen is used each day, whether it worked and how many people asked, never who, from fixed lists, with a short "
            "summary in words) also go to the relay, which keeps those for this house; Console settings > What the "
            "house knows about you shows exactly what is sent and has the switch to stop it."
        ),
    }
