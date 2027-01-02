"""Decodes the map of a robot.

Derived from https://github.com/Tasshack/dreame-vacuum, dreame/map.py
(MIT, Copyright (c) 2022 Tasshack, see licenses/dreame-vacuum.LICENSE).
A map is the floor plan of a home: personal data, do not log or publish it.

All positions are in mm in the coordinates of the robot, y grows upwards.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import json
import re
import struct
import zlib
from dataclasses import dataclass, field, replace
from typing import Any

from . import codes
from ._aes import decrypt_cbc
from .errors import ServerError
from .models import missed_rooms

#: Values of VacuumMap.pixels besides the ids of the rooms
OUTSIDE, FLOOR, WALL = 0, 254, 255
#: map id, frame id, frame type, robot (x, y, angle), station (x, y, angle), grid size (mm),
#: width, height, left, top
_HEADER = struct.Struct("<hhb11h")
_FULL_FRAME = ord("I")
_NO_POSITION = 32767
#: Limit for unpacked data, far more than any home needs
_MAX_SIZE = 32 * 1024 * 1024
_PATH_KINDS = {"S": "sweeping", "W": "sweeping_and_mopping", "M": "mopping"}
#: Unchanged area (pixels) around the map
_MARGIN = 4


@dataclass(frozen=True)
class Position:
    """A place on the map; ``angle`` in degrees, 0 = to the right, counterclockwise."""

    x: int
    y: int
    angle: int = 0


@dataclass(frozen=True)
class Room:
    """A room.

    Attributes:
        id: Number, also used in VacuumMap.pixels.
        name: Name given by the user, "" = none.
        kind: Type like "kitchen", "room" = not set.
        number: Distinguishes rooms of the same kind, starts with 1.
        x: Place inside the room for a label.
        y: See ``x``.
        area: Size in m².
    """

    id: int
    name: str
    kind: str
    number: int
    x: int
    y: int
    area: float


@dataclass(frozen=True)
class Track:
    """A part of the way the robot has driven.

    Attributes:
        kind: "sweeping", "mopping" or "sweeping_and_mopping".
        points: (x, y) of the corners.
    """

    kind: str
    points: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class VacuumMap:
    """Map of one floor.

    Attributes:
        width: Number of pixels per row.
        height: Number of rows.
        grid_size: Size of a pixel in mm.
        left: x of the first column.
        top: y of the first row, which is the lowest one in the drawing.
        rotation: Counterclockwise rotation (0, 90, 180, 270) the user has chosen.
        pixels: One byte per pixel: OUTSIDE, FLOOR (belongs to no room), WALL or the id
            of a room.
        rooms: Rooms sorted by id.
        robot: Position of the robot or None.
        station: Position of the station or None.
        tracks: Way of the current or last cleaning.
        saved: Whether the robot has saved this map and knows where it is on it. Only then
            its rooms can be cleaned one by one.
        active: Ids of the rooms that are cleaned now if VacuumStatus.task is "rooms";
            otherwise those of an earlier cleaning.
        missed: Ids of the rooms the robot did not reach in the cleaning of the map -> why,
            e.g. "blocked_by_door".
    """

    width: int
    height: int
    grid_size: int
    left: int
    top: int
    rotation: int = 0
    pixels: bytes = field(default=b"", repr=False)
    rooms: tuple[Room, ...] = ()
    robot: Position | None = None
    station: Position | None = None
    tracks: tuple[Track, ...] = field(default=(), repr=False)
    saved: bool = False
    active: tuple[int, ...] = ()
    missed: dict[int, str] = field(default_factory=dict)

    @property
    def size(self) -> tuple[int, int]:
        """Width and height of the drawing in pixels, after the rotation."""
        return (self.height, self.width) if self.rotation in (90, 270) else (self.width, self.height)

    def place(self, x: float, y: float) -> tuple[float, float]:
        """Convert a position to the drawing.

        Args:
            x: Position in mm.
            y: Position in mm.

        Returns:
            (pixels from the left, pixels from the top).
        """
        across = (x - self.left) / self.grid_size
        down = self.height - (y - self.top) / self.grid_size
        if self.rotation == 90:
            return down, self.width - across
        if self.rotation == 180:
            return self.width - across, self.height - down
        if self.rotation == 270:
            return self.height - down, across
        return across, down

    def rows(self) -> list[bytes]:
        """Return the pixels as rows of the drawing, from top to bottom."""
        w, data = self.width, self.pixels
        if self.rotation == 90:
            return [data[c::w][::-1] for c in range(w - 1, -1, -1)]
        rows = [data[i:i + w] for i in range(0, len(data), w)]
        if self.rotation == 180:
            return [r[::-1] for r in rows]
        if self.rotation == 270:
            return [data[c::w] for c in range(w)]
        return rows[::-1]

    def png(self, palette: dict[int, tuple[int, int, int, int]]) -> bytes:
        """Draw the pixels as PNG, one image pixel per map pixel.

        Args:
            palette: Value of ``pixels`` -> (red, green, blue, opacity), 0 to 255.
                Missing values are transparent.
        """
        colors = [palette.get(value, (0, 0, 0, 0)) for value in range(256)]

        def chunk(kind: bytes, data: bytes) -> bytes:
            """Build a part of the file.

            Args:
                kind: Four letters.
                data: Content.
            """
            return (struct.pack(">I", len(data)) + kind + data
                    + struct.pack(">I", zlib.crc32(kind + data)))

        header = struct.pack(">IIBBBBB", *self.size, 8, 3, 0, 0, 0)
        image = b"".join(b"\0" + row for row in self.rows())
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                + chunk(b"PLTE", b"".join(bytes(c[:3]) for c in colors))
                + chunk(b"tRNS", bytes(c[3] for c in colors))
                + chunk(b"IDAT", zlib.compress(image)) + chunk(b"IEND", b""))

    def svg(self) -> str:
        """Draw the map with rooms, names, way, robot and station for a web browser."""
        width, height = self.size
        palette = {FLOOR: (222, 226, 230, 255), WALL: (73, 80, 87, 255)}
        palette |= {room.id: _ROOM_COLORS[i % len(_ROOM_COLORS)]
                    for i, room in enumerate(self.rooms)}
        image = base64.b64encode(self.png(palette)).decode()
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width * 4}" height="{height * 4}" font-family="sans-serif">',
            '<rect width="100%" height="100%" fill="#fff"/>',
            f'<image width="{width}" height="{height}" style="image-rendering:pixelated" '
            f'href="data:image/png;base64,{image}"/>',
        ]
        for track in self.tracks:
            points = " ".join("{:.1f},{:.1f}".format(*self.place(*p)) for p in track.points)
            parts.append(f'<polyline points="{points}" fill="none" stroke="#fff" '
                         'stroke-width="0.6" stroke-linejoin="round"/>')
        for position, color, radius in ((self.station, "#2b8a3e", 4), (self.robot, "#c92a2a", 3)):
            if position:
                x, y = self.place(position.x, position.y)
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" fill="{color}" '
                             'stroke="#fff"/>')
        for room in self.rooms:
            x, y = self.place(room.x, room.y)
            text = html.escape(room.name or f"{room.kind.replace('_', ' ')} {room.number}")
            parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="7" text-anchor="middle">'
                         f'{text}</text>')
        return "\n".join([*parts, "</svg>\n"])


_ROOM_COLORS = ((165, 216, 255, 255), (178, 242, 187, 255), (255, 236, 153, 255),
                (255, 201, 201, 255), (208, 191, 255, 255), (153, 233, 242, 255),
                (255, 216, 168, 255), (252, 194, 215, 255))


def _table(convert: Any) -> bytes:
    """Create a table for bytes.translate().

    Args:
        convert: Raw pixel -> value of VacuumMap.pixels.
    """
    return bytes(convert(raw) for raw in range(256))


def _new_format(raw: int) -> int:
    """Convert a pixel of map version 3.

    Args:
        raw: Bits 0-4 room (31 = none), 5-6 wall, 7 carpet.
    """
    room = raw & 0x1F
    return OUTSIDE if not room else WALL if raw & 0x60 else FLOOR if room == 31 else room


def _in_frame(raw: int) -> int:
    """Convert a pixel of a frame that contains the rooms itself.

    Args:
        raw: Bits 2-7 room (61 to 63 special), 0-1 state if there is no room.
    """
    room = raw >> 2
    if room:
        return {63: WALL, 62: FLOOR, 61: FLOOR}.get(room, room)
    return _seen(raw)


def _seen(raw: int) -> int:
    """Convert a pixel of a frame that only tells what the robot has seen.

    Args:
        raw: 1 or 3 = floor, 2 = wall.
    """
    return {1: FLOOR, 2: WALL, 3: FLOOR}.get(raw & 0x3F, OUTSIDE)


def _saved(raw: int) -> int:
    """Convert a pixel of a saved map.

    Args:
        raw: Bits 0-5 room (63 = none), 6 carpet, 7 wall.
    """
    return WALL if raw & 0x80 else _saved_room(raw)


def _saved_room(raw: int) -> int:
    """Convert a pixel of a saved map, walls between rooms belong to a room.

    Args:
        raw: See :func:`_saved`.
    """
    return FLOOR if raw & 0x3F == 63 else raw & 0x3F


_NEW_FORMAT, _IN_FRAME, _SEEN, _SAVED, _SAVED_ROOM = map(
    _table, (_new_format, _in_frame, _seen, _saved, _saved_room))


def _unpack(text: str, key: str | None, iv: str | None) -> bytes:
    """Decode, decrypt and decompress a map.

    Args:
        text: Content of the map file.
        key: Key that came with the file name, None = not encrypted.
        iv: Initial vector of the model.

    Raises:
        ServerError: The content is not usable.
    """
    try:
        text = text.strip()
        if "," in text:
            text, own_key = text.split(",")[:2]
            key = key or own_key
        data = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_")
        if key and iv:
            digest = hashlib.sha256(key.encode()).hexdigest()[:32].encode()
            data = decrypt_cbc(digest, iv.encode(), data)
        return zlib.decompressobj().decompress(data, _MAX_SIZE)
    except (ValueError, binascii.Error, zlib.error):
        # without details, they could contain parts of the map
        raise ServerError("the map cannot be decoded") from None


def decode_map(text: str, model: str, key: str | None = None) -> VacuumMap:
    """Decode a complete map.

    Args:
        text: Content of the map file.
        model: Model id of the robot.
        key: Key that came with the file name, None = not encrypted.

    Raises:
        ServerError: The content is not usable.
    """
    code = model.rpartition(".")[2]
    iv = next((iv for iv, models in codes.MAP_IVS.items() if code in models), None)
    raw = _unpack(text, key, iv)
    try:
        return _crop(_decode(raw, code in codes.MODEL_FEATURES["NEW_MAP_FORMAT"]))
    except (struct.error, ValueError, TypeError, KeyError, IndexError, AttributeError,
            ZeroDivisionError):
        raise ServerError("unexpected format of the map") from None


def _decode(raw: bytes, new_format: bool) -> VacuumMap:
    """Decode an unpacked map.

    Args:
        raw: Header, pixels and JSON.
        new_format: Map version 3.

    Raises:
        ServerError: It is no complete map.
    """
    header = _HEADER.unpack_from(raw)
    if header[2] != _FULL_FRAME:
        raise ServerError("the robot sent only a part of the map")
    grid, width, height, left, top = header[9:]
    end = _HEADER.size + width * height
    if min(grid, width, height) <= 0 or len(raw) < end:
        raise ServerError("unexpected size of the map")
    data = raw[_HEADER.size:end]
    info = json.loads(raw[end:]) if len(raw) > end else {}
    if info.get("origin"):
        left, top = info["origin"][:2]
    base = None
    if info.get("rism"):
        base = _decode(_unpack(info["rism"], None, None), new_format)

    # "ris": 0/1 = without rooms, 2 = has to be laid over the saved map, missing = saved map
    state, in_frame = info.get("ris", -1), info.get("fsm") == 1
    table = (_NEW_FORMAT if new_format else _IN_FRAME if in_frame
             else _SAVED if state not in (0, 1, 2) else _SEEN)
    result = VacuumMap(width, height, grid, left, top, int(info.get("mra") or 0) % 360,
                       data.translate(table))
    names = info.get("seg_inf") or {}
    overlay = state == 2 and not in_frame
    if base:
        restored = info.get("rpur") == 1 or (overlay and not any(data))
        if restored or info.get("us") == 1 or overlay:
            result = _shape(result, base) if restored else _merge(result, base, info["rism"],
                                                                 new_format)
    result = replace(result, rooms=_rooms(result, names, base.rooms if base else ()),
                     tracks=_tracks(info.get("tr") or ""),
                     station=_position(header[6:9], info.get("charger"), info.get("nc")),
                     robot=_position(header[3:6], info.get("robot"), info.get("nr")))
    if base and not result.station:
        result = replace(result, station=base.station)
    if not result.robot and info.get("oc"):
        result = replace(result, robot=result.station)
    # "ris" 1: as 2 in the station; "risp" 0: new map, "suw" 5 or 6: temporary map
    saved = state == 2 or (state == 1 and base is not None and bool(info.get("oc")))
    temporary = info.get("suw") in (5, 6) and info.get("fsm") is None
    chosen = info.get("sa") if isinstance(info.get("sa"), list) else []
    known = {room.id for room in result.rooms}
    active = tuple(entry[0] for entry in chosen
                   if isinstance(entry, list) and entry and entry[0] in known)
    missed = {room: reason for room, reason in missed_rooms(info.get("area_clean_detail")).items()
              if room in known}
    return replace(result, active=active, missed=missed,
                   saved=saved and not temporary and info.get("risp") != 0)


def _shape(new: VacuumMap, base: VacuumMap) -> VacuumMap:
    """Take over the pixels of another map.

    Args:
        new: Map that gives everything else.
        base: Map with the pixels.
    """
    return replace(new, width=base.width, height=base.height, grid_size=base.grid_size,
                   left=base.left, top=base.top, pixels=base.pixels)


def _merge(new: VacuumMap, base: VacuumMap, raw: str, new_format: bool) -> VacuumMap:
    """Lay what the robot sees now over the saved map.

    Args:
        new: What the robot sees.
        base: Decoded saved map.
        raw: The same packed.
        new_format: Map version 3.
    """
    grid = base.grid_size
    left, top = min(new.left, base.left), min(new.top, base.top)
    width = max((m.left - left) // grid + m.width for m in (new, base))
    height = max((m.top - top) // grid + m.height for m in (new, base))
    if width * height > _MAX_SIZE or new.grid_size != grid:
        raise ServerError("unexpected size of the map")
    pixels = base.pixels
    if not new_format:
        # here the borders of the rooms are no walls, the robot tells where they are
        data = _unpack(raw, None, None)[_HEADER.size:]
        pixels = data[:len(pixels)].translate(_SAVED_ROOM)
    result = bytearray(width * height)
    for source, layer in ((base, pixels), (new, new.pixels)):
        shift, start = (source.left - left) // grid, (source.top - top) // grid
        for row in range(source.height):
            line = layer[row * source.width:(row + 1) * source.width]
            at = (start + row) * width + shift
            if source is new:
                old = result[at:at + source.width]
                line = bytes(n if n == WALL or not o else o for n, o in zip(line, old))
            result[at:at + source.width] = line
    return replace(new, width=width, height=height, left=left, top=top, pixels=bytes(result))


def _position(header: tuple[int, int, int], exact: Any, missing: Any) -> Position | None:
    """Read the position of robot or station.

    Args:
        header: x, y and angle from the header.
        exact: [x, y] from the JSON or None.
        missing: True if the robot does not know it.
    """
    x, y, angle = header
    if missing or angle == _NO_POSITION or x == y == _NO_POSITION:
        return None
    if isinstance(exact, list) and len(exact) > 1:
        x, y = exact[:2]
    return Position(x, y, angle)


def _rooms(source: VacuumMap, info: dict[str, Any], known: tuple[Room, ...]) -> tuple[Room, ...]:
    """Collect the rooms that are visible on a map.

    Args:
        source: Map with pixels.
        info: Room id -> name, type etc. from the JSON of the robot.
        known: Rooms of the saved map; their names are used.
    """
    rooms = []
    saved = {room.id: room for room in known}
    for number in sorted(set(source.pixels) - {OUTSIDE, FLOOR, WALL}):
        x, y = _label(source, number)
        area = round(source.pixels.count(number) * (source.grid_size / 1000) ** 2, 1)
        if number in saved:
            rooms.append(replace(saved[number], x=x, y=y, area=area))
            continue
        entry = info.get(str(number)) or {}
        name = base64.b64decode(entry.get("name") or "").decode("utf-8", "replace")
        kind = codes.ROOM_TYPES.get(int(entry.get("type") or 0), "room")
        index = number if kind == "room" else int(entry.get("index") or 0) + 1
        rooms.append(Room(number, name, kind, index, x, y, area))
    return tuple(rooms)


def _label(source: VacuumMap, number: int) -> tuple[int, int]:
    """Find a place for the name of a room: the middle of the widest part near its center.

    Args:
        source: Map with pixels.
        number: Room id, has to occur.
    """
    w, best = source.width, (0, 0, 0)
    rows = [y for y in range(source.height) if number in source.pixels[y * w:(y + 1) * w]]
    middle = rows[len(rows) // 4:len(rows) - len(rows) // 4]
    for y in middle:
        for run in re.finditer(re.escape(bytes([number])) + b"+", source.pixels[y * w:(y + 1) * w]):
            # a wide row far from the center is worth less
            value = len(run[0]) - abs(y - rows[len(rows) // 2]) / 2
            if value > best[0] or not best[0]:
                best = (value, (run.start() + run.end()) / 2, y + 0.5)
    return (round(source.left + best[1] * source.grid_size),
            round(source.top + best[2] * source.grid_size))


def _tracks(text: str) -> tuple[Track, ...]:
    """Decode the way of the robot.

    Args:
        text: Letters with coordinates: S, W and M start a new track, L is relative to the
            point before, l goes on at an absolute position.
    """
    tracks: list[tuple[str, list[tuple[int, int]]]] = []
    x = y = 0
    for letter, a, b in re.findall(r"([MWSLl])(-?\d+),(-?\d+)", text):
        x, y = (x + int(a), y + int(b)) if letter == "L" else (int(a), int(b))
        if letter in _PATH_KINDS:
            tracks.append((_PATH_KINDS[letter], []))
        elif not tracks:
            tracks.append(("sweeping", []))
        tracks[-1][1].append((x, y))
    return tuple(Track(kind, tuple(points)) for kind, points in tracks if len(points) > 1)


def _crop(source: VacuumMap) -> VacuumMap:
    """Remove the empty area around a map except for a small margin.

    Args:
        source: Any map.
    """
    w = source.width
    rows = [source.pixels[i:i + w] for i in range(0, len(source.pixels), w)]
    used = [y for y, row in enumerate(rows) if any(row)]
    if not used:
        return source
    first = min(w - len(rows[y].lstrip(b"\0")) for y in used)
    last = max(len(rows[y].rstrip(b"\0")) for y in used)
    x0, x1 = max(0, first - _MARGIN), min(w, last + _MARGIN)
    y0, y1 = max(0, used[0] - _MARGIN), min(source.height, used[-1] + 1 + _MARGIN)
    return replace(source, width=x1 - x0, height=y1 - y0,
                   left=source.left + x0 * source.grid_size,
                   top=source.top + y0 * source.grid_size,
                   pixels=b"".join(row[x0:x1] for row in rows[y0:y1]))
