"""SLENERGY_API integration."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .config_flow import SlenergyApiImplementation
from .const import (
    AUTHORIZE_URL,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_REDIRECT_URI,
    DOMAIN,
    TOKEN_URL,
)
from .coordinator import SlenergyApiCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]
_ACCESS_TOKEN_SENSOR_UNIQUE_ID_SUFFIX = "_access_token"
_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the OAuth2 integration and its API coordinator."""
    registry = er.async_get(hass)
    access_token_entity_id = registry.async_get_entity_id(
        Platform.SENSOR.value,
        DOMAIN,
        f"{entry.entry_id}{_ACCESS_TOKEN_SENSOR_UNIQUE_ID_SUFFIX}",
    )
    if access_token_entity_id is not None:
        registry.async_remove(access_token_entity_id)

    implementation = SlenergyApiImplementation(
        hass,
        DOMAIN,
        entry.data[CONF_CLIENT_ID],
        entry.data[CONF_CLIENT_SECRET],
        AUTHORIZE_URL,
        TOKEN_URL,
        entry.data.get(CONF_REDIRECT_URI, ""),
    )
    coordinator = SlenergyApiCoordinator(hass, entry, implementation)
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload integration platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration after options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Upgrade older config entries without assuming installation-specific IDs."""
    if entry.version in (1, 2):
        hass.config_entries.async_update_entry(
            entry,
            version=3,
        )
        return True

    if entry.version == 3:
        return True

    _LOGGER.error(
        "Cannot migrate SLENERGY_API config entry from unsupported version %s",
        entry.version,
    )
    return False
