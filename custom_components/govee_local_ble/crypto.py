"""Session encryption helpers for Govee BLE lamps (v1 AES-ECB+RC4 and v2 AES-GCM).

Supports both protocols:
- v1 (e701/e702, AES-128-ECB [0:16] + RC4 [16:20] with PSK = b"MakingLifeSmarte").
- v2 (characteristic 2b12 declares version 2; AES-128-GCM with e711 single-frame
  or e719/e71a split-MTU framing when ATT payload < 50 bytes, e.g. ESPHome proxy).
"""
from __future__ import annotations

import os

PSK = b"MakingLifeSmarte"

V2_HANDSHAKE_KEY = bytes.fromhex("fc03783c7c42cb83e202a1643648aff6")
V2_DEVICE_KEY = bytes.fromhex("ae028b630bae6ecc4bff1b249e22f955")
_V2_HANDSHAKE_MAGIC = b"\xe7\x11"
_V2_SPLIT_HS_MAGIC = b"\xe7\x19"
_V2_SPLIT_DATA_MAGIC = b"\xe7\x1a"
_V2_FINAL = b"\xff"
_V2_IV_SIZE = 8
_V2_NONCE_SIZE = 12
_V2_TAG_SIZE = 16
_V2_SPLIT_TAG_SIZE = 12
_V2_CHUNK_SIZE = 20
_V2_FULL_RESPONSE_SIZE = 2 + 1 + 12 + (8 + 5 + 6) + 16  # 50 bytes
_V2_SPLIT_RESPONSE_SIZE = 2 + 1 + 1 + 12 + (8 + 5 + 6) + 12  # 47 bytes
_V2_SPLIT_DATA_HEADER_SIZE = 2 + 1 + 4  # 7 bytes
_V2_SPLIT_DATA_SIZE = _V2_SPLIT_DATA_HEADER_SIZE + _V2_CHUNK_SIZE + _V2_SPLIT_TAG_SIZE  # 39 bytes

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    def _aes_ecb_encrypt(key: bytes, block16: bytes) -> bytes:
        enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        return enc.update(block16) + enc.finalize()

    def _aes_ecb_decrypt(key: bytes, block16: bytes) -> bytes:
        dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        return dec.update(block16) + dec.finalize()

    def _gcm_seal(key: bytes, nonce: bytes, plain: bytes, aad: bytes, tag_len: int) -> bytes:
        return AESGCM(key).encrypt(nonce, plain, aad)[: len(plain) + tag_len]

    def _gcm_open(key: bytes, nonce: bytes, sealed: bytes, aad: bytes, tag_len: int) -> bytes:
        dec = Cipher(
            algorithms.AES(key),
            modes.GCM(nonce, sealed[-tag_len:], min_tag_length=tag_len),
        ).decryptor()
        dec.authenticate_additional_data(aad)
        return dec.update(sealed[:-tag_len]) + dec.finalize()

    CRYPTO_AVAILABLE = True
    V2_AVAILABLE = True
except ImportError:
    V2_AVAILABLE = False
    try:
        from Crypto.Cipher import AES  # type: ignore[import-not-found]

        def _aes_ecb_encrypt(key: bytes, block16: bytes) -> bytes:
            return AES.new(key, AES.MODE_ECB).encrypt(block16)

        def _aes_ecb_decrypt(key: bytes, block16: bytes) -> bytes:
            return AES.new(key, AES.MODE_ECB).decrypt(block16)

        CRYPTO_AVAILABLE = True
    except ImportError:

        def _aes_ecb_encrypt(key: bytes, block16: bytes) -> bytes:
            raise RuntimeError("No AES library available (expected cryptography or pycryptodome)")

        def _aes_ecb_decrypt(key: bytes, block16: bytes) -> bytes:
            raise RuntimeError("No AES library available (expected cryptography or pycryptodome)")

        CRYPTO_AVAILABLE = False

    def _gcm_seal(key: bytes, nonce: bytes, plain: bytes, aad: bytes, tag_len: int) -> bytes:
        raise RuntimeError("cryptography library required for Govee BLE v2 AES-GCM")

    def _gcm_open(key: bytes, nonce: bytes, sealed: bytes, aad: bytes, tag_len: int) -> bytes:
        raise RuntimeError("cryptography library required for Govee BLE v2 AES-GCM")


def compute_xor(data: bytes | bytearray) -> int:
    res = 0
    for byte in data:
        res ^= byte
    return res & 0xFF


def rc4_apply(key: bytes, data: bytes | bytearray) -> bytes:
    """Apply RC4 keystream (symmetric encrypt/decrypt)."""
    s = list(range(256))
    j = 0
    key_len = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % key_len]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = 0
    j = 0
    out = bytearray(data)
    for n in range(len(out)):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[n] ^= s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def parse_encryption_marker(data: bytes | bytearray) -> int:
    """Parse characteristic 2b12 marker -> encryption version (0=plain, 1=v1, 2=v2)."""
    if not data or len(data) < 2:
        return 0
    fmt = int(data[0])
    if fmt in (1, 2):
        return int(data[1])
    return 0


def encrypt_packet(plain: bytes | bytearray, key: bytes) -> bytes:
    """v1: Pad to 20 bytes, compute XOR checksum at byte 19, AES-128-ECB [0:16] + RC4 [16:20]."""
    padded = bytearray(plain).ljust(20, b"\x00")[:20]
    padded[19] = compute_xor(padded[:19])
    out = bytearray(20)
    out[:16] = _aes_ecb_encrypt(key, bytes(padded[:16]))
    out[16:20] = rc4_apply(key, padded[16:20])
    return bytes(out)


def decrypt_packet(ciphertext: bytes | bytearray, key: bytes) -> bytes:
    """v1: Decrypt a 20-byte frame: AES-128-ECB [0:16] + RC4 [16:20]."""
    out = bytearray(20)
    out[:16] = _aes_ecb_decrypt(key, bytes(ciphertext[:16]))
    out[16:20] = rc4_apply(key, ciphertext[16:20])
    return bytes(out)


def build_auth_packet(sub_cmd: int) -> bytes:
    """v1: Build plaintext e7 01 or e7 02 handshake frame."""
    frame = bytearray(20)
    frame[0] = 0xE7
    frame[1] = sub_cmd & 0xFF
    return bytes(frame)


def session_key_from_e701(plain: bytes) -> bytes:
    """v1: Extract 16-byte session key from decrypted e7 01 reply."""
    if len(plain) < 18 or plain[0] != 0xE7 or plain[1] != 0x01:
        raise ValueError(f"Expected e701 reply, got {plain[:2].hex()}")
    return bytes(plain[2:18])


class V1Session:
    """Unified session wrapper for Govee BLE v1 (AES-ECB + RC4)."""

    mode = "v1"

    def __init__(self, key: bytes) -> None:
        self._key = key

    def encode(self, plain: bytes) -> list[bytes]:
        return [encrypt_packet(plain, self._key)]

    def decode(self, raw: bytes) -> bytes | None:
        if len(raw) < 20:
            return None
        try:
            return decrypt_packet(raw[:20], self._key)
        except Exception:  # noqa: BLE001
            return None


def _v2_derive_key(sku: bytes, mac_wire_order: bytes) -> bytes:
    if len(sku) != 5 or len(mac_wire_order) != 6:
        raise ValueError("Invalid v2 identity lengths")
    material = (sku + mac_wire_order).ljust(16, b"\x00")
    return _aes_ecb_encrypt(V2_DEVICE_KEY, material)


def _v2_split_frame(frame: bytes) -> list[bytes]:
    return [frame[:_V2_CHUNK_SIZE], _V2_FINAL + frame[_V2_CHUNK_SIZE:]]


class _V2SplitAssembly:
    def __init__(self, prefix: bytes, total_size: int) -> None:
        self._prefix = prefix
        self._size = total_size
        self._count = (total_size + _V2_CHUNK_SIZE - 1) // _V2_CHUNK_SIZE
        self._pending = b""
        self._next = 2

    def clear(self) -> None:
        self._pending = b""
        self._next = 2

    def feed(self, frame: bytes) -> bytes | None:
        pending = self._pending
        idx = self._next
        self._pending = b""
        self._next = 2

        if frame.startswith(self._prefix[:2]):
            if len(frame) == _V2_CHUNK_SIZE and frame.startswith(
                self._prefix + bytes((self._count,))
            ):
                self._pending = frame
                return None
            return None
        if not pending or not (1 < len(frame) <= _V2_CHUNK_SIZE + 1):
            return None
        assembled = pending + frame[1:]
        if idx == self._count and frame.startswith(_V2_FINAL) and len(assembled) == self._size:
            return assembled
        if idx < self._count and frame[0] == idx and len(assembled) < self._size:
            self._pending = assembled
            self._next = idx + 1
            return None
        return None


class V2Session:
    """Unified session wrapper for Govee BLE v2 (AES-128-GCM, full or split-MTU)."""

    mode = "v2"

    def __init__(
        self,
        *,
        client_iv: bytes,
        device_iv: bytes,
        key: bytes,
        split_mode: bool,
    ) -> None:
        self._client_iv = client_iv
        self._device_iv = device_iv
        self._key = key
        self._split_mode = split_mode
        self._out_counter = 1
        self._in_counter = 0
        self._assembly = (
            _V2SplitAssembly(_V2_SPLIT_DATA_MAGIC, _V2_SPLIT_DATA_SIZE) if split_mode else None
        )

    def encode(self, plain: bytes) -> list[bytes]:
        padded = bytearray(plain).ljust(20, b"\x00")[:20]
        padded[19] = compute_xor(padded[:19])
        plain20 = bytes(padded)
        counter_bytes = self._out_counter.to_bytes(4, "big")
        self._out_counter += 1
        nonce = self._client_iv + counter_bytes
        if not self._split_mode:
            sealed = _gcm_seal(self._key, nonce, plain20, counter_bytes, _V2_TAG_SIZE)
            return [counter_bytes + sealed]
        aad = _V2_SPLIT_DATA_MAGIC + b"\x02" + counter_bytes
        sealed = _gcm_seal(self._key, nonce, plain20, aad, _V2_SPLIT_TAG_SIZE)
        return _v2_split_frame(aad + sealed)

    def decode(self, raw: bytes) -> bytes | None:
        try:
            if not self._split_mode:
                if len(raw) < 4 + _V2_TAG_SIZE:
                    return None
                counter_bytes = raw[:4]
                counter = int.from_bytes(counter_bytes, "big")
                plain = _gcm_open(
                    self._key,
                    self._device_iv + counter_bytes,
                    raw[4:],
                    counter_bytes,
                    _V2_TAG_SIZE,
                )
            else:
                assert self._assembly is not None
                assembled = self._assembly.feed(raw)
                if assembled is None:
                    return None
                aad = assembled[:_V2_SPLIT_DATA_HEADER_SIZE]
                counter_bytes = aad[-4:]
                counter = int.from_bytes(counter_bytes, "big")
                plain = _gcm_open(
                    self._key,
                    self._device_iv + counter_bytes,
                    assembled[_V2_SPLIT_DATA_HEADER_SIZE:],
                    aad,
                    _V2_SPLIT_TAG_SIZE,
                )
            if counter <= self._in_counter:
                return None
            self._in_counter = counter
            return plain
        except Exception:  # noqa: BLE001
            return None


class V2Handshake:
    """Build v2 handshake requests (e711 full or e719 split-MTU) and parse response."""

    def __init__(self, max_payload: int, client_iv: bytes | None = None) -> None:
        self._client_iv = client_iv if client_iv is not None else os.urandom(_V2_IV_SIZE)
        self._split_mode = max_payload < _V2_FULL_RESPONSE_SIZE
        nonce = os.urandom(_V2_NONCE_SIZE)
        if not self._split_mode:
            aad = _V2_HANDSHAKE_MAGIC + b"\x01" + nonce + bytes((_V2_TAG_SIZE,))
            sealed = _gcm_seal(V2_HANDSHAKE_KEY, nonce, self._client_iv, aad, _V2_TAG_SIZE)
            self._requests = [aad + sealed]
            self._assembly: _V2SplitAssembly | None = None
        else:
            aad = _V2_SPLIT_HS_MAGIC + b"\x01\x02" + nonce + bytes((_V2_SPLIT_TAG_SIZE,))
            sealed = _gcm_seal(V2_HANDSHAKE_KEY, nonce, self._client_iv, aad, _V2_SPLIT_TAG_SIZE)
            self._requests = _v2_split_frame(aad + sealed)
            self._assembly = _V2SplitAssembly(_V2_SPLIT_HS_MAGIC + b"\x00", _V2_SPLIT_RESPONSE_SIZE)

    @property
    def requests(self) -> list[bytes]:
        return self._requests

    def feed(self, raw: bytes) -> V2Session | None:
        if not self._split_mode:
            if len(raw) != _V2_FULL_RESPONSE_SIZE or not raw.startswith(_V2_HANDSHAKE_MAGIC + b"\x00"):
                return None
            aad = raw[:15]
            nonce = raw[3:15]
            plain = _gcm_open(V2_HANDSHAKE_KEY, nonce, raw[15:], aad, _V2_TAG_SIZE)
        else:
            assert self._assembly is not None
            assembled = self._assembly.feed(raw)
            if assembled is None:
                return None
            aad = assembled[:16]
            if not aad.startswith(_V2_SPLIT_HS_MAGIC + b"\x00\x03"):
                return None
            nonce = aad[4:16]
            plain = _gcm_open(V2_HANDSHAKE_KEY, nonce, assembled[16:], aad, _V2_SPLIT_TAG_SIZE)

        device_iv = plain[0:8]
        sku = plain[8:13]
        mac_wire = plain[13:19]
        key = _v2_derive_key(sku, mac_wire)
        return V2Session(
            client_iv=self._client_iv,
            device_iv=device_iv,
            key=key,
            split_mode=self._split_mode,
        )
