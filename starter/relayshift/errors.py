"""Error types shared by the RelayShift modules."""


class RelayError(Exception):
    """Base error carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class DispatchError(RelayError):
    """Raised by the v1 dispatch, driver-shift and billing modules."""


class ReassignError(RelayError):
    """Raised by the v2 reassignment feature."""
