"""水热交换器夜间节能的开始、结束时间。"""

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .ds_air_service import HD, Service
from .hd_night import DsHdNightEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    service: Service = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        DsHdNightTime(service, hd, edge)
        for hd in service.get_hds()
        for edge in ("start", "end")
    )


class DsHdNightTime(DsHdNightEntity, TimeEntity):
    """夜间节能的开始或结束时间（edge 是 start / end）。"""

    def __init__(self, service: Service, hd: HD, edge: str) -> None:
        super().__init__(service, hd, f"night_energy_{edge}")
        self._hour = f"night_energy_{edge}_hour"
        self._minute = f"night_energy_{edge}_minute"

    @property
    def native_value(self) -> time | None:
        hour = getattr(self._device_info.status, self._hour)
        minute = getattr(self._device_info.status, self._minute)
        try:
            return time(hour, minute)
        except (TypeError, ValueError):
            return None

    async def async_set_value(self, value: time) -> None:
        self._set(**{self._hour: value.hour, self._minute: value.minute})
