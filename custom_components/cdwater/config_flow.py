"""Config flow for Chengdu Water."""

from __future__ import annotations

import re

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from . import DEFAULT_OCR_URL, DEFAULT_SCAN_HOURS

KH = "kh"
SCAN_INTERVAL = "scan_interval"
OCR_URL = "ocr_url"


def _schema(defaults: dict | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(KH, default=defaults.get(KH, "")): cv.string,
            vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, "")): cv.string,
            vol.Optional(
                SCAN_INTERVAL, default=defaults.get(SCAN_INTERVAL, DEFAULT_SCAN_HOURS)
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=24)),
            vol.Optional(
                OCR_URL, default=defaults.get(OCR_URL, DEFAULT_OCR_URL)
            ): cv.string,
        }
    )


class CdWaterConfigFlow(ConfigFlow, domain="cdwater"):
    """户号配置流程."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> CdWaterOptionsFlow:
        return CdWaterOptionsFlow()

    async def async_step_user(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            kh = str(user_input[KH]).strip()
            if not re.fullmatch(r"\d{9}", kh):
                errors[KH] = "invalid_kh"
            else:
                await self.async_set_unique_id(kh)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME) or f"成都自来水 {kh}",
                    data={
                        KH: kh,
                        CONF_NAME: user_input.get(CONF_NAME, ""),
                        SCAN_INTERVAL: user_input.get(
                            SCAN_INTERVAL, DEFAULT_SCAN_HOURS
                        ),
                        OCR_URL: user_input.get(OCR_URL, DEFAULT_OCR_URL),
                    },
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(), errors=errors
        )

    async def async_step_import(self, data: dict) -> ConfigFlowResult:
        """YAML cdwater: accounts: [...] 导入."""
        kh = str(data["kh"]).strip()
        await self.async_set_unique_id(kh)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=data.get(CONF_NAME) or f"成都自来水 {kh}", data=data
        )


class CdWaterOptionsFlow(OptionsFlow):
    """修改刷新间隔（config_entry 由 HA 自动绑定到 self.config_entry）."""

    async def async_step_init(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        SCAN_INTERVAL,
                        default=self.config_entry.data.get(
                            SCAN_INTERVAL, DEFAULT_SCAN_HOURS
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=24))
                }
            ),
        )
