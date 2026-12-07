"""Billing sensors for Chengdu Water."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CdWaterConfigEntry, CdWaterCoordinator
from .api import Snapshot


@dataclass(frozen=True, kw_only=True)
class CdWaterSensorDescription(SensorEntityDescription):
    """Read one value from the coordinator snapshot."""

    value: Callable[[Snapshot], str | float | None]
    extra: Callable[[Snapshot], dict[str, Any]] | None = None


def _bill_attr(data: Snapshot, bill_index: int) -> dict[str, Any]:
    if not data.bills or len(data.bills) <= bill_index:
        return {}
    return {f"上月_{k}": v for k, v in asdict(data.bills[bill_index]).items()}


SENSORS = (
    CdWaterSensorDescription(
        key="prepaid_balance",
        translation_key="prepaid_balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="CNY",
        icon="mdi:wallet",
        value=lambda data: data.balance_cny,
    ),
    CdWaterSensorDescription(
        key="arrears",
        translation_key="arrears",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="CNY",
        icon="mdi:cash-remove",
        value=lambda data: data.arrears_total_cny,
        extra=lambda data: {
            "欠缴水费": data.arrears_water_cny,
            "违约金": data.penalty_cny,
            "欠缴垃圾处理费": data.arrears_trash_cny,
            "未缴零头": data.odd_cny,
        },
    ),
    CdWaterSensorDescription(
        key="bill_month",
        translation_key="bill_month",
        icon="mdi:calendar-month",
        value=lambda data: data.last_bill.month if data.last_bill else None,
    ),
    CdWaterSensorDescription(
        key="bill_usage",
        translation_key="bill_usage",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=None,
        value=lambda data: data.last_bill.usage_m3 if data.last_bill else None,
        extra=lambda data: _bill_attr(data, 1),
    ),
    CdWaterSensorDescription(
        key="bill_charge",
        translation_key="bill_charge",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="CNY",
        value=lambda data: data.last_bill.charge_cny if data.last_bill else None,
        extra=lambda data: _bill_attr(data, 1),
    ),
    CdWaterSensorDescription(
        key="bill_reading",
        translation_key="bill_reading",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=None,
        icon="mdi:counter",
        value=lambda data: data.last_bill.reading if data.last_bill else None,
        extra=lambda data: _bill_attr(data, 0),
    ),
    CdWaterSensorDescription(
        key="bill_history",
        translation_key="bill_history",
        icon="mdi:format-list-bulleted",
        value=lambda data: len(data.bills),
        extra=lambda data: {"bills": [asdict(b) for b in data.bills]},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CdWaterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add water billing entities."""
    async_add_entities(
        CdWaterSensor(entry.runtime_data, description) for description in SENSORS
    )


class CdWaterSensor(CoordinatorEntity[CdWaterCoordinator], SensorEntity):
    """Expose water billing values."""

    entity_description: CdWaterSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CdWaterCoordinator,
        description: CdWaterSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.kh}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={("cdwater", coordinator.kh)},
            name=coordinator.display_name,
            manufacturer="成都市自来水有限责任公司",
            model="居民水表户",
        )

    @property
    def native_value(self) -> str | float | None:
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.extra is None:
            return None
        return self.entity_description.extra(self.coordinator.data)
