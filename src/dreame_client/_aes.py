"""AES (FIPS 197) in plain Python: encryption of one header, decryption of maps.

The header is only disguised, not protected: its key is public and the same in every copy
of the Dreamehome app. This avoids a dependency with C code for a few bytes. Do not use it
for real secrets, it is slow and its run time depends on the data. The keys of the maps come
from the cloud together with them; decrypting them on the own device leaks nothing.
"""

from __future__ import annotations

import struct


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
    """Derive the round keys.

    Args:
        key: 16 bytes (gives 11 round keys) or 32 bytes (15).
    """
    size = len(key) // 4
    count = 4 * (size + 7)
    words = [key[i:i + 4] for i in range(0, len(key), 4)]
    constant = 1
    for i in range(size, count):
        word = words[-1]
        if i % size == 0:
            word = bytes(_SBOX[b] for b in word[1:] + word[:1])
            word = bytes([word[0] ^ constant]) + word[1:]
            constant = _double(constant)
        elif size == 8 and i % size == 4:
            word = bytes(_SBOX[b] for b in word)
        words.append(bytes(a ^ b for a, b in zip(words[-size], word)))
    return [b"".join(words[i:i + 4]) for i in range(0, count, 4)]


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


def _make_inverse_tables() -> tuple[bytes, list[list[int]]]:
    """Calculate the tables for decryption.

    Returns:
        (inverse substitution table, 4 tables that combine it with the inverse mixing of
        the column for a byte in row 0 to 3, results are big-endian words).
    """
    inverse = bytearray(256)
    for value, substitute in enumerate(_SBOX):
        inverse[substitute] = value
    first = []
    for value in inverse:
        two = _double(value)
        four = _double(two)
        eight = _double(four)
        first.append((eight ^ four ^ two) << 24 | (eight ^ value) << 16
                     | (eight ^ four ^ value) << 8 | (eight ^ two ^ value))
    tables = [[word >> 8 * n | word << 32 - 8 * n & 0xFFFFFFFF for word in first]
              for n in range(4)]
    return bytes(inverse), tables


_INVERSE, _MIXED = _make_inverse_tables()


def decrypt_cbc(key: bytes, iv: bytes, data: bytes) -> bytes:
    """Decrypt AES in CBC mode without removing the padding.

    Args:
        key: 16 or 32 bytes.
        iv: Initial vector, 16 bytes.
        data: Encrypted data, a multiple of 16 bytes.

    Returns:
        As many bytes as ``data``.

    Raises:
        ValueError: Wrong length of an argument.
    """
    if len(key) not in (16, 32) or len(iv) != 16 or len(data) % 16:
        raise ValueError("wrong length of key, initial vector or data")
    t0, t1, t2, t3 = _MIXED
    inverse, box = _INVERSE, _SBOX
    rounds = [struct.unpack(">4I", k) for k in reversed(_round_keys(key))]
    # the keys in between have to be mixed too; box undoes the substitution in the tables
    middle = [tuple(t0[box[w >> 24]] ^ t1[box[w >> 16 & 255]] ^ t2[box[w >> 8 & 255]]
                    ^ t3[box[w & 255]] for w in k) for k in rounds[1:-1]]
    f0, f1, f2, f3 = rounds[0]
    l0, l1, l2, l3 = rounds[-1]
    p0, p1, p2, p3 = struct.unpack(">4I", iv)
    result = []
    for c0, c1, c2, c3 in struct.iter_unpack(">4I", data):
        a, b, c, d = c0 ^ f0, c1 ^ f1, c2 ^ f2, c3 ^ f3
        for k0, k1, k2, k3 in middle:
            a, b, c, d = (
                t0[a >> 24] ^ t1[d >> 16 & 255] ^ t2[c >> 8 & 255] ^ t3[b & 255] ^ k0,
                t0[b >> 24] ^ t1[a >> 16 & 255] ^ t2[d >> 8 & 255] ^ t3[c & 255] ^ k1,
                t0[c >> 24] ^ t1[b >> 16 & 255] ^ t2[a >> 8 & 255] ^ t3[d & 255] ^ k2,
                t0[d >> 24] ^ t1[c >> 16 & 255] ^ t2[b >> 8 & 255] ^ t3[a & 255] ^ k3)
        result += (
            (inverse[a >> 24] << 24 | inverse[d >> 16 & 255] << 16
             | inverse[c >> 8 & 255] << 8 | inverse[b & 255]) ^ l0 ^ p0,
            (inverse[b >> 24] << 24 | inverse[a >> 16 & 255] << 16
             | inverse[d >> 8 & 255] << 8 | inverse[c & 255]) ^ l1 ^ p1,
            (inverse[c >> 24] << 24 | inverse[b >> 16 & 255] << 16
             | inverse[a >> 8 & 255] << 8 | inverse[d & 255]) ^ l2 ^ p2,
            (inverse[d >> 24] << 24 | inverse[c >> 16 & 255] << 16
             | inverse[b >> 8 & 255] << 8 | inverse[a & 255]) ^ l3 ^ p3)
        p0, p1, p2, p3 = c0, c1, c2, c3
    return struct.pack(f">{len(result)}I", *result)
