"""The command dreame-status with a simulated cloud."""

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

from dreame_cloud import cli
from dreame_cloud.client import DreameCloud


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
            mock.patch.object(cli.getpass, "getpass", self.getpass),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *args):
        """Run the command; returns exit code, stdout and stderr."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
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


if __name__ == "__main__":
    unittest.main()
