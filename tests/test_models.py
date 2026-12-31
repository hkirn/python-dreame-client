"""Conversion of raw robot values and the signature."""

import json
import unittest

from dreame_client import NotSupportedError, _aes, codes, protocol
from dreame_client.models import (
    CLEANING_MODES,
    Session,
    cleaning_mode_value,
    cleaning_modes,
    parse_status,
    warning_value,
)
from dreame_client.protocol import sign

GEN2 = "dreame.vacuum.r2469x"


class ParseTest(unittest.TestCase):
    """parse_status()"""

    def test_real_values(self):
        """Values read from the real robot on 2026-12-23."""
        status = parse_status(GEN2, {(2, 1): 13, (2, 2): 0, (3, 1): 100, (3, 2): 1,
                                     (4, 4): 1, (4, 23): 3840, (4, 25): 0})
        self.assertEqual(status.charging, "charging_completed")
        self.assertEqual(status.cleaning_mode, "sweeping_and_mopping")
        self.assertEqual((status.suction, status.station, status.error), ("standard", "idle", None))
        json.dumps(status.to_dict())

    def test_modes(self):
        """The lowest two bits hold the mode."""
        modes = [parse_status(GEN2, {(4, 23): 3840 + i}).cleaning_mode for i in range(4)]
        self.assertEqual(modes, ["sweeping_and_mopping", "mopping", "sweeping", "mopping_after_sweeping"])

    def test_unknown_values_stay_visible(self):
        """Unknown numbers and models do not hide or invent anything."""
        status = parse_status("dreame.vacuum.new", {(2, 1): 999, (4, 23): 3840})
        self.assertEqual((status.state, status.cleaning_mode), ("unknown_999", None))
        self.assertEqual(status.raw["4.23"], 3840)
        self.assertIsNone(status.battery)

    def test_modes_of_models(self):
        """The modes depend on the model; unknown ones offer nothing."""
        self.assertEqual(cleaning_modes(GEN2), CLEANING_MODES)
        self.assertEqual(cleaning_modes("dreame.vacuum.r2215"), CLEANING_MODES[:3])  # firmware
        for model in ("dreame.vacuum.new", "dreame.vacuum.p2008", "mova.vacuum.r2469x", ""):
            self.assertEqual(cleaning_modes(model), ())
        with self.assertRaises(NotSupportedError):
            cleaning_mode_value("dreame.vacuum.r2215", 0, "mopping_after_sweeping")

    def test_warnings(self):
        """Warnings and errors are told apart; some warnings can be confirmed."""
        for number, warning, clearable in ((0, False, False), (69, False, False),
                                           (107, True, False), (114, True, True)):
            status = parse_status(GEN2, {(2, 1): 8, (4, 25): 2, (2, 2): number})
            self.assertEqual((status.warning, status.clearable), (warning, clearable), number)
        # numbered differently by this model: 84 is shown as 85
        status = parse_status(GEN2, {(2, 2): 84})
        self.assertEqual((status.error, status.clearable), ("check_mop_install", True))
        self.assertEqual(warning_value(GEN2, 85), 84)
        self.assertIsNone(warning_value("dreame.vacuum.r2215", 85))

    def test_mop_humidity(self):
        """Values between the levels are named too; unknown models show nothing."""
        def read(value, model=GEN2):
            """Return name and value of the humidity."""
            status = parse_status(model, {(28, 1): value})
            return status.mop_humidity, status.wetness
        for value, name in ((1, "slightly_dry"), (5, "slightly_dry"), (6, "moist"),
                            (26, "moist"), (27, "wet"), (32, "wet")):
            self.assertEqual(read(value), (name, value))
        for args in ((0,), (None,), (16, "dreame.vacuum.new")):
            self.assertEqual(read(*args), (None, None))

    def test_hidden_fault(self):
        """A number without meaning does not hide a real error behind it."""
        for faults, number in (("68", 0), ("68,69", 69), ("69,68", 69), ("20, 68,107", 107),
                               ("122,84", 85)):
            values = {(2, 2): 68, (4, 18): faults, (4, 25): 0, (3, 2): 1}
            self.assertEqual(parse_status(GEN2, values).error_code, number, faults)

    def test_remove_mop(self):
        """The reminder is only left out if the station washes the mops."""
        washless = "dreame.vacuum." + min(codes.MODEL_FEATURES["WASHLESS_BASE"])
        for model, station, error in ((GEN2, 0, None), (GEN2, None, "remove_mop"),
                                      ("dreame.vacuum.p2009", None, "remove_mop"),
                                      (washless, 0, "remove_mop")):
            status = parse_status(model, {(2, 2): 68, (4, 18): "68", (4, 25): station})
            self.assertEqual((status.error, status.warning), (error, error is not None), model)

    def test_detergent(self):
        """A low level is reported apart from the errors; other models show nothing."""
        for value, name in ((0, "installed"), (1, "disabled"), (2, "low_detergent"),
                            (20, None), (None, None), (7, "unknown_7")):
            status = parse_status(GEN2, {(27, 4): value, (2, 2): 0})
            self.assertEqual((status.detergent, status.error), (name, None), value)
        for model in ("dreame.vacuum.new", "other.vacuum.r2469x"):
            self.assertIsNone(parse_status(model, {(27, 4): 2}).detergent)

    def test_model_tables(self):
        """All models are included and the tables have the expected form."""
        features = codes.MODEL_FEATURES
        self.assertGreater(len(features["MOP_PAD_LIFTING"]), 600)
        self.assertLessEqual(features["MOPPING_AFTER_SWEEPING"], features["MOP_PAD_LIFTING"])
        self.assertIn("r2469x", features["LEGACY_WARNINGS"])
        for model, numbers in codes.IGNORED_WARNINGS.items():
            values = {(2, 2): numbers[0], (4, 18): f"{numbers[0]},12"}
            self.assertEqual(parse_status(f"dreame.vacuum.{model}", values).error, "brush")
            values[4, 18] = ""
            self.assertIsNone(parse_status(f"dreame.vacuum.{model}", values).error)

    def test_errors(self):
        """Faults have priority; warnings of the Gen 2 have shifted numbers."""
        def error(model, **values):
            """Return the error name for error/faults/charging values."""
            keys = {"error": (2, 2), "faults": (4, 18), "charging": (3, 2)}
            return parse_status(model, {keys[k]: v for k, v in values.items()}).error

        self.assertEqual(error(GEN2, error=12), "brush")
        self.assertEqual(error(GEN2, error=0, faults="47,12"), "blocked")
        self.assertEqual(error(GEN2, error=85), "dirty_water_tank_full")
        self.assertEqual(error("other", error=85), "check_mop_install")
        self.assertEqual(error(GEN2, error=20, charging=2), "battery_low")
        self.assertIsNone(error(GEN2, error=20, charging=1))
        self.assertIsNone(error(GEN2, error=0, faults=" "))


class ProtocolTest(unittest.TestCase):
    """Signature and secrets"""

    def test_aes(self):
        """Example from FIPS 197, appendix C.1, and the padding."""
        key, block = bytes(range(16)), bytes.fromhex("00112233445566778899aabbccddeeff")
        encrypted = _aes.encrypt_ecb(key, block)
        self.assertEqual(encrypted[:16].hex(), "69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual([len(_aes.encrypt_ecb(key, bytes(n))) for n in (0, 15, 16)],
                         [16, 16, 32])
        with self.assertRaises(ValueError):
            _aes.encrypt_ecb(b"short", block)

    def test_region_header(self):
        """The encrypted header is the one that the real cloud has accepted so far."""
        session = Session("T", "r", 0, "eu", "de", "DE", "000000")
        self.assertEqual(protocol.headers("u", "v", session, protocol.JSON)["dreame-rlc"],
                         "ApmqNjItoD5Av9nEp24gfA==")

    def test_signature(self):
        """Reference value calculated with the original dreame-vacuum code."""
        params = {"did": "1", "id": 5, "data": {"did": "1", "id": 5, "method": "get_properties",
                                                "params": [{"did": "0", "siid": 2, "piid": 1}]}}
        self.assertEqual(sign(params, 1700000000123)["sign"], "c8b1743ca70411c1dc28ebd33be6a6fb")

    def test_repr_hides_tokens(self):
        """Tokens do not get into logs by accident."""
        self.assertNotIn("secret", repr(Session("secret1", "secret2", 0)))


if __name__ == "__main__":
    unittest.main()
