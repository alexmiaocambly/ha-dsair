"""水热交换器「夜间节能」的开关、降幅、起止时间几个实体共用的部分。"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo, Entity

from .const import DOMAIN, MANUFACTURER
from .ds_air_service import HD, Service


class DsHdNightEntity(Entity):
    """设备状态在 HD.status 里，这里只管显示和发指令。"""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, service: Service, hd: HD, key: str) -> None:
        self.service = service
        self._device_info = hd
        self._attr_unique_id = f"{hd.unique_id}_{key}"
        # 面板靠它认出是哪一项
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hd.unique_id)},
            name=hd.alias if "水热交换器" in hd.alias else f"{hd.alias} 水热交换器",
            manufacturer=MANUFACTURER,
        )

    async def async_added_to_hass(self) -> None:
        self.service.register_hd_hook(self._device_info, self._status_change_hook)

    def _status_change_hook(self, **kwargs) -> None:
        # 在收网关数据的线程里调的，要用线程安全的写法
        self.schedule_update_ha_state()

    @property
    def available(self) -> bool:
        return self._device_info.status.night_energy_known

    def _set(self, **changes) -> None:
        try:
            self.service.hd_night_energy(self._device_info, **changes)
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from exc
