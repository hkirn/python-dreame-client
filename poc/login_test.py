#!/usr/bin/env python3
"""Feasibility test: does the Dreamehome cloud accept Python's normal TLS?

Logs in, lists the vacuums of the account and reads a few status values. It is
read-only: no command is sent to the robot. The password is asked for, never
stored and never printed. The output contains no device id, MAC or token.

Protocol details are taken from https://github.com/Tasshack/dreame-vacuum
(MIT, Copyright (c) 2022 Tasshack, see licenses/dreame-vacuum.LICENSE).

Usage: login_test.py [--region eu]
"""

import argparse
import base64
import getpass
import gzip
import hashlib
import http.client
import json
import random
import ssl
import sys
import time
from urllib.parse import quote

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

PORT = 13267
CLIENT_KEY = "EETjszu*XI5znHsI"       # signs requests, encrypts the region header
PASSWORD_SALT = "RAylYC%fmSKp7%Tq"
BASIC_AUTH = "Basic ZHJlYW1lX2FwcHYxOkFQXmR2QHpAU1FZVnhOODg="
USER_AGENT = "Dart/3.9 (dart:io)"
APP_VERSION = "cv=a_102060300"

STATES = {
    1: "sweeping", 2: "idle", 3: "paused", 4: "error", 5: "returning", 6: "charging",
    7: "mopping", 8: "drying", 9: "washing", 10: "returning to wash", 11: "building map",
    12: "sweeping and mopping", 13: "charging completed", 14: "upgrading",
}
CHARGING = {1: "charging", 2: "not charging", 3: "charging completed", 5: "returning to charge"}
# (siid, piid) -> (label, names of the values)
PROPERTIES = {
    (2, 1): ("state", STATES),
    (2, 2): ("error code", {}),
    (3, 1): ("battery %", {}),
    (3, 2): ("charging", CHARGING),
    (4, 2): ("cleaning time min", {}),
    (4, 3): ("cleaned area m2", {}),
    (4, 4): ("suction level", {}),
    (4, 23): ("cleaning mode (raw)", {}),
    (4, 25): ("wash base status", {}),
}


class ApiError(Exception):
    """The server refused a request or sent an unexpected answer."""


def splice(obj, top=True):
    """Serialise parameters the way the server does for the signature.

    Args:
        obj: Parameters (dict).
        top: True for the outermost dict; nested lists are left out.

    Returns:
        "key=value" pairs sorted by key and joined with "&".
    """
    parts = []
    for key in sorted(obj):
        value = obj[key]
        if isinstance(value, dict):
            inner = splice(value, False)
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


def sign(params, timestamp):
    """Add the signature to request parameters.

    Args:
        params: Parameters (dict), not changed.
        timestamp: Current time in ms.

    Returns:
        Copy of the parameters with "sign" and "timestamp".
    """
    digest = hashlib.md5((splice(params) + str(timestamp) + CLIENT_KEY).encode()).hexdigest()
    return {**params, "sign": digest, "timestamp": timestamp}


class Cloud:
    """Minimal Dreamehome client on top of http.client."""

    def __init__(self, region, username):
        """Prepare the client; does not connect yet.

        Args:
            region: Server region, e.g. "eu".
            username: E-mail or phone number of the Dreamehome account.
        """
        self.host = f"{region}.iot.dreame.tech"
        self.username = username
        self.session = {}
        self.visitor = hashlib.md5(random.randbytes(16)).hexdigest()
        self.request_id = random.randint(1, 100)

    def _headers(self, content_type):
        """Build the request headers.

        Args:
            content_type: Value of the content-type header.

        Returns:
            Headers as dict.
        """
        def short_hash(tag):
            """Return 8 hex digits derived from the user name and a tag."""
            return hashlib.md5(f"{self.username}{tag}".encode()).hexdigest()[:8]

        s = self.session
        headers = {
            "user-agent": USER_AGENT,
            "dreame-meta": f"{APP_VERSION};canvasHash={short_hash('c')}"
                           f";webglHash={short_hash('w')};visitorIdHash={self.visitor}",
            "accept-encoding": "gzip",
            "tenant-id": s.get("tenant_id") or "000000",
            "authorization": BASIC_AUTH,
            "content-type": content_type,
        }
        if s.get("region") and s.get("lang") and s.get("country"):
            text = f"{s['region']}|{s['lang']}|{s['country']}".encode()
            cipher = AES.new(CLIENT_KEY.encode(), AES.MODE_ECB)
            headers["dreame-rlc"] = base64.b64encode(cipher.encrypt(pad(text, 16))).decode()
        if s.get("access_token"):
            headers["dreame-auth"] = s["access_token"]
        return headers

    def _post(self, path, body, content_type):
        """Send one POST request.

        Args:
            path: Path starting with "/".
            body: Request body (str) or None.
            content_type: Value of the content-type header.

        Returns:
            Decoded JSON answer.

        Raises:
            ApiError: HTTP status is not 200 or the answer is not JSON.
        """
        conn = http.client.HTTPSConnection(
            self.host, PORT, timeout=15, context=ssl.create_default_context())
        try:
            conn.request("POST", path, body, self._headers(content_type))
            response = conn.getresponse()
            content = response.read()
            if response.getheader("content-encoding", "").lower() == "gzip":
                content = gzip.decompress(content)
        finally:
            conn.close()
        text = content.decode("utf-8", "replace")
        if response.status != 200:
            raise ApiError(f"HTTP {response.status}: {text[:300]}")
        try:
            return json.loads(text)
        except ValueError:
            raise ApiError(f"no JSON: {text[:300]}") from None

    def login(self, password):
        """Log in with the password.

        Args:
            password: Password of the account in plain text (sent as salted MD5 over TLS).

        Raises:
            ApiError: The login was refused.
        """
        digest = hashlib.md5((password + PASSWORD_SALT).encode()).hexdigest()
        body = ("grant_type=password&scope=all&platform=ANDROID&type=account"
                f"&username={quote(self.username, safe='')}&password={digest}")
        data = self._post("/dreame-auth/oauth/token", body, "application/x-www-form-urlencoded")
        if "access_token" not in data:
            raise ApiError(f"no token, answer has the fields {sorted(data)}")
        self.session = data

    def call(self, path, params=None):
        """Call an API function.

        Args:
            path: Path without leading "/".
            params: Parameters (dict) or None.

        Returns:
            Field "data" of the answer.

        Raises:
            ApiError: The server reported an error.
        """
        body = None
        if params is not None:
            body = json.dumps(sign(params, int(time.time() * 1000)), separators=(",", ":"))
        answer = self._post(f"/{path}", body, "application/json")
        if answer.get("code") != 0 or answer.get("data") is None:
            raise ApiError(f"code {answer.get('code')}: {answer.get('msg') or answer.get('message')}")
        return answer["data"]

    def devices(self):
        """Read the devices of the account.

        Returns:
            List of device dicts.
        """
        return self.call("dreame-user-iot/iotuserbind/device/listV2")["page"]["records"]

    def properties(self, device, keys):
        """Read properties of a device.

        Args:
            device: Device dict from devices().
            keys: List of (siid, piid).

        Returns:
            Dict (siid, piid) -> value; unsupported properties are missing.
        """
        did = str(device["did"])
        domain = (device.get("bindDomain") or "").split(".")[0]
        self.request_id += 1
        labels = {str(i): key for i, key in enumerate(keys)}
        wanted = [{"did": label, "siid": s, "piid": p} for label, (s, p) in labels.items()]
        data = self.call(
            f"dreame-iot-com{'-' + domain if domain else ''}/device/sendCommand",
            {"did": did, "id": self.request_id,
             "data": {"did": did, "id": self.request_id, "method": "get_properties", "params": wanted}},
        )
        result = {}
        for item in data.get("result") or []:
            key = (item["siid"], item["piid"]) if "siid" in item else labels.get(str(item.get("did")))
            if item.get("code") == 0 and "value" in item:
                result[key] = item["value"]
        return result


def main():
    """Run the test.

    Returns:
        Exit code: 0 = values were read, 1 = failed.
    """
    parser = argparse.ArgumentParser(description="Dreamehome login test (read-only)")
    parser.add_argument("--region", default="eu", help="server region (default: eu)")
    args = parser.parse_args()

    username = input("Dreamehome user (e-mail or phone): ").strip()
    cloud = Cloud(args.region, username)
    step = "login"
    try:
        cloud.login(getpass.getpass("Password (not shown): "))
        print("[ok] login with normal TLS")
        step = "device list"
        vacuums = [d for d in cloud.devices() if ".vacuum." in d.get("model", "")]
        print(f"[ok] device list: {len(vacuums)} vacuum(s)")
        got_values = False
        for device in vacuums:
            print(f"\nModel: {device['model']}  firmware: {device.get('ver')}  online: {device.get('online')}")
            step = "status"
            values = cloud.properties(device, list(PROPERTIES))
            got_values = got_values or bool(values)
            for key, (label, names) in PROPERTIES.items():
                value = values.get(key)
                name = names.get(value) if isinstance(value, int) else None
                shown = "not available" if value is None else f"{name} ({value})" if name else value
                print(f"  {label:20} {shown}")
        return 0 if got_values else 1
    except (ApiError, OSError, http.client.HTTPException) as ex:
        print(f"[failed] {step}: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
