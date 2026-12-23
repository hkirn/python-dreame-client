"""Tests against a simulated Dreamehome server; no network, no account."""

import json
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs

import httpx

from dreame_client import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    DreameCloud,
    NoConnectionError,
    NotConfirmedError,
    RateLimitedError,
    RequestError,
    Session,
)

# values read from a real L10s Ultra Gen 2 (r2469x), consumables made up
ROBOT = {
    (2, 1): 13, (2, 2): 0, (3, 1): 100, (3, 2): 1, (4, 2): 65, (4, 3): 37, (4, 4): 1,
    (4, 23): 3840, (4, 25): 0, (9, 1): 250, (9, 2): 83, (11, 1): 70, (11, 2): 105,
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
        self.action_answer = {"code": 0}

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
                 "online": True, "bindDomain": "10000.mt.eu.iot.dreame.tech:19973"},
                {"did": 8, "model": "dreame.mower.x1"},
            ]}}})
        assert request.url.path == "/dreame-iot-com-10000/device/sendCommand"
        body = json.loads(request.content)
        assert body["sign"]
        if body["data"]["method"] == "action":
            params = body["data"]["params"]
            self.actions.append((params["siid"], params["aiid"]))
            if isinstance(self.action_answer, Exception):
                raise self.action_answer
            return httpx.Response(200, json={"code": 0, "data": {"result": self.action_answer}})
        assert body["data"]["method"] == "get_properties"
        if self.command:
            return self.command
        wanted = body["data"]["params"]
        self.batches.append(len(wanted))
        result = [
            {**p, "code": 0, "value": ROBOT[p["siid"], p["piid"]]}
            if (p["siid"], p["piid"]) in ROBOT else {**p, "code": -1}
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
        self.assertEqual(sum(self.server.batches), 20)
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
        self.server.failures = [httpx.ReadTimeout("x")] * 3
        with self.assertRaises(NoConnectionError):
            await self.cloud().list_vacuums()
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


if __name__ == "__main__":
    unittest.main()
