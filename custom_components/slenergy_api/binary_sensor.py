"""Binary sensors for SLENERGY_API."""

from collections.abc import Mapping

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SlenergyApiCoordinator
from .entity import slenergy_api_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SLENERGY_API binary sensors."""
    coordinator: SlenergyApiCoordinator = entry.runtime_data
    async_add_entities(
        [
            SlenergyApiTokenStatusSensor(
                entry, coordinator, "refresh_token_valid"
            ),
            SlenergyApiTokenStatusSensor(
                entry, coordinator, "access_token_valid"
            ),
            SlenergyApiBatteryStatusSensor(
                entry,
                coordinator,
                "battery_charge_status",
                "chargingStatus",
            ),
            SlenergyApiBatteryStatusSensor(
                entry,
                coordinator,
                "battery_discharge_status",
                "dischargeStatus",
            ),
        ]
    )


class SlenergyApiTokenStatusSensor(
    CoordinatorEntity[SlenergyApiCoordinator], BinarySensorEntity
):
    """Show whether an OAuth token remains valid."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        entry: ConfigEntry,
        coordinator: SlenergyApiCoordinator,
        status_key: str,
    ) -> None:
        """Initialize a token status sensor."""
        super().__init__(coordinator)
        self._status_key = status_key
        self._attr_translation_key = status_key
        self._attr_device_info = slenergy_api_device_info(entry)
        self._attr_unique_id = f"{entry.entry_id}_{status_key}"

    @property
    def is_on(self) -> bool:
        """Return whether the requested token is valid."""
        return bool(
            self.coordinator.data
            and self.coordinator.data.get(self._status_key)
        )


class SlenergyApiBatteryStatusSensor(
    CoordinatorEntity[SlenergyApiCoordinator], BinarySensorEntity
):
    """Expose battery charging or discharging status."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    def __init__(
        self,
        entry: ConfigEntry,
        coordinator: SlenergyApiCoordinator,
        unique_id: str,
        response_key: str,
    ) -> None:
        """Initialize a battery status sensor."""
        super().__init__(coordinator)
        self._response_key = response_key
        self._attr_translation_key = unique_id
        self._attr_device_info = slenergy_api_device_info(entry)
        self._attr_unique_id = f"{entry.entry_id}_{unique_id}"

    @property
    def available(self) -> bool:
        """Return whether the API returned battery status."""
        if not super().available or not self.coordinator.data:
            return False
        response = self.coordinator.data.get("response")
        return (
            self.coordinator.data.get("tokens_valid") is True
            and isinstance(response, Mapping)
            and response.get("code") == 200
            and isinstance(response.get("result"), Mapping)
        )

    @property
    def is_on(self) -> bool:
        """Return whether the requested battery state is active."""
        response = (
            self.coordinator.data.get("response")
            if self.coordinator.data
            else None
        )
        if not isinstance(response, Mapping):
            return False
        result = response.get("result")
        if not isinstance(result, Mapping):
            return False
        battery = result.get("batteryDataVO")
        if not isinstance(battery, Mapping):
            return False
        try:
            return int(battery.get(self._response_key, 0)) == 1
        except (TypeError, ValueError):
            return False
