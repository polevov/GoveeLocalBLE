"""Config flow for Govee Local BLE with automatic discovery (H6022, R1630 / H1630)."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .ble import detect_model_from_name
from .const import (
    BRI_SCALE_BYTE,
    BRI_SCALE_PERCENT,
    CONF_ADDRESS,
    CONF_BRIGHTNESS_SCALE,
    CONF_ENABLE_POLLING,
    CONF_MODEL,
    CONF_NAME,
    CONF_RGB_MODE,
    DOMAIN,
    MODEL_AUTO,
    MODEL_H1630,
    MODEL_H6022,
    MODEL_R1630,
    OFFICIAL_MODEL_NAMES,
    RGB_MODE_RGBIC,
    RGB_MODE_STANDARD,
)

NAME_PREFIXES = ("govee", "ihoment", "gbk")

MODEL_OPTIONS = {
    MODEL_AUTO: "Авто (определить по имени Bluetooth)",
    MODEL_H6022: f"{MODEL_H6022} — {OFFICIAL_MODEL_NAMES[MODEL_H6022]}",
    MODEL_R1630: f"{MODEL_R1630} — {OFFICIAL_MODEL_NAMES[MODEL_R1630]}",
    MODEL_H1630: f"{MODEL_H1630} — {OFFICIAL_MODEL_NAMES[MODEL_H1630]}",
}


def _looks_like_govee(name: str | None) -> bool:
    if not name:
        return False
    low = name.strip().lower()
    return any(low.startswith(prefix) for prefix in NAME_PREFIXES)


class GoveeLocalBleConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Govee Local BLE."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_address: str | None = None
        self._discovery_name: str | None = None
        self._discovered_devices: dict[str, str] = {}
        self._discovered_names: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle Bluetooth discovery (works via ESPHome bluetooth_proxy)."""
        address = discovery_info.address.upper()
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()

        name = (discovery_info.name or address).strip()
        self._discovery_address = address
        self._discovery_name = name
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered Govee BLE lamp."""
        assert self._discovery_address is not None
        default_name = self._discovery_name or self._discovery_address
        detected_model = detect_model_from_name(default_name)

        if user_input is not None:
            chosen_model = user_input.get(CONF_MODEL, detected_model)
            if chosen_model == MODEL_AUTO:
                chosen_model = detected_model
            return self.async_create_entry(
                title=user_input.get(CONF_NAME, default_name).strip() or default_name,
                data={
                    CONF_ADDRESS: self._discovery_address,
                    CONF_NAME: user_input.get(CONF_NAME, default_name).strip() or default_name,
                    CONF_MODEL: chosen_model,
                    CONF_RGB_MODE: user_input.get(CONF_RGB_MODE, RGB_MODE_RGBIC),
                    CONF_BRIGHTNESS_SCALE: user_input.get(CONF_BRIGHTNESS_SCALE, BRI_SCALE_PERCENT),
                    CONF_ENABLE_POLLING: bool(user_input.get(CONF_ENABLE_POLLING, True)),
                },
            )

        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": default_name, "address": self._discovery_address},
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default=default_name): str,
                    vol.Required(CONF_MODEL, default=detected_model): vol.In(MODEL_OPTIONS),
                    vol.Required(CONF_RGB_MODE, default=RGB_MODE_RGBIC): vol.In(
                        {
                            RGB_MODE_RGBIC: "RGBIC (0x0D)",
                            RGB_MODE_STANDARD: "Classic (0x02)",
                        }
                    ),
                    vol.Required(CONF_BRIGHTNESS_SCALE, default=BRI_SCALE_PERCENT): vol.In(
                        {
                            BRI_SCALE_PERCENT: "0–100%",
                            BRI_SCALE_BYTE: "0–255",
                        }
                    ),
                    vol.Required(CONF_ENABLE_POLLING, default=True): bool,
                }
            ),
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow choosing a discovered lamp or entering a BLE MAC manually."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_address = str(user_input.get(CONF_ADDRESS, "")).strip().upper()
            if len(raw_address) < 11 or ":" not in raw_address:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                await self.async_set_unique_id(raw_address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                disc_name = self._discovered_names.get(raw_address, "")
                title = (
                    str(user_input.get(CONF_NAME, "")).strip()
                    or disc_name
                    or raw_address
                )
                chosen_model = user_input.get(CONF_MODEL, MODEL_AUTO)
                if chosen_model == MODEL_AUTO:
                    chosen_model = detect_model_from_name(disc_name or title)
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_ADDRESS: raw_address,
                        CONF_NAME: title,
                        CONF_MODEL: chosen_model,
                        CONF_RGB_MODE: user_input.get(CONF_RGB_MODE, RGB_MODE_RGBIC),
                        CONF_BRIGHTNESS_SCALE: user_input.get(
                            CONF_BRIGHTNESS_SCALE, BRI_SCALE_PERCENT
                        ),
                        CONF_ENABLE_POLLING: bool(user_input.get(CONF_ENABLE_POLLING, True)),
                    },
                )

        current_ids = self._async_current_ids()
        discovered: dict[str, str] = {}
        discovered_names: dict[str, str] = {}
        for info in async_discovered_service_info(self.hass, connectable=True):
            addr = info.address.upper()
            if addr in current_ids:
                continue
            if _looks_like_govee(info.name):
                clean_name = (info.name or addr).strip()
                discovered[addr] = f"{clean_name} ({addr})"
                discovered_names[addr] = clean_name
        self._discovered_devices = discovered
        self._discovered_names = discovered_names

        if discovered:
            address_field = vol.In(discovered)
            default_addr = next(iter(discovered))
        else:
            address_field = str
            default_addr = ""

        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=default_addr): address_field,
                    vol.Optional(CONF_NAME, default=""): str,
                    vol.Required(CONF_MODEL, default=MODEL_AUTO): vol.In(MODEL_OPTIONS),
                    vol.Required(CONF_RGB_MODE, default=RGB_MODE_RGBIC): vol.In(
                        {
                            RGB_MODE_RGBIC: "RGBIC (0x0D)",
                            RGB_MODE_STANDARD: "Classic (0x02)",
                        }
                    ),
                    vol.Required(CONF_BRIGHTNESS_SCALE, default=BRI_SCALE_PERCENT): vol.In(
                        {
                            BRI_SCALE_PERCENT: "0–100%",
                            BRI_SCALE_BYTE: "0–255",
                        }
                    ),
                    vol.Required(CONF_ENABLE_POLLING, default=True): bool,
                }
            ),
        )
