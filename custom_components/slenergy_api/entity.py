"""Shared device information for SLENERGY_API entities."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN


def slenergy_api_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return shared device information for the SLENERGY_API account."""
    return DeviceInfo(
        entry_type=DeviceEntryType.SERVICE,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer="SLENERGY",
        name="SLENERGY_API",
    )
