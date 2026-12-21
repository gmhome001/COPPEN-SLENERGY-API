"""Buttons for SLENERGY_API."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import slenergy_api_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the SLENERGY_API authorization button."""
    async_add_entities([SlenergyApiAuthorizeButton(hass, entry)])


class SlenergyApiAuthorizeButton(ButtonEntity):
    """Start the OAuth authorization flow for the configured client."""

    _attr_has_entity_name = True
    _attr_translation_key = "authorize"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the button."""
        self._hass = hass
        self._entry = entry
        self._attr_device_info = slenergy_api_device_info(entry)
        self._attr_unique_id = f"{entry.entry_id}_authorize"

    async def async_press(self) -> None:
        """Start OAuth authorization."""
        self._entry.async_start_reauth(self._hass)
