"""Light entity platform for Govee Local BLE (per-model effect_list)."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import pick_scenes_for_model
from .ble import (
    async_query_state,
    async_send_frames,
    build_brightness_packet,
    build_power_packet,
    build_rgb_packet,
    detect_model_from_name,
    get_official_model_name,
)
from .const import (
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
    POLL_INTERVAL_SEC,
    RGB_MODE_RGBIC,
)

_LOGGER = logging.getLogger(__name__)
SCAN_INTERVAL = timedelta(seconds=POLL_INTERVAL_SEC)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Govee Local BLE light entity from a config entry."""
    store = hass.data.setdefault(DOMAIN, {})
    all_scenes: dict[str, dict[str, list[str]]] = store.get("scenes_by_model", {"default": {}})
    entity = GoveeLocalBleLight(hass, entry, all_scenes)
    store.setdefault("entities", []).append(entity)
    async_add_entities([entity])


class GoveeLocalBleLight(LightEntity):
    """Representation of a local BLE Govee lamp."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_color_mode = ColorMode.RGB
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_assumed_state = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        all_scenes: dict[str, dict[str, list[str]]],
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._address: str = str(entry.data[CONF_ADDRESS]).upper()
        self._device_name: str = str(entry.data.get(CONF_NAME, entry.title))
        configured_model = str(entry.data.get(CONF_MODEL, MODEL_AUTO))
        self._model: str = (
            detect_model_from_name(self._device_name)
            if configured_model == MODEL_AUTO
            else configured_model
        )
        self._rgb_mode: str = str(entry.data.get(CONF_RGB_MODE, RGB_MODE_RGBIC))
        self._bri_scale: str = str(entry.data.get(CONF_BRIGHTNESS_SCALE, BRI_SCALE_PERCENT))
        self._enable_polling: bool = bool(entry.data.get(CONF_ENABLE_POLLING, True))
        self._attr_should_poll = self._enable_polling
        self._scenes: dict[str, list[str]] = dict(pick_scenes_for_model(all_scenes, self._model))

        self._attr_unique_id = self._address
        self._attr_icon = (
            "mdi:floor-lamp"
            if self._model in (MODEL_R1630, MODEL_H1630)
            else "mdi:lamp"
            if self._model == MODEL_H6022
            else "mdi:lightbulb"
        )
        self._attr_is_on = False
        self._attr_brightness = 255
        self._attr_rgb_color = (255, 220, 180)
        self._attr_effect = None
        self._attr_effect_list = sorted(self._scenes.keys())

    async def async_update(self) -> None:
        """Poll real power & brightness from the lamp via BLE notify (syncs external app changes)."""
        if not self._enable_polling:
            return
        result = await async_query_state(
            self.hass,
            self._address,
            self._device_name,
            self._bri_scale,
        )
        if not result:
            return
        if result["is_on"] is not None:
            self._attr_is_on = bool(result["is_on"])
            self._attr_assumed_state = False
        if result["brightness"] is not None:
            self._attr_brightness = int(result["brightness"])

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._address)},
            connections={(CONNECTION_BLUETOOTH, self._address)},
            name=self._device_name,
            manufacturer="Govee",
            model=get_official_model_name(self._model),
        )

    def update_scenes(self, all_scenes: dict[str, dict[str, list[str]]]) -> None:
        self._scenes = dict(pick_scenes_for_model(all_scenes, self._model))
        self._attr_effect_list = sorted(self._scenes.keys())
        if self.hass is not None:
            self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        entities = self.hass.data.get(DOMAIN, {}).get("entities", [])
        if self in entities:
            entities.remove(self)

    async def async_turn_on(self, **kwargs: Any) -> None:
        # Always prepend power-on so a stale cached state never prevents waking the lamp
        frames: list[bytes] = [build_power_packet(True)]

        if ATTR_BRIGHTNESS in kwargs:
            bri = int(kwargs[ATTR_BRIGHTNESS])
            self._attr_brightness = bri
            frames.append(build_brightness_packet(bri, self._bri_scale))

        if ATTR_EFFECT in kwargs:
            effect_name = str(kwargs[ATTR_EFFECT])
            hex_frames = self._scenes.get(effect_name)
            if hex_frames:
                for hx in hex_frames:
                    try:
                        frames.append(bytes.fromhex(hx))
                    except ValueError:
                        _LOGGER.warning("Invalid hex frame in scene '%s'", effect_name)
                self._attr_effect = effect_name
            else:
                _LOGGER.warning(
                    "Govee Local BLE (%s): effect '%s' not found",
                    self._model,
                    effect_name,
                )
        elif ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            self._attr_rgb_color = (int(r), int(g), int(b))
            self._attr_effect = None
            frames.append(build_rgb_packet(r, g, b, self._rgb_mode))

        if await async_send_frames(self.hass, self._address, self._device_name, frames):
            self._attr_is_on = True
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if await async_send_frames(
            self.hass,
            self._address,
            self._device_name,
            [build_power_packet(False)],
        ):
            self._attr_is_on = False
            self.async_write_ha_state()
