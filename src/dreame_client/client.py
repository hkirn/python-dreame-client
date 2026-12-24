"""Asynchronous client of the Dreamehome cloud."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import secrets
import time
from typing import Any, Callable

import httpx

from . import codes, protocol
from .errors import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    NoConnectionError,
    NotConfirmedError,
    NotSupportedError,
    RateLimitedError,
    RequestError,
    ServerError,
)
from .map import VacuumMap, decode_map
from .models import (
    SUCTION_LEVELS,
    Consumable,
    Device,
    RequestInfo,
    Session,
    VacuumStatus,
    can_clean_station,
    has_station_tasks,
    check_wet,
    cleaning_mode_value,
    consumable_keys,
    parse_consumables,
    parse_status,
    status_keys,
    switches,
    warning_value,
    wetness_value,
)

_LOGGER = logging.getLogger(__name__)

#: Renew the access token if it is valid for less than this time (s)
RENEW_MARGIN = 600
#: The robot answers at most this many properties per request
MAX_PROPERTIES = 15
#: Waiting time (s) before each repetition of a request after a temporary failure
RETRY_DELAYS = (0.5, 1.0)
#: The same after a reading request that did not reach the robot
ROBOT_RETRY_DELAYS = (1.0, 2.0)
#: Code of the cloud for "device offline". It often comes although the robot is online and
#: works again seconds later. Whether the robot got the request is unknown.
ROBOT_UNREACHABLE = 80001
#: Waiting time (s) before the map is requested again after an answer without a map
MAP_RETRY_DELAYS = (2.0, 4.0)
#: Larger map files are refused (bytes)
MAX_MAP_FILE = 8 * 1024 * 1024
#: Request for a complete map (FRAME_INFO)
_MAP_REQUEST = '{"req_type":1,"frame_type":"I","force_type":1}'


class DreameCloud:
    """Access to the robots of one Dreamehome account.

    Use it as ``async with DreameCloud(...) as cloud``. The client logs in when
    needed and renews the tokens by itself.
    """

    def __init__(
        self,
        username: str,
        password: str | None = None,
        *,
        region: str = "eu",
        session: Session | None = None,
        on_session: Callable[[Session], None] | None = None,
        timeout: float = 15.0,
        read_timeout: float = 8.0,
        on_request: Callable[[RequestInfo], None] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Create the client; does not connect yet.

        Args:
            username: E-mail address or phone number of the account.
            password: Password; may be None if a session is given.
            region: Server region of the account, e.g. "eu".
            session: Session saved earlier, avoids the login with password.
            on_session: Called with every new session. Save it there if at all:
                a renewal may invalidate the previous tokens.
            timeout: Limit in s for connecting and for each answer.
            read_timeout: The same for requests that only read and are repeated after a
                failure. Logins and commands use ``timeout``: it would be unclear
                whether they worked.
            on_request: Called after every request, e.g. to write a log.
            transport: Replacement for the network, for tests.
        """
        self._username = username
        self._password = password
        self._region = region
        self._session = session
        self._on_session = on_session
        self._read_timeout = read_timeout
        self._on_request = on_request
        self._visitor = secrets.token_hex(16)
        self._request_id = random.randint(1, 100)
        self._auth_lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            base_url=protocol.base_url(region), timeout=timeout, transport=transport)

    async def __aenter__(self) -> DreameCloud:
        """Return the client itself."""
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Close the connections.

        Args:
            exc_info: Exception that ended the block, not used.
        """
        await self.close()

    async def close(self) -> None:
        """Close the connections; the client is not used afterwards."""
        await self._http.aclose()

    # ---- session ---------------------------------------------------------
    async def login(self) -> Session:
        """Make sure that there is a valid session.

        Only needed to check the credentials early, all other methods do it too.

        Returns:
            The current session.

        Raises:
            AuthError: The credentials were refused or are missing.
            DreameError: The server could not be used.
        """
        async with self._auth_lock:
            if self._session is None or self._session.expires_at - time.time() < RENEW_MARGIN:
                await self._authenticate()
            return self._session

    async def _renew(self, refused_token: str) -> None:
        """Get new tokens after the server refused the current one.

        Args:
            refused_token: Access token of the refused request. If another task
                has replaced it in the meantime, nothing is done.
        """
        async with self._auth_lock:
            if self._session is None or self._session.access_token == refused_token:
                await self._authenticate()

    async def _authenticate(self) -> None:
        """Log in with the refresh token, otherwise with the password.

        Raises:
            AuthError: Both were refused or are missing.
        """
        if self._session and self._session.refresh_token:
            try:
                await self._request_token(protocol.refresh_body(self._session.refresh_token))
                return
            except AuthError:
                _LOGGER.info("The refresh token was refused")
        self._session = None
        if not self._password:
            raise AuthError("the session has expired and there is no password")
        try:
            await self._request_token(protocol.password_body(self._username, self._password))
        except AuthError:
            # never repeat a refused password, this could lock the account
            self._password = None
            raise

    async def _request_token(self, body: str) -> None:
        """Request tokens and take them over.

        Args:
            body: Form-encoded body of the login request.

        Raises:
            AuthError: The server refused the login data.
            ServerError: The answer is not usable.
        """
        response = await self._post("login", protocol.LOGIN_PATH, body, protocol.FORM, None)
        if response.status_code in (400, 401, 403):
            raise AuthError(f"login refused (HTTP {response.status_code}): {response.text[:200]}")
        data = _json(response)
        old = self._session
        try:
            session = Session(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token"),
                expires_at=time.time() + float(data["expires_in"]),
                region=data.get("region") or (old and old.region),
                lang=data.get("lang") or (old and old.lang),
                country=data.get("country") or (old and old.country),
                tenant_id=data.get("tenant_id") or (old and old.tenant_id),
            )
        except (KeyError, TypeError, ValueError):
            raise ServerError("the login answer contains no usable token") from None
        self._session = session
        if self._on_session:
            self._on_session(session)

    # ---- requests --------------------------------------------------------
    async def _post(
        self, name: str, path: str, body: str | None, content_type: str,
        session: Session | None, repeat: bool = True,
    ) -> httpx.Response:
        """Send a request.

        Args:
            name: What it does, for RequestInfo.
            path: Path starting with "/".
            body: Body or None.
            content_type: protocol.FORM or protocol.JSON.
            session: Session for the headers, None for the login.
            repeat: Repeat it after temporary failures. False for commands: the robot
                may have received the first one.

        Returns:
            Answer with any HTTP status except the ones reported as error.

        Raises:
            NoConnectionError: No answer.
            RateLimitedError: HTTP 429.
        """
        headers = protocol.headers(self._username, self._visitor, session, content_type)
        reading = repeat and session is not None
        timeout = self._read_timeout if reading else httpx.USE_CLIENT_DEFAULT
        delays = (*(RETRY_DELAYS if repeat else ()), None)
        for attempt, delay in enumerate(delays, 1):
            start = time.monotonic()
            result = "cancelled"
            try:
                response = await self._http.post(path, content=body, headers=headers,
                                                 timeout=timeout)
                result = _summary(response)
            except httpx.TransportError as ex:
                result = type(ex).__name__
                if delay is None:
                    raise NoConnectionError(f"{type(ex).__name__}: {ex}") from ex
            else:
                if response.status_code == 429:
                    raise RateLimitedError("too many requests (HTTP 429)")
                if response.status_code not in (502, 503, 504) or delay is None:
                    return response
            finally:
                if self._on_request:
                    self._on_request(
                        RequestInfo(name, time.monotonic() - start, result, attempt))
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def _call(
        self, path: str, params: dict[str, Any] | None = None, repeat: bool = True
    ) -> Any:
        """Call an API function, logging in before if necessary.

        Args:
            path: Path starting with "/".
            params: Parameters without signature or None.
            repeat: See :meth:`_post`. A request refused because of the session is
                repeated in any case, it did not reach the robot.

        Returns:
            Field "data" of the answer, may be None.

        Raises:
            AuthError: The session was refused, also after a renewal.
            DeviceUnavailableError: The cloud did not reach the robot.
            RequestError: The server reported an error.
            DreameError: Any other failure.
        """
        for attempt in (1, 2):
            session = await self.login()
            body = None
            if params is not None:
                signed = protocol.sign(params, int(time.time() * 1000))
                body = json.dumps(signed, separators=(",", ":"))
            response = await self._post(_name(params), path, body, protocol.JSON, session, repeat)
            if response.status_code != 401:
                break
            if attempt == 2:
                raise AuthError("the server refuses the session")
            await self._renew(session.access_token)
        answer = _json(response)
        if answer.get("code") == ROBOT_UNREACHABLE:
            raise DeviceUnavailableError("the cloud did not reach the robot")
        if answer.get("code") != 0:
            text = answer.get("msg") or answer.get("message") or "unknown error"
            raise RequestError(f"{text} (code {answer.get('code')})", answer.get("code"))
        return answer.get("data")

    # ---- robots ----------------------------------------------------------
    async def list_vacuums(self) -> list[Device]:
        """Read the robot vacuums of the account.

        Returns:
            All vacuums, empty if there are none.

        Raises:
            DreameError: The list could not be read.
        """
        data = await self._call(protocol.DEVICES_PATH)
        try:
            records = data["page"]["records"] or []
        except (KeyError, TypeError):
            raise ServerError("unexpected format of the device list") from None
        return [Device.from_api(r) for r in records if ".vacuum." in (r.get("model") or "")]

    async def get_properties(
        self, device: Device, keys: list[tuple[int, int]]
    ) -> dict[tuple[int, int], Any]:
        """Read raw properties of a robot.

        Args:
            device: Robot from :meth:`list_vacuums`.
            keys: (siid, piid) pairs to read.

        Returns:
            (siid, piid) -> value. Properties the robot does not have are missing.

        Raises:
            DeviceUnavailableError: The robot did not answer.
            DreameError: Any other failure.
        """
        values = {}
        for start in range(0, len(keys), MAX_PROPERTIES):
            batch = keys[start:start + MAX_PROPERTIES]
            labels = {str(start + i): key for i, key in enumerate(batch)}
            wanted = [{"did": label, "siid": s, "piid": p} for label, (s, p) in labels.items()]
            for item in await self._send(device, "get_properties", wanted):
                if "siid" in item and "piid" in item:
                    key = (item["siid"], item["piid"])
                else:
                    key = labels.get(str(item.get("did")))
                if key and item.get("code") == 0 and item.get("value") is not None:
                    values[key] = item["value"]
        return values

    def _message(self, device: Device, method: str, params: Any) -> tuple[str, dict[str, Any]]:
        """Build a request that the cloud passes on to a robot.

        Args:
            device: The robot.
            method: Method name of the robot.
            params: Parameters of the method.

        Returns:
            Path and parameters for :meth:`_call`.
        """
        self._request_id += 1
        common = {"did": device.id, "id": self._request_id}
        return (protocol.command_path(device.bind_domain),
                {**common, "data": {**common, "method": method, "params": params}})

    async def _send(self, device: Device, method: str, params: Any) -> Any:
        """Pass a reading request on to the robot.

        Args:
            device: Robot to ask.
            method: Method name of the robot. Must not change anything, because
                the request is repeated after failures.
            params: Parameters of the method.

        Returns:
            Result sent by the robot.

        Raises:
            DeviceUnavailableError: The robot did not answer, also not after repetitions.
        """
        for delay in (*ROBOT_RETRY_DELAYS, None):
            try:
                data = await self._call(*self._message(device, method, params))
            except DeviceUnavailableError:
                data = None
            if data and data.get("result") is not None:
                return data["result"]
            if delay is not None:
                await asyncio.sleep(delay)
        raise DeviceUnavailableError("the robot did not answer")

    async def get_status(self, device: Device, consumables: bool = True) -> VacuumStatus:
        """Read the status of a robot.

        Args:
            device: Robot from :meth:`list_vacuums`.
            consumables: Read them too. False halves the time, because one request to the
                robot is enough; they change slowly, see :meth:`get_consumables`.

        Returns:
            The current status.

        Raises:
            DeviceUnavailableError: The robot did not answer.
            DreameError: Any other failure.
        """
        return parse_status(
            device.model, await self.get_properties(device, status_keys(consumables)))

    async def get_consumables(self, device: Device) -> dict[str, Consumable]:
        """Read how long the consumables of a robot last.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Returns:
            Like VacuumStatus.consumables.

        Raises:
            DreameError: As for :meth:`get_status`.
        """
        return parse_consumables(await self.get_properties(device, consumable_keys()))

    # ---- map -------------------------------------------------------------
    async def get_map(self, device: Device) -> VacuumMap:
        """Read the map with rooms, positions and the way of the last cleaning.

        The robot uploads its current map to the cloud for this; it does not move. Changes
        nothing, so requests are repeated after failures.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DeviceUnavailableError: The robot did not answer.
            ServerError: The robot sent no map, also not after repetitions, or it is not usable.
            DreameError: Any other failure.
        """
        text, key = await self._map_source(device)
        if key is not None:
            text, key = await self._map_file(device, text), key or None
        # takes a moment, other tasks have to go on
        return await asyncio.to_thread(decode_map, text, device.model, key)

    async def _map_source(self, device: Device) -> tuple[str, str | None]:
        """Ask the robot for its map.

        Args:
            device: The robot.

        Returns:
            (packed map, None) or (file name in the cloud, its key or "").
        """
        ids = {name: codes.PROPERTY_IDS[name][1] for name in
               ("MAP_DATA", "FRAME_INFO", "OBJECT_NAME", "OLD_MAP_DATA")}
        params = protocol.action_params(device.id, *codes.ACTION_IDS["REQUEST_MAP"],
                                        {ids["FRAME_INFO"]: _MAP_REQUEST})
        # the robot sometimes answers without a map and has one a moment later
        for delay in (*MAP_RETRY_DELAYS, None):
            answer = await self._send(device, "action", params)
            items = answer.get("out") if isinstance(answer, dict) else None
            values = {item.get("piid"): item.get("value") for item in items or []
                      if isinstance(item, dict)}
            name = values.get(ids["OBJECT_NAME"])
            if not name and values.get(ids["MAP_DATA"]):
                return str(values[ids["MAP_DATA"]]), None
            if not name and values.get(ids["OLD_MAP_DATA"]):
                kind, _, name = str(values[ids["OLD_MAP_DATA"]]).partition(",")
                if kind == "0" and name:
                    return name, None
            if name:
                break
            if delay is not None:
                await asyncio.sleep(delay)
        else:
            key = codes.PROPERTY_IDS["OBJECT_NAME"]
            name = (await self.get_properties(device, [key])).get(key)
        if isinstance(name, list):
            name = name[0] if name else None
        if not name:
            code = answer.get("code") if isinstance(answer, dict) else None
            fields = ", ".join(str(n) for n, value in values.items() if value in ("", None)) or "none"
            raise ServerError(f"the robot sent no map (code {code}, empty fields: {fields})")
        name, _, key = str(name).partition(",")
        return name, key

    async def _map_file(self, device: Device, name: str) -> str:
        """Download a map file.

        Args:
            device: Robot it belongs to.
            name: File name in the cloud (personal data).

        Raises:
            ServerError: The file is not available.
            NoConnectionError: No answer.
        """
        url = await self._call(protocol.FILE_URL_PATH, {
            "did": device.id, "model": device.model, "filename": name, "region": self._region})
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ServerError("the cloud does not offer the map file")
        for attempt, delay in enumerate((*RETRY_DELAYS, None), 1):
            start, result = time.monotonic(), "cancelled"
            try:
                # the address is signed; no headers of the account to this other server
                async with self._http.stream("GET", url, timeout=self._read_timeout) as response:
                    result = f"HTTP {response.status_code}"
                    if response.status_code == 200:
                        data = bytearray()
                        async for part in response.aiter_bytes():
                            data += part
                            if len(data) > MAX_MAP_FILE:
                                raise ServerError("the map file is too large")
                        return data.decode("ascii", "replace")
                    if delay is None or response.status_code < 500:
                        raise ServerError(f"the map file is not available ({result})")
            except httpx.TransportError as ex:
                result = type(ex).__name__
                if delay is None:
                    # without the text, it could contain the address
                    raise NoConnectionError(result) from None
            finally:
                if self._on_request:
                    self._on_request(
                        RequestInfo("map file", time.monotonic() - start, result, attempt))
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    # ---- commands --------------------------------------------------------
    async def start(self, device: Device) -> None:
        """Start cleaning everything or continue a paused cleaning.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            CommandError: The robot refused the command.
            NotConfirmedError: It is unknown whether the robot got the command.
            DreameError: The command was not sent.
        """
        await self._command(device, "START")

    async def pause(self, device: Device) -> None:
        """Pause the cleaning; :meth:`start` continues it.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DreameError: As for :meth:`start`.
        """
        await self._command(device, "PAUSE")

    async def stop(self, device: Device) -> None:
        """End the cleaning. The robot stays where it is.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DreameError: As for :meth:`start`.
        """
        await self._command(device, "STOP")

    async def return_to_dock(self, device: Device) -> None:
        """End the cleaning and send the robot to its station.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DreameError: As for :meth:`start`.
        """
        await self._command(device, "CHARGE")

    async def locate(self, device: Device) -> None:
        """Let the robot make a sound; it does not move.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DreameError: As for :meth:`start`.
        """
        await self._command(device, "LOCATE")

    async def start_station_cleaning(self, device: Device) -> None:
        """Start the program for cleaning the washboard of the station.

        The robot has to be at its station, which must not wash or drain at the moment;
        the caller has to check that. The robot may drive out of the station.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            NotSupportedError: See ``can_clean_station(device)``; nothing was sent.
            DreameError: As for :meth:`start`.
        """
        if not can_clean_station(device):
            raise NotSupportedError(f"{device.model} with this firmware has no station cleaning")
        await self._command(device, "START_WASHING", "5,1")

    async def continue_washing(self, device: Device) -> None:
        """Continue washing the mops after an interruption, e.g. an empty water tank.

        Only for a status with ``station`` "paused"; the caller has to check that.
        :meth:`start` is for a paused cleaning.

        Args:
            device: Robot from :meth:`list_vacuums`.

        Raises:
            DreameError: As for :meth:`start`.
        """
        if has_station_tasks(device):
            await self._command(device, "START_WASHING", "1,1")
        else:
            await self._command(device, "START")

    async def clear_warning(self, device: Device, error_code: int) -> None:
        """Confirm a warning, so that the robot does not report it any more.

        Args:
            device: Robot from :meth:`list_vacuums`.
            error_code: VacuumStatus.error_code of a status with ``clearable``.

        Raises:
            NotSupportedError: It cannot be confirmed; nothing was sent.
            DreameError: As for :meth:`start`.
        """
        value = warning_value(device.model, error_code)
        if value is None:
            raise NotSupportedError(f"number {error_code} cannot be confirmed")
        await self._command(device, "CLEAR_WARNING", f"[{value}]")

    async def _command(self, device: Device, action: str, value: str | None = None) -> None:
        """Send a command exactly once.

        Args:
            device: Robot that receives it.
            action: Name from codes.ACTION_IDS.
            value: Parameter of the action, sent as CLEANING_PROPERTIES.

        Raises:
            CommandError: The robot refused the command.
            NotConfirmedError: No usable answer after sending.
            DreameError: Failure before sending, or the cloud reported an error.
        """
        await self.login()      # its failures happen before the command is sent
        values = None if value is None else {codes.PROPERTY_IDS["CLEANING_PROPERTIES"][1]: value}
        params = protocol.action_params(device.id, *codes.ACTION_IDS[action], values)
        self._check(await self._send_once(device, "action", params))

    # ---- settings --------------------------------------------------------
    async def set_cleaning_mode(self, device: Device, mode: str) -> None:
        """Choose what the next cleaning does. Nothing is sent if it is set already.

        Has no effect while CleanGenius or room settings are on, see
        :class:`VacuumStatus`. Do not change it during a cleaning.

        Args:
            device: Robot from :meth:`list_vacuums`.
            mode: Name from ``cleaning_modes(device.model)``.

        Raises:
            ValueError: Unknown name.
            NotSupportedError: The model does not have this mode or stores it in an
                unknown way.
            DreameError: As for :meth:`start`.
        """
        cleaning_mode_value(device.model, 0, mode)      # wrong names fail before reading
        key = codes.PROPERTY_IDS["CLEANING_MODE"]
        current = (await self.get_properties(device, [key])).get(key)
        value = cleaning_mode_value(device.model, current, mode)
        if value != current:
            await self._set_property(device, "CLEANING_MODE", value)

    async def set_suction(self, device: Device, level: str) -> None:
        """Choose the suction level; this also switches off the maximum suction.

        Has no effect while CleanGenius or room settings are on, see
        :class:`VacuumStatus`.

        Args:
            device: Robot from :meth:`list_vacuums`.
            level: Name from SUCTION_LEVELS.

        Raises:
            ValueError: Unknown name.
            DreameError: As for :meth:`start`.
        """
        if level not in SUCTION_LEVELS:
            raise ValueError(f"unknown suction level {level!r}")
        key = codes.PROPERTY_IDS["AUTO_SWITCH_SETTINGS"]
        maximum = codes.SWITCH_KEYS["MAX_SUCTION_POWER"]
        if switches((await self.get_properties(device, [key])).get(key)).get(maximum) == 1:
            await self._set_property(device, "AUTO_SWITCH_SETTINGS",
                                     json.dumps({"k": maximum, "v": 0}, separators=(",", ":")))
        number = next(n for n, name in codes.SUCTION_LEVELS.items() if name == level)
        await self._set_property(device, "SUCTION_LEVEL", number)

    async def set_mop_humidity(self, device: Device, level: str) -> None:
        """Choose how wet the mops are.

        Has no effect while CleanGenius or room settings are on, see
        :class:`VacuumStatus`.

        Args:
            device: Robot from :meth:`list_vacuums`.
            level: Name from ``mop_humidity_levels(device.model)``.

        Raises:
            ValueError: Unknown name.
            NotSupportedError: The model stores it in an unknown way, or "wet" does not
                fit the mop washing interval; nothing was sent.
            DreameError: As for :meth:`start`.
        """
        value = wetness_value(device.model, level)
        if level == "wet":
            keys = [codes.PROPERTY_IDS[n] for n in ("CLEANING_MODE", "AUTO_SWITCH_SETTINGS")]
            found = await self.get_properties(device, keys)
            check_wet(*(found.get(key) for key in keys))
        await self._set_property(device, "WETNESS_LEVEL", value)

    async def _set_property(self, device: Device, name: str, value: Any) -> None:
        """Change a property of the robot, sent exactly once.

        Args:
            device: Robot that receives it.
            name: Name from codes.PROPERTY_IDS.
            value: New raw value.

        Raises:
            DreameError: As for :meth:`_command`.
        """
        await self.login()
        params = protocol.property_params(device.id, *codes.PROPERTY_IDS[name], value)
        result = await self._send_once(device, "set_properties", params)
        self._check(result[0] if isinstance(result, list) and result else None)

    async def _send_once(self, device: Device, method: str, params: Any) -> Any:
        """Pass a changing request on to the robot without ever repeating it.

        Args:
            device: Robot that receives it.
            method: Method name of the robot.
            params: Parameters of the method.

        Returns:
            Result sent by the robot, None if there is none.

        Raises:
            NotConfirmedError: No usable answer of the cloud after sending.
            DreameError: The cloud reported an error.
        """
        try:
            data = await self._call(*self._message(device, method, params), repeat=False)
        except RateLimitedError:
            raise
        except (DeviceUnavailableError, NoConnectionError, ServerError) as ex:
            raise NotConfirmedError(f"no confirmation from the robot: {ex}") from ex
        return data.get("result") if isinstance(data, dict) else None

    @staticmethod
    def _check(result: Any) -> None:
        """Check the answer of the robot to a changing request.

        Args:
            result: Result for one action or property.

        Raises:
            CommandError: The robot refused it.
            NotConfirmedError: The answer has no code.
        """
        if not isinstance(result, dict) or "code" not in result:
            raise NotConfirmedError("the robot did not confirm the command")
        if result["code"] != 0:
            raise CommandError(f"the robot refused the command (code {result['code']})",
                               result["code"])


def _name(params: dict[str, Any] | None) -> str:
    """Describe a request for RequestInfo.

    Args:
        params: Parameters of :meth:`DreameCloud._call`.

    Returns:
        Method and what it changes, e.g. "set_properties 4.4=1"; no device id.
    """
    if params is None:
        return "list_vacuums"
    if "data" not in params:
        return "map address"
    method, data = params["data"]["method"], params["data"]["params"]
    if method == "action" and (data["siid"], data["aiid"]) == codes.ACTION_IDS["REQUEST_MAP"]:
        return "request map"
    if method == "action":
        values = "".join(f"={p['value']}" for p in data["in"])
        return f"{method} {data['siid']}.{data['aiid']}{values}"
    if method == "set_properties":
        return " ".join([method, *(f"{p['siid']}.{p['piid']}={p['value']}" for p in data)])
    return method


def _summary(response: httpx.Response) -> str:
    """Describe an answer for RequestInfo, without texts of the server.

    Args:
        response: Answer of the server.

    Returns:
        HTTP status and, if present, the codes of cloud and robot.
    """
    parts = [f"HTTP {response.status_code}"]
    try:
        answer = response.json()
    except ValueError:
        return parts[0]
    if not isinstance(answer, dict):
        return parts[0]
    if isinstance(answer.get("code"), int):
        parts.append(f"code {answer['code']}")
    if response.request.url.path.endswith("/sendCommand"):
        data = answer.get("data")
        result = data.get("result") if isinstance(data, dict) else None
        if result is None:
            parts.append("no answer of the robot")
        elif isinstance(result, dict):
            parts.append(f"robot code {result.get('code')}")
        elif isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict):
            parts.append(f"robot code {result[0].get('code')}")
    return ", ".join(parts)


def _json(response: httpx.Response) -> dict[str, Any]:
    """Decode an answer.

    Args:
        response: Answer of the server.

    Returns:
        The JSON object.

    Raises:
        ServerError: HTTP status is not 200 or the content is no JSON object.
    """
    if response.status_code != 200:
        raise ServerError(f"HTTP {response.status_code}: {response.text[:200]}")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ServerError("the server did not answer with a JSON object")
    return data
