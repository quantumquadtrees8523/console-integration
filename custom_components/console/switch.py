"""The two off switches as Home Assistant switches, so they can sit on a dashboard or in an automation.

- switch.console_cloud_access: cloud access. Off: the house is off Console's relay. The hub drops its
  tunnel and doesn't dial again, so nothing reaches the house from outside (no opening it away from home,
  no Claude through the connector, no operator), and Console sends nothing out: its cloud agent is off,
  no key is renewed, no usage is reported. It can only be turned back on from inside the house.
- switch.console_ai: AI in this house. Off: no AI agent (Console's, Claude, any other) can use the
  house's tools. Only Home Assistant's own sentence matching answers.

- switch.console_updates: updates from Console's site. On: the people who manage the house are asked about
  each update Console's operator has for it, and one of them has to say yes (offers.py). Off: the house isn't asked.

- switch.console_usage_details: usage details (metrics.py). On: this box counts what is used by day, from
  fixed lists, and Console's relay reads those counts. Off: nothing is counted or sent, and the relay deletes
  what it has for this house.

- switch.console_share_requests: sharing how requests go (harness.py). Only in a house whose agent runs at
  Console's relay. On: each request somebody makes leaves a scrubbed trace with Console's makers. Off: none does.

Neither of the first two is a firewall: other things on the box that use the internet by themselves (Home Assistant
Cloud, a music service, HACS) are not affected by them.

Above the first two stands a switch that isn't the household's: Console's operator can turn the agent and cloud access
off for a house (state.operator_says). Both then read off and can't be changed here, and what the household had chosen
comes back when the operator turns it on again. A hub before 0.21.0 takes `off` in switch.console_cloud_access as the
household's word and hangs up, and nobody could then turn it on again from outside; so with such a hub that one reads
unavailable, which every hub takes as on. Console's own screens say off either way.

Only someone who manages the house changes one (a security review, 2027-01-01). Home Assistant lets every account
switch any switch, and these are offered to Assist like any other, so before this a member, a guest, or an agent
asked by one, could turn back on what an administrator had turned off: the relay, AI, updates from Console's site.
Console settings only ever showed them to administrators. A request with no person on it (an automation, a
speaker in the house) is still taken, as before.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from . import harness, wording
from .const import DOMAIN
from .state import OPERATORS, ConsoleData

OLD_CLOUD_SWITCH = "switch.console_cloud_agent"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data: ConsoleData = hass.data[DOMAIN]
    registry = er.async_get(hass)
    if registry.async_get(OLD_CLOUD_SWITCH):  # 0.3 to 0.5 called it the cloud agent switch
        registry.async_remove(OLD_CLOUD_SWITCH)
    async_add_entities(
        [
            KillSwitch(data, entry, "cloud", "switch.console_cloud_access", "Cloud access", "mdi:cloud-outline"),
            KillSwitch(data, entry, "ai", "switch.console_ai", "AI in this house", "mdi:robot-outline"),
            KillSwitch(data, entry, "updates", "switch.console_updates", "Updates from Console's site", "mdi:update"),
            KillSwitch(data, entry, "metrics", "switch.console_usage_details", "Usage details sent to Console", "mdi:chart-box-outline"),
            ShareSwitch(data, entry, harness.TRACES, "switch.console_share_requests", wording.TRACES["title"], "mdi:share-variant-outline"),
        ]
    )


class KillSwitch(SwitchEntity):
    _attr_has_entity_name = False
    _attr_should_poll = False

    def __init__(self, data: ConsoleData, entry: ConfigEntry, key: str, entity_id: str, name: str, icon: str) -> None:
        self.data = data
        self.key = key
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_switch_{'cloud_access' if key == 'cloud' else key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.data.listen(self._changed))
        if self.key == "cloud":  # a hub that stopped asking doesn't say so
            self.async_on_remove(async_track_time_interval(self.hass, self._look, timedelta(minutes=1)))

    @callback
    def _look(self, _now: Any) -> None:
        if self.data.turned_off:
            self._changed()

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self.data.switch(self.key)

    @property
    def available(self) -> bool:
        return not (self.key == "cloud" and self.data.turned_off) or self.data.hub_knows()

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return {"note": wording.OPERATOR_SWITCH} if self.data.turned_off and self.key in OPERATORS else None

    async def _theirs_to_change(self) -> None:
        """Raises unless whoever asked manages the house, or nobody did (an automation)."""
        context = self._context
        if context is None or context.user_id is None:
            return
        user = await self.hass.auth.async_get_user(context.user_id)
        if not (user and user.is_active and user.is_admin):
            raise Unauthorized(context=context, entity_id=self.entity_id)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._theirs_to_change()
        self.data.set_switch(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._theirs_to_change()
        self.data.set_switch(self.key, False)


class ShareSwitch(KillSwitch):
    """Sharing how requests go: there only while it does something."""

    @property
    def available(self) -> bool:
        return harness.can_share(self.data)
