"""Console: the opinionated path on top of Home Assistant and Sunrise.

A conversation agent (local first, then the household's own cloud agent), a chat card, a panel, and
the link to Console's relay. Everything that talks to the internet lives here, never in Sunrise.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.helpers import llm

from . import backups, dashboard, music_app, relay_api, reports, tools, websocket_api, wording
from .const import DOMAIN, PANEL_URL, STATIC_URL, VERSION
from .alerts import UsageAlerts
from .guard import AiGuard
from .history import ChatHistory
from .learned import Learned
from .others import OtherAgents
from .state import ConsoleData
from .style import Style
from .suggestions import Suggestions
from .support import Support

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CONVERSATION, Platform.SENSOR, Platform.SWITCH]
CARD_URL = f"{STATIC_URL}/console-chat-card.js?v={VERSION}"
PANEL_JS = f"{STATIC_URL}/console-panel.js?v={VERSION}"
MUSIC_PANEL_JS = f"{STATIC_URL}/console-music-panel.js?v={VERSION}"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = ConsoleData(hass)
    await data.async_load()
    data.learned = Learned(hass, data)
    data.others = OtherAgents(hass, data)
    data.support = Support(hass, data)
    data.guard = AiGuard(hass, data)
    data.suggestions = Suggestions(hass, data)
    data.style = Style(hass, data)
    data.alerts = UsageAlerts(hass, data)
    data.history = ChatHistory(hass)
    await data.history.async_load()
    data.errors = reports.RecentErrors()  # Console's own recent errors, in memory, for the bug button
    logging.getLogger(__package__).addHandler(data.errors)
    entry.async_on_unload(lambda: logging.getLogger(__package__).removeHandler(data.errors))
    hass.data[DOMAIN] = data

    if not hass.data.get(f"{DOMAIN}_served"):
        hass.data[f"{DOMAIN}_served"] = True
        www = Path(__file__).parent / "www"
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(www), False)])
        # The card is loaded as a dashboard resource, the way other custom cards are: Home Assistant loads
        # those after its own start-up. Only where dashboards keep their resources in YAML (nothing to
        # register it in) is it added to the page's start-up list instead.
        if (await dashboard.ensure_resource(hass, CARD_URL)).startswith("dashboards here"):
            frontend.add_extra_js_url(hass, CARD_URL)
        for view in (
            relay_api.ConfigView,
            relay_api.StatusView,
            relay_api.MetricsView,
            relay_api.NotifyView,
            relay_api.SupportView,
            relay_api.TokenView,
            relay_api.UpdateView,
            *music_app.VIEWS,
        ):
            hass.http.register_view(view())
        websocket_api.async_setup(hass)

    if PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {}):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL,
            webcomponent_name="console-panel",
            sidebar_title=wording.PANEL_TITLE,
            sidebar_icon="mdi:home-heart",
            module_url=PANEL_JS,
            require_admin=False,
            config={},
        )

    # Music Assistant's own app in the sidebar, for admins, wherever Home Assistant knows a Music Assistant.
    if music_app.ma_url(hass) and music_app.PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {}):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=music_app.PANEL_URL,
            webcomponent_name="console-music-panel",
            sidebar_title=wording.MUSIC_PANEL_TITLE,
            sidebar_icon="mdi:music-box-multiple",
            module_url=MUSIC_PANEL_JS,
            require_admin=True,
            config={"title": wording.MUSIC_PANEL_TITLE, "words": wording.MUSIC_PANEL_WORDS},
        )

    entry.async_on_unload(llm.async_register_api(hass, tools.ConsoleAPI(hass)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    data.learned.start()
    data.others.start()
    data.support.start()
    data.guard.start()
    data.suggestions.start()
    data.style.start()
    data.alerts.start()

    async def backups_by_default(_event=None) -> None:
        """Once Home Assistant's backups are loaded: turn them on, once, for a house that hasn't (CON-63)."""
        try:
            await backups.on_by_default(hass, data)
        except Exception:  # noqa: BLE001 (backups that can't be turned on mustn't stop Console)
            _LOGGER.exception("Console: backups couldn't be turned on")

    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, backups_by_default(), "console backups")
    else:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, backups_by_default))

    async def build_dashboard(_event=None) -> None:
        """Once the house's things are all loaded: make the Home dashboard, or bring it up to date."""
        try:
            await dashboard.ensure_resource(hass, CARD_URL)
            await dashboard.ensure(hass, data)
        except Exception:  # noqa: BLE001 (a dashboard that can't be built mustn't stop Console)
            _LOGGER.exception("Console: the Home dashboard couldn't be built")

    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, build_dashboard(), "console dashboard")
    else:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, build_dashboard))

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
        data.suggestions.stop()
        data.style.stop()
        data.alerts.stop()
        hass.services.async_remove(DOMAIN, "rebuild_dashboard")
        frontend.async_remove_panel(hass, PANEL_URL)
        if music_app.PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}):
            frontend.async_remove_panel(hass, music_app.PANEL_URL)
        await hass.data[DOMAIN].async_save_now()
    return unloaded
