"""Finite, non-sensitive diagnostics for the Simulation snapshot boundary."""
import errno

FAILURE_STAGES = {
    "context", "session_login", "account", "orders_refresh", "orders_read",
    "orders_normalize", "margin", "positions_read", "positions_normalize",
    "snapshot_build", "artifact_write",
}
# Names and meanings from the pinned Shioaji 1.7.7 exception interface (the
# names 1.7.3 had are all still raised; 1.7.7 adds ShioajiConnectionError and
# ShioajiPermissionError, the latter raised when the SDK's local contract cache
# directory is not writable, a host I/O problem rather than an access
# rejection). Never classify by provider message text, which can contain
# credentials or accounts.
SDK_ERRORS = {
    "ShioajiTimeoutError": ("timeout", None), "ShioajiConnectionError": ("connection", None),
    "ShioajiPermissionError": ("local_io", None),
    "AuthError": ("authentication", None), "TokenError": ("authentication", 401),
    "CaError": ("permission", None), "CaExpiredError": ("permission", None),
    "CaPasswordError": ("permission", None), "AccountNotSignError": ("permission", None),
    "AccountNotProvideError": ("invalid_data", None),
    "SystemMaintenance": ("maintenance", 503), "ServerError": ("provider", None),
    "ValidationError": ("invalid_data", 422), "BadRequestError": ("invalid_data", 400),
    "ShioajiValueError": ("invalid_data", None), "ShioajiTypeError": ("invalid_data", None),
}
EXCEPTION_TYPES = {
    "CliError", "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError",
    "PermissionError", "FileNotFoundError", "OSError", "ValueError", "TypeError",
    "KeyError", "IndexError", "AttributeError", "RuntimeError", "APIError", "OtherError",
} | set(SDK_ERRORS)


def error_identity(details, fallback_code, fallback_message):
    """A known read failure must not depend on words in a provider message."""
    if details["failure_stage"] not in {"session_login", "orders_refresh", "orders_read", "margin", "positions_read"}:
        return fallback_code, fallback_message
    return {
        "timeout": ("broker_timeout", "Simulation snapshot read timed out"),
        "connection": ("broker_unreachable", "Simulation snapshot connection failed"),
        "authentication": ("authentication_rejected", "Simulation snapshot authentication rejected"),
        "permission": ("access_restricted", "Simulation snapshot access rejected"),
        "maintenance": ("broker_service_error", "Simulation provider is under maintenance"),
        "provider": ("broker_service_error", "Simulation provider rejected the read"),
    }.get(details["failure_kind"], (fallback_code, fallback_message))


def failure_details(stage, exc, elapsed_ms):
    name, module = type(exc).__name__, type(exc).__module__
    kind, code = "unknown", None
    sdk = module == "shioaji" or module.startswith("shioaji.")
    if sdk and name in SDK_ERRORS:
        kind, code = SDK_ERRORS[name]
    elif isinstance(exc, TimeoutError):
        kind, name = "timeout", "TimeoutError"
    elif isinstance(exc, ConnectionError):
        kind, name = "connection", "ConnectionError"
    elif isinstance(exc, PermissionError):
        kind, name = "permission", "PermissionError"
    elif isinstance(exc, OSError):
        if exc.errno in {errno.ECONNRESET, errno.ECONNREFUSED, errno.EPIPE, errno.ENETUNREACH, errno.EHOSTUNREACH}:
            kind, name = "connection", "ConnectionError"
        else:
            kind, name = "local_io", "OSError"
    elif isinstance(exc, (ValueError, TypeError, KeyError, IndexError, AttributeError)):
        kind = "invalid_data"
    if name not in EXCEPTION_TYPES or name in SDK_ERRORS and not sdk:
        name = "OtherError"
    result = {"failure_stage": stage, "exception_type": name, "failure_kind": kind,
              "elapsed_ms": max(0, min(150_000, int(elapsed_ms)))}
    if code is not None:
        result["provider_code"] = code
    return result
