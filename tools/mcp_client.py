#!/usr/bin/env python3
"""
Opt-in, lightweight MCP (Model Context Protocol) client for WordPress Engineer.

Supports both stdio (local MCP servers) and streamable HTTP (remote WordPress
7.0+ Abilities API MCP adapters) with:
- Graceful optional import (`MCP_AVAILABLE`)
- Explicit per-call timeouts
- Per-server tool allowlists (`allowed_tools`)
- Environment variable substitution (`${VAR_NAME}`) with secret redaction
"""

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "mcp_servers.json"
DEFAULT_TIMEOUT_SECONDS = 30.0

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    MCP_AVAILABLE = True
except ImportError:
    ClientSession = None
    StdioServerParameters = None
    stdio_client = None
    MCP_AVAILABLE = False

try:
    from mcp.client.streamable_http import streamablehttp_client

    STREAMABLE_HTTP_AVAILABLE = True
except ImportError:
    streamablehttp_client = None
    STREAMABLE_HTTP_AVAILABLE = False

_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _resolve_env_value(value: Any) -> Any:
    """Recursively replace `${ENV_VAR}` placeholders with environment variable values."""
    if isinstance(value, str):
        return _ENV_VAR_PATTERN.sub(
            lambda m: os.environ.get(m.group(1), ""), value
        )
    if isinstance(value, list):
        return [_resolve_env_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _resolve_env_value(v) for k, v in value.items()}
    return value


def _get_config_path(config_path: Optional[str] = None) -> Path:
    if config_path:
        return Path(config_path)
    env_path = os.environ.get("MCP_CONFIG_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_CONFIG_PATH


def load_mcp_config(config_path: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Load MCP server definitions from JSON config. Returns {} if absent."""
    path = _get_config_path(config_path)
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        servers = raw.get("mcpServers", raw.get("servers", {}))
        return servers if isinstance(servers, dict) else {}
    except (OSError, json.JSONDecodeError) as exc:
        logger.error(f"Failed to load MCP config from {path}: {exc}")
        return {}


@asynccontextmanager
async def _open_session(server_cfg: Dict[str, Any]):
    """Open an MCP ClientSession for either stdio or streamable HTTP transport."""
    transport = str(server_cfg.get("transport", "")).lower()
    if not transport:
        transport = "streamable_http" if server_cfg.get("url") else "stdio"

    if transport in ("streamable_http", "http"):
        if not STREAMABLE_HTTP_AVAILABLE:
            raise RuntimeError(
                "Streamable HTTP transport is not available in the installed mcp SDK."
            )
        url = _resolve_env_value(server_cfg.get("url", ""))
        if not url:
            raise ValueError("MCP HTTP server config requires a non-empty 'url'.")
        headers = _resolve_env_value(server_cfg.get("headers") or {})
        timeout = float(server_cfg.get("timeout", DEFAULT_TIMEOUT_SECONDS))
        async with streamablehttp_client(
            url, headers=headers or None, timeout=timeout
        ) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return

    if transport == "stdio":
        command = server_cfg.get("command")
        if not command:
            raise ValueError("MCP stdio server config requires a 'command'.")
        args = _resolve_env_value(server_cfg.get("args") or [])
        env_overrides = _resolve_env_value(server_cfg.get("env") or {})
        merged_env = {**os.environ, **env_overrides} if env_overrides else None
        params = StdioServerParameters(
            command=str(command),
            args=[str(a) for a in args],
            env=merged_env,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return

    raise ValueError(f"Unsupported MCP transport: {transport}")


def _serialize_tool(tool: Any) -> Dict[str, Any]:
    return {
        "name": getattr(tool, "name", ""),
        "description": getattr(tool, "description", "") or "",
        "input_schema": getattr(tool, "inputSchema", None)
        or getattr(tool, "input_schema", None)
        or {},
    }


def _serialize_call_result(result: Any) -> Dict[str, Any]:
    contents: List[Dict[str, Any]] = []
    for item in getattr(result, "content", []) or []:
        if hasattr(item, "text"):
            contents.append({"type": "text", "text": item.text})
        else:
            contents.append({"type": type(item).__name__, "value": str(item)})
    return {
        "is_error": bool(getattr(result, "isError", False)),
        "content": contents,
    }


def mcp_list_servers(config_path: Optional[str] = None) -> Dict[str, Any]:
    """List configured MCP servers with secrets redacted."""
    servers = load_mcp_config(config_path)
    redacted: List[Dict[str, Any]] = []
    for name, cfg in servers.items():
        if not isinstance(cfg, dict):
            continue
        transport = cfg.get("transport") or (
            "streamable_http" if cfg.get("url") else "stdio"
        )
        redacted.append(
            {
                "name": name,
                "transport": transport,
                "target": cfg.get("url") or cfg.get("command", ""),
                "timeout": float(cfg.get("timeout", DEFAULT_TIMEOUT_SECONDS)),
                "allowed_tools": cfg.get("allowed_tools"),
                "has_headers": bool(cfg.get("headers")),
                "has_env": bool(cfg.get("env")),
            }
        )
    return {
        "status": "success",
        "mcp_available": MCP_AVAILABLE,
        "streamable_http_available": STREAMABLE_HTTP_AVAILABLE,
        "config_path": str(_get_config_path(config_path)),
        "server_count": len(redacted),
        "servers": redacted,
    }


async def mcp_list_tools(
    server_name: str, config_path: Optional[str] = None
) -> Dict[str, Any]:
    """Connect to a configured MCP server and return its allowed tools."""
    if not MCP_AVAILABLE:
        return {
            "status": "error",
            "message": "The 'mcp' Python SDK is not installed. Run: pip install mcp",
        }
    servers = load_mcp_config(config_path)
    server_cfg = servers.get(server_name)
    if not server_cfg:
        return {
            "status": "error",
            "message": f"Unknown MCP server '{server_name}'.",
        }

    timeout = float(server_cfg.get("timeout", DEFAULT_TIMEOUT_SECONDS))
    allowed = server_cfg.get("allowed_tools")
    allow_set = set(allowed) if isinstance(allowed, list) else None

    try:
        async def _fetch():
            async with _open_session(server_cfg) as session:
                listed = await session.list_tools()
                tools = [_serialize_tool(t) for t in getattr(listed, "tools", [])]
                if allow_set is not None:
                    tools = [t for t in tools if t["name"] in allow_set]
                return tools

        tools = await asyncio.wait_for(_fetch(), timeout=timeout)
        return {
            "status": "success",
            "server": server_name,
            "tool_count": len(tools),
            "tools": tools,
        }
    except asyncio.TimeoutError:
        return {
            "status": "error",
            "message": f"Timed out listing tools from MCP server '{server_name}' after {timeout}s.",
        }
    except Exception as exc:
        logger.error(f"Error listing MCP tools from '{server_name}': {exc}")
        return {"status": "error", "message": str(exc)}


async def mcp_call_tool(
    server_name: str,
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
    config_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Invoke a tool on a configured MCP server, enforcing allowlist and timeout."""
    if not MCP_AVAILABLE:
        return {
            "status": "error",
            "message": "The 'mcp' Python SDK is not installed. Run: pip install mcp",
        }
    servers = load_mcp_config(config_path)
    server_cfg = servers.get(server_name)
    if not server_cfg:
        return {
            "status": "error",
            "message": f"Unknown MCP server '{server_name}'.",
        }

    allowed = server_cfg.get("allowed_tools")
    if isinstance(allowed, list) and tool_name not in allowed:
        return {
            "status": "error",
            "message": (
                f"Tool '{tool_name}' is not in allowed_tools for MCP server '{server_name}'."
            ),
        }

    timeout = float(server_cfg.get("timeout", DEFAULT_TIMEOUT_SECONDS))
    call_args = arguments if isinstance(arguments, dict) else {}

    try:
        async def _invoke():
            async with _open_session(server_cfg) as session:
                result = await session.call_tool(tool_name, arguments=call_args)
                return _serialize_call_result(result)

        payload = await asyncio.wait_for(_invoke(), timeout=timeout)
        return {
            "status": "error" if payload["is_error"] else "success",
            "server": server_name,
            "tool": tool_name,
            **payload,
        }
    except asyncio.TimeoutError:
        return {
            "status": "error",
            "message": (
                f"Timed out calling '{tool_name}' on MCP server '{server_name}' after {timeout}s."
            ),
        }
    except Exception as exc:
        logger.error(f"Error calling MCP tool '{tool_name}' on '{server_name}': {exc}")
        return {"status": "error", "message": str(exc)}
