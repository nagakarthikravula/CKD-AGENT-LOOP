"""Local configuration error taxonomy for Member 1 Phase 3 configuration.

Note: These are local Phase 3 configuration errors, distinct from authoritative
shared inter-member execution ErrorCode definitions.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class ConfigErrorCode(str, Enum):
    """Structured error categories for Phase 3 configuration and path policy."""

    CONFIG_FILE_NOT_FOUND = "CONFIG_FILE_NOT_FOUND"
    CONFIG_PARSE_ERROR = "CONFIG_PARSE_ERROR"
    CONFIG_SCHEMA_INVALID = "CONFIG_SCHEMA_INVALID"
    CONFIG_DUPLICATE_KEY = "CONFIG_DUPLICATE_KEY"
    CONFIG_UNSUPPORTED_SCOPE = "CONFIG_UNSUPPORTED_SCOPE"
    CONFIG_UNSUPPORTED_VERSION = "CONFIG_UNSUPPORTED_VERSION"
    CONFIG_PATH_INVALID = "CONFIG_PATH_INVALID"
    CONFIG_PATH_ESCAPE = "CONFIG_PATH_ESCAPE"
    CONFIG_DATASET_NOT_ALLOWED = "CONFIG_DATASET_NOT_ALLOWED"
    CONFIG_FEATURE_INVALID = "CONFIG_FEATURE_INVALID"
    CONFIG_TARGET_LEAKAGE = "CONFIG_TARGET_LEAKAGE"
    CONFIG_MODEL_DOMAIN_INVALID = "CONFIG_MODEL_DOMAIN_INVALID"
    CONFIG_RESOURCE_INVALID = "CONFIG_RESOURCE_INVALID"
    CONFIG_TRACKING_INVALID = "CONFIG_TRACKING_INVALID"


_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "credential",
    "authorization",
    "patient",
    "landmark",
)


def sanitize_error_context(context: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of context with sensitive keys redacted and tracebacks excluded."""
    if not context:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in context.items():
        key_str = str(key)
        lowered = key_str.lower()
        if any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS):
            sanitized[key_str] = "<REDACTED>"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            sanitized[key_str] = value
        else:
            sanitized[key_str] = str(value)
    return sanitized


class ConfigurationError(Exception):
    """Typed, sanitized configuration error raised on fail-closed validation."""

    def __init__(
        self,
        code: ConfigErrorCode,
        message: str,
        *,
        safe_context: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.safe_context = sanitize_error_context(safe_context)
        super().__init__(f"[{code.value}] {message}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize error into a sanitized dictionary without raw credentials."""
        return {
            "error_code": self.code.value,
            "message": str(self),
            "safe_context": dict(self.safe_context),
        }
