"""Errors the domain and application layers raise. Adapters map them to HTTP codes."""


class BadInput(ValueError):
    """The caller sent something invalid (400)."""


class NotFound(LookupError):
    """The thing asked for does not exist (404)."""


class ModelUnavailable(RuntimeError):
    """The local model server cannot be reached (503, or a graceful fallback)."""


class SourceUnavailable(RuntimeError):
    """An outside source such as arXiv cannot be reached (502)."""


class Unauthorized(PermissionError):
    """No valid sign-in (401)."""


class Forbidden(PermissionError):
    """Signed in, but not allowed to do this (403)."""
