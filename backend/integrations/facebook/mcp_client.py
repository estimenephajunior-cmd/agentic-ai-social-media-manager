from __future__ import annotations

from backend.integrations.facebook.results import FacebookCredentialError, decode_result

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


@dataclass(frozen=True)
class FacebookMCPConfig:
    python: str
    server_path: str
    access_token: str
    page_id: str
    cwd: Optional[str] = None
    graph_version: str = "v23.0"


class FacebookMCPClient:
    """
    Thin MCP client wrapper around the facebook-mcp-server tools.

    We spawn the MCP server as a subprocess (stdio transport) and call tools via MCP.
    """

    def __init__(self, cfg: FacebookMCPConfig, on_credential_error: Callable[[], None] | None = None) -> None:
        self._cfg = cfg
        self._on_credential_error = on_credential_error

    async def _call_tool(self, tool_name: str, arguments: Optional[dict[str, Any]] = None) -> Any:
        try:
            with anyio.fail_after(90):
                return await self._call_tool_unbounded(tool_name, arguments)
        except FacebookCredentialError:
            if self._on_credential_error is not None:
                await anyio.to_thread.run_sync(self._on_credential_error)
            raise

    async def _call_tool_unbounded(self, tool_name: str, arguments: Optional[dict[str, Any]] = None) -> Any:
        server_path = str(Path(self._cfg.server_path))
        params = StdioServerParameters(
            command=self._cfg.python,
            args=[server_path],
            cwd=self._cfg.cwd,
            env={
                "FACEBOOK_ACCESS_TOKEN": self._cfg.access_token,
                "FACEBOOK_PAGE_ID": self._cfg.page_id,
                "FACEBOOK_GRAPH_API_VERSION": self._cfg.graph_version,
                "PYTHON_DOTENV_DISABLED": "1",
            },
        )

        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments=arguments or {})

        # Decode outside MCP's task group so explicit Graph rejections preserve
        # their exception type instead of being wrapped as transport failures.
        is_error = result.is_error if hasattr(result, 'is_error') else result.isError
        structured = result.structured_content if hasattr(result, 'structured_content') else result.structuredContent
        if is_error:
            raise RuntimeError("Facebook MCP tool execution failed")
        if structured is not None:
            return decode_result(structured)
        return decode_result(result.content)

    async def post_to_facebook(self, message: str) -> dict[str, Any]:
        return await self._call_tool("post_to_facebook", {"message": message})

    async def post_image_to_facebook(self, image_url: str, caption: str) -> dict[str, Any]:
        return await self._call_tool("post_image_to_facebook", {"image_url": image_url, "caption": caption})

    async def schedule_post(self, message: str, publish_time: int) -> dict[str, Any]:
        return await self._call_tool("schedule_post", {"message": message, "publish_time": publish_time})

    async def reply_to_comment(self, post_id: str, comment_id: str, message: str) -> dict[str, Any]:
        return await self._call_tool(
            "reply_to_comment",
            {"post_id": post_id, "comment_id": comment_id, "message": message},
        )

    async def get_page_posts(self) -> dict[str, Any]:
        return await self._call_tool("get_page_posts")

    async def get_post_comments(self, post_id: str) -> dict[str, Any]:
        return await self._call_tool("get_post_comments", {"post_id": post_id})

    async def get_post_insights(self, post_id: str) -> dict[str, Any]:
        return await self._call_tool("get_post_insights", {"post_id": post_id})

    async def get_page_audience_counts(self) -> dict[str, int]:
        result = await self._call_tool("get_page_audience_counts")
        if not isinstance(result, dict):
            raise RuntimeError('Facebook returned an invalid Page audience response')
        return {key: value for key, value in result.items() if key in {'fan_count', 'followers_count'} and type(value) is int and value >= 0}

    async def get_page_fan_count(self) -> int:
        result = await self._call_tool("get_page_fan_count")
        result = decode_result(result)
        if isinstance(result, int) and not isinstance(result, bool):
            return result
        raise RuntimeError(f"Unexpected result for get_page_fan_count: {result!r}")

    async def get_post_share_count(self, post_id: str) -> int:
        result = await self._call_tool("get_post_share_count", {"post_id": post_id})
        result = decode_result(result)
        if isinstance(result, int) and not isinstance(result, bool):
            return result
        # Some servers may wrap counts; fall back.
        if isinstance(result, dict) and "count" in result:
            return int(result["count"])
        raise RuntimeError(f"Unexpected result for get_post_share_count: {result!r}")

    async def get_post_reactions_breakdown(self, post_id: str) -> dict[str, Any]:
        return await self._call_tool("get_post_reactions_breakdown", {"post_id": post_id})

    async def get_number_of_comments(self, post_id: str) -> int:
        result = await self._call_tool("get_number_of_comments", {"post_id": post_id})
        result = decode_result(result)
        if isinstance(result, int) and not isinstance(result, bool):
            return result
        raise RuntimeError(f"Unexpected result for get_number_of_comments: {result!r}")

    async def get_post_impressions(self, post_id: str) -> dict[str, Any]:
        return await self._call_tool("get_post_impressions", {"post_id": post_id})

    async def like_post(self, post_id: str) -> dict[str, Any]:
        return await self._call_tool("like_post", {"post_id": post_id})

    async def like_comment(self, comment_id: str) -> dict[str, Any]:
        return await self._call_tool("like_comment", {"comment_id": comment_id})

    async def delete_comment(self, comment_id: str) -> dict[str, Any]:
        return await self._call_tool("delete_comment", {"comment_id": comment_id})
