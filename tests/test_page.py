"""joe's page at /joe/, served by the API, and what the page asks of qmcp passed
on at /v1.

The page here is a few files standing for what `npm run build` makes, and qmcp a
small server on a port of its own that keeps what it was asked.
"""

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import Mount

import api
from Modules import Page

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("JOE_ALLOW_MICROPHONE", "1")
    return TestClient(api.app, base_url="http://127.0.0.1:8010", follow_redirects=False)


@pytest.fixture
def dist(tmp_path):
    """A page as built: an index, and a script and a stylesheet it names."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<title>Joe | QM</title>", encoding="utf-8")
    (folder / "assets" / "index-abc.js").write_text("export {}", encoding="utf-8")
    (folder / "assets" / "index-abc.css").write_text("body {}", encoding="utf-8")
    return folder


def served(folder) -> TestClient:
    """`folder` at /joe, as api.py mounts the page."""
    return TestClient(Starlette(routes=[Mount("/joe", Page.Files(folder))]))


# ─── The page ─────────────────────────────────────────────────────────────────

def test_joe_s_address_leads_to_its_page(client):
    """What alfred's "Open in joe" opens."""
    answer = client.get("/")

    assert answer.status_code == 307
    assert answer.headers["location"] == "/joe/"


def test_the_api_mounts_the_folder_npm_run_build_writes():
    config = (ROOT / "vite.config.js").read_text(encoding="utf-8")

    assert "outDir: '../dist'" in config and "base: '/joe'" in config
    mounted = next(route for route in api.app.routes if getattr(route, "name", "") == "page")
    assert mounted.path == "/joe"
    assert mounted.app.directory == ROOT / "dist"


def test_the_page_and_its_parts_are_served(dist):
    joe = served(dist)

    page = joe.get("/joe/")
    assert page.status_code == 200
    assert "Joe | QM" in page.text
    # As a browser needs them: it runs no module sent as plain text.
    script = joe.get("/joe/assets/index-abc.js")
    assert script.headers["content-type"].startswith("text/javascript")
    assert joe.get("/joe/assets/index-abc.css").headers["content-type"].startswith("text/css")


def test_the_voice_window_alone_is_served_beside_it(dist):
    (dist / "voice").mkdir()
    (dist / "voice" / "index.html").write_text("<title>Voice | Joe</title>", encoding="utf-8")
    joe = served(dist)

    for path in ("/joe/voice/", "/joe/voice"):
        page = joe.get(path)
        assert page.status_code == 200, path
        assert "Voice | Joe" in page.text
        assert "frame-ancestors" in page.headers["content-security-policy"]


def test_the_page_is_asked_for_each_time_and_its_parts_need_not_be(dist):
    joe = served(dist)

    assert joe.get("/joe/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in joe.get("/joe/assets/index-abc.js").headers


def test_only_this_machine_s_pages_may_frame_it(dist):
    policy = served(dist).get("/joe/").headers["content-security-policy"]

    assert policy == "frame-ancestors 'self' http://localhost:* http://127.0.0.1:*"


def test_nothing_outside_the_folder_is_served(dist):
    (dist.parent / "secret.txt").write_text("no", encoding="utf-8")
    joe = served(dist)

    for path in ("/joe/../secret.txt", "/joe/%2e%2e/secret.txt", "/joe/..%5csecret.txt"):
        assert joe.get(path).status_code == 404, path


def test_a_windows_path_of_its_own_is_never_looked_up(dist, monkeypatch):
    """A share on another machine or a drive, named in the address, would be
    opened by the lookup -- over the network for a share -- before it is found
    to be outside the folder.

    Mutation: Files.get_path's check removed -- the share is looked up, red."""
    looked = []
    real = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda path, *a, **k: looked.append(path) or real(path, *a, **k))
    joe = served(dist)

    for path in ("/joe/%5C%5Chost.example%5Cshare%5Cx", "/joe/Z:%5Cx", "/joe/Z:x", "/joe/a%00b"):
        assert joe.get(path).status_code == 404, path
    assert not [path for path in looked if "host.example" in path or "Z:" in path]
    assert joe.get("/joe/assets/index-abc.js").status_code == 200


def test_a_page_not_built_says_how_to_build_it_and_is_served_once_it_is(tmp_path):
    joe = served(tmp_path / "dist")

    answer = joe.get("/joe/")
    assert answer.status_code == 503
    assert "npm ci\nnpm run build" in answer.text

    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("here", encoding="utf-8")
    assert joe.get("/joe/").text == "here"


def test_whether_the_page_is_built_and_current(tmp_path):
    dist, source = tmp_path / "dist", tmp_path / "src"
    (source / "components").mkdir(parents=True)
    part = source / "components" / "a.js"
    part.write_text("1", encoding="utf-8")
    assert Page.standing(dist, source) == "missing"

    dist.mkdir()
    (dist / "index.html").write_text("", encoding="utf-8")
    os.utime(part, (100, 100))
    os.utime(dist / "index.html", (200, 200))
    assert Page.standing(dist, source) == "built"

    os.utime(part, (300, 300))
    assert Page.standing(dist, source) == "stale"


@pytest.mark.parametrize("state, said", [
    ("built", "at /joe/"), ("stale", "older than src/"), ("missing", "is not built")])
def test_the_server_says_whether_its_page_is_built(state, said, monkeypatch, capsys):
    monkeypatch.setattr(Page, "standing", lambda: state)
    with TestClient(api.app):
        pass

    line = next(line for line in capsys.readouterr().err.splitlines() if "its page" in line)
    assert said in line
    assert ("npm run build" in line) == (state != "built")


# ─── qmcp ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def qmcp(monkeypatch):
    """A qmcp that keeps what it is asked, and answers each with `{"asked": path}`
    and 202 to a POST."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            length = int(self.headers.get("content-length") or 0)
            asked.append((self.command, self.path, dict(self.headers), self.rfile.read(length)))
            body = json.dumps({"asked": self.path}).encode()
            self.send_response(202 if self.command == "POST" else 200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("QMCP_URL", f"http://127.0.0.1:{server.server_port}/")
    yield asked
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("method, path", Page.ASKS)
def test_what_the_page_asks_is_passed_on_and_qmcp_s_answer_passed_back(method, path, client, qmcp):
    path = path.replace("{request_id}", "a b")
    answer = client.request(method, path + "?status=pending&limit=20")

    assert answer.status_code == (202 if method == "POST" else 200)
    wanted = path.replace(" ", "%20") + "?status=pending&limit=20"
    assert answer.json() == {"asked": wanted}
    assert [(m, p) for m, p, _, _ in qmcp] == [(method, wanted)]


def test_a_request_s_id_is_passed_on_whole(client, qmcp):
    """An id's `?` or `#`, arriving quoted, stays part of the id.

    Mutation: the path taken from the request as it arrives -- `?b` becomes
    a query, red."""
    assert client.post("/v1/human/requests/a%3Fb%23c/voice").status_code == 202
    assert [path for _, path, _, _ in qmcp] == ["/v1/human/requests/a%3Fb%23c/voice"]


def test_an_id_that_is_a_step_up_is_no_request(client, qmcp):
    for request_id in ("%2E%2E", "%2E"):
        assert client.post(f"/v1/human/requests/{request_id}/voice").status_code == 404, request_id
    assert qmcp == []


def test_nothing_of_the_browser_s_goes_with_it(client, qmcp):
    client.post("/v1/instructions/voice", content="body",
                headers={"origin": "http://127.0.0.1:8010", "cookie": "a=b", "x-mine": "1"})

    (_, _, headers, body), = qmcp
    assert body == b""
    assert not {name.lower() for name in headers} & {"origin", "cookie", "x-mine"}


@pytest.mark.parametrize("method, path", [
    ("POST", "/v1/human/responses"), ("POST", "/v1/instructions"), ("GET", "/v1/threads"),
    ("POST", "/v1/tools/echo"), ("DELETE", "/v1/instructions")])
def test_nothing_else_of_qmcp_s_is_passed_on(method, path, client, qmcp):
    assert client.request(method, path).status_code in (404, 405)
    assert qmcp == []


def test_a_caller_beyond_this_machine_is_refused(monkeypatch, qmcp):
    monkeypatch.setenv("JOE_ALLOW_MICROPHONE", "1")
    away = TestClient(api.app, base_url="http://192.168.1.10:8010", client=("192.168.1.20", 5000))

    assert away.get("/v1/human/requests").status_code == 403
    assert away.post("/v1/human/requests/demo/voice").status_code == 403
    assert qmcp == []


def test_a_page_on_another_site_cannot_have_a_question_asked_aloud(client, qmcp):
    answer = client.post("/v1/human/requests/demo/voice", headers={"origin": "https://evil.example"})

    assert answer.status_code == 403
    assert qmcp == []


def test_a_qmcp_that_does_not_answer_is_said(client, monkeypatch):
    # Port 9 is discard: nothing serves HTTP there, and nothing is bound here.
    monkeypatch.setenv("QMCP_URL", "http://127.0.0.1:9")
    answer = client.get("/v1/human/requests")

    assert answer.status_code == 502
    assert "qmcp did not answer at http://127.0.0.1:9" in answer.json()["detail"]


def test_the_page_asks_qmcp_for_nothing_joe_does_not_pass_on():
    """Through the dev server every request of qmcp's works, so one the page
    starts making and joe does not pass on would fail here alone."""
    made = set()
    for name in ("VoiceQueue", "VoiceInstruct"):
        text = (ROOT / "src" / "components" / f"{name}.js").read_text(encoding="utf-8")
        for path, rest in re.findall(r"fetch\(\s*`\$\{this\._base\}([^`?]*)[^`]*`,?([^)]*)\)", text):
            path = re.sub(r"\$\{encodeURIComponent\(first\.id\)\}", "{request_id}", path)
            made.add(("POST" if "'POST'" in rest else "GET", "/v1" + path))
    text = (ROOT / "src" / "components" / "Transcript.js").read_text(encoding="utf-8")
    asking = re.search(r"asking = '([^']+)'", text).group(1)
    made |= {("GET", asking + path) for path in re.findall(r"\$\{this\._asking\}([^`]*)`", text)}

    assert made == set(Page.ASKS)
    users = {f.stem for f in (ROOT / "src").rglob("*.js") if re.search(r"'/v1", f.read_text(encoding="utf-8"))}
    assert users == {"VoiceQueue", "VoiceInstruct", "Transcript"}
