"""Comparison with the original code in the git submodule.

Runs single functions of the original without importing its modules, which would
need NumPy, Pillow and others. Skipped if the submodule is not checked out.
"""

import ast
import base64
import copy
import enum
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

from dreame_client import codes, protocol
from dreame_client._aes import encrypt_ecb
from dreame_client.models import (
    MOP_HUMIDITY_LEVELS,
    STATION_TASKS,
    Device,
    Session,
    cleaning_mode_value,
    interval_value,
    mop_wash_limits,
    parse_cleaning,
    parse_status,
    rooms_value,
    warning_value,
    wash_kind_number,
    wetness_value,
)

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

    def device(self, names, **scope):
        """Build an object with some functions of the original device class.

        Args:
            names: Functions to take over.
            scope: Names the functions use.
        """
        source = sync_upstream.find_class(sync_upstream.parse("dreame/device.py"),
                                          "DreameVacuumDevice")
        module = ast.parse("from __future__ import annotations\nclass DreameVacuumDevice: pass")
        module.body[1].body = [n for n in source.body if getattr(n, "name", "") in names]
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        return scope["DreameVacuumDevice"]()

    def numbers(self, name):
        """Read an enum of the original."""
        return enum.IntEnum(name, sync_upstream.enum_values(sync_upstream.find_class(
            sync_upstream.parse("dreame/types.py"), name)))

    def test_mop_humidity(self):
        """Values for the three levels and the names of all values."""
        obj = self.device({"_update_water_level", "set_wetness_level", "_wetness_level_changed"},
                          DreameVacuumProperty=mock.Mock(),
                          DreameVacuumSelfCleanFrequency=mock.Mock())
        obj.capability = mock.Mock(custom_mopping_route=False, mop_clean_frequency=False,
                                   onboard_wetness_level=False)
        obj.status = mock.Mock(started=False, self_clean_value=15)
        obj.set_property = lambda prop, value: value
        obj._calculate_self_clean_area_limits = lambda: None
        model = "dreame.vacuum.r2469x"
        for number, name in enumerate(MOP_HUMIDITY_LEVELS, 1):
            self.assertEqual(wetness_value(model, name), obj._update_water_level(number))
        for value in range(1, 33):
            obj.status.wetness_level = value
            obj._wetness_level_changed()
            self.assertEqual(MOP_HUMIDITY_LEVELS.index(
                parse_status(model, {(28, 1): value}).mop_humidity) + 1,
                obj.status.mop_pad_humidity)

    def test_mop_washing(self):
        """Same changes for all kinds and the same limits."""
        kinds = self.numbers("DreameVacuumSelfCleanFrequency")
        obj = self.device({"set_self_clean_frequency", "set_self_clean_value",
                           "_update_self_clean_value", "split_group_value",
                           "combine_group_value", "_calculate_self_clean_area_limits"},
                          DreameVacuumProperty=mock.Mock(CLEANING_MODE="mode"),
                          DreameVacuumAutoSwitchProperty=mock.Mock(),
                          DreameVacuumSelfCleanFrequency=kinds)
        obj.capability = mock.Mock(
            mop_clean_frequency=False, small_water_tank=False, hidden_wetness_level=False,
            self_clean_area_min=10, self_clean_area_max=35, self_clean_area_default=20,
            self_clean_time_min=10, self_clean_time_max=50, self_clean_time_default=25,
            self_clean_time_fixed_default=0, self_clean_area_fixed_default=0)
        model = "dreame.vacuum.r2469x"
        for wetness in (5, 16, 26, 27, 32):
            obj.status = mock.Mock(wetness_level=wetness, self_clean_area_min=10,
                                   self_clean_area_max=35)
            obj._calculate_self_clean_area_limits()
            for kind in ("area", "time"):
                self.assertEqual(mop_wash_limits(model, kind, wetness), tuple(
                    getattr(obj.status, f"self_clean_{kind}_{end}") for end in ("min", "max")))
        for number, kind, interval in ((1, "area", 20), (2, "time", 25), (3, "room", 0)):
            for current in (2 << 16 | 15 << 8 | 2, 3840, 1 << 16 | 3):
                sent = []
                obj.status = mock.Mock(previous_self_clean_time=25, previous_self_clean_area=20)
                obj.get_property = lambda prop: current
                obj.get_auto_switch_property = lambda prop: 4
                obj.set_property = lambda prop, value: sent.append(value) or True
                obj.set_auto_switch_property = lambda prop, value, _: sent.append(value)
                obj.set_self_clean_frequency(number)
                self.assertEqual(sent, [wash_kind_number(kind), interval_value(current, interval)])

    def test_station_tasks(self):
        """Parameters for washing and drying."""
        obj = self.device({"start_washing", "start_drying", "stop_drying",
                           "start_self_wash_base"},
                          DreameVacuumProperty=mock.Mock(), DreameVacuumAction=mock.Mock(),
                          DreameVacuumSelfWashBaseStatus=mock.Mock(),
                          DreameVacuumTaskStatus=mock.Mock(), PIID=lambda *_: 10)
        obj.info, obj.property_mapping = mock.Mock(version=1038), {}
        obj.get_properties = obj._update_property = obj.get_property = mock.Mock()
        obj.call_action = mock.Mock(return_value={"code": 0})
        for task, function, drying in (("wash", obj.start_washing, False),
                                       ("dry", obj.start_drying, False),
                                       ("stop_drying", obj.stop_drying, True)):
            obj.status = mock.Mock(drying=drying, drying_dust_bag=False)
            function()
            self.assertEqual(obj.call_action.call_args.args[1],
                             [{"piid": 10, "value": STATION_TASKS[task]}])

    def test_history(self):
        """Request and evaluation of the history."""
        calls = []
        self.original.request = lambda url, data, *_: calls.append((url, data)) or {
            "code": 0, "data": {"list": []}}
        source = sync_upstream.find_class(sync_upstream.parse("dreame/protocol.py"),
                                          "DreameVacuumDreameHomeCloudProtocol")
        module = ast.parse("class Original: pass")
        module.body[0].body = [n for n in source.body if getattr(n, "name", "") in
                               ("get_device_event", "get_device_data")]
        scope = {}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        self.original.get_device_data = scope["Original"].get_device_data.__get__(self.original)
        source = sync_upstream.parse("dreame/protocol.py")
        module.body[0].body = [n for n in sync_upstream.find_class(
            source, "DreameVacuumDreameHomeCloudProtocol").body
            if getattr(n, "name", "") == "_handle_device_info"]
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), info := {"json": json})
        entry = {"did": "1", "model": "m", "bindDomain": "x", "property": "", "masterUid": "u"}
        info["Original"]._handle_device_info(self.original, entry)
        self.assertEqual(Device.from_api(entry).owner, self.original._uid)
        scope["Original"].get_device_event(self.original, "4.1", 50, None)
        self.assertEqual(calls[0][0], protocol.base_url("eu") + protocol.HISTORY_PATH)
        self.assertEqual(calls[0][1], json.dumps(protocol.sign(
            protocol.event_params("u", "1", "eu", (4, 1), 50), 1700000000123),
            separators=(",", ":")))

        class Any_(int):
            """Stands for the enums of the original: accepts every number."""

            _value2member_map_ = range(200)

        source = sync_upstream.find_class(sync_upstream.parse("dreame/types.py"),
                                          "CleaningHistory")
        names = {n.id for n in ast.walk(source) if isinstance(n, ast.Name)}
        module = ast.Module([ast.ImportFrom("__future__", [ast.alias("annotations")], 0),
                             source], [])
        scope = {name: Any_ for name in names if name[0].isupper()}
        scope |= {"json": json, "piid": "piid", "Dict": Dict, "PIID": lambda prop, _: prop,
                  "datetime": mock.Mock(fromtimestamp=lambda value: value),
                  "ObstacleReason": self.numbers("ObstacleReason"),
                  "DreameVacuumProperty": mock.Mock(**{
                      name: ids[1] for name, ids in codes.PROPERTY_IDS.items() if ids[0] == 4})}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        items = [{"piid": p, "value": v} for p, v in {
            1: 18, 2: 37, 3: 65, 4: 2, 6: 1, 8: 1766000000, 9: "file,key", 13: 0,
            10: '{"cmc":2,"abnormal_end":"[25,1]","area_clean_detail":"[[2,3],[5,0],[4,33,1,2],[6,99]]"}'}.items()]
        theirs, ours = scope["CleaningHistory"](items, {}), parse_cleaning(
            "dreame.vacuum.r2469x", json.dumps(items))
        self.assertEqual((ours.start, ours.minutes, ours.area, ours.file),
                         (theirs.date, theirs.cleaning_time, theirs.cleaned_area,
                          f"{theirs.object_name},{theirs.key}"))
        self.assertEqual(
            (ours.kind, ours.suction, ours.result, ours.reason, ours.method),
            (codes.ACTIVITIES[theirs.status], codes.SUCTION_LEVELS[theirs.suction_level],
             codes.CLEANING_RESULTS[theirs.cleaning_status],
             codes.INTERRUPT_REASONS[theirs.task_interrupt_reason],
             codes.CLEANUP_METHODS[theirs.cleanup_method]))
        self.assertEqual(ours.missed, {2: "blocked_by_door", 4: "failed_to_cross_threshold"})
        self.assertEqual(ours.missed, {room: codes.MISS_REASONS[value[0]]
                                       for room, value in theirs.blocked_segments.items()})

    def test_clear_warning(self):
        """The same warnings can be confirmed, with the same parameter."""
        errors = self.numbers("DreameVacuumErrorCode")
        obj = self.device({"clear_warning"}, DreameVacuumErrorCode=errors, copy=copy,
                          DreameVacuumProperty=mock.Mock(), DreameVacuumAction=mock.Mock(),
                          PIID=lambda *_: 10)
        obj.property_mapping, obj.get_property = {}, mock.Mock()
        obj._update_property, obj.clear_low_water_warning = mock.Mock(), mock.Mock()
        for model, legacy in (("dreame.vacuum.r2469x", True), ("dreame.vacuum.r2215", False)):
            obj.capability = mock.Mock(legacy_warnings=legacy)
            for error in errors:
                obj.status = mock.Mock(draining_complete=False, error=error, faults=[],
                                       has_warning=error.value in codes.WARNINGS)
                obj.call_action = mock.Mock(return_value={"code": 0})
                obj.clear_warning()
                value = warning_value(model, error.value)
                sent = [c.args[1] for c in obj.call_action.call_args_list]
                self.assertEqual(
                    sent, [] if value is None else [[{"piid": 10, "value": f"[{value}]"}]], error)

    def test_continue_washing(self):
        """Parameter for continuing an interrupted washing."""
        obj = self.device({"start_washing", "start_self_wash_base"},
                          DreameVacuumProperty=mock.Mock(), DreameVacuumAction=mock.Mock(),
                          DreameVacuumSelfWashBaseStatus=mock.Mock(),
                          DreameVacuumTaskStatus=mock.Mock(), PIID=lambda *_: 10)
        obj.status = mock.Mock(returning_to_wash_paused=False, washing_available=False,
                               washing_paused=True)
        obj.info, obj.property_mapping = mock.Mock(version=1038), {}
        obj.get_properties, obj._update_property = mock.Mock(), mock.Mock()
        obj.call_action = mock.Mock(return_value={"code": 0})
        obj.start_washing()
        self.assertEqual(obj.call_action.call_args.args[1],
                         protocol.action_params("1", 4, 4, {10: "1,1"})["in"])

    def test_station_cleaning(self):
        """Parameter of the station cleaning."""
        obj = self.device({"start_station_cleaning", "start_self_wash_base"},
                          DreameVacuumProperty=mock.Mock(), DreameVacuumAction=mock.Mock(),
                          DreameVacuumTaskStatus=mock.Mock(), PIID=lambda *_: 10)
        obj.capability = mock.Mock(station_cleaning=True, washboard_cleaning_status=False)
        obj.status = mock.Mock(draining=False, self_repairing=False, station_cleaning=False)
        obj.info, obj.property_mapping = mock.Mock(version=1038), {}
        obj.schedule_update, obj._update_property = mock.Mock(), mock.Mock()
        obj.call_action = mock.Mock(return_value={"code": 0})
        obj.start_station_cleaning()
        self.assertEqual(obj.call_action.call_args.args[1],
                         protocol.action_params("1", 4, 4, {10: "5,1"})["in"])
        obj.info.version = 1037
        obj.start_station_cleaning()
        self.assertIsNone(obj.call_action.call_args.args[1])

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

    def test_task(self):
        """The same kind of task as in the original, for every number."""
        source = sync_upstream.find_class(sync_upstream.parse("dreame/device.py"),
                                          "DreameVacuumDeviceStatus")
        module = ast.parse("class Original: pass")
        kinds = {"segment_cleaning": "rooms", "zone_cleaning": "zones", "spot_cleaning": "spots"}
        module.body[0].body = [n for n in source.body if getattr(n, "name", "") in
                               {*kinds, "started"}]
        tasks = self.numbers("DreameVacuumTaskStatus")
        scope = {"DreameVacuumTaskStatus": tasks, "DreameVacuumStatus": mock.Mock()}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        for task in tasks:
            obj = scope["Original"]()
            obj.task_status, obj.status, obj.cleaning_paused = task, None, False
            ours = parse_status("dreame.vacuum.r2469x", {(4, 7): task.value}).task
            self.assertEqual(ours != "none", obj.started, task)
            for name, kind in kinds.items():
                # the original only knows 32 as "rooms" where it continues a cleaning
                if task.value != 32:
                    self.assertEqual(ours == kind, getattr(obj, name), task)
        self.assertEqual([parse_status("dreame.vacuum.r2469x", {(4, 7): n}).task
                          for n in (1, 6, 31, 32, 27, 99, None)],
                         ["complete"] * 3 + ["rooms", "other", "other", None])

    def test_clean_rooms(self):
        """The same parameters for all mop humidities, for old and new robots."""
        source = sync_upstream.find_class(sync_upstream.parse("dreame/device.py"),
                                          "DreameVacuumDevice")
        module = ast.parse("class DreameVacuumDevice: pass")
        names = {"clean_segment", "start_custom", "_wetness_level_changed"}
        module.body[0].body = [n for n in source.body if getattr(n, "name", "") in names]
        prop, state = mock.Mock(STATUS=1, CLEANING_PROPERTIES=10), mock.Mock()
        state.SEGMENT_CLEANING.value = 18
        scope = {"DreameVacuumProperty": prop, "DreameVacuumStatus": state, "json": json,
                 "DreameVacuumAction": mock.Mock(), "DreameVacuumTaskStatus": mock.Mock(),
                 "PIID": lambda number, _: number, "copy": copy, "Any": Any}
        exec(compile(ast.fix_missing_locations(module), "original", "exec"), scope)
        for wetness in (1, 5, 6, 16, 26, 27, 32):
            for custom in (0, None):
                obj = scope["DreameVacuumDevice"]()
                obj.capability = mock.Mock(customized_cleaning=custom is not None,
                                           mop_clean_frequency=False, cruising=True)
                obj.status = mock.Mock(draining=False, self_repairing=False, fast_mapping=False,
                                       current_map=None, wetness_level=wetness)
                obj.status.suction_level.value = 1
                obj._wetness_level_changed()
                obj.status.water_volume.value = obj.status.mop_pad_humidity
                obj.property_mapping = {}
                for name in ("schedule_update", "get_status_properties", "_update_status",
                             "_update_property"):
                    setattr(obj, name, mock.Mock())
                obj.call_action = mock.Mock(return_value={"code": 0})
                obj.clean_segment([3, 1], 2)
                values = {(4, 4): 1, (4, 25): 0, (28, 1): wetness}
                if custom is not None:
                    values[4, 26] = custom
                ours = rooms_value("dreame.vacuum.r2469x", values, [3, 1], 2)
                self.assertEqual(obj.call_action.call_args.args[1],
                                 protocol.action_params("1", 4, 1, {1: 18, 10: ours})["in"])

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
