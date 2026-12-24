import asyncio
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from instructions.tool_schemas import tools as defined_tools
from tools import mcp_client


class TestMCPClient:
    def test_mcp_tool_schemas_registered(self):
        names = {t["name"] for t in defined_tools}
        assert {"mcp_list_servers", "mcp_list_tools", "mcp_call_tool"}.issubset(names)

    def test_list_servers_missing_config_returns_empty(self, tmp_path):
        missing = str(tmp_path / "does_not_exist.json")
        res = mcp_client.mcp_list_servers(missing)
        assert res["status"] == "success"
        assert res["server_count"] == 0
        assert res["servers"] == []

    def test_list_servers_redacts_headers_and_env(self, tmp_path):
        cfg = tmp_path / "mcp_servers.json"
        cfg.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "wp": {
                            "transport": "streamable_http",
                            "url": "https://example.com/wp-json/mcp/v1",
                            "headers": {"Authorization": "Bearer super-secret"},
                            "allowed_tools": ["core/get-site-info"],
                            "timeout": 15,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        res = mcp_client.mcp_list_servers(str(cfg))
        assert res["server_count"] == 1
        entry = res["servers"][0]
        assert entry["name"] == "wp"
        assert entry["has_headers"] is True
        assert "super-secret" not in json.dumps(res)

    def test_env_var_resolution(self, monkeypatch):
        monkeypatch.setenv("TEST_MCP_TOKEN", "abc123")
        resolved = mcp_client._resolve_env_value(
            {"Authorization": "Bearer ${TEST_MCP_TOKEN}"}
        )
        assert resolved == {"Authorization": "Bearer abc123"}

    def test_call_tool_enforces_allowlist(self, tmp_path):
        cfg = tmp_path / "mcp_servers.json"
        cfg.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "wp": {
                            "transport": "streamable_http",
                            "url": "https://example.com/wp-json/mcp/v1",
                            "allowed_tools": ["core/get-site-info"],
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        res = asyncio.run(
            mcp_client.mcp_call_tool("wp", "dangerous/delete-site", {}, str(cfg))
        )
        assert res["status"] == "error"
        assert "allowed_tools" in res["message"]

    def test_call_tool_unknown_server(self, tmp_path):
        cfg = tmp_path / "mcp_servers.json"
        cfg.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
        res = asyncio.run(
            mcp_client.mcp_call_tool("missing", "any-tool", {}, str(cfg))
        )
        assert res["status"] == "error"
        assert "Unknown MCP server" in res["message"]
