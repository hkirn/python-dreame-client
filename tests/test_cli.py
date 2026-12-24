"""The commands dreame-status and dreame-control with a simulated cloud."""

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

import httpx
from test_client import FakeServer

from dreame_client import cli
from dreame_client.client import DreameCloud


class CliTest(unittest.TestCase):
    """dreame-status"""

    def setUp(self):
        """Use a temporary config folder and the simulated server."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = FakeServer()

        def cloud(*args, **kwargs):
            """Create a client that is connected to the simulated server."""
            return DreameCloud(*args, transport=httpx.MockTransport(self.server), **kwargs)

        self.getpass = mock.Mock(return_value="secretpw")
        for patcher in (
            mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": folder.name}),
            mock.patch.object(cli, "DreameCloud", cloud),
            mock.patch.object(cli, "SETTLE_SECONDS", 0),
            mock.patch.object(cli.getpass, "getpass", self.getpass),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *args, command=cli.main):
        """Run a command; returns exit code, stdout and stderr."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_text(self):
        """The text shows the values; nothing is saved by default."""
        code, out, _ = self.run_cli("--user", "a@example.org")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"Battery +100 %")
        self.assertRegex(out, r"Main brush +83 %, 250 h left")
        self.assertFalse(cli.session_file().exists())

    def test_json(self):
        """stdout is pure JSON without the device id."""
        code, out, _ = self.run_cli("--user", "a@example.org", "--json")
        data = json.loads(out)
        self.assertEqual((code, data[0]["status"]["battery"]), (0, 100))
        self.assertNotIn("id", data[0])

    def test_saved_login(self):
        """The second call needs no password; the file is private and has none."""
        self.run_cli("--user", "a@example.org", "--save-login")
        path = cli.session_file()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn("secretpw", path.read_text())
        self.server.valid_token = "expired"          # forces a renewal
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.getpass.call_count, 1)
        self.assertEqual(cli.load_login()[2].access_token, self.server.valid_token)
        self.run_cli("--forget-login")
        self.assertFalse(path.exists())

    def test_refused_login(self):
        """A refused password gives exit code 2."""
        self.server.password_ok = False
        self.assertEqual(self.run_cli("--user", "a@example.org")[0], 2)

    def test_unreachable_robot(self):
        """A robot without an answer gives exit code 3."""
        self.server.command = httpx.Response(200, json={"code": 0, "data": None})
        code, out, _ = self.run_cli("--user", "a@example.org")
        self.assertEqual(code, 3)
        self.assertIn("not reachable", out)

    def control(self, *args):
        """Run dreame-control; returns exit code, stdout and stderr."""
        return self.run_cli("--user", "a@example.org", *args, command=cli.control_main)

    def test_control(self):
        """The command is sent and the state is shown."""
        code, out, _ = self.control("locate")
        self.assertEqual((code, self.server.actions), (0, [(7, 1)]))
        self.assertIn("State: charging completed", out)

    def test_settings(self):
        """A setting is sent and read again; wrong values send nothing."""
        code, out, _ = self.control("mode", "sweeping")
        self.assertEqual((code, self.server.changes), (0, [(4, 23, 3842)]))
        self.assertIn("Cleaning mode: sweeping, suction: standard", out)
        self.assertNotIn("CleanGenius", out)
        self.server.robot[4, 26] = 1
        self.assertIn("replace mode, suction and mop humidity", self.control("suction", "quiet")[1])
        self.server.changes.clear()
        for args in (("mode",), ("mode", "quiet"), ("start", "quiet")):
            with self.assertRaises(SystemExit):
                self.control(*args)
        self.assertEqual((self.server.changes, self.server.actions), ([], []))
        self.server.change_answer = [{"code": 0}]       # accepted, but without effect
        self.assertEqual(self.control("suction", "turbo")[0], 1)

    def test_station_and_warning(self):
        """Both read the status first and send nothing if it does not fit."""
        code, out, _ = self.control("clean-station")
        self.assertEqual((code, self.server.actions), (0, [(4, 4)]))
        self.assertEqual(self.server.parameters, [[{"piid": 10, "value": "5,1"}]])
        self.server.actions.clear()
        for key, value in (((3, 2), 2), ((4, 25), 1), ((2, 1), 1)):
            with mock.patch.dict(self.server.robot, {key: value}):
                code, _, err = self.control("clean-station")
                self.assertEqual(code, 1)
                self.assertIn("Nothing was sent", err)
        self.assertEqual(self.control("continue-washing")[0], 1)
        self.assertEqual(self.server.actions, [])
        with mock.patch.dict(self.server.robot, {(4, 25): 4}):
            self.assertEqual(self.control("continue-washing")[0], 0)
        self.assertEqual(self.server.actions, [(4, 4)])
        self.server.actions.clear()
        for number in (0, 69, 107):         # none, an error, a warning that stays
            self.server.robot[2, 2] = number
            self.assertEqual(self.control("clear-warning")[0], 1)
        self.assertEqual(self.server.actions, [])
        self.server.robot[2, 2] = 114
        code, out, _ = self.control("clear-warning")
        self.assertEqual((code, self.server.actions), (0, [(4, 3)]))
        self.assertIn("Warning: clean mop pad (114)", out)
        self.server.robot[28, 1] = 20
        self.assertIn("Mop humidity   moist (20)", self.run_cli("--user", "a@example.org")[1])

    def test_control_errors(self):
        """Wrong names send nothing; unclear and refused have their own codes."""
        self.assertEqual(self.control("start", "--vacuum", "Other")[0], 3)
        self.assertEqual(self.server.actions, [])
        self.server.action_answer = httpx.ReadTimeout("x")
        self.assertEqual(self.control("start")[0], 4)
        self.server.action_answer = {"code": 1}
        self.assertEqual(self.control("start", "--vacuum", "Robbi")[0], 1)
        with self.assertRaises(SystemExit):
            self.control("fly")


if __name__ == "__main__":
    unittest.main()
