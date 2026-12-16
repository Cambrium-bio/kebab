__version__ = "0.1.0"


class KebapError(Exception):
    """Something went wrong that the user should be told about."""


class CheckFailed(KebapError):
    """The downloaded file did not pass a safety check."""
