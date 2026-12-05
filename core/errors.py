"""Domain errors. Messages are safe to show to end users (no paths, no stack traces)."""

from __future__ import annotations


class KonvertError(Exception):
    """Base class. `user_message` is shown in the UI."""

    status_code = 400

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class NotFoundError(KonvertError):
    status_code = 404


class ValidationFailed(KonvertError):
    status_code = 422


class TooLargeError(KonvertError):
    status_code = 413


class ConflictError(KonvertError):
    status_code = 409


class OperationFailed(KonvertError):
    """Raised by operations when processing fails for a user-explainable reason."""

    status_code = 422
