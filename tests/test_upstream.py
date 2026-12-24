"""Comparison with the original code in the git submodule.

Runs single functions of the original without importing its modules, which would
need NumPy, Pillow and others. Skipped if the submodule is not checked out.
"""

import ast
import base64
import hashlib
import json
import pathlib
import sys
import unittest
from random import Random
from typing import Any, Dict
from unittest import mock

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from dreame_client import protocol
from dreame_client._aes import encrypt_ecb
from dreame_client.models import Session, cleaning_mode_value

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import sync_upstream  # noqa: E402

USER = "a+b@example.org"
VISITOR = "0" * 32


def original():
    """Build an object with the request functions of the original.

    Returns:
        (object after its login() with a stubbed network, recorded login requests).
    """
    tree = sync_upstream.parse("dreame/protocol.py")
    names = {"login", "get_api_url", "get_devices", "_api_call", "_s", "_base_headers",
             "_auth_headers", "_spliced", "_signed", "send"}
    source = sync_upstream.find_class(tree, "DreameVacuumDreameHomeCloudProtocol")
    body = [n for n in source.body if isinstance(n, ast.FunctionDef) and n.name in names]
    module = ast.parse("class Original: pass")
    module.body[0].body = body
    clock = mock.Mock()
    clock.time.return_value = 1700000000.123
    from urllib.parse import quote
    import zlib
    scope = {"AES": AES, "pad": pad, "base64": base64, "hashlib": hashlib, "json": json,
             "time": clock, "quote": quote, "zlib": zlib, "Any": Any, "Dict": Dict,
             "_LOGGER": mock.Mock(),
             "DREAME_STRINGS": sync_upstream.constant(tree, "DREAME_STRINGS")}
    exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
    obj = scope["Original"]()
    vars(obj).update(
        _strings=None, _conns={}, _account_type="dreame", _country="eu", _username=USER,
        _password="pässword", _secondary_key=None, _vs=VISITOR, _region=None, _lang=None,
        _ccode=None, _ti=None, _key=None, _domain=None, _did="1", _id=4,
        _host="10000.mt.eu.iot.dreame.tech:19973")
    calls = []

    def http(method, url, headers, data, timeout):
        """Record a login request and accept it."""
        calls.append((method, url, headers, data))
        return 200, json.dumps({
            "access_token": "T", "refresh_token": "aaa.bbb-c_c", "expires_in": 7200, "uid": "u",
            "region": "eu", "lang": "de", "country": "DE", "tenant_id": "000000"}).encode()

    obj._http = http
    assert obj.login()
    return obj, calls


@unittest.skipUnless(sync_upstream.UPSTREAM.is_dir(), "submodule not checked out")
class UpstreamTest(unittest.TestCase):
    """Our requests are identical to those of the original."""

    def setUp(self):
        """Log in with the original code."""
        self.original, self.logins = original()
        self.session = Session("T", "aaa.bbb-c_c", 0, "eu", "de", "DE", "000000")

    def test_login(self):
        """Address, headers and body of the login with password."""
        self.assertEqual(self.logins[0], (
            "POST", protocol.base_url("eu") + protocol.LOGIN_PATH,
            protocol.headers(USER, VISITOR, None, protocol.FORM),
            protocol.password_body(USER, "pässword")))

    def test_renewal(self):
        """Body of the token renewal."""
        self.original.login()
        self.assertEqual(self.logins[1][3], protocol.refresh_body("aaa.bbb-c_c"))

    def test_aes(self):
        """Our AES gives the same as the library that the original uses."""
        random = Random(1)
        for length in range(200):
            key, data = random.randbytes(16), random.randbytes(length)
            self.assertEqual(encrypt_ecb(key, data),
                             AES.new(key, AES.MODE_ECB).encrypt(pad(data, 16)))

    def test_headers(self):
        """Headers of requests after the login."""
        self.assertEqual(protocol.headers(USER, VISITOR, self.session, protocol.JSON),
                         self.original._auth_headers(protocol.JSON))

    def test_requests(self):
        """Addresses and signed bodies of the device list and of get_properties."""
        calls = []
        self.original.request = lambda url, data, *_: calls.append((url, data)) or {
            "code": 0, "data": {"result": []}}
        self.original.get_devices()
        params = [{"did": "0", "siid": 2, "piid": 1}]
        self.original.send("get_properties", params)
        base = protocol.base_url("eu")
        self.assertEqual(calls[0], (base + protocol.DEVICES_PATH, None))
        common = {"did": "1", "id": 5}
        body = protocol.sign(
            {**common, "data": {**common, "method": "get_properties", "params": params}},
            1700000000123)
        self.assertEqual(calls[1][0], base + protocol.command_path(self.original._host))
        self.assertEqual(calls[1][1], json.dumps(body, separators=(",", ":")))

    def test_action(self):
        """Parameters of a command."""
        tree = sync_upstream.parse("dreame/protocol.py")
        source = sync_upstream.find_class(tree, "DreameVacuumProtocol")
        module = ast.parse("class Original: pass")
        module.body[0].body = [n for n in source.body if getattr(n, "name", "") == "action"]
        scope = {"_LOGGER": mock.Mock(), "Any": Any}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        obj = scope["Original"]()
        obj.dreame_cloud, obj.cloud, obj.send = True, mock.Mock(device_id=1), mock.Mock()
        obj.action(7, 1)
        obj.send.assert_called_once_with(
            "action", parameters=protocol.action_params("1", 7, 1), retry_count=mock.ANY)

    def test_cleaning_mode(self):
        """The packed cleaning mode for all modes and mop humidities."""
        source = sync_upstream.find_class(sync_upstream.parse("dreame/device.py"),
                                          "DreameVacuumDevice")
        module = ast.parse("class DreameVacuumDevice: pass")
        names = {"split_group_value", "combine_group_value", "_update_cleaning_mode"}
        module.body[0].body = [n for n in source.body if getattr(n, "name", "") in names]
        scope = {"DreameVacuumProperty": mock.Mock()}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        obj = scope["DreameVacuumDevice"]()
        obj.capability = mock.Mock(self_wash_base=True, mop_pad_lifting=True)
        numbers = {"sweeping": 0, "mopping": 1, "sweeping_and_mopping": 2,
                   "mopping_after_sweeping": 3}
        for humidity in (1, 2, 3):
            for old in range(4):
                current = humidity << 16 | 15 << 8 | old
                obj.get_property = lambda prop: current
                obj.set_property = lambda prop, value: value
                for mode, number in numbers.items():
                    self.assertEqual(
                        cleaning_mode_value("dreame.vacuum.r2469x", current, mode),
                        obj._update_cleaning_mode(number))

    def test_set_property(self):
        """Parameters to change a property."""
        source = sync_upstream.find_class(sync_upstream.parse("dreame/protocol.py"),
                                          "DreameVacuumProtocol")
        module = ast.parse("class Original: pass")
        module.body[0].body = [n for n in source.body
                               if getattr(n, "name", "") in ("set_property", "_set_properties")]
        scope = {"_LOGGER": mock.Mock(), "Any": Any}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        obj = scope["Original"]()
        obj.dreame_cloud, obj.cloud, obj.send = True, mock.Mock(device_id=1), mock.Mock()
        obj.set_property(4, 4, 2)
        obj.send.assert_called_once_with(
            "set_properties", parameters=protocol.property_params("1", 4, 4, 2),
            retry_count=mock.ANY)

    def test_codes_are_up_to_date(self):
        """codes.py was generated from the current submodule."""
        self.assertEqual(sync_upstream.CODES.read_text(encoding="utf-8"), sync_upstream.generate())

    def test_watched_functions_are_reviewed(self):
        """Functions we re-implemented did not change in the original."""
        self.assertEqual(sync_upstream.changed_functions(), [])


if __name__ == "__main__":
    unittest.main()
