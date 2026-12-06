"""Tiny HTTP helper (stdlib only) with retries and polite backoff."""
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import paths

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
TOOL_UA = f"{paths.APP_NAME}/{paths.VERSION} (personal library tool; +https://github.com/fujiason/kanzen)"      # for the public APIs (MangaDex, Wikipedia)
MAC_KEYCHAINS = ("/System/Library/Keychains/SystemRootCertificates.keychain",   # Apple's trusted roots
                 "/Library/Keychains/System.keychain")                          # and ones an admin added


def mac_tls_context():
    """An HTTPS context that trusts the Mac's own root certificates. Python from python.org (which builds the
    Mac app) looks for a certificate file that isn't there, so without this every site fails with
    CERTIFICATE_VERIFY_FAILED. (Python on Windows already reads the system's store.) None if it can't be made."""
    import ssl
    import subprocess
    pem = []
    for chain in MAC_KEYCHAINS:
        try:
            r = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p", chain],
                               capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0:
            pem.append(r.stdout)
    if not any("BEGIN CERTIFICATE" in p for p in pem):
        return None
    ctx = ssl.create_default_context()          # verification and host names checked, as by default
    ctx.load_verify_locations(cadata="".join(pem))
    return ctx


def _tls_handlers():
    if paths.SYSTEM != "Darwin":
        return []
    ctx = mac_tls_context()
    return [urllib.request.HTTPSHandler(context=ctx)] if ctx else []


_tls = _tls_handlers()              # how HTTPS is checked (only set on a Mac): part of every opener
_opener = urllib.request.build_opener(*_tls)
_handlers = list(_tls)              # and the proxy, if one is set: every opener is built with these
MAX_FILE = 50 * 1024 * 1024         # one page image is a few MB; nothing the app fetches should be larger
MAX_TEXT = 16 * 1024 * 1024         # web pages and JSON answers


class Refused(OSError):
    """An address the app won't fetch, or an answer too large to be what was asked for."""


def configure(proxy=None):
    """Route all requests through an HTTP(S) proxy, e.g. 'http://127.0.0.1:8080' (empty = direct)."""
    global _opener, _handlers
    _handlers = _tls + ([urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else [])
    _opener = urllib.request.build_opener(*_handlers)


class _OnlyTo(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an address `allow` accepts."""
    def __init__(self, allow):
        self.allow = allow

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allow(newurl):
            raise Refused("The download was sent on to an address the app doesn't accept for it.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(req, timeout, allow=None):
    """Open a request. With `allow` (a test of an address), the first address, every redirect on the way
    and the address that finally answered must all pass it."""
    if allow is None:
        return _opener.open(req, timeout=timeout)
    if not allow(req.full_url):
        raise Refused("That address isn't one the app accepts for this download.")
    r = urllib.request.build_opener(*_handlers, _OnlyTo(allow)).open(req, timeout=timeout)
    if not allow(getattr(r, "geturl", lambda: req.full_url)() or req.full_url):
        r.close()
        raise Refused("The download was sent on to an address the app doesn't accept for it.")
    return r


NOT_PUBLIC = (".localhost", ".local", ".internal", ".lan", ".home", ".corp", ".home.arpa")


def public_https(url):
    """True for an https address on a public host. Page images and covers come from addresses a site's page
    names, and a page must not be able to point the app at this computer or the home network (a router, a
    NAS, another program's local port), nor at plain http. Names are judged as written: a public name that
    resolves to a private address is not caught here."""
    try:
        u = urllib.parse.urlsplit(str(url))
        host = (u.hostname or "").rstrip(".").lower()
        u.port                                     # a port that isn't a number raises
    except ValueError:
        return False
    if u.scheme.lower() != "https" or not host or u.username is not None or u.password is not None:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    last = host.rsplit(".", 1)[-1]
    if "." not in host or last.isdigit() or last.startswith("0x"):     # "localhost", "nas", 127.1, 0x7f.0.0.1
        return False
    return not ("." + host).endswith(NOT_PUBLIC)


def _read_capped(r, limit):
    chunks, size = [], 0
    while True:
        b = r.read(65536)
        if not b:
            return b"".join(chunks)
        size += len(b)
        if size > limit:
            raise Refused(f"The site sent more than {limit // (1024 * 1024)} MB, which is too large to be right.")
        chunks.append(b)


def _web(url):
    return str(url).lower().startswith(("http://", "https://"))


def fetch(url, headers=None, params=None, timeout=30, retries=4, ua=BROWSER_UA, limit=MAX_FILE, allow=None):
    """The bytes at a web address. Only http and https (never file: or anything else a site's page might
    name), and never more than `limit` bytes. `allow` narrows it further: see _open."""
    if not _web(url):
        raise Refused("That isn't a web address.")
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    h = {"User-Agent": ua, "Accept": "*/*"}
    h.update(headers or {})
    delay = 1.5
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with _open(req, timeout, allow) as r:
                if not _web(getattr(r, "geturl", lambda: url)() or url):      # redirected somewhere else
                    raise Refused("The site sent the app to something that isn't a web address.")
                return _read_capped(r, limit)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504, 520, 521, 522, 524):
                if attempt + 1 < retries:
                    ra = e.headers.get("Retry-After") if e.headers else None
                    wait = float(ra) if ra and ra.isdigit() else delay
                    time.sleep(min(wait, 30))
                    delay *= 2
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            if isinstance(getattr(e, "reason", None), socket.gaierror):
                raise                   # the name can't be looked up: offline. Waiting 20 s won't help
            if attempt + 1 < retries:
                time.sleep(delay)
                delay *= 2
    raise last


def download(url, dest, limit, ua=TOOL_UA, timeout=60, allow=None, deadline=None):
    """Save what is at a web address into file `dest` without holding it in memory, never more than `limit`
    bytes. Returns the SHA-256 of what was saved (hex). A failed or refused download leaves no file.
    `timeout` is for one read; `deadline` (seconds) is for the whole download, so a server that sends a
    few bytes now and then can't keep it going for ever. `allow`: see _open."""
    import hashlib
    if not _web(url):
        raise Refused("That isn't a web address.")
    h, size = hashlib.sha256(), 0
    end = time.monotonic() + deadline if deadline else None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/octet-stream"})
        with _open(req, timeout, allow) as r, open(dest, "wb") as f:
            if not _web(getattr(r, "geturl", lambda: url)() or url):
                raise Refused("The site sent the app to something that isn't a web address.")
            while True:
                b = r.read(256 * 1024)
                if not b:
                    break
                if end is not None and time.monotonic() > end:
                    raise TimeoutError(f"the download took longer than {int(deadline // 60) or 1} minutes")
                size += len(b)
                if size > limit:
                    raise Refused(f"The site sent more than {limit // (1024 * 1024)} MB, which is too large to be right.")
                h.update(b)
                f.write(b)
    except BaseException:
        Path(dest).unlink(missing_ok=True)          # half a download is worse than none
        raise
    return h.hexdigest()


def explain(e):
    """A network error in plain words, for the page."""
    if isinstance(e, urllib.error.HTTPError):
        return {403: "The site refused the request (403). It may be blocking downloads right now.",
                404: "The site doesn't have that page any more (404).",
                429: "The site says too many requests (429). Wait a few minutes and try again."}.get(
                    e.code, f"The site answered with an error ({e.code}). Try again later.")
    if isinstance(e, urllib.error.URLError):
        if isinstance(e.reason, socket.gaierror):
            return "Couldn't reach the site. Check your internet connection."
        return f"Couldn't reach the site ({e.reason})."
    if isinstance(e, TimeoutError):
        return "The site took too long to answer. Try again."
    return str(e)


def fetch_text(url, **kw):
    kw.setdefault("limit", MAX_TEXT)
    return fetch(url, **kw).decode("utf-8", errors="replace")


def fetch_json(url, **kw):
    kw.setdefault("limit", MAX_TEXT)
    return json.loads(fetch(url, **kw).decode("utf-8"))
