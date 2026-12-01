"""One shared password for the whole site, and the gate every request passes.

The password comes from ITEMIZER_SITE_PASSWORD, or from the file ITEMIZER_SITE_PASSWORD_FILE names. It is never logged or
shown. A login stores a signed token in the session cookie; the token is derived from the password, so changing the
password logs everyone out. With no password the site stays on this machine only, as before: `itemizer ui` refuses a
public host without one.
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import os
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urlparse

from starlette.requests import HTTPConnection, Request
from starlette.responses import PlainTextResponse, RedirectResponse

from ..bootstrap.data import ContractError

PASSWORD_ENV = "ITEMIZER_SITE_PASSWORD"
PASSWORD_FILE_ENV = "ITEMIZER_SITE_PASSWORD_FILE"
SECRET_ENV = "ITEMIZER_SESSION_SECRET"
OPEN_PATHS = ("/login",)  # the login page is self-contained, so it needs no other path
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
_LOCAL_PEERS = ("127.0.0.1", "::1", "localhost")


def site_password(environ: Mapping[str, str] | None = None) -> str | None:
    """The configured password, or None. A named file that cannot be read stops the start rather than opening the site."""
    environ = os.environ if environ is None else environ
    if environ.get(PASSWORD_ENV):
        return environ[PASSWORD_ENV]
    path = environ.get(PASSWORD_FILE_ENV)
    if not path:
        return None
    try:
        value = Path(path).read_text(encoding="utf-8").strip("\r\n")
    except OSError:
        raise ContractError(f"{PASSWORD_FILE_ENV} names a file that cannot be read.") from None
    if not value:
        raise ContractError(f"The file {PASSWORD_FILE_ENV} names is empty.")
    return value


def session_token(password: str, secret: str) -> str:
    return hmac.new(secret.encode(), b"itemizer-site:" + password.encode(), hashlib.sha256).hexdigest()


def password_matches(given: str, password: str) -> bool:
    return hmac.compare_digest(given.encode(), password.encode())


def safe_next(target: str | None) -> str:
    """Only a path on this site, so the login cannot send anyone elsewhere."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    parsed = urlparse(target)
    return target if not parsed.scheme and not parsed.netloc else "/"


def client_ip(request: Request) -> str:
    """The visitor's address. Behind a tunnel on this machine every peer is local, so the tunnel's header names the visitor."""
    peer = request.client.host if request.client else ""
    if peer in _LOCAL_PEERS:
        return request.headers.get("cf-connecting-ip") or peer
    return peer


class FailedLogins:
    """At most `limit` wrong passwords per address in `window` seconds."""

    def __init__(self, limit: int = 5, window: float = 300.0):
        self.limit, self.window = limit, window
        self._seen: dict[str, collections.deque] = {}
        self._lock = threading.Lock()

    def _recent(self, ip: str, now: float) -> collections.deque:
        times = self._seen.setdefault(ip, collections.deque())
        while times and now - times[0] > self.window:
            times.popleft()
        return times

    def blocked(self, ip: str) -> bool:
        with self._lock:
            return len(self._recent(ip, time.monotonic())) >= self.limit

    def record(self, ip: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._recent(ip, now).append(now)
            if len(self._seen) > 10_000:  # forget quiet addresses, so the table cannot grow without bound
                for key in [key for key, times in self._seen.items() if not times or now - times[-1] > self.window]:
                    del self._seen[key]

    def clear(self, ip: str) -> None:
        with self._lock:
            self._seen.pop(ip, None)


def host_name(value: str) -> str:
    return value.rsplit(":", 1)[0].strip("[]").lower() if value else ""


class SiteGate:
    """Every request: a known Host, an Origin from this site on anything that changes state, and a login when one is set.

    Plain ASGI rather than an http middleware, so the agent page's streamed replies pass through untouched. It must sit
    inside the session middleware, which puts the cookie's contents in scope["session"].
    """

    def __init__(self, app, hosts: tuple[str, ...], token: str | None):
        self.app, self.hosts, self.token = app, hosts, token

    def _signed_in(self, scope) -> bool:
        return self.token is None or hmac.compare_digest(str(scope.get("session", {}).get("auth", "")), self.token)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = HTTPConnection(scope).headers
        reply = None
        if host_name(headers.get("host", "")) not in self.hosts:
            reply = PlainTextResponse("This site does not answer to that name.", status_code=400)
        elif scope["type"] == "http" and scope["method"] not in _SAFE_METHODS and \
                (urlparse(headers.get("origin", "")).hostname or "").lower() not in self.hosts:
            reply = PlainTextResponse("This site only takes requests from its own pages.", status_code=403)
        elif scope["path"] not in OPEN_PATHS and not self._signed_in(scope):
            target = scope["path"] + (f"?{scope['query_string'].decode('latin-1')}" if scope.get("query_string") else "")
            reply = RedirectResponse("/login" if target in ("/", "/logout") else f"/login?next={quote(target, safe='')}", status_code=302)
        if reply is not None:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await reply(scope, receive, send)
        return await self.app(scope, receive, send)
