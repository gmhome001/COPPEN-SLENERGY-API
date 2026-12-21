"""Sensors for SLENERGY_API."""

from collections.abc import Mapping
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SlenergyApiCoordinator
from .entity import slenergy_api_device_info


SENSOR_SPECS = (
    SensorEntityDescription(
        key="response_code",
        translation_key="response_code",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="response_timestamp",
        translation_key="response_timestamp",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="pv_power_1",
        translation_key="pv_power_1",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pv_power_2",
        translation_key="pv_power_2",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pv_power",
        translation_key="pv_power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="home_load_power",
        translation_key="home_load_power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pv_total_power_gen",
        translation_key="pv_total_power_gen",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key="battery_power",
        translation_key="battery_power",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="battery_health",
        translation_key="battery_health",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="battery_cycles",
        translation_key="battery_cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key="battery_charging_power",
        translation_key="battery_charging_power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="battery_discharging_power",
        translation_key="battery_discharging_power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="radiator_temperature",
        translation_key="radiator_temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="internal_environmental_temperature",
        translation_key="internal_environmental_temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)

SENSOR_PATHS: dict[str, tuple[tuple[str | int, ...], str]] = {
    "response_code": (("code",), "raw"),
    "response_timestamp": (("timestamp",), "raw"),
    "pv_power_1": (
        ("result", "inverterVo", "pvInformation", 0, "power"),
        "float",
    ),
    "pv_power_2": (
        ("result", "inverterVo", "pvInformation", 1, "power"),
        "float",
    ),
    "pv_power": (("result", "inverterVo", "pvPower"), "float"),
    "home_load_power": (("result", "inverterVo", "homeLoadPower"), "float"),
    "pv_total_power_gen": (
        ("result", "inverterVo", "todayPowerGeneration"),
        "float",
    ),
    "battery_power": (("result", "batteryDataVO", "soc"), "float"),
    "battery_health": (("result", "batteryDataVO", "soh"), "float"),
    "battery_cycles": (
        ("result", "batteryDataVO", "accumulatedNumberOfCycles"),
        "int",
    ),
    "battery_charging_power": (
        ("result", "batteryDataVO", "batteryChargingPower"),
        "float",
    ),
    "battery_discharging_power": (
        ("result", "batteryDataVO", "batteryDischargePower"),
        "float",
    ),
    "radiator_temperature": (
        (
            "result",
            "inverterVo",
            "temperatureInformation",
            "radiatorTemperature",
        ),
        "float",
    ),
    "internal_environmental_temperature": (
        (
            "result",
            "inverterVo",
            "temperatureInformation",
            "environmentTemperature",
        ),
        "float",
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the SLENERGY_API sensors."""
    coordinator: SlenergyApiCoordinator = entry.runtime_data
    async_add_entities(
        SlenergyApiSensor(entry, coordinator, spec) for spec in SENSOR_SPECS
    )


class SlenergyApiSensor(CoordinatorEntity[SlenergyApiCoordinator], SensorEntity):
    """Expose a value from the SLENERGY_API device status response."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: ConfigEntry,
        coordinator: SlenergyApiCoordinator,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the API sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_device_info = slenergy_api_device_info(entry)
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def available(self) -> bool:
        """Return whether the API response contains the required data."""
        if not super().available or not self.coordinator.data:
            return False
        if self.entity_description.key in {"response_code", "response_timestamp"}:
            return True
        response = self.coordinator.data.get("response")
        if not isinstance(response, Mapping):
            return False
        return (
            self.coordinator.data.get("tokens_valid") is True
            and response.get("code") == 200
            and isinstance(response.get("result"), Mapping)
        )

    @property
    def native_value(self) -> str | int | float | None:
        """Return the value extracted from the API response."""
        response = (
            self.coordinator.data.get("response")
            if self.coordinator.data
            else None
        )
        if not isinstance(response, Mapping):
            return None
        path, value_type = SENSOR_PATHS[self.entity_description.key]
        value: Any = response
        for part in path:
            if isinstance(part, int) and isinstance(value, list):
                value = value[part] if len(value) > part else None
            elif isinstance(part, str) and isinstance(value, Mapping):
                value = value.get(part)
            else:
                value = None
            if value is None:
                break

        if value_type == "raw":
            if isinstance(value, (str, int, float)):
                return value
            return None
        if value_type == "int":
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
