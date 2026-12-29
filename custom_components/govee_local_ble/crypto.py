"""Session encryption helpers for newer Govee BLE lamps (e701/e702 AES-128-ECB + RC4).

Protocol matches egold555/Govee-Reverse-Engineering (H600B / newer RGBICWW devices):
1. Send encrypt(e7 01 00 ..., PSK) where PSK = b"MakingLifeSmarte".
2. Decrypt e7 01 reply under PSK -> bytes[2:18] is the 16-byte session key.
3. Send encrypt(e7 02 00 ..., PSK) to finalize handshake.
4. All subsequent 20-byte frames (33/A3/AA) are XOR-stamped at byte 19, then
   AES-128-ECB encrypted on bytes 0..15 and RC4 encrypted on bytes 16..19 with the session key.
"""
from __future__ import annotations

PSK = b"MakingLifeSmarte"

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def _aes_ecb_encrypt(key: bytes, block16: bytes) -> bytes:
        enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        return enc.update(block16) + enc.finalize()

    def _aes_ecb_decrypt(key: bytes, block16: bytes) -> bytes:
        dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        return dec.update(block16) + dec.finalize()

    CRYPTO_AVAILABLE = True
except ImportError:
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


def encrypt_packet(plain: bytes | bytearray, key: bytes) -> bytes:
    """Pad to 20 bytes, compute XOR checksum at byte 19, AES-128-ECB [0:16] + RC4 [16:20]."""
    padded = bytearray(plain).ljust(20, b"\x00")[:20]
    padded[19] = compute_xor(padded[:19])
    out = bytearray(20)
    out[:16] = _aes_ecb_encrypt(key, bytes(padded[:16]))
    out[16:20] = rc4_apply(key, padded[16:20])
    return bytes(out)


def decrypt_packet(ciphertext: bytes | bytearray, key: bytes) -> bytes:
    """Decrypt a 20-byte frame: AES-128-ECB [0:16] + RC4 [16:20]."""
    out = bytearray(20)
    out[:16] = _aes_ecb_decrypt(key, bytes(ciphertext[:16]))
    out[16:20] = rc4_apply(key, ciphertext[16:20])
    return bytes(out)


def build_auth_packet(sub_cmd: int) -> bytes:
    """Build plaintext e7 01 or e7 02 handshake frame."""
    frame = bytearray(20)
    frame[0] = 0xE7
    frame[1] = sub_cmd & 0xFF
    return bytes(frame)


def session_key_from_e701(plain: bytes) -> bytes:
    """Extract 16-byte session key from decrypted e7 01 reply."""
    if len(plain) < 18 or plain[0] != 0xE7 or plain[1] != 0x01:
        raise ValueError(f"Expected e701 reply, got {plain[:2].hex()}")
    return bytes(plain[2:18])
