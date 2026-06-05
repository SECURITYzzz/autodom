class GisError(Exception):
    """Base exception for ГИС ЖКХ client errors."""


class GisUnavailableError(GisError):
    """ГИС ЖКХ returned 404 / 5xx — likely maintenance or a breaking update."""


class GisAuthError(GisError):
    """Cookies invalid or session expired."""
