"""Immutable per-job YouTube routing. Other services keep their existing environment."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
import re
from urllib.parse import quote
from uuid import uuid4

import requests

from . import desktop, proxy_credentials


@dataclass(frozen=True)
class Route:
    enabled: bool = False
    protocol: str = "SOCKS5"
    host: str = "127.0.0.1"
    port: int = 10808
    remote_dns: bool = True
    timeout: int = 15
    auth: bool = False
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    def validate(self):
        if self.protocol not in ("HTTP", "SOCKS5"):
            raise ValueError("Choose HTTP or SOCKS5.")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Choose a proxy port from 1 to 65535.")
        if type(self.timeout) is not int or not 1 <= self.timeout <= 120:
            raise ValueError("Choose a timeout from 1 to 120 seconds.")
        try:
            ip_address(self.host)
            if "%" in self.host:
                raise ValueError()
        except ValueError:
            if len(self.host) > 253 or not all(
                    re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
                    for part in self.host.split(".")):
                raise ValueError("Enter a host name or IP address without a scheme, port or credentials.") from None
        if self.auth:
            if not self.username or not self.password:
                raise ValueError("Enter the proxy username and password in Settings > Network.")
            if ":" in self.username or any(ch in self.username + self.password for ch in "\r\n\x00"):
                raise ValueError("Invalid proxy credentials.")
            if max(len(v.encode()) for v in (self.username, self.password)) > 255:
                raise ValueError("Proxy credentials must be at most 255 bytes per field.")
            if self.protocol == "HTTP" and not (self.username + self.password).isascii():
                raise ValueError("Use ASCII credentials for HTTP proxies.")

    def url(self):
        self.validate()
        scheme = "http" if self.protocol == "HTTP" else ("socks5h" if self.remote_dns else "socks5")
        userinfo = f"{quote(self.username, safe='')}:{quote(self.password, safe='')}@" if self.auth else ""
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{scheme}://{userinfo}{host}:{self.port}"

    def label(self):
        if not self.enabled:
            return "System defaults"
        dns = "proxy DNS" if self.protocol == "HTTP" or self.remote_dns else "local DNS"
        return f"{self.protocol} proxy · {dns}"

    def preferences(self):
        keys = ("enabled", "protocol", "host", "port", "remote_dns", "timeout", "auth")
        return {key: getattr(self, key) for key in keys}

    def target(self, ref):
        return f"KaraokeMaker/YouTube/{self.protocol}/{self.host}/{self.port}/{ref}"


def load(prefs):
    data = prefs.get("youtube_proxy", {})
    if not isinstance(data, dict):
        data = {"enabled": True, "host": ""}
    try:
        route = Route(**{key: data[key] for key in Route().preferences() if key in data})
        if any(type(value) is not type(getattr(Route(), key)) for key, value in route.preferences().items()):
            raise ValueError()
        replace(route, auth=False).validate()
    except ValueError:
        # Keep a broken manual configuration closed until explicitly repaired.
        return Route(enabled=True, host="")
    ref = data.get("credential")
    if route.auth and isinstance(ref, str) and re.fullmatch("[a-f0-9]{32}", ref):
        try:
            user, password = proxy_credentials.read(route.target(ref))
            return replace(route, username=user, password=password)
        except (OSError, ValueError):
            pass
    return route


def save(route, **changes):
    route.validate()
    prefs = desktop.preferences()
    old = load(prefs)
    data = route.preferences()
    previous = prefs.get("youtube_proxy")
    ref = previous.get("credential") if isinstance(previous, dict) else None
    target = old.target(ref) if old.auth and old.username else None
    new_target = None
    if route.auth:
        if route == old:
            data["credential"] = ref
        else:
            data["credential"] = uuid4().hex
            new_target = route.target(data["credential"])
            proxy_credentials.write(new_target, route.username, route.password)
    try:
        desktop.update_preferences(youtube_proxy=data, **changes)
    except Exception:
        if new_target:
            proxy_credentials.delete(new_target)
        raise
    if target and old != route:
        proxy_credentials.delete(target)
    return data


_active = ContextVar("youtube_route", default=None)


def current():
    return _active.get() or load(desktop.preferences())


@contextmanager
def using(route):
    token = _active.set(route)
    try:
        yield
    finally:
        _active.reset(token)


def get(url, route, timeout):
    if not route.enabled:
        return requests.get(url, timeout=timeout, allow_redirects=False, stream=True)
    proxy = route.url()
    return requests.get(url, timeout=route.timeout, allow_redirects=False, stream=True,
                        proxies={"http": proxy, "https": proxy})
