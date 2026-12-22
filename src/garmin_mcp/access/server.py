"""The MCP server with rights per request."""

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from garmin_mcp.access import accounts
from garmin_mcp.access.store import Grant
from garmin_mcp.tool_annotations import READ_ONLY_TOOLS


class AccessFastMCP(FastMCP):
    """FastMCP that runs each request as the person and rights of its grant.

    The grant is read from the HTTP request that carried the message, not from
    the session, so it can never be somebody else's.
    """

    def _grant(self) -> Grant:
        try:
            request = self._mcp_server.request_context.request
        except LookupError:
            request = None
        grant = accounts.grant_of_request(request)
        if grant is None:
            raise ToolError("This request is not signed in.")
        return grant

    async def list_tools(self):
        grant = self._grant()
        tools = await super().list_tools()
        # An unclassified tool counts as a write tool.
        return tools if grant.can_write else [t for t in tools if t.name in READ_ONLY_TOOLS]

    async def call_tool(self, name, arguments):
        grant = self._grant()
        if not grant.can_write and name not in READ_ONLY_TOOLS:
            raise ToolError(
                "This connection may only read. The administrator of this server can "
                "give it read and write access."
            )
        token = accounts.use_grant(grant)
        try:
            return await super().call_tool(name, arguments)
        finally:
            accounts.release(token)
