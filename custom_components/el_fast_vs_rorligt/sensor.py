from __future__ import annotations

from dataclasses import dataclass
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ElDiffCoordinator


@dataclass(frozen=True, kw_only=True)
class DiffSensorDescription(SensorEntityDescription):
    period_key: str


@dataclass(frozen=True, kw_only=True)
class CostSensorDescription(SensorEntityDescription):
    data_key: str


DIFF_SENSOR_DESCRIPTIONS: tuple[DiffSensorDescription, ...] = (
    DiffSensorDescription(
        key="diff_hour",
        period_key="hour",
        name="Diff fast vs rörligt (Timme)",
        icon="mdi:clock-outline",
    ),
    DiffSensorDescription(
        key="diff_day",
        period_key="day",
        name="Diff fast vs rörligt (Dag)",
        icon="mdi:calendar-today",
    ),
    DiffSensorDescription(
        key="diff_week",
        period_key="week",
        name="Diff fast vs rörligt (Vecka)",
        icon="mdi:calendar-week",
    ),
    DiffSensorDescription(
        key="diff_month",
        period_key="month",
        name="Diff fast vs rörligt (Månad)",
        icon="mdi:calendar-month",
    ),
    DiffSensorDescription(
        key="diff_year",
        period_key="year",
        name="Diff fast vs rörligt (År)",
        icon="mdi:calendar",
    ),
)

COST_SENSOR_DESCRIPTIONS: tuple[CostSensorDescription, ...] = (
    CostSensorDescription(
        key="spot_cost_day",
        data_key="spot_cost_day",
        name="Rörlig kostnad (Dag)",
        icon="mdi:chart-line",
    ),
    CostSensorDescription(
        key="fixed_cost_day",
        data_key="fixed_cost_day",
        name="Fast kostnad (Dag)",
        icon="mdi:lock-outline",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: ElDiffCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        ElDiffPeriodSensor(coordinator, entry, desc)
        for desc in DIFF_SENSOR_DESCRIPTIONS
    ]
    entities.extend(
        ElDailyCostSensor(coordinator, entry, desc) for desc in COST_SENSOR_DESCRIPTIONS
    )
    entities.append(ElFixedPriceSensor(coordinator, entry))
    entities.append(ElCurrentQuarterPriceSensor(coordinator, entry))
    async_add_entities(entities)


class ElDiffPeriodSensor(CoordinatorEntity[ElDiffCoordinator], SensorEntity):
    entity_description: DiffSensorDescription
    _attr_native_unit_of_measurement = "SEK"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ElDiffCoordinator,
        entry: ConfigEntry,
        description: DiffSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def native_value(self) -> float:
        period = self.entity_description.period_key
        val = self.coordinator.state_data["diff"].get(period, 0.0)
        return round(float(val), 2)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.state_data
        return {
            "fixed_price_sek_kwh": self.coordinator.fixed_price,
            "current_quarter_price_sek_kwh": data.get("current_quarter_price"),
            "spot_cost_day_sek": round(float(data.get("spot_cost_day", 0.0)), 2),
            "fixed_cost_day_sek": round(float(data.get("fixed_cost_day", 0.0)), 2),
            "last_kwh": data.get("last_kwh"),
        }


class ElDailyCostSensor(CoordinatorEntity[ElDiffCoordinator], SensorEntity):
    entity_description: CostSensorDescription
    _attr_native_unit_of_measurement = "SEK"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ElDiffCoordinator,
        entry: ConfigEntry,
        description: CostSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def native_value(self) -> float:
        key = self.entity_description.data_key
        val = self.coordinator.state_data.get(key, 0.0)
        return round(float(val), 2)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.state_data
        return {
            "fixed_price_sek_kwh": self.coordinator.fixed_price,
            "current_quarter_price_sek_kwh": data.get("current_quarter_price"),
            "last_kwh": data.get("last_kwh"),
        }


class ElFixedPriceSensor(CoordinatorEntity[ElDiffCoordinator], SensorEntity):
    _attr_native_unit_of_measurement = "SEK/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_has_entity_name = True
    _attr_name = "Aktivt fast elpris"
    _attr_icon = "mdi:tag-outline"

    def __init__(self, coordinator: ElDiffCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_fixed_price"

    @property
    def native_value(self) -> float:
        return self.coordinator.fixed_price


class ElCurrentQuarterPriceSensor(CoordinatorEntity[ElDiffCoordinator], SensorEntity):
    _attr_native_unit_of_measurement = "SEK/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_has_entity_name = True
    _attr_name = "Nuvarande kvarts elpris"
    _attr_icon = "mdi:flash-outline"

    def __init__(self, coordinator: ElDiffCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_current_quarter_price"

    @property
    def native_value(self) -> float | None:
        val = self.coordinator.state_data.get("current_quarter_price")
        return round(float(val), 4) if val is not None else None
