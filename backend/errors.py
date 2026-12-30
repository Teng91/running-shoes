"""Transport-independent domain errors shared by backend rules and services."""

RUN_NOT_FOUND = "找不到這筆跑步，可能已經刪除"
SHOE_NOT_FOUND = "找不到這雙跑鞋，可能已經刪除"


class DomainError(Exception):
    pass


class NotFound(DomainError):
    pass


class Invalid(DomainError):
    pass


class Unprocessable(DomainError):
    """A valid value that breaks a rule only the account can decide, such as its today."""


class Conflict(DomainError):
    pass


class Unauthorized(DomainError):
    pass


class CapacityExceeded(DomainError):
    pass
