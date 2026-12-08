"""Only the app's own page may use the local server: other sites, other host names and callers without
the launch token are refused, and "open" never starts a program."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from kanzen import paths, server
from test_server import call, status_of

FOREIGN = "https://evil.example"


def own(url):
    return url.rstrip("/")


def test_a_request_without_the_token_is_refused(app):
    url, lib = app
    for path in ("api/settings", "api/library", "api/jobs", "api/sources", "api/kcc/schema", "api/update",
                 "api/file?" + urllib.parse.urlencode({"path": str(lib / "x.jpg")}),
                 "api/pages?" + urllib.parse.urlencode({"path": str(lib)}),
                 "api/readlist?folder=x", "api/series?folder=x", "api/meta?path=x", "api/cover?title=x&volume=1"):
        assert status_of(url, path, token=False) == 403, path
    for path in ("api/settings", "api/shutdown", "api/open", "api/run", "api/focus", "api/convert_files",
                 "api/cancel", "api/progress", "api/openurl", "api/dialog", "api/cover/upload?title=x&volume=1"):
        assert status_of(url, path, body={}, token=False) == 403, path
    assert status_of(url, "api/settings", headers={server.TOKEN_HEADER: "wrong"}, token=False) == 403
    assert status_of(url, "api/settings") == 200                     # and with it, they work


def test_a_text_plain_post_from_another_site_changes_nothing(app):
    """What a web page can send without a preflight: a 'simple' POST with a JSON body labelled text/plain."""
    url, lib = app
    before = call(url, "settings")
    body = json.dumps({"library": "C:/somewhere/else", "proxy": "http://evil.example:1"}).encode()
    assert status_of(url, "api/settings", body=body, headers={"Content-Type": "text/plain", "Origin": FOREIGN},
                     token=False) == 403
    assert status_of(url, "api/shutdown", body=b"{}", headers={"Content-Type": "text/plain"}, token=False) == 403
    assert status_of(url, "api/open", body=json.dumps({"path": "C:/Windows/System32/calc.exe"}).encode(),
                     headers={"Content-Type": "text/plain"}, token=False) == 403
    after = call(url, "settings")
    assert after["library"] == before["library"] and after["proxy"] == before["proxy"]
    assert call(url, "version")["version"]                           # still running


def test_a_foreign_origin_is_refused_even_with_the_token(app):
    url, lib = app
    assert status_of(url, "api/settings", headers={"Origin": FOREIGN}) == 403
    assert status_of(url, "api/settings", body={}, headers={"Origin": FOREIGN}) == 403
    assert status_of(url, "api/settings", headers={"Origin": "null"}) == 403
    assert status_of(url, "api/settings", headers={"Sec-Fetch-Site": "cross-site"}) == 403
    assert status_of(url, "api/version", headers={"Origin": FOREIGN}, token=False) == 403
    assert status_of(url, "", headers={"Origin": FOREIGN}, token=False) == 403           # the page itself
    port = urllib.parse.urlparse(url).port
    assert status_of(url, "api/settings", headers={"Origin": f"http://localhost:{port}"}) == 200
    assert status_of(url, "api/settings", body={}, headers={"Origin": own(url)}) == 200


def test_a_bad_host_is_refused(app):
    """DNS rebinding: evil.example resolves to 127.0.0.1, so the browser sends that name as Host."""
    url, lib = app
    port = urllib.parse.urlparse(url).port
    for host in ("evil.example", f"evil.example:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}", f"127.0.0.1.evil.example:{port}", ""):
        assert status_of(url, "api/settings", headers={"Host": host}) == 403, host
        assert status_of(url, "", headers={"Host": host}, token=False) == 403, host
        assert status_of(url, "api/version", headers={"Host": host}, token=False) == 403, host
    assert status_of(url, "api/settings", headers={"Host": f"localhost:{port}"}) == 200
    assert status_of(url, "api/settings", headers={"Host": f"LOCALHOST:{port}"}) == 200


def test_the_page_does_not_carry_the_token_and_cannot_be_embedded(app):
    url, lib = app
    with urllib.request.urlopen(url) as r:
        html = r.read().decode()
        assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert r.headers["X-Content-Type-Options"] == "nosniff" and not r.headers.get("Access-Control-Allow-Origin")
    assert server.TOKEN not in html and "%APP_" not in html and paths.APP_NAME in html
    with urllib.request.urlopen(url + "js/core.js") as r:
        assert server.TOKEN not in r.read().decode()


def test_the_token_in_the_address_works_only_where_a_header_cannot_be_set(app):
    url, lib = app
    tk = "tk=" + urllib.parse.quote(server.TOKEN)
    (lib / "Tok" / "Chapter 1").mkdir(parents=True)
    (lib / "Tok" / "Chapter 1" / "01.jpg").write_bytes(b"\xff\xd8\xff page")
    img = "api/file?" + urllib.parse.urlencode({"path": str(lib / "Tok" / "Chapter 1" / "01.jpg")})
    assert status_of(url, img, token=False) == 403
    assert status_of(url, img + "&" + tk, token=False) == 200                          # <img src>
    beacon = json.dumps({"folder": "Tok", "chapter": "Chapter 1", "page": 0, "pages": 3}).encode()
    assert status_of(url, "api/progress?" + tk, body=beacon, headers={"Content-Type": "text/plain;charset=UTF-8"},
                     token=False) == 200                                               # navigator.sendBeacon
    assert status_of(url, "api/progress?tk=wrong", body=beacon, token=False) == 403
    assert status_of(url, "api/settings?" + tk, body={}, token=False) == 403           # other POSTs need the header
    assert status_of(url, "api/shutdown?" + tk, body={}, token=False) == 403


def test_open_is_limited_to_documents_in_the_library(app, tmp_path, monkeypatch):
    url, lib = app
    opened = []
    monkeypatch.setattr(paths, "open_path", lambda p, reveal=False: opened.append((str(p), reveal)))
    d = lib / "Open Me"
    d.mkdir()
    (d / "Book v01.cbz").write_bytes(b"PK")
    (d / "run.exe").write_bytes(b"MZ")
    (d / "run.bat").write_text("echo hi")
    (d / "link.lnk").write_bytes(b"L")
    outside = tmp_path / "Elsewhere.cbz"
    outside.write_bytes(b"PK")

    def code(path, reveal=False):
        return status_of(url, "api/open", body={"path": str(path), "reveal": reveal})

    assert code(d) == 200 and code(d / "Book v01.cbz", True) == 200 and code(lib) == 200
    assert opened == [(str(d.resolve()), False), (str((d / "Book v01.cbz").resolve()), True), (str(lib.resolve()), False)]
    for bad in (d / "run.exe", d / "run.bat", d / "link.lnk", outside, tmp_path, d / "missing.cbz",
                d / ".." / ".." / outside.name, "C:/Windows/System32/calc.exe", "C:/Windows", ""):
        assert code(bad) == 403 and code(bad, True) == 403, bad
    assert len(opened) == 3
    # a folder chosen as the output of Convert files this session can be shown too
    monkeypatch.setattr(server, "OPEN_ROOTS", {str(tmp_path.resolve())})
    assert code(outside, True) == 200 and code(tmp_path) == 200
    (tmp_path / "tool.exe").write_bytes(b"MZ")
    assert code(tmp_path / "tool.exe") == 403


def test_a_second_launch_can_still_talk_to_the_first(app, monkeypatch):
    """The single-instance handoff: version without a token, focus and shutdown with the token left on disk."""
    url, lib = app
    assert json.loads(urllib.request.urlopen(url + "api/version", timeout=5).read())["version"] == server.STARTED_VERSION
    assert server._take_over(url) == "reuse"
    hit = []
    monkeypatch.setattr(server, "ON_FOCUS", lambda: hit.append(1))
    assert server.focus_other(url) is True and hit == [1]
    assert server._other_headers(url)[server.TOKEN_HEADER] == server.TOKEN
    # an outdated copy asks the running one to quit: allowed with the token, refused without it
    stopped = []
    monkeypatch.setattr(server, "stop", lambda: stopped.append(1))
    assert status_of(url, "api/shutdown", body={}, token=False) == 403 and not stopped
    assert status_of(url, "api/shutdown", body={}, headers=server._other_headers(url), token=False) == 200
    for _ in range(50):
        if stopped:
            break
        time.sleep(0.05)
    assert stopped == [1]


def test_a_copy_that_refuses_us_is_left_alone(monkeypatch):
    """Another settings folder means another token: the new launch must pick its own port, not fight over this one."""
    import io

    def fake(req, timeout=None):
        if isinstance(req, str):                    # GET api/version
            return io.BytesIO(json.dumps({"version": "someone else"}).encode())
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert server._take_over("http://127.0.0.1:1/") == "foreign"


def test_oversized_and_malformed_bodies_are_refused(app):
    url, lib = app
    h = {server.TOKEN_HEADER: server.TOKEN}
    assert status_of(url, "api/settings", body=b"not json") == 400
    assert status_of(url, "api/settings", body=b"[1, 2]") == 400
    req = urllib.request.Request(url + "api/settings", data=b"{}", headers={**h, "Content-Length": str(server.MAX_BODY + 1)})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 413


def test_a_refused_upload_gets_its_answer_even_while_it_is_still_sending(app):
    """The body arrives after the server has already said 413: the answer must still reach the caller
    (closing on unread data would reset the connection instead)."""
    import socket
    url, lib = app
    port = urllib.parse.urlparse(url).port
    for _ in range(20):
        with socket.create_connection(("127.0.0.1", port), timeout=10) as c:
            c.sendall((f"POST /api/settings HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{server.TOKEN_HEADER}: {server.TOKEN}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {server.MAX_BODY + 1}\r\n\r\n").encode())
            time.sleep(0.05)                          # the server has answered by now; the body comes after
            c.sendall(b"x" * 200000)
            got = b""
            while chunk := c.recv(65536):
                got += chunk
        assert got.startswith(b"HTTP/1.0 413") or got.startswith(b"HTTP/1.1 413"), got[:80]
        assert got.endswith(b'{"error": "too large"}')
