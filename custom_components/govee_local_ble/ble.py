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
    ENCRYPTION_CHAR_UUID,
    FRAME_DELAY_SEC,
    MODEL_AUTO,
    MODEL_H1630,
    MODEL_H6022,
    MODEL_R1630,
    NOTIFY_CHAR_UUID,
    OFFICIAL_MODEL_NAMES,
    POST_WRITE_FLUSH_SEC,
    RECONNECT_COOLDOWN_SEC,
    RGB_MODE_RGBIC,
)
from .crypto import (
    CRYPTO_AVAILABLE,
    PSK,
    V1Session,
    V2Handshake,
    V2Session,
    V2_AVAILABLE,
    build_auth_packet,
    decrypt_packet,
    encrypt_packet,
    parse_encryption_marker,
    session_key_from_e701,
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


def _get_store(hass: HomeAssistant) -> dict[str, Any]:
    return hass.data.setdefault(DOMAIN, {})


def _get_lock(hass: HomeAssistant, address: str) -> asyncio.Lock:
    store = _get_store(hass)
    locks: dict[str, asyncio.Lock] = store.setdefault("locks", {})
    key = address.upper()
    if key not in locks:
        locks[key] = asyncio.Lock()
    return locks[key]


def _get_poll_lock(hass: HomeAssistant) -> asyncio.Lock:
    store = _get_store(hass)
    lock: asyncio.Lock | None = store.get("poll_lock")
    if lock is None:
        lock = asyncio.Lock()
        store["poll_lock"] = lock
    return lock


async def _wait_cooldown(hass: HomeAssistant, mac: str) -> None:
    store = _get_store(hass)
    last_disc: dict[str, float] = store.setdefault("last_disconnect", {})
    prev = last_disc.get(mac)
    if prev is None:
        return
    elapsed = asyncio.get_running_loop().time() - prev
    if elapsed < RECONNECT_COOLDOWN_SEC:
        await asyncio.sleep(RECONNECT_COOLDOWN_SEC - elapsed)


def _mark_disconnected(hass: HomeAssistant, mac: str) -> None:
    store = _get_store(hass)
    last_disc: dict[str, float] = store.setdefault("last_disconnect", {})
    last_disc[mac] = asyncio.get_running_loop().time()


def _resolve_write_with_response(client: BleakClientWithServiceCache) -> bool:
    """Use write-without-response when supported, otherwise fall back to write-with-response."""
    try:
        char = client.services.get_characteristic(CHAR_UUID)
    except Exception:  # noqa: BLE001
        return False
    if char is None:
        return False
    props = {str(p).lower() for p in getattr(char, "properties", ())}
    if "write-without-response" in props:
        return False
    if "write" in props:
        return True
    return False


async def _write_frames(
    client: BleakClientWithServiceCache,
    frames: list[bytes],
) -> None:
    use_response = _resolve_write_with_response(client)
    for idx, frame in enumerate(frames):
        try:
            await client.write_gatt_char(CHAR_UUID, frame, response=use_response)
        except Exception as write_err:  # noqa: BLE001
            # Retry once with inverted response flag for firmware/proxy quirks
            _LOGGER.debug(
                "Govee Local BLE: write (response=%s) failed (%s), retrying with response=%s",
                use_response,
                write_err,
                not use_response,
            )
            use_response = not use_response
            await client.write_gatt_char(CHAR_UUID, frame, response=use_response)
        if idx + 1 < len(frames):
            await asyncio.sleep(FRAME_DELAY_SEC)
    # Give ESPHome Bluetooth Proxy time to flush the final unacknowledged BLE packet before disconnect
    if not use_response and POST_WRITE_FLUSH_SEC > 0:
        await asyncio.sleep(POST_WRITE_FLUSH_SEC)


def _format_gatt_summary(client: BleakClientWithServiceCache) -> str:
    items: list[str] = []
    try:
        for service in client.services:
            for char in service.characteristics:
                props = ",".join(str(p) for p in getattr(char, "properties", ()))
                items.append(f"{char.uuid} [{props}]")
    except Exception:  # noqa: BLE001
        return "unavailable"
    return "; ".join(items) if items else "empty"


async def _wait_decrypted(
    queue: asyncio.Queue[bytes],
    key: bytes,
    predicate: Any,
    timeout: float,
) -> bytes | None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            return None
        try:
            raw = await asyncio.wait_for(queue.get(), timeout=remaining)
        except asyncio.TimeoutError:
            return None
        if len(raw) < 20:
            continue
        try:
            plain = decrypt_packet(raw[:20], key)
        except Exception:  # noqa: BLE001
            continue
        if predicate(plain):
            return plain


async def _read_encryption_marker(client: BleakClientWithServiceCache) -> tuple[int, str]:
    """Read Govee 2b12 encryption version marker if present."""
    try:
        char = client.services.get_characteristic(ENCRYPTION_CHAR_UUID)
    except Exception:  # noqa: BLE001
        char = None
    if char is None:
        return 0, "none"
    try:
        raw = bytes(await asyncio.wait_for(client.read_gatt_char(ENCRYPTION_CHAR_UUID), timeout=2.0))
    except Exception as err:  # noqa: BLE001
        return 0, f"err:{type(err).__name__}"
    return parse_encryption_marker(raw), raw.hex().upper() or "empty"


async def _try_v2_handshake(
    hass: HomeAssistant,
    mac: str,
    name: str,
    client: BleakClientWithServiceCache,
    queue: asyncio.Queue[bytes],
    max_payload: int,
) -> tuple[V2Session | None, list[str]]:
    """Run Govee BLE v2 AES-128-GCM handshake (e711 full or e719 split-MTU)."""
    rx_seen: list[str] = []
    if not V2_AVAILABLE:
        _LOGGER.warning("Govee Local BLE: cryptography library missing for v2 on %s (%s)", name, mac)
        return None, rx_seen

    use_response = _resolve_write_with_response(client)
    hs = V2Handshake(max_payload=max_payload)
    try:
        for idx, pkt in enumerate(hs.requests):
            await client.write_gatt_char(CHAR_UUID, pkt, response=use_response)
            if idx + 1 < len(hs.requests):
                await asyncio.sleep(0.05)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Govee Local BLE: v2 handshake write failed for %s (%s): %s", name, mac, err)
        return None, rx_seen

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 2.5
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        try:
            raw = await asyncio.wait_for(queue.get(), timeout=remaining)
        except asyncio.TimeoutError:
            break
        rx_seen.append(raw.hex().upper())
        try:
            session = hs.feed(raw)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Govee Local BLE: v2 handshake parse error on %s (%s): %s", name, mac, err)
            continue
        if session is not None:
            await asyncio.sleep(0.06)
            _LOGGER.info(
                "Govee Local BLE: v2 AES-GCM session established for %s (%s, split=%s)",
                name,
                mac,
                max_payload < 50,
            )
            return session, rx_seen
    return None, rx_seen


async def _try_handshake(
    hass: HomeAssistant,
    mac: str,
    name: str,
    client: BleakClientWithServiceCache,
    queue: asyncio.Queue[bytes],
    enc_version: int,
    max_payload: int,
) -> tuple[Any | None, list[str]]:
    """Negotiate v2 (when 2b12 declares v2) or v1 (e701/e702); return (session, raw_hs_replies)."""
    if enc_version == 2:
        session, rx_seen = await _try_v2_handshake(hass, mac, name, client, queue, max_payload)
        return session, rx_seen

    rx_seen: list[str] = []
    if not CRYPTO_AVAILABLE:
        _LOGGER.debug("Govee Local BLE: AES library unavailable, using plaintext for %s", mac)
        return None, rx_seen

    use_response = _resolve_write_with_response(client)
    try:
        await client.write_gatt_char(
            CHAR_UUID,
            encrypt_packet(build_auth_packet(0x01), PSK),
            response=use_response,
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Govee Local BLE: e701 write failed for %s (%s): %s", name, mac, err)
        return None, rx_seen

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 1.5
    e701: bytes | None = None
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        try:
            raw = await asyncio.wait_for(queue.get(), timeout=remaining)
        except asyncio.TimeoutError:
            break
        rx_seen.append(raw.hex().upper())
        if len(raw) < 20:
            continue
        try:
            plain = decrypt_packet(raw[:20], PSK)
        except Exception:  # noqa: BLE001
            continue
        if plain[0] == 0xE7 and plain[1] == 0x01:
            e701 = plain
            break
    if e701 is None:
        return None, rx_seen

    session_key = session_key_from_e701(e701)
    try:
        await client.write_gatt_char(
            CHAR_UUID,
            encrypt_packet(build_auth_packet(0x02), PSK),
            response=use_response,
        )
        await _wait_decrypted(
            queue,
            PSK,
            lambda p: p[0] == 0xE7 and p[1] == 0x02,
            timeout=0.8,
        )
    except Exception:  # noqa: BLE001
        pass
    await asyncio.sleep(0.08)
    _LOGGER.info("Govee Local BLE: v1 e701/e702 session established for %s (%s)", name, mac)
    return V1Session(session_key), rx_seen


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
    store = _get_store(hass)
    store["active_commands"] = int(store.get("active_commands", 0)) + 1
    lock = _get_lock(hass, mac)
    try:
        async with lock:
            last_err: Exception | None = None
            for attempt, use_cache in enumerate((True, False), start=1):
                await _wait_cooldown(hass, mac)
                ble_device = bluetooth.async_ble_device_from_address(hass, mac, connectable=True)
                if ble_device is None:
                    passive = bluetooth.async_ble_device_from_address(hass, mac, connectable=False)
                    if passive is not None:
                        _LOGGER.warning(
                            "Govee Local BLE: device %s (%s) is visible only as non-connectable; "
                            "check that ESPHome bluetooth_proxy has 'active: true' and free connection slots",
                            name,
                            mac,
                        )
                    else:
                        _LOGGER.warning(
                            "Govee Local BLE: device %s (%s) is not reachable via Bluetooth / Proxy",
                            name,
                            mac,
                        )
                    return False

                client = None
                notify_started = False
                notify_queue: asyncio.Queue[bytes] = asyncio.Queue()
                raw_replies: list[bytes] = []

                def _on_cmd_notify(_sender: Any, data: bytearray) -> None:
                    payload = bytes(data)
                    raw_replies.append(payload)
                    notify_queue.put_nowait(payload)

                try:
                    client = await asyncio.wait_for(
                        establish_connection(
                            BleakClientWithServiceCache,
                            ble_device,
                            ble_device.name or name,
                            max_attempts=2,
                            use_services_cache=use_cache,
                        ),
                        timeout=12.0,
                    )
                    enc_version, marker_hex = await _read_encryption_marker(client)
                    mtu_size = int(getattr(client, "mtu_size", 23) or 23)
                    max_payload = max(20, mtu_size - 3)

                    try:
                        await asyncio.wait_for(
                            client.start_notify(NOTIFY_CHAR_UUID, _on_cmd_notify),
                            timeout=2.0,
                        )
                        notify_started = True
                        await asyncio.sleep(0.05)
                    except Exception as notify_err:  # noqa: BLE001
                        _LOGGER.debug(
                            "Govee Local BLE: start_notify skipped for %s (%s): %s",
                            name,
                            mac,
                            notify_err,
                        )

                    session = None
                    hs_rx: list[str] = []
                    if notify_started:
                        session, hs_rx = await _try_handshake(
                            hass, mac, name, client, notify_queue, enc_version, max_payload
                        )

                    raw_replies.clear()
                    outbound: list[bytes] = []
                    for frame in frames:
                        if session is not None:
                            outbound.extend(session.encode(frame))
                        else:
                            outbound.append(frame)

                    write_timeout = max(8.0, len(outbound) * 0.6 + 4.0)
                    await asyncio.wait_for(_write_frames(client, outbound), timeout=write_timeout)

                    decoded_replies: list[str] = []
                    for pkt in raw_replies:
                        if session is not None:
                            decoded = session.decode(pkt)
                            if decoded is not None:
                                decoded_replies.append(decoded.hex().upper())
                            continue
                        decoded_replies.append(pkt.hex().upper())

                    _LOGGER.info(
                        "Govee Local BLE: sent %d frame(s) (%d pkts) to %s (%s) "
                        "[first=%s, last=%s, auth=%s, marker=%s, mtu=%d, attempt=%d, notify=%s, hs_rx=%s, replies=%s]",
                        len(frames),
                        len(outbound),
                        name,
                        mac,
                        frames[0][:5].hex().upper(),
                        frames[-1][:5].hex().upper(),
                        session.mode if session is not None else "plain",
                        marker_hex,
                        mtu_size,
                        attempt,
                        notify_started,
                        hs_rx[:3] or "none",
                        decoded_replies or "none",
                    )
                    return True
                except Exception as err:  # noqa: BLE001
                    last_err = err
                    gatt_info = _format_gatt_summary(client) if client is not None else "not connected"
                    _LOGGER.warning(
                        "Govee Local BLE write attempt %d failed for %s (%s, cache=%s): %s | chars: %s",
                        attempt,
                        name,
                        mac,
                        use_cache,
                        err,
                        gatt_info,
                    )
                finally:
                    if client is not None:
                        if notify_started:
                            try:
                                await asyncio.wait_for(
                                    client.stop_notify(NOTIFY_CHAR_UUID),
                                    timeout=2.0,
                                )
                            except Exception:  # noqa: BLE001
                                pass
                        try:
                            await asyncio.wait_for(client.disconnect(), timeout=3.0)
                        except Exception:  # noqa: BLE001
                            pass
                    _mark_disconnected(hass, mac)

            _LOGGER.error(
                "Govee Local BLE write failed for %s (%s) after retries: %s",
                name,
                mac,
                last_err,
            )
            return False
    finally:
        store["active_commands"] = max(0, int(store.get("active_commands", 1)) - 1)


async def async_query_state(
    hass: HomeAssistant,
    address: str,
    name: str,
    bri_scale: str = "percent",
) -> dict[str, int | bool | None] | None:
    """Query live power (0xAA 0x01) and brightness (0xAA 0x04) via BLE notify.

    Strictly serialized (1 lamp at a time) with short timeouts so polling can never
    exhaust ESP32-C5 proxy slots or block user turn_on/turn_off commands.
    """
    mac = address.upper()
    store = _get_store(hass)
    if int(store.get("active_commands", 0)) > 0:
        return None

    poll_lock = _get_poll_lock(hass)
    lock = _get_lock(hass, mac)
    if poll_lock.locked() or lock.locked():
        # Never stack multiple simultaneous BLE polls on the same ESP32 proxy
        return None

    async with poll_lock:
        if int(store.get("active_commands", 0)) > 0 or lock.locked():
            return None
        async with lock:
            await _wait_cooldown(hass, mac)
            ble_device = bluetooth.async_ble_device_from_address(hass, mac, connectable=True)
            if ble_device is None:
                return None

            state: dict[str, int | bool | None] = {"is_on": None, "brightness": None}
            got_power = asyncio.Event()
            got_bri = asyncio.Event()
            notify_queue: asyncio.Queue[bytes] = asyncio.Queue()
            session_holder: list[Any | None] = [None]
            handshake_done = False

            def _apply_plain_notify(plain: bytes) -> None:
                if len(plain) < 3 or plain[0] != 0xAA:
                    return
                if plain[1] == 0x01:
                    state["is_on"] = plain[2] == 0x01
                    got_power.set()
                elif plain[1] == 0x04:
                    raw_val = int(plain[2])
                    if bri_scale == BRI_SCALE_BYTE:
                        state["brightness"] = max(0, min(255, raw_val))
                    else:
                        state["brightness"] = max(0, min(255, round(raw_val * 255 / 100)))
                    got_bri.set()

            def _on_notify(_sender: Any, data: bytearray) -> None:
                raw = bytes(data)
                session = session_holder[0]
                if session is not None:
                    decoded = session.decode(raw)
                    if decoded is not None:
                        _apply_plain_notify(decoded)
                    return
                if not handshake_done:
                    notify_queue.put_nowait(raw)
                else:
                    _apply_plain_notify(raw)

            client = None
            notify_started = False
            try:
                client = await asyncio.wait_for(
                    establish_connection(
                        BleakClientWithServiceCache,
                        ble_device,
                        ble_device.name or name,
                        max_attempts=1,
                        use_services_cache=True,
                    ),
                    timeout=6.0,
                )
                enc_version, _marker_hex = await _read_encryption_marker(client)
                mtu_size = int(getattr(client, "mtu_size", 23) or 23)
                max_payload = max(20, mtu_size - 3)

                await client.start_notify(NOTIFY_CHAR_UUID, _on_notify)
                notify_started = True
                session, _hs_rx = await _try_handshake(
                    hass, mac, name, client, notify_queue, enc_version, max_payload
                )
                session_holder[0] = session
                handshake_done = True

                use_response = _resolve_write_with_response(client)
                q_power_list = (
                    session.encode(build_query_packet(0x01))
                    if session is not None
                    else [build_query_packet(0x01)]
                )
                q_bri_list = (
                    session.encode(build_query_packet(0x04))
                    if session is not None
                    else [build_query_packet(0x04)]
                )

                for pkt in q_power_list:
                    await client.write_gatt_char(CHAR_UUID, pkt, response=use_response)
                    await asyncio.sleep(0.04)
                await asyncio.sleep(0.06)
                for pkt in q_bri_list:
                    await client.write_gatt_char(CHAR_UUID, pkt, response=use_response)
                    await asyncio.sleep(0.04)
                try:
                    await asyncio.wait_for(
                        asyncio.gather(got_power.wait(), got_bri.wait()),
                        timeout=1.5,
                    )
                except asyncio.TimeoutError:
                    pass
                if state["is_on"] is None and state["brightness"] is None:
                    return None
                return state
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Govee Local BLE poll skipped for %s (%s): %s", name, mac, err)
                return None
            finally:
                if client is not None:
                    if notify_started:
                        try:
                            await asyncio.wait_for(client.stop_notify(NOTIFY_CHAR_UUID), timeout=2.0)
                        except Exception:  # noqa: BLE001
                            pass
                    try:
                        await asyncio.wait_for(client.disconnect(), timeout=3.0)
                    except Exception:  # noqa: BLE001
                        pass
                _mark_disconnected(hass, mac)
