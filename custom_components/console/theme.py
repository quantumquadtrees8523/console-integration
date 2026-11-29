"""Console's theme: the Hearth look for whatever Home Assistant draws around Console's cards.

Console's own cards carry their colours with them (www/console-hearth.js). This theme gives the same
paper, ink and ember to the page behind them, the chat card and any stock card beside them. The Home
dashboard's view names it, so nothing else in Home Assistant changes colour unless a person picks
"Console" as their theme. It has a day look and an evening look, and follows Home Assistant's light and
dark mode.

Home Assistant reads themes from configuration.yaml. A household never edits that file, so this one is
put into the list Home Assistant keeps in memory, and put back whenever that list is reloaded.
"""

from __future__ import annotations

from homeassistant.components.frontend import DATA_THEMES
from homeassistant.const import EVENT_THEMES_UPDATED
from homeassistant.core import Event, HomeAssistant, callback

NAME = "Console"

_FONT = '"Figtree", Roboto, Noto, sans-serif'


def _mode(c: dict[str, str]) -> dict[str, str]:
    return {
        "primary-color": c["ember"],
        "accent-color": c["ember"],
        "text-primary-color": c["ember_fg"],
        "primary-text-color": c["fg"],
        "secondary-text-color": c["muted_fg"],
        "disabled-text-color": c["off_text"],
        "primary-background-color": c["bg"],
        "secondary-background-color": c["muted"],
        "lovelace-background": c["bg"],
        "card-background-color": c["card"],
        "ha-card-background": c["card"],
        "ha-card-border-color": c["border"],
        "divider-color": c["border"],
        "outline-color": c["border"],
        "app-header-background-color": c["bg"],
        "app-header-text-color": c["fg"],
        "app-header-border-bottom": f"1px solid {c['border']}",
        "sidebar-background-color": c["sidebar"],
        "sidebar-text-color": c["fg"],
        "sidebar-icon-color": c["muted_fg"],
        "sidebar-selected-text-color": c["fg"],
        "sidebar-selected-icon-color": c["ember"],
        "error-color": c["danger"],
        "success-color": c["sage"],
        "warning-color": c["glow"],
        "info-color": c["dusk"],
        "state-icon-color": c["muted_fg"],
        "input-fill-color": c["muted"],
        "switch-checked-color": c["fg"],
    }


LIGHT = _mode(
    {"bg": "#f8f3e9", "fg": "#2b1f16", "card": "#fefbf5", "muted": "#efe8df", "muted_fg": "#74665b", "off_text": "#a89c90",
     "border": "#dfd6cb", "ember": "#d97230", "ember_fg": "#fffbf4", "sidebar": "#f3ece1", "danger": "#c13e2e",
     "sage": "#678b6d", "glow": "#d9962f", "dusk": "#4f6486"}
)  # fmt: skip
DARK = _mode(
    {"bg": "#1c1410", "fg": "#f0eae0", "card": "#271e19", "muted": "#2f2722", "muted_fg": "#a79d91", "off_text": "#756b62",
     "border": "#3c332e", "ember": "#e78a45", "ember_fg": "#1d140d", "sidebar": "#201914", "danger": "#e45e4d",
     "sage": "#7fab88", "glow": "#eeb154", "dusk": "#8fa6cb"}
)  # fmt: skip

THEME = {
    "ha-card-border-radius": "22px",
    "ha-font-family-body": _FONT,
    "primary-font-family": _FONT,
    "paper-font-common-base_-_font-family": _FONT,
    "modes": {"light": LIGHT, "dark": DARK},
}


@callback
def _put(hass: HomeAssistant) -> bool:
    themes = hass.data.get(DATA_THEMES)
    if themes is None or themes.get(NAME) == THEME:
        return False
    themes[NAME] = THEME
    return True


@callback
def async_setup(hass: HomeAssistant):
    """Add the theme, and keep it there. Returns what takes it away again."""

    @callback
    def keep(_event: Event) -> None:
        # Home Assistant just replaced its list (a reload of themes from YAML): ours goes back in. The
        # event is sent again only when that changed something, so this can't go round in circles.
        if _put(hass):
            hass.bus.async_fire(EVENT_THEMES_UPDATED)

    if _put(hass):
        hass.bus.async_fire(EVENT_THEMES_UPDATED)
    stop = hass.bus.async_listen(EVENT_THEMES_UPDATED, keep)

    @callback
    def remove() -> None:
        stop()
        themes = hass.data.get(DATA_THEMES)
        if themes is not None and themes.pop(NAME, None) is not None:
            hass.bus.async_fire(EVENT_THEMES_UPDATED)

    return remove
