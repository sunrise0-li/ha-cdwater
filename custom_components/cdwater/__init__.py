"""Chengdu Water for Home Assistant."""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import TypedDict

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api import CdWaterClient, CdWaterError, Snapshot

DOMAIN = "cdwater"
PLATFORMS = (Platform.SENSOR,)
DEFAULT_SCAN_HOURS = 6
DEFAULT_OCR_URL = "http://192.168.50.10:18420/ocr"
DEFAULT_DEVICE_NAME = "成都自来水"
_LOGGER = logging.getLogger(__name__)


class AccountData(TypedDict, total=False):
    """一条账户配置."""

    kh: str
    name: str
    scan_interval: int


ACCOUNT_SCHEMA = vol.Schema(
    {
        vol.Required("kh"): cv.string,
        vol.Optional("name", default=""): cv.string,
        vol.Optional("scan_interval", default=DEFAULT_SCAN_HOURS): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=24)
        ),
    }
)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional("ocr_url", default=DEFAULT_OCR_URL): cv.string,
                vol.Optional("accounts", default=[]): vol.All(
                    cv.ensure_list, [ACCOUNT_SCHEMA]
                ),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)

type CdWaterConfigEntry = ConfigEntry[CdWaterCoordinator]


class CdWaterCoordinator(DataUpdateCoordinator[Snapshot]):
    """轮询一个户号的水费/余额/账单明细."""

    def __init__(self, hass: HomeAssistant, entry: CdWaterConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"cdwater {entry.data['kh']}",
            config_entry=entry,
            update_interval=timedelta(hours=entry.data.get("scan_interval", DEFAULT_SCAN_HOURS)),
            always_update=False,
        )
        self.kh = entry.data["kh"]
        self.display_name = entry.data.get("name") or DEFAULT_DEVICE_NAME
        self.client = CdWaterClient(hass, self.kh, entry.data.get("ocr_url", DEFAULT_OCR_URL))

    async def _async_update_data(self) -> Snapshot:
        try:
            return await self.client.async_query()
        except CdWaterError as err:
            raise UpdateFailed(str(err)) from err


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """YAML 配置入口：cdwater: accounts: [...] → 转成 config entry."""
    domain_conf = config.get(DOMAIN, {})
    for account in domain_conf.get("accounts", []):
        data = dict(account)
        data.setdefault("ocr_url", domain_conf.get("ocr_url", DEFAULT_OCR_URL))
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": "import"}, data=data
            )
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CdWaterConfigEntry) -> bool:
    """首次成功刷新后创建传感器."""
    coordinator = CdWaterCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # 注册图标静态路径，供设备图片与集成页展示（/cdwater/icon.png）
    icon_path = Path(__file__).parent / "icon.png"
    if icon_path.is_file():
        seen = hass.data.setdefault(DOMAIN, {})
        if not seen.get("_icon_registered"):
            from homeassistant.components.http import StaticPathConfig

            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        f"/{DOMAIN}/icon.png", str(icon_path), cache_headers=False
                    )
                ]
            )
            seen["_icon_registered"] = True

    # 预创建设备：默认名"成都自来水"+ 集成自带图标（不覆盖用户在 UI 的手动改名）
    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, coordinator.kh)},
        manufacturer="成都市自来水有限责任公司",
        model="居民水表户",
    )
    if not device_entry.name_by_user:
        picture_url = f"/{DOMAIN}/icon.png"
        try:
            device_registry.async_update_device(
                device_entry.id, name=coordinator.display_name, picture_url=picture_url
            )
        except TypeError:  # 兼容旧版本参数名
            device_registry.async_update_device(
                device_entry.id, name=coordinator.display_name, picture=picture_url
            )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CdWaterConfigEntry) -> bool:
    """卸载平台并关闭会话."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and (coordinator := entry.runtime_data):
        await coordinator.client.async_close()
    return unloaded
