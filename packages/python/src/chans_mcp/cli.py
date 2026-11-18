"""Native Python launcher using official MCP transports, without product logic."""

import argparse
import logging
import os
import signal
import sys
from urllib.parse import urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.stdio import stdio_server
from mcp.shared.message import ClientMessageMetadata, SessionMessage

from chans_mcp import __version__
from chans_mcp.headers import request_headers


def configuration(environ=None, *, url=None, extra_headers=()):
    env = os.environ if environ is None else environ
    url = url if url is not None else env.get("CHANS_MCP_URL", "https://api.chans.ai/mcp/")
    try:
        parsed = urlsplit(url)
        _ = parsed.port
        valid = (
            parsed.hostname
            and (
                parsed.scheme == "https"
                or (
                    parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                )
            )
            and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
            and not any(character.isspace() for character in url)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            "CHANS_MCP_URL requires HTTPS (HTTP is allowed on loopback), without credentials, query or fragment."
        )
    headers = request_headers(env, extra_headers)
    return url, headers


INTERRUPTED = " Check operation status before retrying an interrupted tool call."
CONNECTION_CLOSED = "MCP connection closed or protocol exchange failed. Check DNS, TLS, endpoint and network connectivity."


def report_failure(diagnostics, reason):
    if diagnostics[0] is None:
        diagnostics[0] = reason
        print(reason + INTERRUPTED, file=sys.stderr, flush=True)


def response_failure(response):
    if response.request.method != "POST":
        return None
    status, headers = response.status_code, response.headers
    content_type = headers.get("content-type", "").lower()
    try:
        target = response.url.join(headers.get("location", ""))
        access_login = target.host.endswith(".cloudflareaccess.com") or target.path.startswith(
            "/cdn-cgi/access/"
        )
    except (ValueError, AttributeError):
        access_login = False
    if (
        (300 <= status < 400 and access_login)
        or headers.get("cf-mitigated") == "challenge"
        or (
            status == 403
            and content_type.startswith("text/html")
            and "cloudflare"
            in [value.strip() for value in headers.get("server", "").lower().split(",")]
        )
    ):
        return (
            "Cloudflare blocked MCP access. Check the service-token ID, secret and Access policy."
        )
    if status == 401:
        return "MCP authentication failed (HTTP 401). Check the Chans API key; it may be invalid or revoked."
    if status == 403:
        return (
            "MCP access denied (HTTP 403). Check key permissions and any Cloudflare Access policy."
        )
    if 300 <= status < 400:
        return "MCP endpoint redirected. Use the final MCP URL and check gateway access; redirects are not followed."
    if status == 404 and "mcp-session-id" in response.request.headers:
        return "MCP session is no longer available (HTTP 404). Reconnect the client."
    if status in (404, 405, 406, 415):
        return f"Wrong MCP endpoint or transport (HTTP {status}). Use the exact /mcp/ URL with Streamable HTTP."
    if status == 400:
        return "MCP request rejected (HTTP 400). Check client/server protocol compatibility."
    if status == 429:
        return "MCP rate limit reached (HTTP 429). Wait before reconnecting."
    if status >= 500:
        return f"MCP server or gateway failed (HTTP {status}). Check service availability."
    if status == 200 and content_type.startswith("text/html"):
        return "MCP endpoint returned a web page instead of protocol data. Check the endpoint and gateway access."
    return None


def http_client(headers, diagnostics):
    async def observe(response):
        reason = response_failure(response)
        if reason:
            # Report before native stdio cleanup waits for the host to close stdin.
            report_failure(diagnostics, reason)

    return httpx2.AsyncClient(
        headers=headers,
        timeout=httpx2.Timeout(300, connect=15),
        follow_redirects=False,
        event_hooks={"response": [observe]},
    )


async def doctor(url, headers, diagnostics):
    async with http_client(headers, diagnostics) as http:
        async with Client(streamable_http_client(url, http_client=http), mode="legacy") as client:
            count = 0
            cursor = None
            while True:
                page = await client.list_tools(cursor=cursor)
                count += len(page.tools)
                cursor = page.next_cursor
                if not cursor:
                    break
            print(
                f"Chans MCP connected; {count} authorized tools available. No tools executed.",
                file=sys.stderr,
            )


async def bridge(url, headers, diagnostics):
    # No local Server/Client session: the host and remote server negotiate directly.
    # SDK transports own framing, HTTP sessions, SSE and cancellation delivery.
    version = None
    initialize_id = None
    async with anyio.create_task_group() as tasks:
        old_handlers = {}
        for number in (signal.SIGINT, signal.SIGTERM):
            old_handlers[number] = signal.signal(number, lambda *_: tasks.cancel_scope.cancel())
        try:
            async with http_client(headers, diagnostics) as http:
                async with streamable_http_client(url, http_client=http) as (
                    remote_read,
                    remote_write,
                ):
                    async with stdio_server() as (local_read, local_write):

                        async def upstream():
                            nonlocal initialize_id
                            async for item in local_read:
                                if isinstance(item, Exception):
                                    raise ValueError("Invalid stdio protocol message")
                                # A failed HTTP exchange may become an SDK-generated RPC
                                # error containing a raw redirect URL. Close that transport;
                                # genuine MCP responses still pass through unchanged.
                                if diagnostics[0] is not None:
                                    raise RuntimeError("Remote HTTP transport failed")
                                message = item.message
                                if getattr(message, "method", None) == "initialize":
                                    initialize_id = message.id
                                metadata = ClientMessageMetadata(
                                    headers={"mcp-protocol-version": version} if version else None
                                )
                                await remote_write.send(SessionMessage(message, metadata))
                            tasks.cancel_scope.cancel()

                        async def downstream():
                            nonlocal version
                            async for item in remote_read:
                                if isinstance(item, Exception):
                                    report_failure(diagnostics, CONNECTION_CLOSED)
                                    raise item
                                # A failed HTTP exchange may become an SDK-generated RPC
                                # error containing a raw redirect URL. Close that transport;
                                # genuine MCP responses still pass through unchanged.
                                if diagnostics[0] is not None:
                                    raise RuntimeError("Remote HTTP transport failed")
                                message = item.message
                                result = getattr(message, "result", None)
                                if getattr(message, "id", None) == initialize_id and isinstance(
                                    result, dict
                                ):
                                    version = result.get("protocolVersion", version)
                                await local_write.send(item)
                            report_failure(diagnostics, CONNECTION_CLOSED)
                            raise RuntimeError("Remote MCP stream closed")

                        tasks.start_soon(upstream)
                        tasks.start_soon(downstream)
                        await anyio.sleep_forever()
        finally:
            for number, handler in old_handlers.items():
                signal.signal(number, handler)


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes unknown arguments, which could contain secrets.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid command-line arguments.\n")


def main():
    parser = ArgumentParser(
        description="Chans MCP stdio bridge. Set CHANS_API_KEY or pass an Authorization header."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", nargs="?", choices=["doctor"])
    parser.add_argument("--url", help="HTTPS MCP endpoint; overrides CHANS_MCP_URL")
    parser.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="NAME: VALUE",
        help="HTTP header; repeat for additional headers",
    )
    args = parser.parse_args()
    # Third-party errors may embed URLs or headers. Only our sanitized diagnostics
    # reach stderr; stdout belongs exclusively to the stdio transport.
    logging.disable(logging.CRITICAL)
    try:
        config = configuration(url=args.url, extra_headers=args.header)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    diagnostics = [None]
    try:
        anyio.run(doctor if args.command == "doctor" else bridge, *config, diagnostics)
    except KeyboardInterrupt:
        return 1 if diagnostics[0] is not None else 0
    except Exception:
        if diagnostics[0] is None:
            report_failure(diagnostics, CONNECTION_CLOSED)
        return 1
    return 1 if diagnostics[0] is not None else 0
