"""Typed exceptions shared by mcp_sdk.client and mcp_sdk.launcher."""


class McpSdkError(Exception):
    """Base class for every error this SDK raises."""


class McpConnectionError(McpSdkError):
    """Raised when the client can't establish or maintain a connection to mcp_server."""


class ToolNotFoundError(McpSdkError):
    """Raised when a requested tool name isn't in the server's advertised tool list."""


class AuthError(McpSdkError):
    """Raised when a required credential can't be resolved (env, keychain, and prompt all failed)."""
