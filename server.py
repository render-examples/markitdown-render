"""MarkItDown as an authenticated HTTP API and remote MCP server.

Upstream's markitdown-mcp is meant for local use: it has no authentication,
reads local files through file: URIs, and fetches any URL. This server adds
what a public deployment needs:

- Every route except /healthz requires `Authorization: Bearer <API_KEY>`.
- Only http:, https:, and data: URIs are converted. file: is refused.
- Outbound fetches can only reach public IP addresses. The check runs on each
  connection, so it also covers redirects and DNS rebinding.
- Outbound fetches time out, and uploads have a size limit.
"""

import ipaddress
import logging
import os
import secrets
import socket
import tempfile

import requests
import urllib3.util.connection as urllib3_connection
from markitdown import MarkItDown, StreamInfo
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

logger = logging.getLogger("markitdown-render")

API_KEY = os.environ.get("API_KEY", "")
if len(API_KEY) < 16:
    raise SystemExit("API_KEY must be set to at least 16 characters.")

MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "50")) * 1024 * 1024
FETCH_TIMEOUT = float(os.environ.get("FETCH_TIMEOUT_SECONDS", "30"))
ALLOWED_SCHEMES = ("http:", "https:", "data:")


# --- Outbound fetch guard --------------------------------------------------

_original_create_connection = urllib3_connection.create_connection


def _public_create_connection(address, *args, **kwargs):
    """Resolve the host, refuse non-public addresses, then connect by IP.

    urllib3 still uses the original hostname for TLS verification and SNI.
    """
    host, port = address
    infos = socket.getaddrinfo(host.strip("[]"), port, type=socket.SOCK_STREAM)
    last_error = None
    for info in infos:
        ip = info[4][0]
        if not ipaddress.ip_address(ip.split("%")[0]).is_global:
            last_error = OSError(f"Refusing to connect to non-public address for {host}")
            continue
        try:
            return _original_create_connection((ip, port), *args, **kwargs)
        except OSError as exc:
            last_error = exc
    raise last_error or OSError(f"Could not resolve {host}")


urllib3_connection.create_connection = _public_create_connection


class TimeoutSession(requests.Session):
    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", FETCH_TIMEOUT)
        return super().request(*args, **kwargs)


def make_converter() -> MarkItDown:
    return MarkItDown(enable_plugins=False, requests_session=TimeoutSession())


def convert_uri(uri: str) -> str:
    if not uri.lower().startswith(ALLOWED_SCHEMES):
        raise ValueError("Only http:, https:, and data: URIs are supported.")
    return make_converter().convert_uri(uri).markdown


# --- HTTP API --------------------------------------------------------------


async def healthz(request: Request):
    return PlainTextResponse("ok")


async def convert(request: Request):
    """POST a file as multipart/form-data (field `file`) or JSON {"url": "..."}."""
    content_type = request.headers.get("content-type", "")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
        return JSONResponse({"error": "Upload too large."}, status_code=413)

    try:
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("file")
            if upload is None or isinstance(upload, str):
                return JSONResponse({"error": "Send the file in a form field named `file`."}, status_code=400)
            # A real file, because MarkItDown's type detection rejects
            # SpooledTemporaryFile.
            with tempfile.TemporaryFile() as buffer:
                size = 0
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        return JSONResponse({"error": "Upload too large."}, status_code=413)
                    buffer.write(chunk)
                buffer.seek(0)
                name = upload.filename or ""
                info = StreamInfo(
                    filename=name or None,
                    extension=os.path.splitext(name)[1] or None,
                    mimetype=upload.content_type or None,
                )
                result = await run_in_threadpool(make_converter().convert_stream, buffer, stream_info=info)
            return JSONResponse({"title": result.title, "markdown": result.markdown})

        if content_type.startswith("application/json"):
            body = await request.json()
            url = body.get("url") if isinstance(body, dict) else None
            if not isinstance(url, str):
                return JSONResponse({"error": 'Send JSON like {"url": "https://..."}.'}, status_code=400)
            markdown = await run_in_threadpool(convert_uri, url)
            return JSONResponse({"markdown": markdown})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except requests.RequestException as exc:
        logger.info("fetch failed: %s", exc)
        return JSONResponse({"error": "Could not fetch the URL."}, status_code=502)
    except Exception as exc:  # converter errors
        logger.info("conversion failed: %s: %s", type(exc).__name__, exc)
        return JSONResponse({"error": f"Conversion failed: {type(exc).__name__}"}, status_code=422)

    return JSONResponse({"error": "Use multipart/form-data or application/json."}, status_code=415)


# --- MCP -------------------------------------------------------------------

mcp = MCPServer("markitdown")


@mcp.tool()
async def convert_to_markdown(uri: str) -> str:
    """Convert a resource described by an http:, https:, or data: URI to Markdown."""
    try:
        return await run_in_threadpool(convert_uri, uri)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    except requests.RequestException as exc:
        raise ToolError("Could not fetch the resource.") from exc
    except Exception as exc:
        raise ToolError(f"Conversion failed: {type(exc).__name__}") from exc


mcp_app = mcp.streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")


# --- Auth and app ----------------------------------------------------------


class BearerAuth:
    def __init__(self, app):
        self.app = app
        self.expected = f"Bearer {API_KEY}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] != "/healthz":
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(supplied, self.expected):
                response = JSONResponse(
                    {"error": "Unauthorized"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                return await response(scope, receive, send)
        return await self.app(scope, receive, send)


app = BearerAuth(
    Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/convert", convert, methods=["POST"]),
            *mcp_app.routes,
        ],
        lifespan=mcp_app.router.lifespan_context,
    )
)
