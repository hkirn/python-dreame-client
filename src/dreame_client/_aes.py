"""AES-128 encryption (FIPS 197) in plain Python, for one header of the cloud requests.

The header is only disguised, not protected: its key is public and the same in every copy
of the Dreamehome app. This avoids a dependency with C code for a few bytes. Do not use it
for real secrets, it is slow and its run time depends on the data.
"""

from __future__ import annotations


def _double(a: int) -> int:
    """Multiply by 2 in the finite field of AES.

    Args:
        a: 0 to 255.
    """
    return (a << 1) ^ (0x11B if a & 0x80 else 0)


def _make_sbox() -> bytes:
    """Calculate the substitution table."""
    box = bytearray(256)
    p = q = 1
    while True:
        p ^= _double(p)                 # times 3
        for shift in (1, 2, 4):         # divided by 3
            q ^= q << shift & 0xFF
        q ^= 0x09 if q & 0x80 else 0
        rotated = q * 0x101             # q twice, to rotate by shifting
        box[p] = (q ^ rotated >> 7 ^ rotated >> 6 ^ rotated >> 5 ^ rotated >> 4 ^ 0x63) & 0xFF
        if p == 1:
            box[0] = 0x63
            return bytes(box)


_SBOX = _make_sbox()


def _round_keys(key: bytes) -> list[bytes]:
    """Derive the 11 round keys.

    Args:
        key: 16 bytes.
    """
    words = [key[i:i + 4] for i in range(0, 16, 4)]
    constant = 1
    for i in range(4, 44):
        word = words[-1]
        if i % 4 == 0:
            word = bytes(_SBOX[b] for b in word[1:] + word[:1])
            word = bytes([word[0] ^ constant]) + word[1:]
            constant = _double(constant)
        words.append(bytes(a ^ b for a, b in zip(words[-4], word)))
    return [b"".join(words[i:i + 4]) for i in range(0, 44, 4)]


def _encrypt_block(keys: list[bytes], block: bytes) -> bytes:
    """Encrypt one block.

    Args:
        keys: Result of :func:`_round_keys`.
        block: 16 bytes.
    """
    state = [a ^ b for a, b in zip(block, keys[0])]
    for number, key in enumerate(keys[1:], 1):
        # substitute the bytes and shift the rows; the state is stored by columns
        state = [_SBOX[state[(i + 4 * (i % 4)) % 16]] for i in range(16)]
        if number < 10:
            mixed = []
            for c in range(0, 16, 4):
                column = state[c:c + 4]
                total = column[0] ^ column[1] ^ column[2] ^ column[3]
                mixed += [column[r] ^ total ^ _double(column[r] ^ column[(r + 1) % 4])
                          for r in range(4)]
            state = mixed
        state = [a ^ b for a, b in zip(state, key)]
    return bytes(state)


def encrypt_ecb(key: bytes, data: bytes) -> bytes:
    """Encrypt with AES-128 in ECB mode and PKCS #7 padding.

    Args:
        key: 16 bytes.
        data: Any length.

    Returns:
        Encrypted data, always longer than ``data`` and a multiple of 16 bytes.

    Raises:
        ValueError: The key has a wrong length.
    """
    if len(key) != 16:
        raise ValueError("the key must have 16 bytes")
    size = 16 - len(data) % 16
    data += bytes([size]) * size
    keys = _round_keys(key)
    return b"".join(_encrypt_block(keys, data[i:i + 16]) for i in range(0, len(data), 16))
