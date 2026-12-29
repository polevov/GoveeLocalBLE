"""BLE transport and Govee 20-byte packet helpers (works via ESPHome bluetooth_proxy).

Optimizations for paired lamps sharing a single ESP32-C5 Bluetooth proxy:
- Serializes initial BLE connect/handshake via a shared connect_lock so two lamps
  controlled as a HA light group never collide on the ESP32 radio.
- Keeps up to MAX_CACHED_SESSIONS (2) idle sessions open for SESSION_IDLE_SEC (20s)
  with LRU eviction, leaving a free slot for non-Govee devices (e.g. SkyKettle) while
  making follow-up writes to a pair nearly simultaneous and instantaneous.
- Caches characteristic 2b12 encryption marker per MAC and skips stop_notify before disconnect.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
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
    MAX_CACHED_SESSIONS,
    MODEL_AUTO,
    MODEL_H1630,
    MODEL_H6022,
    MODEL_R1630,
    NOTIFY_CHAR_UUID,
    OFFICIAL_MODEL_NAMES,
    POST_WRITE_FLUSH_SEC,
    RECONNECT_COOLDOWN_SEC,
    RGB_MODE_RGBIC,
    SESSION_IDLE_SEC,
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


@dataclass
class _CachedSession:
    """Reusable BLE client + negotiated crypto session for a single lamp."""

    mac: str
    name: str
    client: BleakClientWithServiceCache
    use_response: bool
    marker_hex: str
    mtu_size: int
    session: Any | None = None
    hs_rx: list[str] = field(default_factory=list)
    notify_started: bool = False
    handshake_done: bool = False
    notify_queue: asyncio.Queue[bytes] = field(default_factory=asyncio.Queue)
    raw_replies: list[bytes] = field(default_factory=list)
    poll_callback: Callable[[bytes], None] | None = None
    last_used: float = 0.0
    idle_handle: asyncio.TimerHandle | None = None
    alive: bool = True

    def is_usable(self) -> bool:
        return self.alive and bool(getattr(self.client, "is_connected", False))

    def cancel_idle_timer(self) -> None:
        if self.idle_handle is not None:
            self.idle_handle.cancel()
            self.idle_handle = None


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


def _get_named_lock(hass: HomeAssistant, name: str) -> asyncio.Lock:
    store = _get_store(hass)
    lock: asyncio.Lock | None = store.get(name)
    if lock is None:
        lock = asyncio.Lock()
        store[name] = lock
    return lock


def _get_poll_lock(hass: HomeAssistant) -> asyncio.Lock:
    return _get_named_lock(hass, "poll_lock")


def _get_connect_lock(hass: HomeAssistant) -> asyncio.Lock:
    return _get_named_lock(hass, "connect_lock")


def _get_sessions(hass: HomeAssistant) -> dict[str, _CachedSession]:
    return _get_store(hass).setdefault("sessions", {})


def _get_enc_cache(hass: HomeAssistant) -> dict[str, tuple[int, str]]:
    return _get_store(hass).setdefault("enc_versions", {})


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
    cached: _CachedSession,
    frames: list[bytes],
    *,
    flush: bool = False,
) -> None:
    use_response = cached.use_response
    for idx, frame in enumerate(frames):
        try:
            await cached.client.write_gatt_char(CHAR_UUID, frame, response=use_response)
        except Exception as write_err:  # noqa: BLE001
            _LOGGER.debug(
                "Govee Local BLE: write (response=%s) failed (%s), retrying with response=%s",
                use_response,
                write_err,
                not use_response,
            )
            use_response = not use_response
            cached.use_response = use_response
            await cached.client.write_gatt_char(CHAR_UUID, frame, response=use_response)
        if idx + 1 < len(frames):
            await asyncio.sleep(FRAME_DELAY_SEC)
    if flush and not use_response and POST_WRITE_FLUSH_SEC > 0:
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


async def _read_encryption_marker(
    hass: HomeAssistant,
    mac: str,
    client: BleakClientWithServiceCache,
    *,
    force_refresh: bool = False,
) -> tuple[int, str]:
    """Read Govee 2b12 encryption version marker, cached per MAC across reconnects."""
    cache = _get_enc_cache(hass)
    if not force_refresh and mac in cache:
        return cache[mac]
    try:
        char = client.services.get_characteristic(ENCRYPTION_CHAR_UUID)
    except Exception:  # noqa: BLE001
        char = None
    if char is None:
        result = (0, "none")
        cache[mac] = result
        return result
    try:
        raw = bytes(await asyncio.wait_for(client.read_gatt_char(ENCRYPTION_CHAR_UUID), timeout=2.0))
    except Exception as err:  # noqa: BLE001
        return 0, f"err:{type(err).__name__}"
    result = (parse_encryption_marker(raw), raw.hex().upper() or "empty")
    cache[mac] = result
    return result


async def _try_v2_handshake(
    mac: str,
    name: str,
    client: BleakClientWithServiceCache,
    use_response: bool,
    queue: asyncio.Queue[bytes],
    max_payload: int,
) -> tuple[V2Session | None, list[str]]:
    """Run Govee BLE v2 AES-128-GCM handshake (e711 full or e719 split-MTU)."""
    rx_seen: list[str] = []
    if not V2_AVAILABLE:
        _LOGGER.warning("Govee Local BLE: cryptography library missing for v2 on %s (%s)", name, mac)
        return None, rx_seen

    hs = V2Handshake(max_payload=max_payload)
    try:
        for idx, pkt in enumerate(hs.requests):
            await client.write_gatt_char(CHAR_UUID, pkt, response=use_response)
            if idx + 1 < len(hs.requests):
                await asyncio.sleep(FRAME_DELAY_SEC)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Govee Local BLE: v2 handshake write failed for %s (%s): %s", name, mac, err)
        return None, rx_seen

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 2.0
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
            await asyncio.sleep(0.02)
            _LOGGER.info(
                "Govee Local BLE: v2 AES-GCM session established for %s (%s, split=%s)",
                name,
                mac,
                max_payload < 50,
            )
            return session, rx_seen
    return None, rx_seen


async def _try_handshake(
    mac: str,
    name: str,
    client: BleakClientWithServiceCache,
    use_response: bool,
    queue: asyncio.Queue[bytes],
    enc_version: int,
    max_payload: int,
) -> tuple[Any | None, list[str]]:
    """Negotiate v2 (when 2b12 declares v2) or v1 (e701/e702); return (session, raw_hs_replies)."""
    if enc_version == 2:
        return await _try_v2_handshake(mac, name, client, use_response, queue, max_payload)

    rx_seen: list[str] = []
    if not CRYPTO_AVAILABLE:
        _LOGGER.debug("Govee Local BLE: AES library unavailable, using plaintext for %s", mac)
        return None, rx_seen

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
    deadline = loop.time() + 1.2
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
            timeout=0.4,
        )
    except Exception:  # noqa: BLE001
        pass
    await asyncio.sleep(0.02)
    _LOGGER.info("Govee Local BLE: v1 e701/e702 session established for %s (%s)", name, mac)
    return V1Session(session_key), rx_seen


async def _close_session(hass: HomeAssistant, mac: str, expected: _CachedSession | None = None) -> None:
    sessions = _get_sessions(hass)
    entry = sessions.get(mac)
    if entry is None:
        return
    if expected is not None and entry is not expected:
        return
    sessions.pop(mac, None)
    entry.alive = False
    entry.cancel_idle_timer()
    try:
        await asyncio.wait_for(entry.client.disconnect(), timeout=2.5)
    except Exception:  # noqa: BLE001
        pass
    _mark_disconnected(hass, mac)


async def _idle_disconnect(hass: HomeAssistant, mac: str, entry: _CachedSession) -> None:
    lock = _get_lock(hass, mac)
    if lock.locked():
        # Command in flight; its completion handler will reschedule the idle timer
        return
    async with lock:
        sessions = _get_sessions(hass)
        if sessions.get(mac) is not entry:
            return
        elapsed = asyncio.get_running_loop().time() - entry.last_used
        if elapsed < SESSION_IDLE_SEC - 0.1:
            _schedule_idle(hass, mac, entry)
            return
        _LOGGER.debug("Govee Local BLE: closing idle session for %s (%s)", entry.name, mac)
        await _close_session(hass, mac, entry)


def _schedule_idle(hass: HomeAssistant, mac: str, entry: _CachedSession) -> None:
    entry.cancel_idle_timer()
    entry.last_used = asyncio.get_running_loop().time()
    loop = asyncio.get_running_loop()

    def _on_timer() -> None:
        if entry.alive:
            hass.async_create_task(_idle_disconnect(hass, mac, entry))

    entry.idle_handle = loop.call_later(SESSION_IDLE_SEC, _on_timer)


async def async_disconnect_device(hass: HomeAssistant, address: str) -> None:
    """Close any cached BLE session for a specific device (e.g. on config entry unload)."""
    mac = address.upper()
    lock = _get_lock(hass, mac)
    async with lock:
        await _close_session(hass, mac)


async def _evict_lru_if_needed(hass: HomeAssistant, exclude_mac: str) -> None:
    """Keep at most MAX_CACHED_SESSIONS active so ESP32-C5 always keeps a slot for other BLE devices."""
    sessions = _get_sessions(hass)
    # Remove dead entries first
    for other_mac in list(sessions.keys()):
        if not sessions[other_mac].is_usable():
            entry = sessions.pop(other_mac, None)
            if entry is not None:
                entry.cancel_idle_timer()
                entry.alive = False

    while len(sessions) >= MAX_CACHED_SESSIONS:
        candidates = [
            entry
            for other_mac, entry in sessions.items()
            if other_mac != exclude_mac and not _get_lock(hass, other_mac).locked()
        ]
        if not candidates:
            return
        oldest = min(candidates, key=lambda e: e.last_used)
        _LOGGER.debug("Govee Local BLE: evicting idle LRU session %s (%s)", oldest.name, oldest.mac)
        await _close_session(hass, oldest.mac, oldest)


async def _open_session(
    hass: HomeAssistant,
    mac: str,
    name: str,
    *,
    use_cache: bool,
    keep_alive: bool,
    connect_timeout: float = 10.0,
    max_attempts: int = 2,
) -> _CachedSession | None:
    """Establish connection and run crypto handshake under the shared connect_lock."""
    connect_lock = _get_connect_lock(hass)
    async with connect_lock:
        if keep_alive:
            await _evict_lru_if_needed(hass, mac)
        await _wait_cooldown(hass, mac)

        ble_device = bluetooth.async_ble_device_from_address(hass, mac, connectable=True)
        if ble_device is None:
            if keep_alive:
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
            return None

        entry_box: list[_CachedSession | None] = [None]

        def _on_disconnect(_client: Any) -> None:
            cur = entry_box[0]
            if cur is not None:
                cur.alive = False
                cur.cancel_idle_timer()
                sessions = _get_sessions(hass)
                if sessions.get(mac) is cur:
                    sessions.pop(mac, None)
            _mark_disconnected(hass, mac)

        client = await asyncio.wait_for(
            establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                ble_device.name or name,
                disconnected_callback=_on_disconnect,
                max_attempts=max_attempts,
                use_services_cache=use_cache,
            ),
            timeout=connect_timeout,
        )

        cached = _CachedSession(
            mac=mac,
            name=name,
            client=client,
            use_response=_resolve_write_with_response(client),
            marker_hex="cached",
            mtu_size=int(getattr(client, "mtu_size", 23) or 23),
        )
        entry_box[0] = cached

        def _on_notify(_sender: Any, data: bytearray) -> None:
            payload = bytes(data)
            if not cached.handshake_done:
                cached.notify_queue.put_nowait(payload)
                return
            cached.raw_replies.append(payload)
            cb = cached.poll_callback
            if cb is not None:
                cb(payload)

        try:
            enc_version, marker_hex = await _read_encryption_marker(
                hass, mac, client, force_refresh=not use_cache
            )
            cached.marker_hex = marker_hex
            max_payload = max(20, cached.mtu_size - 3)

            try:
                await asyncio.wait_for(
                    client.start_notify(NOTIFY_CHAR_UUID, _on_notify),
                    timeout=2.0,
                )
                cached.notify_started = True
                await asyncio.sleep(0.02)
            except Exception as notify_err:  # noqa: BLE001
                _LOGGER.debug(
                    "Govee Local BLE: start_notify skipped for %s (%s): %s",
                    name,
                    mac,
                    notify_err,
                )

            if cached.notify_started:
                cached.session, cached.hs_rx = await _try_handshake(
                    mac,
                    name,
                    client,
                    cached.use_response,
                    cached.notify_queue,
                    enc_version,
                    max_payload,
                )
            cached.handshake_done = True
            cached.last_used = asyncio.get_running_loop().time()

            if keep_alive:
                _get_sessions(hass)[mac] = cached
                _schedule_idle(hass, mac, cached)
            return cached
        except Exception:
            cached.alive = False
            cached.cancel_idle_timer()
            try:
                await asyncio.wait_for(client.disconnect(), timeout=2.5)
            except Exception:  # noqa: BLE001
                pass
            _mark_disconnected(hass, mac)
            raise


async def async_send_frames(
    hass: HomeAssistant,
    address: str,
    name: str,
    frames: list[bytes],
) -> bool:
    """Send frames over a cached session if alive, otherwise connect cleanly under connect_lock."""
    if not frames:
        return False

    mac = address.upper()
    store = _get_store(hass)
    store["active_commands"] = int(store.get("active_commands", 0)) + 1
    lock = _get_lock(hass, mac)
    try:
        async with lock:
            last_err: Exception | None = None
            sessions = _get_sessions(hass)

            # Fast path: reuse warm keep-alive session (zero connect / zero handshake!)
            cached = sessions.get(mac)
            if cached is not None and cached.is_usable():
                cached.cancel_idle_timer()
                cached.raw_replies.clear()
                try:
                    outbound: list[bytes] = []
                    for frame in frames:
                        if cached.session is not None:
                            outbound.extend(cached.session.encode(frame))
                        else:
                            outbound.append(frame)
                    write_timeout = max(6.0, len(outbound) * 0.4 + 3.0)
                    await asyncio.wait_for(_write_frames(cached, outbound, flush=False), timeout=write_timeout)
                    _schedule_idle(hass, mac, cached)
                    _LOGGER.info(
                        "Govee Local BLE: sent %d frame(s) (%d pkts) to %s (%s) "
                        "[first=%s, last=%s, auth=%s, reused=True, mtu=%d]",
                        len(frames),
                        len(outbound),
                        name,
                        mac,
                        frames[0][:5].hex().upper(),
                        frames[-1][:5].hex().upper(),
                        cached.session.mode if cached.session is not None else "plain",
                        cached.mtu_size,
                    )
                    return True
                except Exception as err:  # noqa: BLE001
                    last_err = err
                    _LOGGER.debug(
                        "Govee Local BLE: reused session write failed for %s (%s): %s; reconnecting",
                        name,
                        mac,
                        err,
                    )
                    await _close_session(hass, mac, cached)
            elif cached is not None:
                await _close_session(hass, mac, cached)

            for attempt, use_cache in enumerate((True, False), start=1):
                new_cached: _CachedSession | None = None
                try:
                    new_cached = await _open_session(
                        hass,
                        mac,
                        name,
                        use_cache=use_cache,
                        keep_alive=True,
                        connect_timeout=10.0,
                        max_attempts=2,
                    )
                    if new_cached is None:
                        return False

                    new_cached.cancel_idle_timer()
                    new_cached.raw_replies.clear()
                    outbound = []
                    for frame in frames:
                        if new_cached.session is not None:
                            outbound.extend(new_cached.session.encode(frame))
                        else:
                            outbound.append(frame)

                    write_timeout = max(6.0, len(outbound) * 0.4 + 3.0)
                    await asyncio.wait_for(
                        _write_frames(new_cached, outbound, flush=False),
                        timeout=write_timeout,
                    )
                    _schedule_idle(hass, mac, new_cached)

                    decoded_replies: list[str] = []
                    for pkt in new_cached.raw_replies:
                        if new_cached.session is not None:
                            decoded = new_cached.session.decode(pkt)
                            if decoded is not None:
                                decoded_replies.append(decoded.hex().upper())
                            continue
                        decoded_replies.append(pkt.hex().upper())

                    _LOGGER.info(
                        "Govee Local BLE: sent %d frame(s) (%d pkts) to %s (%s) "
                        "[first=%s, last=%s, auth=%s, reused=False, marker=%s, mtu=%d, attempt=%d, notify=%s, hs_rx=%s, replies=%s]",
                        len(frames),
                        len(outbound),
                        name,
                        mac,
                        frames[0][:5].hex().upper(),
                        frames[-1][:5].hex().upper(),
                        new_cached.session.mode if new_cached.session is not None else "plain",
                        new_cached.marker_hex,
                        new_cached.mtu_size,
                        attempt,
                        new_cached.notify_started,
                        new_cached.hs_rx[:3] or "none",
                        decoded_replies or "none",
                    )
                    return True
                except Exception as err:  # noqa: BLE001
                    last_err = err
                    gatt_info = (
                        _format_gatt_summary(new_cached.client)
                        if new_cached is not None
                        else "not connected"
                    )
                    _LOGGER.warning(
                        "Govee Local BLE write attempt %d failed for %s (%s, cache=%s): %s | chars: %s",
                        attempt,
                        name,
                        mac,
                        use_cache,
                        err,
                        gatt_info,
                    )
                    if new_cached is not None:
                        await _close_session(hass, mac, new_cached)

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

    Reuses an existing keep-alive session when available; otherwise connects briefly
    under poll_lock + connect_lock and disconnects immediately so polling never holds
    a keep-alive slot or blocks user commands.
    """
    mac = address.upper()
    store = _get_store(hass)
    if int(store.get("active_commands", 0)) > 0:
        return None

    poll_lock = _get_poll_lock(hass)
    lock = _get_lock(hass, mac)
    if poll_lock.locked() or lock.locked():
        return None

    async with poll_lock:
        if int(store.get("active_commands", 0)) > 0 or lock.locked():
            return None
        async with lock:
            state: dict[str, int | bool | None] = {"is_on": None, "brightness": None}
            got_power = asyncio.Event()
            got_bri = asyncio.Event()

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

            sessions = _get_sessions(hass)
            cached = sessions.get(mac)
            reused = cached is not None and cached.is_usable()
            active: _CachedSession | None = None
            try:
                if reused and cached is not None:
                    active = cached
                    active.cancel_idle_timer()
                else:
                    active = await _open_session(
                        hass,
                        mac,
                        name,
                        use_cache=True,
                        keep_alive=False,
                        connect_timeout=6.0,
                        max_attempts=1,
                    )
                if active is None:
                    return None

                def _poll_cb(raw: bytes) -> None:
                    if active.session is not None:
                        decoded = active.session.decode(raw)
                        if decoded is not None:
                            _apply_plain_notify(decoded)
                        return
                    _apply_plain_notify(raw)

                active.poll_callback = _poll_cb
                q_power_list = (
                    active.session.encode(build_query_packet(0x01))
                    if active.session is not None
                    else [build_query_packet(0x01)]
                )
                q_bri_list = (
                    active.session.encode(build_query_packet(0x04))
                    if active.session is not None
                    else [build_query_packet(0x04)]
                )

                for pkt in q_power_list:
                    await active.client.write_gatt_char(CHAR_UUID, pkt, response=active.use_response)
                    await asyncio.sleep(FRAME_DELAY_SEC)
                await asyncio.sleep(0.04)
                for pkt in q_bri_list:
                    await active.client.write_gatt_char(CHAR_UUID, pkt, response=active.use_response)
                    await asyncio.sleep(FRAME_DELAY_SEC)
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
                if reused and active is not None:
                    await _close_session(hass, mac, active)
                return None
            finally:
                if active is not None:
                    active.poll_callback = None
                    if reused and active.is_usable():
                        _schedule_idle(hass, mac, active)
                    elif not reused:
                        active.alive = False
                        try:
                            await asyncio.wait_for(active.client.disconnect(), timeout=2.5)
                        except Exception:  # noqa: BLE001
                            pass
                        _mark_disconnected(hass, mac)
