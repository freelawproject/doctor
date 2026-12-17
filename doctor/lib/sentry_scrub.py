"""Keep presigned URLs and credentials out of Sentry.

Bitonal requests carry presigned S3 URLs, which are bearer credentials
until they expire: whoever reads one can fetch or overwrite that object.
Error events, breadcrumbs for outgoing HTTP calls and exception messages
can all quote them, so everything bound for Sentry goes through here.
"""

import re
from typing import Any

REDACTED = "[redacted]"

# A URL, with everything after its "?" in a group of its own: that is
# where a presigned URL keeps its signature and credential. The query is
# optional so a URL without one is consumed in a single match; required,
# every "https://" the scan had run over was tried again as a new start,
# quadratic in a string of them. Case-insensitive because urlparse
# lowercases the scheme, so "HTTPS://" passes the egress check and the
# event's request data quotes it as sent.
URL = re.compile(r"(https?://[^\s\"'<>?#]+)(\?[^\s\"'<>]*)?", re.IGNORECASE)
# Values dropped whole, by key: credentials, and the query string that
# the SDK's HTTP-client breadcrumbs store bare, with no URL in front of
# it for URL_QUERY to find.
REDACTED_KEYS = {
    "authorization",
    "cookie",
    "proxy-authorization",
    "http.query",
    "http.fragment",
}


def _redact_query(match: re.Match[str]) -> str:
    url = match.group(1)
    if match.group(2) is None:
        return url
    return f"{url}?{REDACTED}"


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return URL.sub(_redact_query, value)
    if isinstance(value, dict):
        return {
            key: (
                REDACTED
                if isinstance(key, str) and key.lower() in REDACTED_KEYS
                else _scrub(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_scrub(item) for item in value]
    return value


def scrub_event(event: Any, hint: Any = None) -> Any:
    """``before_send`` hook: drop cookies, scrub URLs and secrets."""
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("cookies", None)
    return _scrub(event)


def scrub_breadcrumb(crumb: Any, hint: Any = None) -> Any:
    """``before_breadcrumb`` hook: outgoing HTTP calls log their URL."""
    return _scrub(crumb)
