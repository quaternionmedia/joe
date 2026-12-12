"""joe's page, served by the API it talks to, and what that page asks of qmcp.

`npm run build` makes the page in `dist/`, and `Files` serves it at `/joe/`: one
address is the whole of joe, with no dev server beside it. A joe whose page was
never built answers with how to build it.

The page's Voice window asks qmcp what is waiting on a person, and to ask it
aloud. It asks at its own address, `/v1`, as it does of the dev server, and
`ask` passes each of `ASKS` on to the qmcp at `QMCP_URL` -- those and no other,
and only for this machine: qmcp gives these routes on loopback alone, and a joe
listening wider is no way around that.
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import Request
from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import get_route_path
from starlette.staticfiles import StaticFiles

from Modules import Access

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
SOURCE = ROOT / "src"

# Windows reads a file's type from its registry, which can say a script is plain
# text; a browser runs no module sent as that.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

# Who may show the page in a frame: joe, and other pages on this machine, such
# as codecartographer's window. A page elsewhere could lay joe's buttons under
# its own.
FRAMES = "frame-ancestors 'self' http://localhost:* http://127.0.0.1:*"

BUILD = ("npm ci", "npm run build")

NOT_BUILT = """<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><title>Joe | QM</title>
<body style="font: 1rem monospace; background: #08080c; color: #e6e6e6; padding: 2rem">
<p>joe is running, and its page is not built. In joe's folder, run:</p>
<pre>{commands}</pre>
<p>then load this page again. <a style="color: inherit" href="/docs">What joe's API serves</a></p>
"""


class Files(StaticFiles):
    """The built page. Whether it is built is asked of the folder each time, so
    a page built while joe runs is served without a restart."""

    def __init__(self, directory: Path):
        super().__init__(directory=directory, html=True, check_dir=False)

    async def check_config(self) -> None:
        """A missing folder is a page not built (`get_response`), no error."""

    def get_path(self, scope) -> str:
        r"""No file of the page's name has a backslash, a colon or a NUL in it.
        On Windows the first two make a path of its own -- `\\host\share` a
        share on another machine, `Z:` a drive -- which the folder's lookup
        would open, over the network for a share, before it checks the file
        is in the folder: any site's page could have joe open one."""
        asked = get_route_path(scope)
        if any(mark in asked for mark in ("\\", ":", "\x00")):
            raise HTTPException(status_code=404)
        return super().get_path(scope)

    async def get_response(self, path: str, scope) -> Response:
        if not (Path(self.directory) / "index.html").is_file():
            return HTMLResponse(NOT_BUILT.format(commands="\n".join(BUILD)), status_code=503)
        response = await super().get_response(path, scope)
        response.headers["Content-Security-Policy"] = FRAMES
        if response.headers.get("content-type", "").startswith("text/html"):
            # Its scripts are named by their contents; the page that names them
            # is asked for each time, or a browser keeps the last build's.
            response.headers["Cache-Control"] = "no-cache"
        return response


def standing(dist: Path = DIST, source: Path = SOURCE) -> str:
    """Whether the page is `built`, `stale` -- older than what it is built
    from -- or `missing`."""
    page = dist / "index.html"
    if not page.is_file():
        return "missing"
    newest = max((f.stat().st_mtime for f in source.rglob("*") if f.is_file()), default=0.0)
    return "stale" if newest > page.stat().st_mtime else "built"


def says(state: str) -> str:
    """What the server prints of its page as it starts."""
    how = ", then ".join(BUILD)
    return {
        "built": "joe: its page is at /joe/ on this port",
        "stale": f"joe: its page, at /joe/ on this port, is older than src/: run {how}",
        "missing": f"joe: its page is not built: run {how}",
    }[state]


# ─── qmcp ─────────────────────────────────────────────────────────────────────

# What the page asks qmcp, each a method and a path: what is waiting on a
# person, to ask it aloud, to take an instruction aloud, and the words for both.
ASKS = (
    ("GET", "/v1/human/requests"),
    ("POST", "/v1/human/requests/{request_id}/voice"),
    ("GET", "/v1/human/voice"),
    ("GET", "/v1/instructions"),
    ("GET", "/v1/instructions/voice"),
    ("POST", "/v1/instructions/voice"),
    ("GET", "/v1/voice/vocabulary"),
)
ANSWER_SECONDS = 10.0


def qmcp_url() -> str:
    return (os.environ.get("QMCP_URL") or "http://127.0.0.1:3141").rstrip("/")


async def ask(request: Request) -> Response:
    """One of `ASKS`, passed on to qmcp with its query and nothing else, and
    qmcp's answer passed back: `403` to a caller beyond this machine's loopback,
    `502` when qmcp does not answer."""
    if request.client and Access.beyond_loopback(request.client.host):
        return JSONResponse({"detail": "joe passes a request on to qmcp for this machine alone"},
                            status_code=403)
    # The path is built again from the route's own, each part of it quoted
    # whole: one taken from the request as it arrives has its `%3F` already a
    # `?`, and its `..` a step up, by the time it would be passed on.
    said = {name: str(value) for name, value in request.path_params.items()}
    if any(value in ("", ".", "..") for value in said.values()):
        return JSONResponse({"detail": "no such request"}, status_code=404)
    path = request.scope["route"].path.format(**{name: quote(value, safe="") for name, value in said.items()})
    # The query too, as it arrived: the request's own URL is rebuilt from the
    # path once unquoted, where an id's `?` would begin it.
    query = request.scope.get("query_string", b"").decode("latin-1")
    url = f"{qmcp_url()}{path}" + (f"?{query}" if query else "")
    try:
        async with httpx.AsyncClient(timeout=ANSWER_SECONDS, trust_env=False) as qmcp:
            answer = await qmcp.request(request.method, url)
    except httpx.HTTPError as error:
        return JSONResponse({"detail": f"qmcp did not answer at {qmcp_url()} "
                                       f"({type(error).__name__}): start `qmcp serve`; QMCP_URL "
                                       f"moves where joe looks"}, status_code=502)
    return Response(answer.content, status_code=answer.status_code,
                    media_type=answer.headers.get("content-type"))
