"""Exceptions of the library. Callers only have to catch :class:`DreameError`."""


class DreameError(Exception):
    """Base class of all errors of this library."""


class AuthError(DreameError):
    """The credentials or the saved session were refused; ask the user to log in."""


class NoConnectionError(DreameError):
    """The server could not be reached or did not answer in time."""


class ServerError(DreameError):
    """The server answered with an HTTP error or something that is not valid."""


class RateLimitedError(ServerError):
    """The server refuses requests for now because there were too many."""


class RequestError(DreameError):
    """The server understood the request but reported an error.

    Attributes:
        code: Error code of the Dreame cloud, None if there was none.
    """

    def __init__(self, message, code=None):
        """Create the error.

        Args:
            message: Description for logs.
            code: Error code of the Dreame cloud or None.
        """
        super().__init__(message)
        self.code = code


class DeviceUnavailableError(DreameError):
    """The cloud did not get an answer from the robot (e.g. it is offline)."""
