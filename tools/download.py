"""Download a direct video URL without letting it reach this server's own network.

Every hop is resolved once, each address must be public, and the socket connects to the address that was
checked (so a DNS answer cannot change between the check and the connection).
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from config.settings import get_settings
from tools.ffmpeg import Cancelled, MediaError
from tools.files import check_disk, new_upload_path

MAX_REDIRECTS = 5


def public_address(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise MediaError(f"Could not find the host {host}.") from None
    addrs = [i[4][0] for i in infos]
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise MediaError("That URL points to a private or local address, which is not allowed.")
    return addrs[0]


class _Pinned(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str):
        super().__init__(host, port, timeout=30, context=ssl.create_default_context())
        self._address = address

    def connect(self):
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _open(url: str) -> tuple[http.client.HTTPResponse, str]:
    """-> (response, final URL after redirects)"""
    for _ in range(MAX_REDIRECTS + 1):
        u = urlsplit(url)
        if u.scheme != "https" or not u.hostname:
            raise MediaError("Only https:// links are accepted.")
        if u.username or u.password:
            raise MediaError("Links containing a username or password are not accepted.")
        port = u.port or 443
        conn = _Pinned(u.hostname, port, public_address(u.hostname, port))
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        conn.request("GET", path, headers={"User-Agent": "Mozilla/5.0 (video-fetch)", "Accept": "video/*,*/*;q=0.5"})
        r = conn.getresponse()
        if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
            url = urljoin(url, r.getheader("Location"))
            conn.close()
            continue
        if r.status != 200:
            conn.close()
            raise MediaError(f"The server answered HTTP {r.status}.")
        return r, url
    raise MediaError("Too many redirects.")


def filename_for(url: str, disposition: str | None) -> str:
    m = re.search(r'filename="?([^";]+)', disposition or "")
    return m.group(1) if m else unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or "video.mp4"


def download(url: str, progress: Callable[[float], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> Path:
    limit = get_settings().max_video_mb * 1_000_000
    r, url = _open(url)
    ctype = (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
    if ctype.startswith("text/") or ctype in ("application/json", "application/xhtml+xml"):
        r.close()
        raise MediaError("That link opens a web page, not a video file. Send a direct link to the file.")
    total = int(r.getheader("Content-Length") or 0)
    if total > limit:
        r.close()
        raise MediaError(f"The file is {total / 1e6:.0f} MB; the limit is {limit / 1e6:.0f} MB.")
    check_disk(total)
    out = new_upload_path(filename_for(url, r.getheader("Content-Disposition")))
    part = out.with_name(f".{out.name}.part")
    done = 0
    try:
        with r, part.open("xb") as f:
            while chunk := r.read(1 << 20):
                done += len(chunk)
                if done > limit:
                    raise MediaError(f"The download passed the {limit / 1e6:.0f} MB limit.")
                if cancelled and cancelled():
                    raise Cancelled("cancelled")
                if done % (256 << 20) < (1 << 20):
                    check_disk()
                f.write(chunk)
                if progress and total:
                    progress(done / total)
        if total and done != total:
            raise ConnectionError("The connection dropped before the download finished.")
        part.rename(out)
    finally:
        part.unlink(missing_ok=True)
    return out
