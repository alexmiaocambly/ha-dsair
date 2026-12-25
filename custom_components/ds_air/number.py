"""水热交换器夜间节能的降幅。"""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .ds_air_service import HD, Service
from .hd_night import DsHdNightEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    service: Service = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(DsHdNightReduce(service, hd) for hd in service.get_hds())


class DsHdNightReduce(DsHdNightEntity, NumberEntity):
    """夜间水温降低多少度，范围和官方 App 一样。不设 device_class：这是温差，按温度换算单位会算错。"""

    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.BOX

    def __init__(self, service: Service, hd: HD) -> None:
        super().__init__(service, hd, "night_energy_reduce")

    @property
    def native_value(self) -> float | None:
        return self._device_info.status.night_energy_reduce_temp

    async def async_set_native_value(self, value: float) -> None:
        self._set(night_energy_reduce_temp=value)
