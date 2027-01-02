"""Tests of the map with an invented home; no network, no account."""

import io
import json
import pathlib
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import httpx
from Crypto.Cipher import AES

import home
from dreame_client import (
    FLOOR,
    OUTSIDE,
    WALL,
    Device,
    DreameCloud,
    NoConnectionError,
    ServerError,
    Session,
    cli,
    codes,
)
from dreame_client._aes import decrypt_cbc
from dreame_client.map import decode_map

MODEL = "dreame.vacuum.r2469x"
IV = next(iv for iv, models in codes.MAP_IVS.items() if "r2469x" in models)
ROBOT = Device("7", "Robbi", MODEL, "4.3.9_1642", True, "10000.mt.eu.iot.dreame.tech:19973")
URL = "https://files.example/map?signature=secret"


class AesTest(unittest.TestCase):
    """Decryption."""

    def test_reference(self):
        """Compare with another implementation."""
        for size in (16, 32):
            key, iv, data = bytes(range(size)), bytes(range(16)), bytes(range(160))
            self.assertEqual(decrypt_cbc(key, iv, data),
                             AES.new(key, AES.MODE_CBC, iv).decrypt(data))

    def test_wrong_length(self):
        """Refuse incomplete blocks."""
        with self.assertRaises(ValueError):
            decrypt_cbc(bytes(32), bytes(16), bytes(15))


class DecodeTest(unittest.TestCase):
    """Decoding; the expected values were compared with the code of the original."""

    def value(self, result, x, y):
        """Return the pixel at a position in mm."""
        g = result.grid_size
        return result.pixels[(y - result.top) // g * result.width + (x - result.left) // g]

    def test_docked(self):
        """The rooms come from the saved map, the robot stands in the station."""
        result = decode_map(home.pack(home.docked()), MODEL)
        self.assertEqual([(r.id, r.name, r.kind, r.number) for r in result.rooms],
                         [(1, "", "kitchen", 1), (2, "Büro <1>", "room", 2)])
        self.assertEqual((result.robot, result.rotation), (result.station, 90))
        for room in result.rooms:
            self.assertEqual(self.value(result, room.x, room.y), room.id)

    def test_cleaning(self):
        """Newly seen floor and walls are added, the way is decoded."""
        result = decode_map(home.pack(home.cleaning()), MODEL)
        self.assertEqual((result.robot.x, result.robot.y, result.robot.angle), (100, 200, 90))
        self.assertEqual([(t.kind, t.points) for t in result.tracks], [
            ("sweeping", ((100, 200), (150, 200), (150, 300))),
            ("sweeping_and_mopping", ((-200, 300), (-180, 320)))])
        self.assertEqual({OUTSIDE, FLOOR, WALL, 1, 2}, set(result.pixels))

    def test_other_formats(self):
        """Frames with rooms and the newer format show the same rooms."""
        for raw, model in ((home.with_rooms(), MODEL), (home.new_format(), "dreame.vacuum.r500c")):
            with self.subTest(model):
                result = decode_map(home.pack(raw), model)
                self.assertEqual([r.name for r in result.rooms], ["", "Büro <1>"])

    def test_saved(self):
        """Only a saved map allows cleaning single rooms."""
        self.assertTrue(decode_map(home.pack(home.docked()), MODEL).saved)
        self.assertTrue(decode_map(home.pack(home.cleaning()), MODEL).saved)
        base = {"ris": 2, "rism": home.saved()}
        for info, saved in (({"risp": 0}, False), ({"suw": 5}, False), ({"ris": 0}, False),
                            ({"ris": 1}, False), ({"ris": 1, "oc": 1}, True), ({"suw": 1}, True)):
            with self.subTest(info):
                raw = home.frame(home.seen_pixels(), {**base, **info})
                self.assertEqual(decode_map(home.pack(raw), MODEL).saved, saved)

    def test_active(self):
        """The rooms of the current cleaning; unknown ones and wrong entries are left out."""
        for given, active in (([[2, 1, 1, 2, 1], [1, 1]], (2, 1)), ([[9], [], 3, [1]], (1,)),
                              (None, ()), ("x", ())):
            with self.subTest(given):
                raw = home.frame(home.seen_pixels(), {"ris": 2, "rism": home.saved(), "sa": given})
                self.assertEqual(decode_map(home.pack(raw), MODEL).active, active)

    def test_missed(self):
        """Rooms that were not reached, as list or text; wrong entries are left out."""
        for given, missed in (([[2, 3], [1, 0]], {2: "blocked_by_door"}), ("[[1,5,10,20]]",
                              {1: "blocked_by_obstacle"}), ([[9, 3], [], [1], 4, ["1", 3]], {}),
                              ("", {}), ("{", {}), (None, {}), (7, {})):
            with self.subTest(given):
                raw = home.frame(home.seen_pixels(), {"ris": 2, "rism": home.saved(),
                                                      "area_clean_detail": given})
                self.assertEqual(decode_map(home.pack(raw), MODEL).missed, missed)

    def test_encrypted(self):
        """The key arrives separately or behind the content."""
        text = home.pack(home.docked(), "key", IV)
        plain = decode_map(home.pack(home.docked()), MODEL)
        self.assertEqual(decode_map(text, MODEL, "key"), plain)
        self.assertEqual(decode_map(text + ",key", MODEL), plain)

    def test_unusable(self):
        """Wrong content gives one kind of error without parts of the map."""
        partial = home.pack(home.frame(home.saved_pixels(), {}, "P"))
        short = home.pack(home.docked()[:20])
        for text in ("", "???", home.pack(b""), partial, short,
                     home.pack(home.docked(), "key", IV) + ",other"):
            with self.subTest(text[:5]), self.assertRaises(ServerError) as caught:
                decode_map(text, MODEL)
            self.assertIsNone(caught.exception.__cause__)

    def test_drawing(self):
        """The rotation fits positions and pixels, names are escaped."""
        result = decode_map(home.pack(home.cleaning()), MODEL)
        rows = result.rows()
        self.assertEqual((len(rows[0]), len(rows)), result.size)
        for room in result.rooms:
            x, y = result.place(room.x, room.y)
            self.assertEqual(rows[int(y)][int(x)], room.id)
        self.assertIn("Büro &lt;1&gt;", result.svg())
        self.assertTrue(result.png({}).startswith(b"\x89PNG"))


class CloudTest(unittest.IsolatedAsyncioTestCase):
    """Fetching the map."""

    def setUp(self):
        """Prepare a cloud with an encrypted map file."""
        self.out = [{"piid": 3, "value": "user/7/0,key"}]
        self.files = [httpx.Response(200, text=home.pack(home.docked(), "key", IV))]
        self.asked, self.actions, self.log = [], [], []
        self.later = []             # answers of the robot after the first one
        self.stored = None          # file name the robot reports as a property
        for name in ("RETRY_DELAYS", "MAP_RETRY_DELAYS"):
            patcher = mock.patch(f"dreame_client.client.{name}", (0, 0))
            patcher.start()
            self.addCleanup(patcher.stop)

    def answer(self, request):
        """Answer a request."""
        if request.url.host == "files.example":
            self.assertNotIn("dreame-auth", request.headers)
            self.assertNotIn("authorization", request.headers)
            answer = self.files.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        body = json.loads(request.content)
        if request.url.path.endswith("/getDownloadUrl"):
            self.asked.append(body)
            return httpx.Response(200, json={"code": 0, "data": URL})
        params = body["data"]["params"]
        if body["data"]["method"] == "get_properties":
            return httpx.Response(200, json={"code": 0, "data": {"result": [
                {**params[0], "code": 0, "value": self.stored}]}})
        self.actions.append((params["siid"], params["aiid"], params["in"]))
        out = self.out
        if self.later:
            self.out = self.later.pop(0)
        return httpx.Response(200, json={"code": 0, "data": {
            "result": {"code": 0, "out": out}}})

    async def load(self):
        """Fetch the map."""
        async with DreameCloud("u", session=Session("t", "r", time.time() + 7200),
                               on_request=self.log.append,
                               transport=httpx.MockTransport(self.answer)) as cloud:
            return await cloud.get_map(ROBOT)

    async def test_file(self):
        """The robot names a file, the cloud its address."""
        result = await self.load()
        self.assertEqual(len(result.rooms), 2)
        [(siid, aiid, [value])] = self.actions
        self.assertEqual((siid, aiid, value["piid"]), (6, 1, 2))
        self.assertEqual(json.loads(value["value"]),
                         {"req_type": 1, "frame_type": "I", "force_type": 1})
        self.assertEqual([a["filename"] for a in self.asked], ["user/7/0"])

    async def test_log_is_private(self):
        """Neither file name nor address nor key get into the log."""
        await self.load()
        text = repr(self.log)
        for secret in ("user/7", "example", "secret", "key"):
            self.assertNotIn(secret, text)
        self.assertEqual([i.name for i in self.log], ["request map", "map address", "map file"])

    async def test_direct(self):
        """Small maps come without a file."""
        self.out = [{"piid": 1, "value": home.pack(home.docked())}]
        self.assertEqual(len((await self.load()).rooms), 2)
        self.out = [{"piid": 13, "value": "0," + home.pack(home.docked(), "key", IV) + ",key"}]
        self.assertEqual(len((await self.load()).rooms), 2)
        self.assertEqual(self.asked, [])

    async def test_empty_answer(self):
        """An answer without a map is no final result."""
        empty = [{"piid": 1, "value": ""}, {"piid": 3, "value": ""}]
        self.later, self.out = [empty, self.out], empty
        self.assertEqual(len((await self.load()).rooms), 2)
        self.assertEqual(len(self.actions), 3)

    async def test_stored_name(self):
        """The last file is used if the robot sends no new one."""
        self.stored, self.out = ["user/7/0,key"], []
        self.assertEqual(len((await self.load()).rooms), 2)

    async def test_no_map(self):
        """The error tells what the robot answered."""
        self.out = [{"piid": 1, "value": ""}, {"piid": 5, "value": "123456"}]
        with self.assertRaisesRegex(ServerError, r"code 0, empty fields: 1\)"):
            await self.load()
        self.assertEqual(len(self.actions), 3)

    async def test_failures(self):
        """Temporary failures are repeated, errors do not contain the address."""
        good = self.files[0]
        self.files = [httpx.ConnectError("secret"), httpx.Response(503), good]
        self.assertEqual(len((await self.load()).rooms), 2)
        self.files = [httpx.ConnectError(URL)] * 3
        with self.assertRaises(NoConnectionError) as caught:
            await self.load()
        self.assertNotIn("secret", str(caught.exception))
        self.files = [httpx.Response(404)]
        with self.assertRaises(ServerError):
            await self.load()

    async def test_command(self):
        """dreame-map writes a file only the user can read."""
        async def devices():
            """Return the only robot."""
            return [ROBOT]

        async def load(_device):
            """Return the map."""
            return decode_map(home.pack(home.cleaning()), MODEL)

        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "map.svg"
            path.write_text("old")
            path.chmod(0o644)
            with redirect_stdout(io.StringIO()) as output:
                code = await cli._map(SimpleNamespace(list_vacuums=devices, get_map=load),
                                      SimpleNamespace(vacuum=None, file=str(path)))
            self.assertEqual((code, stat.S_IMODE(path.stat().st_mode)), (0, 0o600))
            self.assertIn("kitchen 1", output.getvalue())
            self.assertTrue(path.read_text(encoding="utf-8").startswith("<svg"))


if __name__ == "__main__":
    unittest.main()
