"""Request format of the Dreamehome cloud: constants, headers, signature.

Derived from https://github.com/Tasshack/dreame-vacuum, dreame/protocol.py
(MIT, Copyright (c) 2022 Tasshack, see licenses/dreame-vacuum.LICENSE).
Pure functions without network access.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from ._aes import encrypt_ecb

if TYPE_CHECKING:
    from .models import Session

PORT = 13267
DOMAIN = "iot.dreame.tech"
CLIENT_KEY = "EETjszu*XI5znHsI"       # signs requests, encrypts the region header
PASSWORD_SALT = "RAylYC%fmSKp7%Tq"
BASIC_AUTH = "Basic ZHJlYW1lX2FwcHYxOkFQXmR2QHpAU1FZVnhOODg="
USER_AGENT = "Dart/3.9 (dart:io)"
APP_VERSION = "cv=a_102060300"
DEFAULT_TENANT = "000000"

LOGIN_PATH = "/dreame-auth/oauth/token"
DEVICES_PATH = "/dreame-user-iot/iotuserbind/device/listV2"
HISTORY_PATH = "/dreame-user-iot/iotstatus/history"
FILE_URL_PATH = "/dreame-user-iot/iotfile/getDownloadUrl"

#: Earliest time of recorded events that the original asks for, Unix time in s
HISTORY_START = 1687019188

FORM = "application/x-www-form-urlencoded"
JSON = "application/json"


def base_url(region: str) -> str:
    """Build the address of a server region.

    Args:
        region: Region code, e.g. "eu".

    Returns:
        URL without trailing slash.
    """
    return f"https://{region}.{DOMAIN}:{PORT}"


def command_path(bind_domain: str) -> str:
    """Build the path for requests that are passed on to a robot.

    Args:
        bind_domain: Field "bindDomain" of the device list, may be empty.

    Returns:
        Path starting with "/".
    """
    node = bind_domain.split(".")[0]
    return f"/dreame-iot-com{'-' + node if node else ''}/device/sendCommand"


def _splice(obj: dict[str, Any], top: bool = True) -> str:
    """Serialise parameters the way the server does to check the signature.

    Args:
        obj: Parameters.
        top: True for the outermost dict; nested lists are left out.

    Returns:
        "key=value" pairs sorted by key and joined with "&".
    """
    parts = []
    for key in sorted(obj):
        value = obj[key]
        if isinstance(value, dict):
            inner = _splice(value, False)
            parts.append(f"{key}=[{inner}]" if inner else f"{key}=]")
        elif isinstance(value, list):
            if top:
                text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                parts.append(f"{key}={text}")
        elif isinstance(value, bool):
            parts.append(f"{key}={'true' if value else 'false'}")
        elif value is None:
            parts.append(f"{key}=null")
        else:
            parts.append(f"{key}={value if top else json.dumps(value, ensure_ascii=False)}")
    return "&".join(parts)


def sign(params: dict[str, Any], timestamp: int) -> dict[str, Any]:
    """Add the signature to request parameters.

    Args:
        params: Parameters, not changed.
        timestamp: Current time in ms.

    Returns:
        Copy of the parameters with "sign" and "timestamp".
    """
    digest = hashlib.md5((_splice(params) + str(timestamp) + CLIENT_KEY).encode()).hexdigest()
    return {**params, "sign": digest, "timestamp": timestamp}


def headers(username: str, visitor: str, session: Session | None, content_type: str) -> dict[str, str]:
    """Build the headers of a request.

    Args:
        username: Account name.
        visitor: Random hex id, constant for one client object.
        session: Session of the account, None before the first login.
        content_type: FORM or JSON.

    Returns:
        Header name -> value.
    """
    hashes = [hashlib.md5(f"{username}{tag}".encode()).hexdigest()[:8] for tag in "cw"]
    result = {
        "user-agent": USER_AGENT,
        "dreame-meta": f"{APP_VERSION};canvasHash={hashes[0]};webglHash={hashes[1]}"
                       f";visitorIdHash={visitor}",
        "accept-encoding": "gzip",
        "tenant-id": (session and session.tenant_id) or DEFAULT_TENANT,
        "authorization": BASIC_AUTH,
        "content-type": content_type,
    }
    if session:
        if session.region and session.lang and session.country:
            text = f"{session.region}|{session.lang}|{session.country}".encode()
            result["dreame-rlc"] = base64.b64encode(
                encrypt_ecb(CLIENT_KEY.encode(), text)).decode()
        result["dreame-auth"] = session.access_token
    return result


def action_params(
    did: str, siid: int, aiid: int, values: dict[int, Any] | None = None
) -> dict[str, Any]:
    """Build the parameters of a command for the robot.

    Args:
        did: Device id.
        siid: Service id, see codes.ACTION_IDS.
        aiid: Action id, see codes.ACTION_IDS.
        values: Parameters of the action, piid -> value.

    Returns:
        Parameters of the method "action".
    """
    return {"did": did, "siid": siid, "aiid": aiid,
            "in": [{"piid": p, "value": v} for p, v in (values or {}).items()]}


def property_params(did: str, siid: int, piid: int, value: Any) -> list[dict[str, Any]]:
    """Build the parameters to change a property of the robot.

    Args:
        did: Device id.
        siid: Service id, see codes.PROPERTY_IDS.
        piid: Property id, see codes.PROPERTY_IDS.
        value: New raw value.

    Returns:
        Parameters of the method "set_properties".
    """
    return [{"did": did, "siid": siid, "piid": piid, "value": value}]


def event_params(
    uid: str, did: str, region: str, key: tuple[int, int], limit: int
) -> dict[str, Any]:
    """Build the parameters to read what the cloud has recorded about a property.

    Args:
        uid: User id of the owner of the robot, field "masterUid" of the device list.
        did: Device id.
        region: Server region.
        key: (siid, piid) of the property.
        limit: Largest number of entries.

    Returns:
        Parameters for HISTORY_PATH.
    """
    return {"uid": uid, "did": did, "from": HISTORY_START, "limit": limit, "siid": str(key[0]),
            "region": region, "type": 3, "eiid": str(key[1])}


def password_body(username: str, password: str) -> str:
    """Build the body of a login with password.

    Args:
        username: Account name (e-mail or phone number).
        password: Password in plain text; only its salted MD5 is part of the body.

    Returns:
        Form-encoded body.
    """
    digest = hashlib.md5((password + PASSWORD_SALT).encode()).hexdigest()
    return ("grant_type=password&scope=all&platform=ANDROID&type=account"
            f"&username={quote(username, safe='')}&password={digest}")


def refresh_body(refresh_token: str) -> str:
    """Build the body of a token renewal.

    Args:
        refresh_token: Refresh token of the last login or renewal.

    Returns:
        Form-encoded body.
    """
    return ("grant_type=refresh_token&scope=all&platform=ANDROID&type=account"
            f"&refresh_token={quote(refresh_token, safe='')}")
