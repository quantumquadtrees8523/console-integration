"""Console: the opinionated path on top of Home Assistant and Sunrise.

A conversation agent (local first, then the household's own cloud agent), a chat card, a panel, and
the link to Console's relay. Everything that talks to the internet lives here, never in Sunrise.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.auth import EVENT_USER_ADDED, EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.helpers.start import async_at_started
import probatio as vol  # for the block above async_setup_entry
from homeassistant.helpers import llm as ha_llm  # this folder has an llm.py of its own

from . import at_home, backups, dashboard, desktop, inference, music_app, relay_api, setup_api, theme, tools, voice, websocket_api, wording
from .const import DOMAIN, PANEL_URL, STATIC_URL
from . import screens  # screens in the chat (owner, 2026-12-30)
from . import adapters
from .adapters import Adapters
from .app import Apps
from .alerts import UsageAlerts
from .box import Box
from .browse import Browsers
from .nudges import Nudges
from .offers import Offers
from .extras import Extras
from .guard import AiGuard
from .guide import Guide
from .history import ChatHistory
from .installer import Installer
from .learned import Learned
from .others import OtherAgents
from .people import Logins
from .plain import Plain
from .state import ConsoleData
from .timings import Timings
from .voices import Voices
from .style import Style
from .house_history import HouseHistory
from .suggestions import Suggestions
from .today import Today
from .support import Support
from . import browse, phone, vault
from .search import Search
from .phone import Phones
from .vault import Vault

_LOGGER = logging.getLogger(__name__)
SERVED = f"{DOMAIN}_served"  # where the pages' files are served from, once they are
PLATFORMS = [Platform.CONVERSATION, Platform.SENSOR, Platform.SWITCH]
# What a page loads: the chat card, and the Home dashboard's cards in one file. Then the two pages in the sidebar.
RESOURCES = ("console-chat-card.js", "console.js")
PANEL_JS = "console-panel.js"
MUSIC_PANEL_JS = "console-music-panel.js"


def _served_from(www: Path) -> str:
    """The folder's address, with what is in it: it changes when any file does, so a phone never mixes a file it kept
    from an earlier version with a new one (it did, on 2026-12-23: the page stayed empty), and may keep each for good."""
    seen = hashlib.sha256()
    for path in sorted(www.rglob("*")):
        if path.is_file():
            seen.update(path.relative_to(www).as_posix().encode() + b"\0" + path.read_bytes())
    return f"{STATIC_URL}/{seen.hexdigest()[:12]}"


# --- Music on a box that was shipped with it (music_setup.py; owner, 2026-12-30) ---
# Console links Music Assistant by itself, and hands it a way to sign people in, only on a box whose starting
# configuration.yaml says the box was shipped with its music:
#
#     console:
#       music: shipped
#
# Nothing else turns that on: not a setting, not a screen, not whatever answers at the box's own address. With those
# lines Home Assistant also loads Console at every start, before the house is claimed, so that Music Assistant's
# first account is made while it still can be (it takes one only in its first 15 minutes). A bare `console:`, any
# other value, or no line at all means "not shipped": nothing is looked for and nothing is linked by itself. The
# schema takes anything under `console:`, so a slip in that file can't stop Console from starting.
CONFIG_SCHEMA = vol.Schema(
    {vol.Optional(DOMAIN): vol.Any(None, vol.Schema({vol.Optional("music"): vol.Any(None, str, bool)}, extra=vol.ALLOW_EXTRA))}, extra=vol.ALLOW_EXTRA
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    from . import music_setup  # noqa: PLC0415 (kept with its block)

    if music_setup.says_shipped(config.get(DOMAIN)):
        hass.data[music_setup.SHIPPED] = True
        music_setup.start(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = ConsoleData(hass)
    await data.async_load()
    data.learned = Learned(hass, data)
    data.others = OtherAgents(hass, data)
    data.support = Support(hass, data)
    data.guard = AiGuard(hass, data)
    data.suggestions = Suggestions(hass, data)
    data.today = Today(hass, data)
    data.style = Style(hass, data)
    data.alerts = UsageAlerts(hass, data)
    data.desktops = desktop.Desktops(hass, data.now)
    data.nudges = Nudges(hass, data)
    data.offers = Offers(hass, data)
    data.box = Box(hass)
    data.installer = Installer(hass, data)
    entry.async_on_unload(data.installer.start_listening())
    data.extras = Extras(hass, data)
    data.guide = Guide(hass, data)
    data.plain = Plain(hass, data)
    entry.async_on_unload(async_at_started(hass, data.extras.tidy))

    async def warm_up(hass: HomeAssistant) -> None:
        """Home Assistant reads its sentences the first time it's asked something, which took over a second on a box."""
        from homeassistant.components import conversation  # noqa: PLC0415 (this folder has a conversation.py of its own)

        try:
            await conversation.async_prepare_agent(hass, conversation.HOME_ASSISTANT_AGENT, hass.config.language)
        except Exception:  # noqa: BLE001 (then the first request is the slow one, as before)
            _LOGGER.debug("Console: couldn't warm up", exc_info=True)

    entry.async_on_unload(async_at_started(hass, warm_up))
    data.browsers = Browsers(hass, data)
    data.phones = Phones(hass, data)  # the house's own phone, for makers' apps (phone.py)
    # The house's keys and web search (vault.py, search.py): owner, 2026-12-30.
    data.vault = Vault(hass, data)
    await data.vault.async_load()
    data.search = Search(hass, data)
    # Adapters (adapters.py): how each integration fits Console, as data. Proved at start and whenever one is set up.
    data.adapters = Adapters(hass, data)
    await data.adapters.async_load()
    entry.async_on_unload(data.adapters.start())
    data.apps = Apps(hass, data.adapters)  # app.py: what the adapters' apps can do beyond the generic
    screens.connect_apps(hass, adapters.app_screen)  # an app's settings screen in the chat is its adapter's
    data.logins = Logins(hass)
    await data.logins.async_load()
    entry.async_on_unload(data.logins.listen())
    data.at_home = at_home.AtHome(hass)
    await data.at_home.async_load()
    data.timings = Timings(hass)
    await data.timings.async_load()
    data.history = ChatHistory(hass)
    await data.history.async_load()
    data.house_history = HouseHistory(hass, data.now)
    await data.house_history.async_load()
    data.voices = Voices(hass)
    await data.voices.async_load()
    hass.data[DOMAIN] = data

    if SERVED not in hass.data:
        www = Path(__file__).parent / "www"
        served = hass.data[SERVED] = await hass.async_add_executor_job(_served_from, www)
        await hass.http.async_register_static_paths(
            [StaticPathConfig(served, str(www), True), StaticPathConfig(STATIC_URL, str(www), False)]  # the second: pages open since before
        )
        # The card is loaded as a dashboard resource, the way other custom cards are: Home Assistant loads
        # those after its own start-up. Only where dashboards keep their resources in YAML (nothing to
        # register it in) is it added to the page's start-up list instead.
        for name in RESOURCES:
            if (await dashboard.ensure_resource(hass, f"{served}/{name}")).startswith("dashboards here"):
                frontend.add_extra_js_url(hass, f"{served}/{name}")
        for view in (
            relay_api.ConfigView,
            relay_api.AccessView,
            relay_api.StatusView,
            relay_api.MetricsView,
            relay_api.NotifyView,
            relay_api.SupportView,
            relay_api.TokenView,
            relay_api.AllowView,
            relay_api.PeopleView,
            relay_api.LinkTicketView,
            relay_api.DevicesView,
            relay_api.LinkView,
            relay_api.UpdateView,
            relay_api.OfferView,
            backups.CodeView,  # the recovery code never goes over the websocket (backups.py)
            *music_app.VIEWS,
            *at_home.VIEWS,  # the native apps' way in on the home's own network
            *voice.VIEWS,
            inference.OwnKeyView,  # the house's own OpenRouter key: a secret, so never over the websocket either
        ):
            hass.http.register_view(view())
        websocket_api.async_setup(hass)
        vault.async_setup(hass)
        browse.async_setup(hass)
        phone.async_setup(hass)
        desktop.async_setup(hass)
        setup_api.async_setup(hass)
        # Screens in the chat, and Console's own look on every page (owner, 2026-12-30), one block.
        screens.async_setup(hass)
        screens.connect_vault(hass, vault.put_from_screen)  # what's typed on the chat's secret screen goes to the house's keys
        frontend.add_extra_js_url(hass, f"{served}/console-shell.js")

    served = hass.data[SERVED]
    if PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {}):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL,
            webcomponent_name="console-panel",
            sidebar_title=wording.PANEL_TITLE,
            sidebar_icon="mdi:home-heart",
            module_url=f"{served}/{PANEL_JS}",
            require_admin=False,
            config={},
        )

    # Music's own page, for admins, wherever Home Assistant knows a Music Assistant. The one a box comes with is
    # linked by Console itself (music_setup.py, owner 2026-12-30), and its page appears with no restart. The sidebar
    # that lists it is hidden (www/console-shell.js), so the House screen has a button to it (music_app.home_button):
    # when the page comes or goes while the house is running, that screen is brought up to date.
    from . import music_setup  # noqa: PLC0415 (kept with its block)

    async def show_music() -> None:
        there, wanted = music_app.PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}), bool(music_app.ma_url(hass))
        if wanted and not there:
            await panel_custom.async_register_panel(
                hass,
                frontend_url_path=music_app.PANEL_URL,
                webcomponent_name="console-music-panel",
                sidebar_title=wording.MUSIC_PANEL_TITLE,
                sidebar_icon="mdi:music-box-multiple",
                module_url=f"{served}/{MUSIC_PANEL_JS}",
                require_admin=True,
                config={"title": wording.MUSIC_PANEL_TITLE, "words": wording.MUSIC_PANEL_WORDS},
            )
        elif there and not wanted:
            frontend.async_remove_panel(hass, music_app.PANEL_URL)
        if there != wanted and hass.state is CoreState.running and (data.data.get("dashboard") or {}).get("written"):
            try:
                await dashboard.ensure(hass, data)
            except Exception:  # noqa: BLE001 (a dashboard that can't be built mustn't stop music)
                _LOGGER.exception("Console: the Home dashboard couldn't be brought up to date")

    await show_music()
    music_setup.start(hass, entry, show_music)

    entry.async_on_unload(theme.async_setup(hass))
    entry.async_on_unload(ha_llm.async_register_api(hass, tools.ConsoleAPI(hass)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    data.learned.start()
    data.others.start()
    data.support.start()
    data.guard.start()
    data.house_history.start()
    data.suggestions.start()
    data.style.start()
    data.alerts.start()
    data.nudges.start()
    data.offers.start()
    data.box.start()

    async def build_dashboard(_event=None) -> None:
        """Once the house's things are all loaded: make the Home dashboard, or bring it up to date."""
        try:
            for name in RESOURCES:
                await dashboard.ensure_resource(hass, f"{served}/{name}")
            await dashboard.ensure(hass, data)
        except Exception:  # noqa: BLE001 (a dashboard that can't be built mustn't stop Console)
            _LOGGER.exception("Console: the Home dashboard couldn't be built")

    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, build_dashboard(), "console dashboard")
    else:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, build_dashboard))

    async def people_changed(_event) -> None:
        """Perhaps who may add things to the house, which is who sees that tab."""
        if hass.state is CoreState.running:
            await build_dashboard()

    async def person_gone(event) -> None:
        await data.voices.forget(event.data["user_id"])
        await data.house_history.forget(event.data["user_id"])
        await data.browsers.forget(event.data["user_id"])  # and the websites it was signed in to
        await data.phones.forget(event.data["user_id"])

    entry.async_on_unload(hass.bus.async_listen(EVENT_USER_REMOVED, person_gone))

    async def shutting_down(_event) -> None:
        await data.house_history.save()
        await data.browsers.close_all()
        await data.phones.close_all()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutting_down)
    for event in (EVENT_USER_ADDED, EVENT_USER_UPDATED, EVENT_USER_REMOVED):
        entry.async_on_unload(hass.bus.async_listen(event, people_changed))

    async def rebuild(call: ServiceCall) -> None:
        await dashboard.ensure(hass, data, force=bool(call.data.get("force", True)))

    hass.services.async_register(DOMAIN, "rebuild_dashboard", rebuild)

    async def suggest_routines(call: ServiceCall) -> None:
        """The house asks Console to look for routines now (suggestions.py): what it heard, or the whole house."""
        await data.suggestions.run(heard=bool(call.data.get("heard", True)))

    hass.services.async_register(DOMAIN, "suggest_routines", suggest_routines)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        data = hass.data[DOMAIN]
        data.learned.stop()
        data.others.stop()
        data.support.stop()
        data.guard.stop()
        await data.house_history.stop()
        data.suggestions.stop()
        data.style.stop()
        data.alerts.stop()
        data.nudges.stop()
        data.offers.stop()
        data.box.stop()
        await data.browsers.close_all()
        await data.phones.close_all()
        hass.services.async_remove(DOMAIN, "rebuild_dashboard")
        frontend.async_remove_panel(hass, PANEL_URL)
        if music_app.PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}):
            frontend.async_remove_panel(hass, music_app.PANEL_URL)
        await hass.data[DOMAIN].async_save_now()
    return unloaded
