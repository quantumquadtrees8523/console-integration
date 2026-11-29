"""The two off switches as Home Assistant switches, so they can sit on a dashboard or in an automation.

- switch.console_cloud_access: cloud access. Off: the house is off Console's relay. The hub drops its
  tunnel and doesn't dial again, so nothing reaches the house from outside (no opening it away from home,
  no Claude through the connector, no operator), and Console sends nothing out: its cloud agent is off,
  no key is renewed, no usage is reported. It can only be turned back on from inside the house.
- switch.console_ai: AI in this house. Off: no AI agent (Console's, Claude, any other) can use the
  house's tools. Only Home Assistant's own sentence matching answers.

- switch.console_updates: updates from Console's site. On: Console's operator can install the latest release of
  each integration HACS manages here, then restart Home Assistant (updates.py). Off: only someone at the house can.

- switch.console_usage_details: usage details (metrics.py). On: this box counts what is used by day, from
  fixed lists, and Console's relay reads those counts. Off: nothing is counted or sent, and the relay deletes
  what it has for this house.

Neither of the first two is a firewall: other things on the box that use the internet by themselves (Home Assistant
Cloud, a music service, HACS) are not affected by them.

All four are the household's, so only a Home Assistant administrator changes them (CON-54): a signed-in person who
isn't one is refused by every path (a tap, Assist, the chat, a script they run), and so is a request through
Console's agent with nobody signed in (a voice speaker). They are settings, not things in the house: not offered
to Assist or voice, and not on the Home dashboard. An administrator's own automations may still use them.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import wording
from .const import DOMAIN
from .state import ConsoleData

OLD_CLOUD_SWITCH = "switch.console_cloud_agent"
SWITCHES = ("switch.console_cloud_access", "switch.console_ai", "switch.console_updates", "switch.console_usage_details")


class AdminOnly(HomeAssistantError):
    """A household-wide switch, changed by someone who isn't a Home Assistant administrator."""


async def may_change(hass: HomeAssistant, data: ConsoleData, context: Context | None) -> bool:
    """Whether whoever is asking may change one of the household's switches: a signed-in administrator, or
    the house itself (an administrator's automation). Not a signed-in person who isn't an administrator, and
    not a request through Console's agent with nobody signed in (a voice speaker)."""
    user_id = context.user_id if context else None
    if user_id:
        user = await hass.auth.async_get_user(user_id)
        return bool(user and user.is_admin)
    return context is None or context.id not in data.asking


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data: ConsoleData = hass.data[DOMAIN]
    registry = er.async_get(hass)
    if registry.async_get(OLD_CLOUD_SWITCH):  # 0.3 to 0.5 called it the cloud agent switch
        registry.async_remove(OLD_CLOUD_SWITCH)
    if not data.data.get("switches_unexposed"):  # up to 0.16 Home Assistant offered them to Assist: take them back, once
        for entity_id in SWITCHES:
            async_expose_entity(hass, "conversation", entity_id, False)
        data.data["switches_unexposed"] = True
        data.changed()
    async_add_entities(
        [
            KillSwitch(data, entry, "cloud", "switch.console_cloud_access", "Cloud access", "mdi:cloud-outline"),
            KillSwitch(data, entry, "ai", "switch.console_ai", "AI in this house", "mdi:robot-outline"),
            KillSwitch(data, entry, "updates", "switch.console_updates", "Updates from Console's site", "mdi:update"),
            KillSwitch(data, entry, "metrics", "switch.console_usage_details", "Usage details sent to Console", "mdi:chart-box-outline"),
        ]
    )


class KillSwitch(SwitchEntity):
    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG  # a setting: never offered to Assist by default

    def __init__(self, data: ConsoleData, entry: ConfigEntry, key: str, entity_id: str, name: str, icon: str) -> None:
        self.data = data
        self.key = key
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_switch_{'cloud_access' if key == 'cloud' else key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.data.listen(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self.data.switch(self.key)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._allowed()
        self.data.set_switch(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._allowed()
        self.data.set_switch(self.key, False)

    async def _allowed(self) -> None:
        if not await may_change(self.hass, self.data, self._context):
            raise AdminOnly(wording.SWITCH_ADMIN_ONLY)
