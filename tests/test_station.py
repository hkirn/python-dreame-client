"""Mop washing, station tasks, counters and history with a simulated cloud."""

import json
import pathlib
import tempfile
import unittest
from unittest import mock

import home
import test_cli
import test_client
from test_map import IV, MODEL, URL

import httpx

from dreame_client import (
    Device,
    NoConnectionError,
    NotSupportedError,
    ServerError,
    can_set_mop_washing,
    cli,
    mop_wash_limits,
)
from dreame_client.models import parse_cleaning, parse_status, station_tasks

ROBOT = Device("7", "Robbi", MODEL, "4.3.9_1642", True, "10000.mt.eu.iot.dreame.tech:19973",
               "U1")
#: a robot that waits in its station with mops
RESTING = {(4, 7): 0, (4, 6): 1, (15, 3): 1, (15, 5): 0}
SWITCHES = '[{"k":"BackWashType","v":1},{"k":"SmartHost","v":0}]'


def entry(start, minutes=37, area=65, **extra):
    """Return a recorded cleaning as the cloud sends it.

    Args:
        start: Unix time.
        minutes: Duration.
        area: Cleaned area.
        extra: "p<piid>" -> value of further properties.
    """
    items = {1: 2, 2: minutes, 3: area, 4: 1, 6: 1, 8: start, 13: 1,
             **{int(k[1:]): v for k, v in extra.items()}}
    return {"history": json.dumps([{"piid": p, "value": v} for p, v in items.items()])}


class HistoryServer(test_client.FakeServer):
    """Also knows the history and its map files."""

    def __init__(self):
        """Create a server with two cleanings, one of them recorded twice."""
        super().__init__()
        self.robot.update(RESTING)
        self.robot[4, 50] = SWITCHES
        self.history = [entry(1766000000, p9="ali/map1,secretkey"), entry(1766000000),
                        {"history": "broken"}, entry(1766100000, 3, 4, p13=0, p1=18,
                                                     p10='{"abnormal_end":"[25]","cmc":2}')]
        self.requests = []

    def __call__(self, request):
        """Answer requests for the history and files, leave the rest to the base class."""
        if str(request.url) == URL:
            return httpx.Response(200, text=home.pack(home.cleaning(), "secretkey", IV))
        if request.url.path == "/dreame-user-iot/iotstatus/history":
            self.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"code": 0, "data": {"list": self.history}})
        if request.url.path == "/dreame-user-iot/iotfile/getDownloadUrl":
            self.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"code": 0, "data": URL})
        return super().__call__(request)


class StationTest(unittest.IsolatedAsyncioTestCase):
    """New functions of DreameCloud."""

    cloud = test_client.ClientTest.cloud

    def setUp(self):
        """Create the server."""
        self.server = HistoryServer()

    async def test_mop_washing(self):
        """Kind and interval are changed separately, the other bits stay."""
        cloud = self.cloud()
        await cloud.set_mop_washing(ROBOT, "area", 15)          # is set already
        self.assertEqual(self.server.changes, [])
        await cloud.set_mop_washing(ROBOT, "area", 20)
        self.assertEqual(self.server.changes, [(4, 23, 20 << 8)])
        self.server.changes.clear()
        self.server.robot[4, 23] = 3 << 16 | 15 << 8 | 2
        await cloud.set_mop_washing(ROBOT, "time", 25)
        self.assertEqual(self.server.changes, [
            (4, 50, '{"k":"BackWashType","v":2}'), (4, 23, 3 << 16 | 25 << 8 | 2)])
        self.server.changes.clear()
        await cloud.set_mop_washing(ROBOT, "room")
        self.assertEqual(self.server.changes, [
            (4, 50, '{"k":"BackWashType","v":3}'), (4, 23, 3 << 16 | 2)])

    async def test_mop_washing_refused(self):
        """Nothing is sent if the values do not fit."""
        cloud = self.cloud()
        for kind, interval in (("area", 9), ("area", 36), ("time", 51), ("area", None),
                               ("room", 10), ("never", 1), ("area", True)):
            with self.assertRaises(ValueError):
                await cloud.set_mop_washing(ROBOT, kind, interval)
        self.server.robot[28, 1] = 27                           # wet
        for kind in ("area", "time"):
            with self.assertRaises(ValueError):
                await cloud.set_mop_washing(ROBOT, kind, 21)
        self.server.robot[4, 50] = "[]"
        with self.assertRaises(NotSupportedError):
            await cloud.set_mop_washing(ROBOT, "area", 20)
        other = Device("7", "R", "dreame.vacuum.p2009", None, True, "")
        with self.assertRaises(NotSupportedError):
            await cloud.set_mop_washing(other, "area", 20)
        self.assertEqual(self.server.changes, [])

    async def test_tasks(self):
        """Every task sends its command once."""
        cloud = self.cloud()
        self.assertEqual(await cloud.get_station_tasks(ROBOT), ("empty", "wash", "dry"))
        for task in ("empty", "wash", "dry", "stop_drying"):
            await cloud.start_station_task(ROBOT, task)
        self.assertEqual(self.server.actions, [(15, 1), (4, 4), (4, 4), (4, 4)])
        self.assertEqual(self.server.parameters, [
            [], *([{"piid": 10, "value": v}] for v in ("2,1", "3,1", "3,0"))])
        with self.assertRaises(ValueError):
            await cloud.start_station_task(ROBOT, "fly")

    async def test_wait(self):
        """Ask until the task is reported; a short failure does not matter."""
        cloud = self.cloud()
        states = {"empty": ((15, 5), 0, 1), "wash": ((4, 25), 2, 1), "dry": ((4, 25), 0, 2),
                  "stop_drying": ((4, 25), 2, 0)}
        for task, (key, before, after) in states.items():
            self.server.robot[key] = before
            asked = []

            async def sleep(seconds):
                """Change the state after the second question."""
                asked.append(seconds)
                if len(asked) == 2:
                    self.server.robot[key] = after

            with mock.patch("dreame_client.client.asyncio.sleep", sleep):
                self.assertTrue(await cloud.wait_for_station_task(ROBOT, task), task)
            self.assertEqual(len(asked), 2)
        self.server.robot[4, 25] = 0
        self.assertFalse(await cloud.wait_for_station_task(ROBOT, "wash", timeout=0))
        with mock.patch.object(cloud, "get_properties", side_effect=NoConnectionError("x")):
            self.assertFalse(await cloud.wait_for_station_task(ROBOT, "wash", timeout=0))
        with self.assertRaises(ValueError):
            await cloud.wait_for_station_task(ROBOT, "fly")
        self.assertEqual(self.server.actions, [])

    async def test_old_firmware(self):
        """An old station would wash instead of drying."""
        old = Device("7", "R", MODEL, "4.3.9_1037", True, ROBOT.bind_domain)
        cloud = self.cloud()
        await cloud.start_station_task(old, "wash")
        self.assertEqual(self.server.parameters, [[]])
        with self.assertRaises(NotSupportedError):
            await cloud.start_station_task(old, "dry")
        self.assertEqual(len(self.server.actions), 1)

    async def test_reset(self):
        """Each part has its own action."""
        cloud = self.cloud()
        for name in ("main_brush", "side_brush", "filter", "sensors", "mop_pad"):
            await cloud.reset_consumable(ROBOT, name)
        self.assertEqual(self.server.actions, [(9, 1), (10, 1), (11, 1), (16, 1), (18, 1)])
        with self.assertRaises(ValueError):
            await cloud.reset_consumable(ROBOT, "wheel")

    async def test_history(self):
        """Newest first, without duplicates and unusable entries; the robot is not asked."""
        found = await self.cloud().get_history(ROBOT)
        self.assertEqual([c.start for c in found], [1766100000, 1766000000])
        self.assertEqual(
            (found[0].kind, found[0].result, found[0].reason, found[0].method),
            ("segment_cleaning", "interrupted", "robot_is_stuck_on_step", "cleangenius"))
        self.assertEqual((found[1].area, found[1].minutes, found[1].result, found[1].mop),
                         (65, 37, "completed", True))
        self.assertNotIn("secretkey", repr(found) + json.dumps(found[1].raw))
        self.assertEqual((self.server.requests[0]["uid"], self.server.batches), ("U1", []))
        self.assertEqual(len(await self.cloud().get_history(ROBOT, limit=1)), 1)
        self.server.history = None
        self.assertEqual(await self.cloud().get_history(ROBOT), [])

    async def test_history_map(self):
        """The map of a cleaning is decrypted; without a file there is an error."""
        log = []
        cloud = self.cloud(on_request=log.append)
        newest, oldest = await cloud.get_history(ROBOT)
        result = await cloud.get_cleaning_map(ROBOT, oldest)
        self.assertEqual(len(result.rooms), 2)
        self.assertTrue(result.tracks)
        self.assertEqual(self.server.requests[-1]["filename"], "ali/map1")
        self.assertEqual([i.name for i in log], ["login", "history", "map address", "map file"])
        with self.assertRaises(ServerError):
            await cloud.get_cleaning_map(ROBOT, newest)

    async def test_owner(self):
        """The owner comes from the device list and is not shown."""
        [device] = await self.cloud().list_vacuums()
        self.assertEqual(device.owner, "U1")
        self.assertNotIn("U1", repr(device))
        with self.assertRaises(ServerError):
            await self.cloud().get_history(Device("7", "R", MODEL, None, True, ""))


class RulesTest(unittest.TestCase):
    """Functions without network."""

    def tasks(self, **changes):
        """Return the tasks of a resting robot with changed properties ("p<siid>_<piid>")."""
        values = {(2, 1): 6, (2, 2): 0, (3, 2): 1, (4, 25): 0, **RESTING}
        for key, value in changes.items():
            values[tuple(int(n) for n in key[1:].split("_"))] = value
        return station_tasks(MODEL, values)

    def test_station_tasks(self):
        """Only a resting robot in a free station can be sent a task."""
        self.assertEqual(self.tasks(), ("empty", "wash", "dry"))
        self.assertEqual(self.tasks(p2_1=8, p4_25=2), ("empty", "wash", "stop_drying"))
        for busy in ({"p2_1": 1}, {"p2_1": 9}, {"p2_1": 30}, {"p3_2": 2}, {"p4_7": 1},
                     {"p4_7": None}, {"p4_25": 1}, {"p4_25": 4}, {"p15_5": 1}):
            self.assertEqual(self.tasks(**busy), (), busy)
        self.assertEqual(self.tasks(p15_3=0), ("wash", "dry"))
        self.assertEqual(self.tasks(p4_6=0), ("empty",))
        self.assertEqual(self.tasks(p2_2=69), ("empty", "dry"))         # an error
        self.assertEqual(self.tasks(p2_2=114), ("empty", "wash", "dry"))    # a warning
        self.assertEqual(self.tasks(p4_25=None), ("empty",))            # station without mops

    def test_status(self):
        """Kind and interval in the status."""
        def washing(kind, interval, model=MODEL):
            """Return both fields."""
            status = parse_status(model, {
                (4, 23): 1 << 16 | interval << 8,
                (4, 50): json.dumps([{"k": "BackWashType", "v": kind}])})
            return status.mop_wash_kind, status.mop_wash_interval

        self.assertEqual(washing(1, 15), ("area", 15))
        self.assertEqual(washing(2, 25), ("time", 25))
        self.assertEqual(washing(3, 0), ("room", None))
        self.assertEqual(washing(4, 15), ("intelligent", None))
        self.assertEqual(washing(9, 15), (None, None))
        self.assertEqual(washing(1, 15, "dreame.vacuum.p2009"), (None, None))
        self.assertFalse(can_set_mop_washing("dreame.vacuum.p2009"))
        self.assertEqual(mop_wash_limits(MODEL, "time", 26), (10, 50))
        self.assertEqual(mop_wash_limits(MODEL, "time", 27), (10, 20))

    def test_cleaning(self):
        """Unusable entries are left out, missing values are None."""
        for text in (None, "", "5", "[]", "[5]", '[{"piid":8,"value":"x"}]', '{"a":1}'):
            self.assertIsNone(parse_cleaning(MODEL, text), text)
        found = parse_cleaning(MODEL, '[{"piid":8,"val":1766000000},{"piid":10,"value":"x"},'
                               '{"piid":1,"value":77}]')
        self.assertEqual((found.area, found.mop, found.kind, found.file, found.method),
                         (None, None, "unknown_77", None, None))
        text = entry(1766000000, p10='{"cmc":1}')["history"]
        self.assertEqual(parse_cleaning(MODEL, text).method, "default_mode")
        self.assertEqual(parse_cleaning("dreame.vacuum.p2009", text).method,
                         "customized_cleaning")


class CommandTest(unittest.TestCase):
    """The new commands."""

    run_cli = test_cli.CliTest.run_cli
    control = test_cli.CliTest.control

    def setUp(self):
        """Use the simulated server with a history."""
        test_cli.CliTest.setUp(self)
        self.server = HistoryServer()

    def history(self, *args):
        """Run dreame-history."""
        return self.run_cli("--user", "a@example.org", *args, command=cli.history_main)

    def test_station(self):
        """A task is only sent if it is possible."""
        with mock.patch("dreame_client.client.TASK_POLL_SECONDS", 99):
            code, _, err = self.control("dry-mops")
        self.assertEqual(code, 1)
        self.assertIn("does not confirm it", err)
        code, _, err = self.control("stop-drying")
        self.assertEqual(code, 1)
        self.assertIn("the station can do: empty-dust-box, wash-mops, dry-mops", err)
        self.server.robot[4, 7] = 1
        self.assertIn("nothing", self.control("empty-dust-box")[2])
        self.assertEqual(self.server.actions, [(4, 4)])
        self.server.robot.update({(4, 7): 0, (15, 5): 0})
        with mock.patch("dreame_client.client.station_task_started", return_value=True):
            code, out, _ = self.control("wash-mops")
        self.assertEqual(code, 0)
        self.assertIn("The robot confirms it", out)
        self.assertIn("Mop station: idle", out)

    def test_mop_washing(self):
        """The new value is set, wrong ones are refused."""
        code, out, _ = self.control("mop-washing", "area:20")
        self.assertEqual((code, self.server.changes), (0, [(4, 23, 20 << 8)]))
        self.assertIn("Mop washing: area:20", out)
        self.assertRegex(self.run_cli("--user", "a@example.org")[1], r"Mop washing +area:20")
        self.assertEqual(self.control("mop-washing", "area:99")[0], 1)
        for value in ("area", "room:5", "area:0", "often"):
            with self.assertRaises(SystemExit):
                self.control("mop-washing", value)
        self.assertEqual(len(self.server.changes), 1)

    def test_reset(self):
        """The user has to agree."""
        with mock.patch("builtins.input", return_value=""):
            code, _, err = self.control("reset", "main_brush")
        self.assertEqual((code, self.server.actions), (1, []))
        self.assertIn("83 %, 250 h left", err)
        self.assertEqual(self.control("reset", "sensors")[0], 1)        # not reported
        with mock.patch("builtins.input", return_value="y"):
            self.assertEqual(self.control("reset", "main_brush")[0], 1)     # without effect
            self.assertEqual(self.server.actions, [(9, 1)])
        with self.assertRaises(SystemExit):
            self.control("reset", "wheel")

    def test_history(self):
        """List, JSON and map."""
        code, out, _ = self.history()
        self.assertEqual(code, 0)
        self.assertRegex(out, r"  1  .* 4 m² +3 min  segment cleaning, interrupted, "
                              r"robot is stuck on step, cleangenius, standard, with mops, no map")
        code, out, _ = self.history("--json")
        self.assertEqual(len(json.loads(out)), 2)
        self.assertNotIn("map1", out)
        with tempfile.TemporaryDirectory() as folder:
            file = pathlib.Path(folder, "a.svg")
            self.assertEqual(self.history("--map", "2", str(file))[0], 0)
            self.assertIn("<svg", file.read_text())
            self.assertEqual(self.history("--map", "3", str(file))[0], 1)
            self.assertEqual(self.history("--map", "1", str(file))[0], 1)       # no map


if __name__ == "__main__":
    unittest.main()
