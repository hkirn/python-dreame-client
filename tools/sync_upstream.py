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
import textwrap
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
    "DreameVacuumSelfCleanFrequency": "MOP_WASH_KINDS",
    "DreameVacuumStatus": "ACTIVITIES",
    "CleaningStatus": "CLEANING_RESULTS",
    "TaskInterruptReason": "INTERRUPT_REASONS",
    "CleanupMethod": "CLEANUP_METHODS",
    "DreameVacuumDetergentStatus": "DETERGENT_STATES",
    "DreameVacuumTaskStatus": "TASK_STATES",
    "ObstacleReason": "MISS_REASONS",
}
#: properties used by the library
PROPERTIES = [
    "STATE", "ERROR", "BATTERY_LEVEL", "CHARGING_STATUS", "CLEANING_TIME", "CLEANED_AREA",
    "SUCTION_LEVEL", "FAULTS", "CLEANING_MODE", "SELF_WASH_BASE_STATUS",
    "MAIN_BRUSH_LEFT", "MAIN_BRUSH_TIME_LEFT", "SIDE_BRUSH_LEFT", "SIDE_BRUSH_TIME_LEFT",
    "FILTER_LEFT", "FILTER_TIME_LEFT", "SENSOR_DIRTY_LEFT", "SENSOR_DIRTY_TIME_LEFT",
    "MOP_PAD_LEFT", "MOP_PAD_TIME_LEFT", "CUSTOMIZED_CLEANING", "AUTO_SWITCH_SETTINGS",
    "CLEANING_PROPERTIES", "WETNESS_LEVEL", "MAP_DATA", "FRAME_INFO", "OBJECT_NAME",
    "OLD_MAP_DATA", "STATUS", "TASK_STATUS", "WATER_TANK", "DUST_COLLECTION",
    "AUTO_EMPTY_STATUS", "CLEANING_START_TIME", "CLEAN_LOG_FILE_NAME", "CLEAN_LOG_STATUS",
    "MAP_NAME", "DETERGENT_STATUS", "WATER_VOLUME",
]
#: keys used by the library inside the property AUTO_SWITCH_SETTINGS
SWITCHES = ["CLEANGENIUS", "MAX_SUCTION_POWER", "SELF_CLEAN_FREQUENCY"]
#: actions used by the library
ACTIONS = ["START", "PAUSE", "STOP", "CHARGE", "LOCATE", "START_WASHING", "CLEAR_WARNING",
           "REQUEST_MAP", "START_AUTO_EMPTY", "RESET_MAIN_BRUSH", "RESET_SIDE_BRUSH",
           "RESET_FILTER", "RESET_SENSOR", "RESET_MOP_PAD", "START_CUSTOM"]
#: feature in codes.py -> capabilities of the original that imply it (as in the original
#: function DreameVacuumDeviceCapability.load, except for what depends on properties)
FEATURES = {
    "MOP_PAD_LIFTING": {"MOP_PAD_LIFTING", "MOP_PAD_LIFTING_PLUS", "MOP_PAD_UNMOUNTING"},
    "MOPPING_AFTER_SWEEPING": {"MOPPING_AFTER_SWEEPING"},
    "LEGACY_WARNINGS": {"LEGACY_WARNINGS"},
    "WETNESS_LEVEL": {"WETNESS_LEVEL"},
    "STATION_CLEANING": {"GEN5"},
    "NEW_MAP_FORMAT": {"MAP_V2"},
    "AUTO_EMPTYING": {"AUTO_EMPTYING"},
    "WASHLESS_BASE": {"WASHLESS_BASE"},
    "CLEANGENIUS": {"CLEANGENIUS"},
    "MOP_WASH_FREQUENCY": {"SELF_CLEAN_FREQUENCY"},
    "DETERGENT": {"DOCK_STATUS"},
}
#: feature -> check of the capabilities; True = the model works in another way
EXCLUDED = {
    # other property, other range or other scale
    "WETNESS_LEVEL": lambda found: (
        "ONBOARD_WETNESS_LEVEL" in found or "MOP_CLEAN_FREQUENCY" in found
        or (("MOPPING_SETTINGS" in found or "MOPPING_TYPE" in found)
            and found.get("CLEANING_ROUTE") != 1)),
    "STATION_CLEANING": lambda found: "WASHLESS_BASE" in found,
    "DETERGENT": lambda found: "NO_DETERGENT" in found,
    # other limits of the interval
    "MOP_WASH_FREQUENCY": lambda found: any(
        name in found for name in ("WASHLESS_BASE", "SMALL_WATER_TANK", "MOP_CLEAN_FREQUENCY"))
        or any(str(name).startswith(("SELF_CLEAN_TIME_", "SELF_CLEAN_AREA_")) for name in found),
}
#: file -> class -> functions re-implemented by hand
WATCHED = {
    "dreame/protocol.py": {"DreameVacuumDreameHomeCloudProtocol": [
        "login", "request", "send", "get_devices", "get_api_url", "_api_call", "_auth_failure",
        "_base_headers", "_auth_headers", "_spliced", "_signed", "_s", "get_device_event",
        "get_device_data", "get_interim_file_url", "_handle_device_info"],
        "DreameVacuumProtocol": ["action", "set_property", "_set_properties"]},
    "dreame/types.py": {"DreameVacuumDeviceCapability": ["load"],
                        "CleaningHistory": ["__init__"]},
    "dreame/device.py": {
        "DreameVacuumDevice": ["clean_segment", "start_custom",
                               "split_group_value", "_cleaning_mode_changed", "_faults_changed",
                               "_request_properties", "start", "pause", "stop",
                               "return_to_base", "locate", "combine_group_value",
                               "set_cleaning_mode", "_update_cleaning_mode",
                               "set_suction_level", "_update_suction_level",
                               "set_auto_switch_property", "_auto_switch_settings_changed",
                               "clear_warning", "start_station_cleaning", "start_self_wash_base",
                               "start_washing", "start_drying", "stop_drying",
                               "set_self_clean_frequency", "set_self_clean_value",
                               "_update_self_clean_value", "_calculate_self_clean_area_limits",
                               "_request_cleaning_history",
                               "set_wetness_level", "_update_water_level",
                               "_wetness_level_changed"],
        "DreameVacuumDeviceStatus": ["state", "error", "charging_status", "suction_level",
                                     "self_wash_base_status", "max_suction_power",
                                     "cleangenius_cleaning", "customized_cleaning",
                                     "has_warning", "station_cleaning", "docked",
                                     "washing_paused", "washing_available", "drying_available",
                                     "dust_collection_available", "started",
                                     "water_tank_or_mop_installed",
                                     "wetness_level", "self_clean_frequency"]},
    "dreame/map.py": {
        "DreameMapVacuumMapManager": ["_request_map", "_request_i_map", "_get_object_file_data",
                                      "get_history_map",
                                      "map_version"],
        "DreameVacuumMapDecoder": ["decode_map_partial", "decode_map_data_from_partial"]},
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


def warnings(types: ast.Module) -> list[int]:
    """Read which numbers of the error table are only warnings.

    Args:
        types: Syntax tree of types.py.

    Returns:
        Sorted numbers.

    Raises:
        SystemExit: The original has no such list any more.
    """
    numbers = enum_values(find_class(types, "DreameVacuumErrorCode"))
    for node in types.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "WARNING_ERROR_CODE":
            return sorted(numbers[item.attr] for item in node.value.elts)
    raise SystemExit("WARNING_ERROR_CODE is missing in the original: adapt tools/sync_upstream.py")


def model_data(types: ast.Module) -> tuple[dict[str, list[str]], dict[str, list[int]]]:
    """Read the special features of all models.

    Args:
        types: Syntax tree of types.py.

    Returns:
        Feature -> sorted model codes, model code -> numbers of ignored warnings.
        A feature that needs a certain firmware is left out.
    """
    names = {v: k for k, v in enum_values(find_class(types, "DeviceCapability")).items()}
    devices, capabilities, _, index = unpack(constant(parse("dreame/const.py"), "DEVICE_INFO"))
    features = {feature: [] for feature in FEATURES}
    ignored = {}
    for model in sorted(index):
        found = {names.get(c[0]): c[1] for c in capabilities[devices[index[model]][2]] or []}
        for feature, implied_by in FEATURES.items():
            if (any(found.get(name) == 1 for name in implied_by)
                    and not EXCLUDED.get(feature, lambda _: False)(found)):
                features[feature].append(model)
        numbers = [int(n) for n in str(found.get("IGNORED_WARNINGS", "")).split(",") if n.isdigit()]
        if numbers:
            ignored[model] = numbers
    return features, ignored


def map_ivs() -> dict[str, list[str]]:
    """Read which initial vector the encrypted maps of a model use.

    Returns:
        Initial vector -> sorted model codes. Models without encryption are left out.
    """
    devices, _, ivs, index = unpack(constant(parse("dreame/const.py"), "DEVICE_INFO"))
    result = {}
    for model in sorted(index):
        device = devices[index[model]]
        if len(device) == 4:
            result.setdefault(ivs[device[3]], []).append(model)
    return result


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
    lines += ["", "#: numbers from ERRORS that are only warnings",
              *textwrap.wrap(f"WARNINGS = frozenset({warnings(types)})", 92,
                             subsequent_indent=" " * 4)]
    lines += ["", "#: property -> (siid, piid)", "PROPERTY_IDS = {"]
    lines += [f'    "{name}": {ids},' for name, ids
              in mapped_ids(types, "DreameVacuumProperty", "piid", PROPERTIES).items()]
    switches = enum_values(find_class(types, "DreameVacuumAutoSwitchProperty"))
    lines += ["}", "", "#: setting -> key inside the property AUTO_SWITCH_SETTINGS", "SWITCH_KEYS = {"]
    lines += [f'    "{name}": "{switches[name]}",' for name in SWITCHES]
    lines += ["}", "", "#: action -> (siid, aiid)", "ACTION_IDS = {"]
    lines += [f'    "{name}": {ids},' for name, ids
              in mapped_ids(types, "DreameVacuumAction", "aiid", ACTIONS).items()]
    features, ignored = model_data(types)
    lines += ["}", "", "#: feature -> models that have it, without the prefix \"dreame.vacuum.\"",
              "MODEL_FEATURES = {"]
    for feature, models in features.items():
        lines += [f'    "{feature}": frozenset("""',
                  *textwrap.wrap(" ".join(models), 92, initial_indent=" " * 8,
                                 subsequent_indent=" " * 8),
                  '    """.split()),']
    lines += ["}", "", "#: model -> warnings without meaning", "IGNORED_WARNINGS = {"]
    lines += [f'    "{model}": {numbers},' for model, numbers in ignored.items()]
    lines += ["}", "", "#: number of a room type -> name", "ROOM_TYPES = {"]
    lines += [f'    {number}: "{name.lower().replace(" ", "_")}",' for number, name
              in constant(types, "SEGMENT_TYPE_CODE_TO_NAME").items()]
    lines += ["}", "", "#: initial vector for decrypting the map -> models that use it",
              "MAP_IVS = {"]
    for iv, models in map_ivs().items():
        lines += [f'    {iv!r}: frozenset("""',
                  *textwrap.wrap(" ".join(models), 92, initial_indent=" " * 8,
                                 subsequent_indent=" " * 8),
                  '    """.split()),']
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
