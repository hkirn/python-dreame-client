"""Tests against a simulated Dreamehome server; no network, no account."""

import json
import time
import unittest
from dataclasses import replace
from unittest import mock
from urllib.parse import parse_qs

import httpx

from dreame_client import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    DreameCloud,
    NoAnswerError,
    NoConnectionError,
    NotConfirmedError,
    NotSupportedError,
    RateLimitedError,
    RequestError,
    ServerError,
    Session,
)

# values read from a real L10s Ultra Gen 2 (r2469x), consumables made up
ROBOT = {
    (2, 1): 13, (2, 2): 0, (3, 1): 100, (3, 2): 1, (4, 2): 65, (4, 3): 37, (4, 4): 1,
    (4, 23): 3840, (4, 26): 0,
    (4, 50): '[{"k":"SmartHost","v":0},{"k":"SuctionMax","v":1}]', (4, 25): 0, (9, 1): 250, (9, 2): 83, (11, 1): 70, (11, 2): 105,
}


class FakeServer:
    """Simulated cloud with one robot and one other device."""

    def __init__(self):
        """Create the server with working defaults."""
        self.logins = []            # grant types in order
        self.valid_token = None
        self.refresh_ok = True
        self.password_ok = True
        self.failures = []          # answers or exceptions sent before the normal ones
        self.command = None         # replacement for the answer of the robot
        self.batches = []
        self.actions = []           # (siid, aiid) of received commands
        self.parameters = []        # their parameters
        self.action_answer = {"code": 0}
        self.robot = dict(ROBOT)
        self.changes = []           # (siid, piid, value) of received settings
        self.change_answer = None   # replacement for the answer, or an exception

    def __call__(self, request):
        """Answer a request."""
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        assert request.url.host == "eu.iot.dreame.tech" and request.url.port == 13267
        if request.url.path == "/dreame-auth/oauth/token":
            return self._login(parse_qs(request.content.decode()))
        if request.headers.get("dreame-auth") != self.valid_token:
            return httpx.Response(401, json={"code": 401})
        if request.url.path.endswith("/device/listV2"):
            return httpx.Response(200, json={"code": 0, "data": {"page": {"records": [
                {"did": 7, "model": "dreame.vacuum.r2469x", "customName": "Robbi", "ver": "4.3.9_1642",
                 "online": True, "bindDomain": "10000.mt.eu.iot.dreame.tech:19973", "masterUid": "U1"},
                {"did": 8, "model": "dreame.mower.x1"},
            ]}}})
        assert request.url.path == "/dreame-iot-com-10000/device/sendCommand"
        body = json.loads(request.content)
        assert body["sign"]
        if body["data"]["method"] == "action":
            params = body["data"]["params"]
            self.actions.append((params["siid"], params["aiid"]))
            self.parameters.append(params["in"])
            if isinstance(self.action_answer, Exception):
                raise self.action_answer
            return httpx.Response(200, json={"code": 0, "data": {"result": self.action_answer}})
        if body["data"]["method"] == "set_properties":
            [params] = body["data"]["params"]
            assert params["did"] == "7"
            self.changes.append((params["siid"], params["piid"], params["value"]))
            if isinstance(self.change_answer, Exception):
                raise self.change_answer
            if isinstance(self.change_answer, httpx.Response):
                return self.change_answer
            answer = self.change_answer or [{**params, "code": 0}]
            if not self.change_answer and params["piid"] != 50:
                self.robot[params["siid"], params["piid"]] = params["value"]
            return httpx.Response(200, json={"code": 0, "data": {"result": answer}})
        assert body["data"]["method"] == "get_properties"
        if self.command:
            return self.command
        wanted = body["data"]["params"]
        self.batches.append(len(wanted))
        result = [
            {**p, "code": 0, "value": self.robot[p["siid"], p["piid"]]}
            if (p["siid"], p["piid"]) in self.robot else {**p, "code": -1}
            for p in wanted
        ]
        return httpx.Response(200, json={"code": 0, "data": {"result": result}})

    def _login(self, form):
        """Answer a login or a token renewal."""
        grant = form["grant_type"][0]
        self.logins.append(grant)
        if not (self.password_ok if grant == "password" else self.refresh_ok):
            return httpx.Response(400, json={"error_description": "refused"})
        self.valid_token = f"token{len(self.logins)}"
        return httpx.Response(200, json={
            "access_token": self.valid_token, "refresh_token": "r", "expires_in": 7200,
            "region": "eu", "lang": "de", "country": "DE", "tenant_id": "000000"})


def session(seconds=7200):
    """Return a saved session that is valid for the given time."""
    return Session("old", "r", time.time() + seconds)


class ClientTest(unittest.IsolatedAsyncioTestCase):
    """Behaviour of DreameCloud."""

    def setUp(self):
        """Create a server and skip the waiting times."""
        self.server = FakeServer()
        robot = mock.patch("dreame_client.client.ROBOT_RETRY_DELAYS", (0, 0))
        robot.start()
        self.addCleanup(robot.stop)
        patcher = mock.patch("dreame_client.client.RETRY_DELAYS", (0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def cloud(self, password="pw", **kwargs):
        """Create a client that is connected to the simulated server."""
        client = DreameCloud("a@example.org", password,
                             transport=httpx.MockTransport(self.server), **kwargs)
        self.addAsyncCleanup(client.close)
        return client

    async def test_status(self):
        """Login, device list and status work together; requests are split."""
        cloud = self.cloud()
        devices = await cloud.list_vacuums()
        self.assertEqual([(d.name, d.id) for d in devices], [("Robbi", "7")])
        status = await cloud.get_status(devices[0])
        self.assertEqual((status.state, status.battery, status.cleaned_area),
                         ("charging_completed", 100, 37))
        self.assertEqual(status.consumables["main_brush"].percent, 83)
        self.assertNotIn("mop_pad", status.consumables)
        self.assertLessEqual(max(self.server.batches), 15)
        self.assertEqual(sum(self.server.batches), 24)
        self.server.batches.clear()
        fast = await cloud.get_status(devices[0], consumables=False)
        self.assertEqual((fast.state, fast.consumables), (status.state, {}))
        self.assertEqual(self.server.batches, [14])
        self.assertEqual(await cloud.get_consumables(devices[0]), status.consumables)
        self.assertEqual(self.server.batches, [14, 10])
        self.assertEqual((status.max_suction, status.cleangenius, status.room_settings),
                         (True, False, False))
        self.assertEqual(self.server.logins, ["password"])

    async def test_expiring_token_is_renewed_and_reported(self):
        """The refresh token is used before the end; the new session is passed on."""
        saved = []
        cloud = self.cloud(None, session=session(60), on_session=saved.append)
        await cloud.list_vacuums()
        self.assertEqual(self.server.logins, ["refresh_token"])
        self.assertEqual(saved[0].access_token, "token1")

    async def test_refused_token_is_renewed(self):
        """HTTP 401 leads to one renewal and a repetition."""
        self.assertEqual(len(await self.cloud(None, session=session()).list_vacuums()), 1)
        self.assertEqual(self.server.logins, ["refresh_token"])

    async def test_password_after_refused_refresh(self):
        """The password is used if the refresh token is refused."""
        self.server.refresh_ok = False
        await self.cloud(session=session(0)).list_vacuums()
        self.assertEqual(self.server.logins, ["refresh_token", "password"])

    async def test_no_password_after_refused_refresh(self):
        """Without a password the caller has to log in again."""
        self.server.refresh_ok = False
        with self.assertRaises(AuthError):
            await self.cloud(None, session=session(0)).list_vacuums()

    async def test_refused_password_is_sent_only_once(self):
        """A wrong password is not repeated, so the account is not locked."""
        self.server.password_ok = False
        cloud = self.cloud()
        for _ in range(2):
            with self.assertRaises(AuthError):
                await cloud.list_vacuums()
        self.assertEqual(self.server.logins, ["password"])

    async def test_temporary_failures_are_repeated(self):
        """One 503 and one network error are bridged."""
        self.server.failures = [httpx.Response(503), httpx.ConnectError("x")]
        self.assertEqual(len(await self.cloud().list_vacuums()), 1)

    async def test_permanent_failures(self):
        """Network errors and 429 become errors of the library."""
        for failure, error in ((httpx.ReadTimeout, NoAnswerError),
                               (httpx.ConnectTimeout, NoConnectionError),
                               (httpx.ConnectError, NoConnectionError)):
            self.server.failures = [failure("x")] * 3
            with self.assertRaises(NoConnectionError) as caught:
                await self.cloud().list_vacuums()
            self.assertIs(type(caught.exception), error)
        self.server.failures = [httpx.Response(429)]
        with self.assertRaises(RateLimitedError):
            await self.cloud().list_vacuums()

    async def test_robot_errors(self):
        """No result means unavailable; error codes are passed on."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        self.server.command = httpx.Response(200, json={"code": 0, "data": None, "success": True})
        with self.assertRaises(DeviceUnavailableError):
            await cloud.get_status(device)
        self.server.command = httpx.Response(200, json={"code": 123, "msg": "offline"})
        with self.assertRaises(RequestError) as caught:
            await cloud.get_status(device)
        self.assertEqual(caught.exception.code, 123)

    async def test_commands(self):
        """Every command sends its action once."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        for command in (cloud.start, cloud.pause, cloud.stop, cloud.return_to_dock, cloud.locate):
            await command(device)
        self.assertEqual(self.server.actions, [(2, 1), (2, 2), (4, 2), (3, 1), (7, 1)])

    async def test_command_is_not_repeated(self):
        """After a timeout or 503 it is unclear whether the robot got the command."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        self.server.action_answer = httpx.ReadTimeout("x")
        with self.assertRaises(NotConfirmedError):
            await cloud.start(device)
        self.assertEqual(len(self.server.actions), 1)
        self.server.action_answer = None
        with self.assertRaises(NotConfirmedError):
            await cloud.start(device)
        self.assertEqual(len(self.server.actions), 2)
        self.server.failures = [httpx.Response(503)]
        with self.assertRaises(NotConfirmedError):
            await cloud.start(device)
        self.assertEqual((len(self.server.actions), self.server.failures), (2, []))

    async def test_unreachable_robot(self):
        """Code 80001: reading is repeated, for changes the result is unclear."""
        cloud = self.cloud()
        [device] = await cloud.list_vacuums()
        failure = httpx.Response(200, json={"code": 80001, "msg": "offline"})
        self.server.failures = [failure] * 2
        self.assertEqual((await cloud.get_status(device)).battery, 100)
        self.server.failures = [failure] * 3
        with self.assertRaises(DeviceUnavailableError):
            await cloud.get_status(device)
        self.server.failures = [failure]
        with self.assertRaises(NotConfirmedError):
            await cloud.pause(device)
        self.server.change_answer = failure
        with self.assertRaises(NotConfirmedError):
            await cloud.set_suction(device, "quiet")
        self.assertEqual((self.server.actions, len(self.server.changes)), ([], 1))

    async def test_command_after_refused_token(self):
        """A command refused because of the token is sent again after the renewal."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        self.server.valid_token = "other"
        await cloud.locate(device)
        self.assertEqual(self.server.actions, [(7, 1)])

    async def test_refused_command(self):
        """The error code of the robot is passed on."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        self.server.action_answer = {"code": -9999}
        with self.assertRaises(CommandError) as caught:
            await cloud.start(device)
        self.assertEqual(caught.exception.code, -9999)

    async def test_cleaning_mode(self):
        """Only the mode changes; the settings packed with it stay. No needless request."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        self.server.robot[4, 23] = (2 << 16) | 3840 | 0b100     # humidity, interval, unknown bit
        for mode, bits in (("sweeping", 2), ("mopping", 1), ("mopping_after_sweeping", 3),
                           ("mopping_after_sweeping", 3), ("sweeping_and_mopping", 0)):
            await cloud.set_cleaning_mode(device, mode)
            self.assertEqual(self.server.robot[4, 23], (2 << 16) | 3840 | 0b100 | bits)
            self.assertEqual((await cloud.get_status(device)).cleaning_mode, mode)
        self.assertEqual(len(self.server.changes), 4)

    async def test_suction(self):
        """The maximum suction is switched off first, but only if it is on."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        await cloud.set_suction(device, "turbo")
        self.server.robot[4, 50] = "broken"
        await cloud.set_suction(device, "quiet")
        self.assertEqual(self.server.changes, [
            (4, 50, '{"k":"SuctionMax","v":0}'), (4, 4, 3), (4, 4, 0)])

    async def test_mop_humidity(self):
        """Only "wet" needs a look at the washing interval, which is never changed."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        for level, value in (("slightly_dry", 5), ("moist", 16), ("wet", 27)):
            await cloud.set_mop_humidity(device, level)
            status = await cloud.get_status(device, consumables=False)
            self.assertEqual((status.mop_humidity, status.wetness), (level, value))
        self.assertEqual(self.server.changes, [(28, 1, 5), (28, 1, 16), (28, 1, 27)])
        self.assertLessEqual(max(self.server.batches), 15)
        self.server.changes.clear()
        self.server.robot[4, 23] = 25 << 8
        for kind, allowed in ((1, True), (4, True), (2, False), (3, False), (0, False)):
            self.server.robot[4, 50] = json.dumps([{"k": "BackWashType", "v": kind}])
            self.server.changes.clear()
            if allowed:
                await cloud.set_mop_humidity(device, "wet")
            else:
                with self.assertRaises(NotSupportedError):
                    await cloud.set_mop_humidity(device, "wet")
            self.assertEqual(len(self.server.changes), allowed)
        self.server.changes.clear()
        del self.server.robot[4, 23]
        with self.assertRaises(NotSupportedError):
            await cloud.set_mop_humidity(device, "wet")
        with self.assertRaises(NotSupportedError):
            await cloud.set_mop_humidity(replace(device, model="dreame.vacuum.new"), "moist")
        self.assertEqual(self.server.changes, [])

    async def test_continue_washing(self):
        """Old firmware continues with START, all others with a station task."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        await cloud.continue_washing(device)
        await cloud.continue_washing(replace(device, firmware=None))
        await cloud.continue_washing(replace(device, firmware="4.3.9_1037"))
        self.assertEqual(self.server.actions, [(4, 4), (4, 4), (2, 1)])
        self.assertEqual(self.server.parameters,
                         [[{"piid": 10, "value": "1,1"}], [{"piid": 10, "value": "1,1"}], []])

    async def test_station_and_warning(self):
        """Commands with a parameter are sent once; unfit ones are not sent."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        await cloud.start_station_cleaning(device)
        await cloud.clear_warning(device, 114)
        self.assertEqual(self.server.actions, [(4, 4), (4, 3)])
        self.assertEqual(self.server.parameters,
                         [[{"piid": 10, "value": "5,1"}], [{"piid": 10, "value": "[114]"}]])
        # an older firmware would ignore the parameter and wash the mops
        for wrong in ({"firmware": "4.3.9_1037"}, {"firmware": None}, {"firmware": ""},
                      {"model": "dreame.vacuum.new"}):
            with self.assertRaises(NotSupportedError):
                await cloud.start_station_cleaning(replace(device, **wrong))
        for number in (0, 69, 107):
            with self.assertRaises(NotSupportedError):
                await cloud.clear_warning(device, number)
        self.server.action_answer = httpx.ReadTimeout("x")
        with self.assertRaises(NotConfirmedError):
            await cloud.start_station_cleaning(device)
        self.assertEqual(len(self.server.actions), 3)

    async def test_impossible_settings(self):
        """Unknown names, models and missing values send nothing."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        for method in (cloud.set_cleaning_mode, cloud.set_suction, cloud.set_mop_humidity):
            with self.assertRaises(ValueError):
                await method(device, "fly")
        with self.assertRaises(NotSupportedError):
            await cloud.set_cleaning_mode(replace(device, model="dreame.vacuum.new"), "mopping")
        del self.server.robot[4, 23]
        with self.assertRaises(NotSupportedError):
            await cloud.set_cleaning_mode(device, "mopping")
        self.assertEqual(self.server.changes, [])

    async def test_setting_errors(self):
        """A setting is not repeated; refused and unclear are told apart."""
        cloud = self.cloud()
        device = (await cloud.list_vacuums())[0]
        for answer, error in ((httpx.ReadTimeout("x"), NotConfirmedError),
                              ([{"code": -1}], CommandError), ([{}], NotConfirmedError)):
            self.server.changes.clear()
            self.server.change_answer = answer
            with self.assertRaises(error):
                await cloud.set_cleaning_mode(device, "mopping")
            self.assertEqual(len(self.server.changes), 1)

    async def test_request_info(self):
        """Every attempt is reported, without personal data."""
        infos = []
        cloud = self.cloud(on_request=infos.append)
        self.server.failures = [httpx.ReadTimeout("a@example.org")]
        device = (await cloud.list_vacuums())[0]
        await cloud.set_suction(device, "strong")
        await cloud.locate(device)
        self.server.command = httpx.Response(200, json={"code": 0, "data": None})
        with self.assertRaises(DeviceUnavailableError):
            await cloud.get_status(device)
        self.server.failures = [httpx.Response(503, text="secret")] * 3
        with self.assertRaises(ServerError):
            await cloud.list_vacuums()
        silent = "HTTP 200, code 0, no answer of the robot"
        done = "HTTP 200, code 0, robot code 0"
        self.assertEqual([(i.name, i.result, i.attempt) for i in infos], [
            ("login", "ReadTimeout", 1), ("login", "HTTP 200", 2),
            ("list_vacuums", "HTTP 200, code 0", 1),
            ("get_properties", done, 1),
            ('set_properties 4.50={"k":"SuctionMax","v":0}', done, 1),
            ("set_properties 4.4=2", done, 1), ("action 7.1", done, 1),
            *[("get_properties", silent, 1)] * 3,
            *(("list_vacuums", "HTTP 503", n) for n in (1, 2, 3))])
        self.assertTrue(all(i.seconds >= 0 for i in infos))

    async def test_timeouts(self):
        """Only reading is given up early; logins and changes get more time."""
        limits = []

        def server(request):
            """Remember the limit."""
            limits.append(request.extensions["timeout"]["read"])
            return self.server(request)

        cloud = DreameCloud("a@example.org", "pw", timeout=20, read_timeout=5,
                            transport=httpx.MockTransport(server))
        self.addAsyncCleanup(cloud.close)
        device = (await cloud.list_vacuums())[0]
        await cloud.set_cleaning_mode(device, "mopping")
        await cloud.locate(device)
        self.assertEqual(limits, [20, 5, 5, 20, 20])


if __name__ == "__main__":
    unittest.main()
