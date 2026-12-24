import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import httpx
import pytest

import main
from tools.llm_provider import (
    ANTHROPIC_URL,
    LLMConfig,
    LLMRuntime,
    environment_key,
    validate_openai_base_url,
)
from web import app as web_app
from web import llm_settings


def test_native_anthropic_preserves_prompt_cache_blocks():
    def handle(request):
        assert request.url == f"{ANTHROPIC_URL}/v1/messages"
        assert request.headers["x-api-key"] == "test-anthropic"
        body = json.loads(request.content)
        assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
        return httpx.Response(
            200,
            json={
                "id": "msg_test",
                "role": "assistant",
                "type": "message",
                "model": body["model"],
                "content": [{"type": "text", "text": "Native reply"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 42,
                    "output_tokens": 12,
                    "cache_read_input_tokens": 18,
                },
            },
        )

    config = LLMConfig(
        "anthropic", ANTHROPIC_URL, "claude-sonnet-5-6", "test-anthropic"
    )
    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        response = LLMRuntime(config, transport).create(
            messages=[{"role": "user", "content": "Hello"}],
            system=[
                {
                    "type": "text",
                    "text": "WordPress",
                    "cache_control": {"type": "ephemeral"},
                }
            ],
        )
    assert response.text == "Native reply"
    assert response.usage.cache_read_input_tokens == 18


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.0.2:11434/v1",
        "https://name:key@example.com/v1",
        "https://example.com/v1?key=secret",
        "https://example.com/v1/chat/completions",
    ],
)
def test_invalid_base_urls_are_rejected(url):
    with pytest.raises(ValueError):
        validate_openai_base_url(url)


def test_environment_credentials_are_bound_to_their_endpoint(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")
    assert environment_key("openai", "https://api.openai.com/v1") == "test-openai"
    assert environment_key("openai", "https://api.anthropic.com/v1") == "test-anthropic"
    assert environment_key("openai", "https://other.example/api.anthropic.com/v1") == ""
    assert environment_key("openai", "http://127.0.0.1:11434/v1") == ""


class MemoryKeyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, reference):
        return self.values.get((service, reference))

    def set_password(self, service, reference, value):
        self.values[service, reference] = value

    def delete_password(self, service, reference):
        del self.values[service, reference]


def test_web_settings_save_endpoint_scoped_keys(tmp_path, monkeypatch):
    credentials = MemoryKeyring()
    store = llm_settings.WebLLMSettings(tmp_path / "preferences.json")
    monkeypatch.setattr(llm_settings, "system_keyring", lambda: credentials)
    monkeypatch.setattr(web_app, "llm_settings", store)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-test-key")
    headers = {"Origin": "http://localhost"}
    data = {
        "provider": "openai",
        "model": "coder",
        "baseUrl": "https://one.example/v1",
        "apiKey": "saved-test-key",
    }
    with web_app.app.test_client() as client:
        assert client.put("/api/settings/ai", json=data).status_code == 403
        assert (
            client.put(
                "/api/settings/ai",
                json=data,
                headers=headers,
                environ_overrides={
                    "REMOTE_ADDR": "192.0.2.1",
                },
            ).status_code
            == 403
        )
        response = client.put("/api/settings/ai", json=data, headers=headers)
        assert response.status_code == 200
        assert response.get_json()["hasSavedKey"]
        assert b"saved-test-key" not in response.data
        assert "saved-test-key" not in store.path.read_text(encoding="utf-8")
        assert (
            llm_settings.WebLLMSettings(store.path).config().api_key == "saved-test-key"
        )
        native = client.put(
            "/api/settings/ai",
            json={
                "provider": "anthropic",
                "model": "claude-sonnet-5-6",
            },
            headers=headers,
        ).get_json()
        assert native["profiles"]["openai"]["model"] == "coder"
        assert native["profiles"]["openai"]["baseUrl"] == "https://one.example/v1"
        data.update(baseUrl="https://other.example/v1", apiKey="")
        assert not client.put(
            "/api/settings/ai", json=data, headers=headers
        ).get_json()["hasKey"]
        data.update(baseUrl="https://one.example/v1", clearKey=True)
        assert not client.put(
            "/api/settings/ai", json=data, headers=headers
        ).get_json()["hasSavedKey"]
        assert credentials.values == {}


def test_web_chat_replays_parallel_tools_and_image_with_local_provider(
    tmp_path, monkeypatch
):
    requests = []
    responses = [
        {
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "read_multiple_files",
                        "arguments": '{"paths":["one"]}',
                    },
                    "extra_content": {"google": {"thought_signature": "fixture"}},
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {
                        "name": "read_multiple_files",
                        "arguments": '{"paths":["two"]}',
                    },
                },
            ]
        },
        {"content": "Both files reviewed."},
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    self.headers,
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            response = {
                "choices": [{"message": responses[len(requests) - 1]}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    async def read_tool(name, arguments):
        return {"content": arguments["paths"], "is_error": False}

    main.clear_agent_context()
    monkeypatch.setattr(main, "execute_tool", read_tool)
    monkeypatch.setattr(
        main, "encode_image_to_base64", lambda _: base64.b64encode(b"fixture").decode()
    )
    monkeypatch.setattr(main, "tts_enabled", False)
    monkeypatch.setattr(main, "use_tts", False)
    monkeypatch.setattr(
        web_app,
        "llm_settings",
        llm_settings.WebLLMSettings(tmp_path / "preferences.json"),
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with web_app.app.test_client() as client:
                settings = client.put(
                    "/api/settings/ai",
                    headers={"Origin": "http://localhost"},
                    json={
                        "provider": "openai",
                        "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                        "model": "local-coder",
                    },
                )
                assert settings.get_json()["ready"]
                result = client.post(
                    "/api/chat/message",
                    json={
                        "session_id": "local-provider-test",
                        "message": "Review both files",
                        "image_path": "fixture.jpg",
                    },
                )
                assert result.status_code == 200
                assert result.get_json()["response"].strip() == "Both files reviewed."
        finally:
            server.shutdown()
            worker.join()
            main.clear_agent_context()

    first, second = requests
    assert first[0] == "/v1/chat/completions"
    assert "Authorization" not in first[1]
    assert first[2]["model"] == "local-coder"
    assert first[2]["tools"][0]["type"] == "function"
    assert first[2]["messages"][-1]["content"][0]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    assistant, tool_one, tool_two = second[2]["messages"][-3:]
    assert (
        assistant["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
        == "fixture"
    )
    assert [tool_one["tool_call_id"], tool_two["tool_call_id"]] == ["call_1", "call_2"]
