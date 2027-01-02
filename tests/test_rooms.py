"""Cleaning single rooms with a simulated cloud."""

import json
import unittest
from unittest import mock

import home
import test_cli
import test_client
from test_map import MODEL

import httpx

from dreame_client import Device, NotConfirmedError, NotSupportedError, cli
from dreame_client.map import decode_map
from dreame_client.models import rooms_value

ROBOT = Device("7", "Robbi", MODEL, "4.3.9_1642", True, "10000.mt.eu.iot.dreame.tech:19973", "U1")


class RoomsTest(unittest.IsolatedAsyncioTestCase):
    """DreameCloud.clean_rooms"""

    cloud = test_client.ClientTest.cloud
    setUp = test_client.ClientTest.setUp

    async def test_sent(self):
        """The command has the current settings and is sent once."""
        self.server.robot[28, 1] = 27
        await self.cloud().clean_rooms(ROBOT, [2, 1], 2)
        self.assertEqual(self.server.actions, [(4, 1)])
        [[activity, rooms]] = self.server.parameters
        self.assertEqual(activity, {"piid": 1, "value": 18})
        self.assertEqual(rooms["piid"], 10)
        self.assertEqual(json.loads(rooms["value"]),
                         {"selects": [[2, 2, 1, 3, 1], [1, 2, 1, 3, 1]]})

    async def test_not_repeated(self):
        """A missing answer is unclear, the command is not repeated."""
        self.server.action_answer = httpx.ReadTimeout("x")
        with self.assertRaises(NotConfirmedError):
            await self.cloud().clean_rooms(ROBOT, [1])
        self.assertEqual(len(self.server.actions), 1)

    async def test_wrong_values(self):
        """Nothing is sent for wrong rooms or without the settings."""
        for rooms, repeat in (([], 1), ([1, 1], 1), ([0], 1), ([254], 1), (["1"], 1),
                              ([True], 1), ([1], 0), ([1], 4)):
            with self.subTest(rooms=rooms, repeat=repeat), self.assertRaises(ValueError):
                await self.cloud().clean_rooms(ROBOT, rooms, repeat)
        del self.server.robot[4, 4]
        with self.assertRaises(NotSupportedError):
            await self.cloud().clean_rooms(ROBOT, [1])
        self.assertEqual(self.server.actions, [])

    def test_other_models(self):
        """Water volume without station, packed humidity for older stations."""
        def water(values, model="dreame.vacuum.p2008"):
            """Return the number for the humidity."""
            return json.loads(rooms_value(model, {(4, 4): 1, **values}, [5], 1))["selects"][0][3]
        self.assertEqual(water({(4, 5): 2}), 2)
        self.assertEqual(water({(4, 25): 0, (4, 23): 3 << 16 | 15 << 8}), 3)
        self.assertEqual(water({(4, 25): 0}, MODEL), 2)     # as the original
        for values in ({}, {(4, 25): 0, (4, 23): 0}):
            with self.assertRaises(NotSupportedError):
                water(values)


class RoomsCliTest(unittest.TestCase):
    """dreame-control clean-rooms"""

    setUp = test_cli.CliTest.setUp
    run_cli = test_cli.CliTest.run_cli
    control = test_cli.CliTest.control

    def rooms(self, *args, raw=None):
        """Run the command with a map; returns exit code, stdout and stderr."""
        result = decode_map(home.pack(raw or home.docked()), MODEL)
        with mock.patch.object(test_cli.DreameCloud, "get_map",
                               mock.AsyncMock(return_value=result)):
            return self.control("clean-rooms", *args)

    def test_clean(self):
        """The chosen rooms are named and sent."""
        code, out, _ = self.rooms("2,1", "--repeat", "3")
        self.assertEqual((code, self.server.actions), (0, [(4, 1)]))
        self.assertIn("Büro <1>", out)
        self.assertIn("3 times", out)

    def test_refused(self):
        """Nothing is sent for unknown rooms, a busy robot, an error or a new map."""
        new = home.frame(home.saved_pixels(), {"ris": 2, "rism": home.saved(), "risp": 0})
        for args, robot, raw in ((("9",), {}, None), (("1,1",), {}, None), (("1",), {}, new),
                                 (("1",), {(2, 1): 1}, None), (("1",), {(2, 1): 3}, None),
                                 (("1",), {(4, 25): 1}, None), (("1",), {(2, 2): 69}, None)):
            with self.subTest(args=args, robot=robot), mock.patch.dict(self.server.robot, robot):
                code, _, err = self.rooms(*args, raw=raw)
                self.assertEqual(code, 1)
                self.assertIn("Nothing was sent", err)
        for value in ((), ("a",), ("1,",), ("0",)):
            with self.assertRaises(SystemExit):
                self.rooms(*value)
        self.assertEqual(self.server.actions, [])


if __name__ == "__main__":
    unittest.main()
