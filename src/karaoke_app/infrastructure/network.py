"""Immutable per-job network settings for independent services."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
import re
import socket
from time import monotonic
from urllib.parse import quote
from uuid import uuid4

import requests

from . import desktop, proxy_credentials


YOUTUBE = "youtube"
MODELS = "models"
COMPONENTS = "components"
UPDATES = "updates"
SERVICES = {
    YOUTUBE: "YouTube",
    MODELS: "Model downloads",
    COMPONENTS: "Component installation",
    UPDATES: "Tool updates",
}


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


def load(prefs, service=YOUTUBE):
    data = prefs.get(service + "_proxy", {})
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
    return save_routes({YOUTUBE: route}, **changes)["youtube_proxy"]


def save_routes(routes, **changes):
    """Publish references together, retiring old credentials only after saving."""
    prefs = desktop.preferences()
    pending, retired = [], []
    updates = {}
    try:
        for service, route in routes.items():
            route.validate()
            old = load(prefs, service)
            key = service + "_proxy"
            data = route.preferences()
            if old.auth and old.username and old != route:
                retired.append(old.target(prefs[key]["credential"]))
            if route.auth:
                if route == old:
                    data["credential"] = prefs[key]["credential"]
                else:
                    data["credential"] = uuid4().hex
                    target = route.target(data["credential"])
                    proxy_credentials.write(target, route.username, route.password)
                    pending.append(target)
            updates[key] = data
        desktop.update_preferences(**updates, **changes)
    except Exception:
        for target in pending:
            proxy_credentials.delete(target)
        raise
    for target in retired:
        proxy_credentials.delete(target)
    return updates


_active = ContextVar("network_routes", default={})


def current(service=YOUTUBE):
    return _active.get().get(service) or load(desktop.preferences(), service)


def snapshot():
    prefs = desktop.preferences()
    return {key: _active.get().get(key) or load(prefs, key) for key in SERVICES}


@contextmanager
def using(route):
    routes = {YOUTUBE: route} if isinstance(route, Route) else route
    token = _active.set({**_active.get(), **routes})
    try:
        yield
    finally:
        _active.reset(token)


def run_with_routes(routes, action, *args):
    with using(routes):
        return action(*args)


@contextmanager
def download(service, url, *, timeout, **kwargs):
    """Allow CDN redirects while keeping proxy details out of installer errors."""
    route = current(service)
    if route.enabled:
        proxy = route.url()
        kwargs["proxies"] = {"https": proxy, "http": proxy}
        timeout = route.timeout
    try:
        with requests.get(url, timeout=timeout, **kwargs) as response:
            yield response
    except requests.RequestException as exc:
        if not route.enabled:
            raise
        code = exc.response.status_code if exc.response is not None else None
        detail = f"HTTP {code}" if code else "connection failed"
        raise requests.RequestException(
            f"{SERVICES[service]} via {route.protocol} proxy: {detail}. Check Settings > Network."
        ) from None


def get(url, route, timeout, *, headers_only=False):
    request = requests.head if headers_only else requests.get
    if not route.enabled:
        return request(url, timeout=timeout, allow_redirects=False, stream=True)
    proxy = route.url()
    return request(url, timeout=route.timeout, allow_redirects=False, stream=True,
                        proxies={"http": proxy, "https": proxy})


def check_connection(route=None, service=YOUTUBE, *, report=None):
    """Only probe public infrastructure. Never send a recording URL or follow redirects."""
    preview = route is not None
    route = route or current(service)
    lines = [SERVICES[service] + " route  " + route.label()]
    github = ("GitHub", "https://api.github.com/")
    targets = {
        YOUTUBE: [("YouTube", "https://www.youtube.com/generate_204"),
                  ("Thumbnails", "https://i.ytimg.com/robots.txt")],
        MODELS: [("Hugging Face", "https://huggingface.co/robots.txt"),
                 ("PyTorch", "https://download.pytorch.org/whl/"),
                 ("Demucs", "https://dl.fbaipublicfiles.com/robots.txt")],
        COMPONENTS: [("GitHub", "https://github.com/robots.txt"),
                     ("PyTorch", "https://download-r2.pytorch.org/whl/")],
        UPDATES: [github, ("GitHub releases", "https://github.com/robots.txt")],
    }[service]
    if route.enabled:
        try:
            route.validate()
            with socket.create_connection((route.host, route.port), timeout=route.timeout):
                lines.append("Proxy TCP connection established.")
        except ValueError as exc:
            return str(exc)
        except OSError:
            return "\n".join(lines + ["Proxy unreachable. Check the server and port. No direct retry."])
    checks = [(label, url, route, False) for label, url in targets]
    if service == COMPONENTS:
        from .portable_runtime import locked_wheels
        wheel = next(w.url for w in locked_wheels() if w.url.startswith("https://files.pythonhosted.org/"))
        checks.append(("PyPI", wheel, route, True))
    if not preview and service == YOUTUBE:
        updates = current(UPDATES)
        checks.append((f"GitHub ({updates.label()})", github[1], updates, False))
    for label, url, selected, headers_only in checks:
        start = monotonic()
        try:
            with get(url, selected, (4, 5), headers_only=headers_only) as response:
                code = response.status_code
                status = f"HTTPS reachable (HTTP {code})"
                if 300 <= code < 400:
                    status += ". Unexpected redirect. Check network sign-in."
                elif code in (403, 429):
                    status += ". Access limited. Retry later."
                elif code >= 500:
                    status += ". Service error. Retry later."
        except requests.exceptions.SSLError:
            status = "TLS verification failed. Check the system clock and trusted certificates."
        except requests.exceptions.ProxyError:
            status = "Proxy connection failed. Check proxy settings."
        except requests.exceptions.InvalidSchema:
            status = "Proxy support unavailable. Repair the application installation."
        except ValueError:
            status = "Invalid proxy settings. Check Settings > Network."
        except requests.Timeout:
            status = "Connection timed out. Check network connectivity."
        except requests.RequestException as exc:
            cause = exc
            for _ in range(8):
                if not cause.__context__ or isinstance(cause, socket.gaierror):
                    break
                cause = cause.__context__
            if isinstance(cause, socket.gaierror):
                status = "DNS lookup failed. Check your DNS settings."
            elif selected.enabled:
                status = "Proxy request failed. Check protocol, authentication and DNS settings."
            else:
                status = "HTTPS connection failed. Check connectivity and firewall settings."
        line = f"{label}  {status}  ({(monotonic() - start) * 1000:.0f} ms)"
        lines.append(line)
        if report and not preview and not status.startswith("HTTPS reachable (HTTP 2"):
            report(line)
    return "\n".join(lines + (["These checks do not test access to a recording."] if service == YOUTUBE else []))
