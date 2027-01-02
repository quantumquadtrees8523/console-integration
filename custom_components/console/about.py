"""Console's own facts, read live, for an agent that is asked about Console (the `about` tool, and the
Console half of Sunrise's self-knowledge skill). Product facts that can't be read are written here once."""

from __future__ import annotations

from typing import Any

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant

from . import features, harness, music, preferences, wording
from .const import DOMAIN, MODEL_NAMES, VERSION
from .credits import credits
from .state import next_reset


async def facts(hass: HomeAssistant, user_id: str | None = None) -> dict[str, Any]:
    data = hass.data[DOMAIN]
    no_browser = await data.browsers.why_not(user_id)
    no_phone = await data.phones.why_not(user_id)
    no_search = await data.search.why_not(user_id)
    user = await hass.auth.async_get_user(user_id) if user_id else None
    sunrise = hass.data.get("integrations", {}).get("sunrise")
    plan = data.plan
    quick, strong, spare = (MODEL_NAMES[model] for model in (*preferences.models(data), preferences.spare(data)))
    return {
        "what_console_is": (
            "Console is the opinionated layer on Home Assistant and Sunrise: this chat's agent, the Home "
            "dashboard, Console settings in the sidebar (your profile, plan and usage, what the house knows about you, AI "
            "features, how the box is doing, general), and the "
            "link to Console's relay, which lets the household open the house away from home."
        ),
        "versions": {"console": VERSION, "sunrise": str(sunrise.version) if sunrise and sunrise.version else None, "home_assistant": HA_VERSION},
        "plan": {
            "name": plan.get("tier_name"),
            "has_ai": data.plan_has_ai,
            "runs_on_the_houses_own_openrouter_key": data.own_key() is not None,
            "credits_a_month": credits(data.cap_usd),
            "credits_used": credits(data.shown_usd),
            "percent_used": int(data.used * 100),
            "starts_again": next_reset(data.now()).date().isoformat(),
            "one_credit_is": "one US cent of AI use by Console's cloud agent",
            "next_plan": plan.get("next"),
            "to_change_plan": f"contact {plan.get('contact')}",
        },
        "cloud_agent": data.cloud_state(),
        "off_switches": {
            "AI in this house": {"on": data.switch("ai"), "off_means": "no AI agent can use this house's tools; plain commands still work"},
            "Cloud access": {"on": data.switch("cloud"), "off_means": "the house is off Console's relay: no access from outside, no other agent through the connector, no cloud agent; it can only be turned back on from inside the house"},
            "where": "Home dashboard tiles, or Console settings > General",
            **({"turned_off_by_the_operator": wording.OPERATOR_OFF} if data.turned_off else {}),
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
        "your_profile": (
            "Each person has a page of their own, the first tab of Console settings: [Your profile](/console#profile). It has who "
            "they are in this home (owner, admin, member or guest), what they're signed in on with a Sign out for each, their "
            "voice, their chats and website sign-ins, their password, and the language, clock and light or dark they see. Nobody "
            "sees anybody else's. An admin signs out other people under People on Console's site."
        ),
        "support_mode": {"on": data.support.on(), "until": data.data["support"].get("until")},
        "relay_site": data.data.get("site"),
        "this_box": await data.box.facts(),
        # adapters.py: how each app fits Console, and what its record says needn't be in the history (Console can't change that).
        "how_apps_fit": data.adapters.about(),
        "how_a_request_is_answered": [
            "1. Home Assistant's own agent, at home: built-in sentences and sentences this house learned.",
            f"2. {quick} with thinking off, for a plain command.",
            f"3. {quick} with a little thinking, for everything else.",
            f"4. {strong}, when the first model fails or asks for help, or when the house asked for the most thinking.",
            f"5. {spare}, only when neither of those can be reached.",
        ],
        **({"where_the_agent_runs": harness.passes(data)} if harness.passes(data) else {}),  # only in a house set to the cloud
        "music": {"music_assistant": music.entry_id(hass) is not None, "speakers": [p["name"] for p in music.players(hass)]},
        "this_chat_can": [
            "switch and set anything exposed to Assist, with a read-back",
            "answer questions about the house",
            "search and play music, playlists and radio on a room's speaker; queue, move, pause, skip, volume",
            "make and change routines, rename things and rooms, add devices Home Assistant found",
            "make, change and remove dashboards, including maps, graphs and conditional cards (undoable)",
            "diagnose unreachable devices and the network, and undo its own changes",
            "answer how any device or app here is used and what it can do, from the house's own records (look about=device, about=app)",
            "follow Sunrise's guides (guide), including set-up for a new house",
            "change itself when an administrator asks: how hard it thinks, quiet hours, its optional AI features (settings)",
            "keep house rules: what an administrator says only administrators may do here is refused to everyone else (change rule.add)",
            "make routines for anyone signed in, from the things they can switch by asking; only an administrator can make any other",
            *(["use a website for an administrator, in this chat: fill in forms, do something in an account. It signs in with a login the house keeps for that website, and can make a key in an account the house has and keep it. How much it does without asking is the acting setting, and it always asks before money, a new account, agreeing to terms, locks, garage doors, alarms and heat. They can watch the browser in the bar at the side, stop it and take it over (hand_off)"] if not no_browser else []),
            *(["use a maker's app for an administrator, in this chat, on a phone of the house's own: get it from the store, sign in and do something in it. They see the phone in the bar at the side and can stop it or take it over. A first sign-in is theirs to do, and the password they type goes to the house's keys, unread. It always asks before money, a new account, terms, locks, garage doors, alarms and heat (hand_off to=app)"] if not no_phone else []),
            *(["search the web for anything the house itself can't answer, and say which website a fact is from (search)"] if not no_search else []),
            *(["keep the house's keys, passwords and notes, sealed on this box, and use them for an administrator: to connect a service, or to sign in to a website. It uses one without ever seeing it or saying it. Administrators see, add and change them in Console settings, under Keys (look about=keys)"] if user and user.is_admin else []),
            "connect a service or a phone, doing every step it can itself: what only the person can give (a sign-in on the maker's page, a key the house doesn't hold yet) is asked for with a button, never in words (change service.connect)",
        ],
        "who_it_is_for": (
            "Someone who is not technical and never needs to be. Console does a step itself whenever it can, and never "
            "tells anyone to look something up, open a settings page, find an address or copy a key."
        ),
        "this_chat_cannot": [
            "open the router's pages",
            "type a code that was sent to someone's phone or email, a card number, or a password the house doesn't keep: the person types those themselves",
            *([f"use a website: {no_browser}"] if no_browser else []),
            *([f"use a maker's app: {no_phone}"] if no_phone and data.data.get("phone") else []),
            *([f"search the web: {no_search}"] if no_search else []),
            "run commands on the box or install software",
            "read a password, key or token, or say one out loud: the box puts it where it goes, and only an administrator sees one, in Console settings",
            "turn the off switches, its own switch or support mode on or off",
        ],
        "when_it_cannot": "use ask with kind=cant: the person is told plainly, with the nearest thing they can do",
        "what_is_kept": (
            "Chats are kept on this box only, per signed-in person, as threads with the steps behind each reply, "
            "and are deletable in the chat card's list and on the person's own page, Your profile, in Console "
            "settings. A saved voice is 512 numbers on this box, never the sound. Monthly totals (counts by kind and route, and "
            "credits used) go to Console's relay, and so do counts of what kind of thing each request was, as "
            "labels from a fixed list such as lights.on_off, which the relay adds to one total for all houses "
            "and does not keep for this house; no message, device name or room does. Usage details (how often each "
            "feature, tool, skill and screen is used each day, whether it worked, how many people asked and how much of each every one of them used, under a number and never a name, from fixed lists, with a short "
            "summary in words) also go to the relay, which keeps those for this house; Console settings > What the "
            "house knows about you shows exactly what is sent and has the switch to stop it. When Console uses a website for "
            "someone, the browser is rented from Browser Use (https://browser-use.com), which handles the pages it opens and "
            "keeps that person's website sign-ins until they erase them there in Console settings or by asking; Console's relay is told only that "
            "a browser was opened and for how long. The house's keys and passwords are sealed on this box; Console's site holds a "
            "sealed copy that only the household's recovery phrase opens. A web search sends the question, and nothing about who "
            "asked or which house, to Exa (https://exa.ai) through Console's site, which keeps neither the question nor the answer."
            + (f" {wording.HARNESS_SHARED}" if harness.shares(data) else "")
        ),
    }
