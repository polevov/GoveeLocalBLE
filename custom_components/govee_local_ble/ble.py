"""BLE transport and Govee 20-byte packet helpers (works via ESPHome bluetooth_proxy)."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .const import (
    BRI_SCALE_BYTE,
    CHAR_UUID,
    DOMAIN,
    FRAME_DELAY_SEC,
    MODEL_AUTO,
    MODEL_H1630,
    MODEL_H6022,
    MODEL_R1630,
    NOTIFY_CHAR_UUID,
    OFFICIAL_MODEL_NAMES,
    RGB_MODE_RGBIC,
)

_LOGGER = logging.getLogger(__name__)
_SKU_RE = re.compile(r"(?:^|[_\-\s])([HR][0-9A-Z]{4})(?:$|[_\-\s])")


def detect_model_from_name(name: str | None) -> str:
    """Detect Govee SKU from Bluetooth local name (e.g. Govee_H6022_1234 -> H6022)."""
    if not name:
        return MODEL_AUTO
    upper = name.upper()
    if "H6022" in upper:
        return MODEL_H6022
    if "R1630" in upper:
        return MODEL_R1630
    if "H1630" in upper or "LANTERN" in upper:
        return MODEL_H1630
    match = _SKU_RE.search(upper)
    if match:
        return match.group(1)
    return MODEL_AUTO


def get_official_model_name(model: str) -> str:
    """Return official Govee product name for known SKUs, or formatted SKU label."""
    code = model.strip().upper()
    if not code or code == MODEL_AUTO.upper():
        return "BLE (Local)"
    official = OFFICIAL_MODEL_NAMES.get(code)
    if official:
        return f"{code} — {official}"
    return code


def build_packet(payload: list[int]) -> bytes:
    """Pad payload to 19 bytes and append XOR checksum at byte 20."""
    frame = bytearray(20)
    checksum = 0
    for idx, value in enumerate(payload[:19]):
        byte = value & 0xFF
        frame[idx] = byte
        checksum ^= byte
    frame[19] = checksum & 0xFF
    return bytes(frame)


def build_power_packet(on: bool) -> bytes:
    """Build power on/off frame."""
    return build_packet([0x33, 0x01, 0x01 if on else 0x00])


def build_brightness_packet(brightness_255: int, scale: str = "percent") -> bytes:
    """Build brightness frame (0..100 percent or 0..255 raw byte)."""
    clamped = max(0, min(255, int(brightness_255)))
    raw = clamped if scale == BRI_SCALE_BYTE else round(clamped * 100 / 255)
    return build_packet([0x33, 0x04, raw])


def build_rgb_packet(r: int, g: int, b: int, rgb_mode: str = RGB_MODE_RGBIC) -> bytes:
    """Build manual RGB frame (0x0D for RGBIC / H6022 / R1630, 0x02 for classic models)."""
    cr = max(0, min(255, int(r)))
    cg = max(0, min(255, int(g)))
    cb = max(0, min(255, int(b)))
    mode_byte = 0x0D if rgb_mode == RGB_MODE_RGBIC else 0x02
    return build_packet([0x33, 0x05, mode_byte, cr, cg, cb])


def build_query_packet(sub_cmd: int) -> bytes:
    """Build status query frame (0x01 power, 0x04 brightness)."""
    return build_packet([0xAA, sub_cmd])


def _get_lock(hass: HomeAssistant, address: str) -> asyncio.Lock:
    store = hass.data.setdefault(DOMAIN, {})
    locks: dict[str, asyncio.Lock] = store.setdefault("locks", {})
    key = address.upper()
    if key not in locks:
        locks[key] = asyncio.Lock()
    return locks[key]


async def async_send_frames(
    hass: HomeAssistant,
    address: str,
    name: str,
    frames: list[bytes],
) -> bool:
    """Connect through Home Assistant Bluetooth (incl. ESPHome proxy), send frames, disconnect."""
    if not frames:
        return False

    mac = address.upper()
    lock = _get_lock(hass, mac)
    async with lock:
        ble_device = bluetooth.async_ble_device_from_address(hass, mac, connectable=True)
        if ble_device is None:
            _LOGGER.warning(
                "Govee Local BLE: device %s (%s) is not reachable via Bluetooth / Proxy",
                name,
                mac,
            )
            return False

        client = None
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                ble_device.name or name,
                max_attempts=3,
            )
            for idx, frame in enumerate(frames):
                await client.write_gatt_char(CHAR_UUID, frame, response=False)
                if idx + 1 < len(frames):
                    await asyncio.sleep(FRAME_DELAY_SEC)
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Govee Local BLE write failed for %s (%s): %s", name, mac, err)
            return False
        finally:
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass


async def async_query_state(
    hass: HomeAssistant,
    address: str,
    name: str,
    bri_scale: str = "percent",
) -> dict[str, int | bool | None] | None:
    """Query live power (0xAA 0x01) and brightness (0xAA 0x04) via BLE notify."""
    mac = address.upper()
    lock = _get_lock(hass, mac)
    if lock.locked():
        # Skip polling if a control command is already in flight
        return None

    async with lock:
        ble_device = bluetooth.async_ble_device_from_address(hass, mac, connectable=True)
        if ble_device is None:
            return None

        state: dict[str, int | bool | None] = {"is_on": None, "brightness": None}
        got_power = asyncio.Event()
        got_bri = asyncio.Event()

        def _on_notify(_sender: Any, data: bytearray) -> None:
            if len(data) < 3 or data[0] != 0xAA:
                return
            if data[1] == 0x01:
                state["is_on"] = data[2] == 0x01
                got_power.set()
            elif data[1] == 0x04:
                raw_val = int(data[2])
                if bri_scale == BRI_SCALE_BYTE:
                    state["brightness"] = max(0, min(255, raw_val))
                else:
                    state["brightness"] = max(0, min(255, round(raw_val * 255 / 100)))
                got_bri.set()

        client = None
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                ble_device.name or name,
                max_attempts=2,
            )
            await client.start_notify(NOTIFY_CHAR_UUID, _on_notify)
            await client.write_gatt_char(CHAR_UUID, build_query_packet(0x01), response=False)
            await asyncio.sleep(0.08)
            await client.write_gatt_char(CHAR_UUID, build_query_packet(0x04), response=False)
            try:
                await asyncio.wait_for(
                    asyncio.gather(got_power.wait(), got_bri.wait()),
                    timeout=1.5,
                )
            except asyncio.TimeoutError:
                pass
            try:
                await client.stop_notify(NOTIFY_CHAR_UUID)
            except Exception:  # noqa: BLE001
                pass
            if state["is_on"] is None and state["brightness"] is None:
                return None
            return state
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Govee Local BLE poll skipped for %s (%s): %s", name, mac, err)
            return None
        finally:
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
