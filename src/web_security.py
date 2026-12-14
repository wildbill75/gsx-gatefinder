"""
Request filtering for the local GateFinder web server (port 8420).

The server has no password: any device on the local network may use it. These checks only stop
web pages opened in a browser from driving GateFinder behind the user's back, without asking
anything from the MSFS panel, the cockpit EFBs or the tablet Web EFB.
"""
import ipaddress
import socket
from urllib.parse import urlparse

_LAN_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".localdomain", ".fritz.box", ".ts.net")


def is_known_host(host_header) -> bool:
    """
    True when the `Host` header names this PC: an IP address, `localhost` or its own network name.
    Any other name means a foreign domain was pointed at this server (DNS rebinding).
    """
    value = str(host_header or "").strip().lower()
    if not value:
        return True  # browsers always send Host
    if value.startswith("["):
        name = value[1:].split("]", 1)[0]
    else:
        name = value.split(":", 1)[0]
    name = name.rstrip(".")
    try:
        return not ipaddress.ip_address(name).is_unspecified
    except ValueError:
        pass
    if name == "localhost":
        return True
    own = socket.gethostname().lower()
    if name in (own, socket.getfqdn().lower()):
        return True
    return name.startswith(own + ".") and name.endswith(_LAN_SUFFIXES)


def is_foreign_web_request(headers) -> bool:
    """
    True when the request was triggered by a web page that GateFinder did not serve.
    Requests from the simulator (coui:// pages), from the desktop app and from the address bar pass.
    """
    if "coherent" in str(headers.get("User-Agent") or "").lower():
        return False  # MSFS in-game UI engine
    host = str(headers.get("Host") or "").strip().lower()
    site = str(headers.get("Sec-Fetch-Site") or "").strip().lower()
    origin = str(headers.get("Origin") or "").strip().lower()
    if origin:
        if origin.startswith(("http://", "https://")):
            return urlparse(origin).netloc != host
        if origin == "null":
            return site == "cross-site"
        return False  # coui:// and other non-web schemes
    if site in ("cross-site", "same-site"):
        return True
    referer = str(headers.get("Referer") or "").strip().lower()
    if referer.startswith(("http://", "https://")):
        return urlparse(referer).netloc != host
    return False
