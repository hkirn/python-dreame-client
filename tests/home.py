"""Builds maps of an invented home in the format of the robots."""

import base64
import hashlib
import json
import struct
import zlib

WIDTH, HEIGHT = 40, 30


def saved_pixels():
    """Return a saved map: kitchen (1) left, room 2 right, walls around and between."""
    rows = [bytearray(WIDTH) for _ in range(HEIGHT)]
    for y in range(5, 25):
        for x in range(5, 35):
            room = 1 if x < 18 else 2
            border = x in (5, 34) or y in (5, 24) or (x == 18 and not 12 <= y < 16)
            rows[y][x] = 0x80 | room if border else room
    rows[20][30] |= 0x40        # carpet
    return b"".join(rows)


def seen_pixels():
    """Return what the robot sees: floor, a wall and new floor below the known home."""
    rows = [bytearray(WIDTH) for _ in range(HEIGHT)]
    for x in range(10, 25):
        for y in range(2, 10):
            rows[y][x] = 1
    rows[7][12] = 2
    return b"".join(rows)


def frame(pixels, info, kind="I", left=-1000, top=-500, size=(WIDTH, HEIGHT)):
    """Return an unpacked frame; robot at (100, 200) looking at 90°, station at (0, 0)."""
    return (struct.pack("<hhb11h", 3, 1, ord(kind), 100, 200, 90, 0, 0, 0, 50, *size, left, top)
            + pixels + json.dumps(info).encode())


def pack(raw, key=None, iv=None):
    """Compress, encrypt if there is a key, and encode a frame."""
    data = zlib.compress(raw)
    if key:
        from Crypto.Cipher import AES
        from Crypto.Util.Padding import pad

        digest = hashlib.sha256(key.encode()).hexdigest()[:32].encode()
        data = AES.new(digest, AES.MODE_CBC, iv.encode()).encrypt(pad(data, 16))
    return base64.urlsafe_b64encode(data).decode()


ROOMS = {"seg_inf": {"1": {"type": 4, "index": 0},
                     "2": {"type": 0, "name": base64.b64encode("Büro <1>".encode()).decode()}}}
TRACK = "S100,200L50,0L0,100W-200,300L20,20"


def saved():
    """Return the packed saved map."""
    return pack(frame(saved_pixels(), {**ROOMS, "mra": 90}))


def docked():
    """Return the frame of a robot that waits in its station: nothing new seen."""
    return frame(bytes(4), {"ris": 2, "rism": saved(), "mra": 90, "oc": 1, "nr": 1},
                 size=(2, 2))


def cleaning():
    """Return the frame of a robot that is cleaning."""
    return frame(seen_pixels(), {"ris": 2, "rism": saved(), "mra": 90, "tr": TRACK},
                 left=-1200, top=-600)


def with_rooms():
    """Return a frame that contains the rooms itself."""
    pixels = bytes(0 if not p else 63 << 2 if p & 0x80 else (p & 0x3F) << 2
                   for p in saved_pixels())
    return frame(pixels, {"ris": 2, "fsm": 1, "rism": saved(), "mra": 270, "tr": TRACK})


def new_format():
    """Return a frame of map version 3."""
    pixels = bytes(0 if not p else 0x20 | p & 0x1F if p & 0x80 else p & 0x1F
                   for p in saved_pixels())
    return frame(pixels, {**ROOMS, "origin": [-900, -400], "robot": [150, 250]})
