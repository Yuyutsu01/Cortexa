"""Cortexa MCP Server over Streamable HTTP.

``McpEndpoint`` is an ASGI app mounted at ``/mcp``. Every HTTP request must carry
``Authorization: Bearer <access key>``; the key is checked on each request, so a
revoked key stops working at the client's next call. The authenticated key travels
to the MCP handlers through a context variable.

The session manager runs stateless with JSON responses: each request is
self-contained, which suits horizontally scaled API replicas behind a load balancer.
"""

import json
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyUrl
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.core.database import get_session_factory
from app.mcp import catalog, handlers
from app.mcp.handlers import McpCallError
from app.models.mcp import McpAccessKey
from app.services.mcp_key_service import McpKeyService

SessionFactoryProvider = Callable[[], async_sessionmaker[AsyncSession]]

current_key: ContextVar[McpAccessKey] = ContextVar("cortexa_mcp_key")

INSTRUCTIONS = (
    "Cortexa is a multi-tenant AI sales platform. These tools act inside one "
    "organization: look up and update leads and deals, log interactions, search the "
    "knowledge base, read revenue figures and start sales agents. Messages are only "
    "drafted; a person approves them in the Cortexa outbox before anything is sent."
)


def build_mcp_server(sessions: SessionFactoryProvider) -> Server[Any, Any]:
    server: Server[Any, Any] = Server("cortexa", instructions=INSTRUCTIONS)

    @server.list_tools()  # type: ignore[no-untyped-call, unused-ignore]
    async def list_tools() -> list[types.Tool]:
        return catalog.tool_definitions(current_key.get().scope)

    # Arguments are validated by each tool's Pydantic model, and the visible tool set
    # depends on the key, so the SDK's cached schema validation is turned off.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        async with sessions()() as session:
            try:
                result = await handlers.call_tool(session, current_key.get(), name, arguments)
            except McpCallError as exc:
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=exc.message)], isError=True
                )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(result, default=str))],
            structuredContent=result,
            isError=False,
        )

    @server.list_resources()  # type: ignore[no-untyped-call, unused-ignore]
    async def list_resources() -> list[types.Resource]:
        async with sessions()() as session:
            return await handlers.list_resources(session, current_key.get())

    @server.read_resource()  # type: ignore[no-untyped-call, unused-ignore]
    async def read_resource(uri: AnyUrl) -> list[ReadResourceContents]:
        async with sessions()() as session:
            text = await handlers.read_resource(session, current_key.get(), str(uri))
        return [ReadResourceContents(content=text, mime_type="text/plain")]

    return server


class McpEndpoint:
    """ASGI app: authenticate the access key, then hand the request to the MCP SDK."""

    def __init__(self, sessions: SessionFactoryProvider = get_session_factory) -> None:
        self.sessions = sessions
        self.session_manager = StreamableHTTPSessionManager(
            app=build_mcp_server(sessions),
            stateless=True,
            json_response=True,
            # Clients authenticate with a bearer key rather than ambient browser
            # credentials, so DNS-rebinding (Host/Origin) checks add nothing here and
            # would reject legitimate deployments behind proxies or custom domains.
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        key = await self._authenticate(scope)
        if key is None:
            response = JSONResponse(
                {
                    "error": {
                        "code": "MCP_UNAUTHORIZED",
                        "message": "A valid Cortexa MCP access key is required "
                        "(Authorization: Bearer ctx_mcp_...)",
                    }
                },
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="cortexa-mcp"'},
            )
            await response(scope, receive, send)
            return
        token = current_key.set(key)
        try:
            await self.session_manager.handle_request(scope, receive, send)
        finally:
            current_key.reset(token)

    async def _authenticate(self, scope: Scope) -> McpAccessKey | None:
        headers = dict(scope.get("headers") or [])
        value = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = value.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        async with self.sessions()() as session:
            return await McpKeyService(session).authenticate(token.strip())


def build_mcp_endpoint(sessions: SessionFactoryProvider = get_session_factory) -> McpEndpoint:
    return McpEndpoint(sessions)
