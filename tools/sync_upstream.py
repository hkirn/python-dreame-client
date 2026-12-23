#!/usr/bin/env python3
"""Take over changes of the original project (git submodule dreame-vacuum).

1. Generates src/dreame_client/codes.py: value names, property/action ids, model data.
2. Compares the original functions that this library re-implements by hand with
   the state reviewed last (tools/upstream_reviewed.json) and lists changes.

The original code is only parsed, never executed.

Usage:
  sync_upstream.py            generate codes.py, list changed functions
  sync_upstream.py --check    change nothing; exit code 1 if something is outdated
  sync_upstream.py --reviewed the listed changes were checked and taken over by hand
"""

import argparse
import ast
import base64
import hashlib
import json
import pathlib
import sys
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "third_party" / "dreame-vacuum" / "custom_components" / "dreame_vacuum"
CODES = ROOT / "src" / "dreame_client" / "codes.py"
REVIEWED = ROOT / "tools" / "upstream_reviewed.json"

#: original enum -> table in codes.py
ENUMS = {
    "DreameVacuumState": "STATES",
    "DreameVacuumErrorCode": "ERRORS",
    "DreameVacuumChargingStatus": "CHARGING",
    "DreameVacuumSuctionLevel": "SUCTION_LEVELS",
    "DreameVacuumSelfWashBaseStatus": "STATION_STATES",
}
#: properties used by the library
PROPERTIES = [
    "STATE", "ERROR", "BATTERY_LEVEL", "CHARGING_STATUS", "CLEANING_TIME", "CLEANED_AREA",
    "SUCTION_LEVEL", "FAULTS", "CLEANING_MODE", "SELF_WASH_BASE_STATUS",
    "MAIN_BRUSH_LEFT", "MAIN_BRUSH_TIME_LEFT", "SIDE_BRUSH_LEFT", "SIDE_BRUSH_TIME_LEFT",
    "FILTER_LEFT", "FILTER_TIME_LEFT", "SENSOR_DIRTY_LEFT", "SENSOR_DIRTY_TIME_LEFT",
    "MOP_PAD_LEFT", "MOP_PAD_TIME_LEFT", "CUSTOMIZED_CLEANING", "AUTO_SWITCH_SETTINGS",
]
#: keys used by the library inside the property AUTO_SWITCH_SETTINGS
SWITCHES = ["CLEANGENIUS", "MAX_SUCTION_POWER"]
#: actions used by the library
ACTIONS = ["START", "PAUSE", "STOP", "CHARGE", "LOCATE"]
#: models whose special features the library evaluates
MODELS = ["r2469a", "r2469x"]
#: capabilities of the original the library knows
FLAGS = {"MOP_PAD_LIFTING", "LEGACY_WARNINGS"}
#: file -> class -> functions re-implemented by hand
WATCHED = {
    "dreame/protocol.py": {"DreameVacuumDreameHomeCloudProtocol": [
        "login", "request", "send", "get_devices", "get_api_url", "_api_call", "_auth_failure",
        "_base_headers", "_auth_headers", "_spliced", "_signed", "_s"],
        "DreameVacuumProtocol": ["action", "set_property", "_set_properties"]},
    "dreame/device.py": {
        "DreameVacuumDevice": ["split_group_value", "_cleaning_mode_changed", "_faults_changed",
                               "_request_properties", "start", "pause", "stop",
                               "return_to_base", "locate", "combine_group_value",
                               "set_cleaning_mode", "_update_cleaning_mode",
                               "set_suction_level", "_update_suction_level",
                               "set_auto_switch_property", "_auto_switch_settings_changed"],
        "DreameVacuumDeviceStatus": ["state", "error", "charging_status", "suction_level",
                                     "self_wash_base_status", "max_suction_power",
                                     "cleangenius_cleaning", "customized_cleaning"]},
}


def parse(name: str) -> ast.Module:
    """Parse a file of the original.

    Args:
        name: Path below UPSTREAM.

    Returns:
        Syntax tree.
    """
    return ast.parse((UPSTREAM / name).read_text(encoding="utf-8"))


def find_class(tree: ast.Module, name: str) -> ast.ClassDef:
    """Find a class.

    Args:
        tree: Syntax tree of a file.
        name: Class name.

    Returns:
        The class.

    Raises:
        SystemExit: The original has no such class any more.
    """
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise SystemExit(f"class {name} is missing in the original: adapt tools/sync_upstream.py")


def constant(tree: ast.Module, name: str):
    """Read a literal constant.

    Args:
        tree: Syntax tree of a file.
        name: Name of the constant.

    Returns:
        Its value.

    Raises:
        SystemExit: The original has no such constant any more.
    """
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == name:
            return ast.literal_eval(node.value)
    raise SystemExit(f"constant {name} is missing in the original: adapt tools/sync_upstream.py")


def unpack(text: str):
    """Decode the packed JSON constants of the original.

    Args:
        text: Base64 text of compressed JSON.

    Returns:
        Decoded data.
    """
    return json.loads(zlib.decompress(base64.b64decode(text), zlib.MAX_WBITS | 32))


def enum_values(node: ast.ClassDef) -> dict[str, int]:
    """Read the members of an enum.

    Args:
        node: Class of the enum.

    Returns:
        Name -> number.
    """
    return {
        s.targets[0].id: ast.literal_eval(s.value)
        for s in node.body if isinstance(s, ast.Assign)
    }


def mapped_ids(tree: ast.Module, enum: str, second: str, wanted: list[str]) -> dict[str, tuple[int, int]]:
    """Read property or action ids from the mappings of the original.

    Args:
        tree: Syntax tree of types.py.
        enum: Enum used for the keys, e.g. "DreameVacuumProperty".
        second: Name of the second id, "piid" or "aiid".
        wanted: Names to read.

    Returns:
        Name -> (siid, second id) for the wanted names.

    Raises:
        SystemExit: A name is missing.
    """
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if (isinstance(key, ast.Attribute) and isinstance(value, ast.Dict)
                    and getattr(key.value, "id", "") == enum):
                ids = {k.id: v.value for k, v in zip(value.keys, value.values)
                       if isinstance(k, ast.Name) and isinstance(v, ast.Constant)}
                if "siid" in ids and second in ids:
                    found.setdefault(key.attr, (ids["siid"], ids[second]))
    missing = [name for name in wanted if name not in found]
    if missing:
        raise SystemExit(f"ids are missing in the original: {missing}")
    return {name: found[name] for name in wanted}


def model_flags(types: ast.Module) -> dict[str, list[str]]:
    """Read the special features of MODELS.

    Args:
        types: Syntax tree of types.py.

    Returns:
        Model id -> sorted names from FLAGS.
    """
    names = {v: k for k, v in enum_values(find_class(types, "DeviceCapability")).items()}
    devices, capabilities, _, index = unpack(constant(parse("dreame/const.py"), "DEVICE_INFO"))
    return {
        f"dreame.vacuum.{model}": sorted(
            FLAGS & {names.get(c[0]) for c in capabilities[devices[index[model]][2]]})
        for model in MODELS
    }


def generate() -> str:
    """Create the content of codes.py.

    Returns:
        Python source.
    """
    types = parse("dreame/types.py")
    version = json.loads((UPSTREAM / "manifest.json").read_text(encoding="utf-8"))["version"]
    lines = [
        f'"""Value names, property ids and model data of dreame-vacuum {version}.',
        "",
        "Generated by tools/sync_upstream.py, do not edit.",
        "Source: https://github.com/Tasshack/dreame-vacuum",
        "(MIT, Copyright (c) 2022 Tasshack, see licenses/dreame-vacuum.LICENSE).",
        '"""',
    ]
    for enum, table in ENUMS.items():
        lines += ["", f"{table} = {{"]
        lines += [f'    {number}: "{name.lower()}",'
                  for name, number in enum_values(find_class(types, enum)).items() if number >= 0]
        lines.append("}")
    lines += ["", "#: property -> (siid, piid)", "PROPERTY_IDS = {"]
    lines += [f'    "{name}": {ids},' for name, ids
              in mapped_ids(types, "DreameVacuumProperty", "piid", PROPERTIES).items()]
    switches = enum_values(find_class(types, "DreameVacuumAutoSwitchProperty"))
    lines += ["}", "", "#: setting -> key inside the property AUTO_SWITCH_SETTINGS", "SWITCH_KEYS = {"]
    lines += [f'    "{name}": "{switches[name]}",' for name in SWITCHES]
    lines += ["}", "", "#: action -> (siid, aiid)", "ACTION_IDS = {"]
    lines += [f'    "{name}": {ids},' for name, ids
              in mapped_ids(types, "DreameVacuumAction", "aiid", ACTIONS).items()]
    lines += ["}", "", "#: model -> special features", "MODEL_FLAGS = {"]
    for model, flags in model_flags(types).items():
        lines.append(f'    "{model}": {{{", ".join(json.dumps(f) for f in flags)}}},')
    return "\n".join([*lines, "}", ""])


def fingerprints() -> dict[str, str]:
    """Calculate a checksum of every watched function.

    Returns:
        "file:class.function" -> checksum, "missing" if it does not exist.
        Comments and formatting do not matter.
    """
    result = {}
    for file, classes in WATCHED.items():
        tree = parse(file)
        for class_name, functions in classes.items():
            found = {n.name: n for n in find_class(tree, class_name).body
                     if isinstance(n, ast.FunctionDef)}
            for name in functions:
                node = found.get(name)
                result[f"{file}:{class_name}.{name}"] = (
                    hashlib.sha256(ast.unparse(node).encode()).hexdigest()[:16]
                    if node else "missing")
    return result


def changed_functions() -> list[str]:
    """Compare the watched functions with the state reviewed last.

    Returns:
        Names of the functions that differ.
    """
    reviewed = json.loads(REVIEWED.read_text(encoding="utf-8")) if REVIEWED.is_file() else {}
    current = fingerprints()
    return [name for name in current if current[name] != reviewed.get(name)]


def main() -> int:
    """Run the command.

    Returns:
        Exit code: 0 = up to date, 1 = something has to be done, 2 = no submodule.
    """
    parser = argparse.ArgumentParser(description="Take over changes of dreame-vacuum")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="only compare, change nothing")
    group.add_argument("--reviewed", action="store_true",
                       help="mark the changed functions as checked by hand")
    args = parser.parse_args()
    if not UPSTREAM.is_dir():
        print("submodule missing - run: git submodule update --init", file=sys.stderr)
        return 2
    outdated = not CODES.is_file() or CODES.read_text(encoding="utf-8") != generate()
    if outdated and not args.check:
        CODES.write_text(generate(), encoding="utf-8")
        print("codes.py was updated")
        outdated = False
    elif outdated:
        print("codes.py is outdated - run tools/sync_upstream.py")
    if args.reviewed:
        REVIEWED.write_text(json.dumps(fingerprints(), indent=2) + "\n", encoding="utf-8")
        print("the current functions are marked as reviewed")
    changed = changed_functions()
    for name in changed:
        print(f"changed in the original, compare by hand: {name}")
    if not outdated and not changed:
        print("up to date")
    return 1 if outdated or changed else 0


if __name__ == "__main__":
    sys.exit(main())
