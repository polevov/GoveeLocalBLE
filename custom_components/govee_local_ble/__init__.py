"""Govee Local BLE custom integration for Home Assistant (supports per-model scenes)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    CONF_MODEL,
    DOMAIN,
    MODEL_AUTO,
    PLATFORMS,
    SCENES_BY_MODEL,
    SCENES_FALLBACK,
)
from .scene_fetcher import _write_json_sync, async_fetch_and_save_scenes, repair_cached_scenes

_LOGGER = logging.getLogger(__name__)


def _read_json_scenes(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Failed to read %s: %s", path, err)
        return {}
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, list[str]] = {}
    for name, frames in raw.items():
        if isinstance(name, str) and isinstance(frames, list):
            valid = [f.strip() for f in frames if isinstance(f, str) and len(f.strip()) >= 8]
            if valid:
                cleaned[name] = valid
    return cleaned


def _load_and_repair_model_scenes(sku: str, path: Path) -> dict[str, list[str]]:
    scenes = _read_json_scenes(path)
    if not scenes:
        return {}
    repaired, changed = repair_cached_scenes(sku, scenes)
    if changed > 0:
        try:
            _write_json_sync(path, repaired)
            _LOGGER.info(
                "Govee Local BLE: migrated %d cached scene(s) for %s to per-model prefix format",
                changed,
                sku,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Govee Local BLE: failed saving migrated %s: %s", path.name, err)
    return repaired


def _read_all_scenes_sync(base_dir: Path) -> dict[str, dict[str, list[str]]]:
    result: dict[str, dict[str, list[str]]] = {
        "default": _read_json_scenes(base_dir / SCENES_FALLBACK),
    }
    for model, filename in SCENES_BY_MODEL.items():
        result[model] = _load_and_repair_model_scenes(model, base_dir / filename)
    for extra in base_dir.glob("scenes_*.json"):
        key = extra.stem.replace("scenes_", "", 1).upper()
        if key and key not in result:
            result[key] = _load_and_repair_model_scenes(key, extra)
    return result


def pick_scenes_for_model(
    all_scenes: dict[str, dict[str, list[str]]],
    model: str,
) -> dict[str, list[str]]:
    """Return model-specific animations, falling back to default scenes.json."""
    key = model.upper()
    if key in all_scenes and all_scenes[key]:
        return all_scenes[key]
    return all_scenes.get("default", {})


async def async_reload_scenes(hass: HomeAssistant) -> dict[str, dict[str, list[str]]]:
    """Load scenes*.json in executor thread and notify light entities."""
    base_dir = Path(__file__).parent
    all_scenes = await hass.async_add_executor_job(_read_all_scenes_sync, base_dir)
    store: dict[str, Any] = hass.data.setdefault(DOMAIN, {})
    store["scenes_by_model"] = all_scenes
    for entity in list(store.get("entities", [])):
        entity.update_scenes(all_scenes)
    summary = ", ".join(f"{k}={len(v)}" for k, v in all_scenes.items())
    _LOGGER.info("Govee Local BLE: loaded animations (%s)", summary)
    return all_scenes


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register reload_scenes and fetch_scenes services once."""
    store = hass.data.setdefault(DOMAIN, {})
    store.setdefault("scenes_by_model", {"default": {}})
    store.setdefault("locks", {})
    store.setdefault("entities", [])

    if not hass.services.has_service(DOMAIN, "reload_scenes"):
        async def _handle_reload(call: ServiceCall) -> None:
            await async_reload_scenes(hass)

        hass.services.async_register(DOMAIN, "reload_scenes", _handle_reload)

    if not hass.services.has_service(DOMAIN, "fetch_scenes"):
        async def _handle_fetch(call: ServiceCall) -> None:
            raw_sku = str(call.data.get("sku", "")).strip().upper()
            translate_ru = bool(call.data.get("translate_ru", True))
            base_dir = Path(__file__).parent
            skus: list[str]
            if raw_sku:
                skus = [raw_sku]
            else:
                detected = {
                    str(entry.data.get(CONF_MODEL, "")).strip().upper()
                    for entry in hass.config_entries.async_entries(DOMAIN)
                }
                skus = sorted(s for s in detected if s and s != MODEL_AUTO.upper())
                if not skus:
                    skus = list(SCENES_BY_MODEL.keys())
            for sku in skus:
                await async_fetch_and_save_scenes(hass, sku, base_dir, translate_ru=translate_ru)
            await async_reload_scenes(hass)

        hass.services.async_register(DOMAIN, "fetch_scenes", _handle_fetch)

    return True


async def _fetch_missing_scenes_bg(hass: HomeAssistant, model: str) -> None:
    await async_fetch_and_save_scenes(hass, model, Path(__file__).parent, translate_ru=True)
    await async_reload_scenes(hass)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Govee Local BLE from a config entry (auto-fetches missing scenes in background)."""
    all_scenes = await async_reload_scenes(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    model = str(entry.data.get(CONF_MODEL, MODEL_AUTO)).strip().upper()
    if model and model != MODEL_AUTO.upper() and not all_scenes.get(model):
        hass.async_create_task(_fetch_missing_scenes_bg(hass, model))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and release any cached BLE session."""
    from .ble import async_disconnect_device
    from .const import CONF_ADDRESS

    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    addr = entry.data.get(CONF_ADDRESS)
    if addr:
        await async_disconnect_device(hass, str(addr))
    return ok
