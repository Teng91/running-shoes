"""Compatibility imports for transport-independent application domain errors."""

from backend.errors import (
    RUN_NOT_FOUND,
    SHOE_NOT_FOUND,
    CapacityExceeded,
    Conflict,
    DomainError,
    Invalid,
    NotFound,
    Unauthorized,
    Unprocessable,
)

__all__ = [
    "RUN_NOT_FOUND", "SHOE_NOT_FOUND", "CapacityExceeded", "Conflict", "DomainError",
    "Invalid", "NotFound", "Unauthorized", "Unprocessable",
]
