"""WordPress Engineer's Anthropic and OpenAI-compatible model runtime."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit

import httpx
from anthropic import Anthropic, APIConnectionError, APIError, APIStatusError


ANTHROPIC_URL = "https://api.anthropic.com"
OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_COMPAT_URL = f"{ANTHROPIC_URL}/v1"
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-6", "openai": "gpt-5-mini"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def is_local_base_url(url: str) -> bool:
    return urlsplit(url).hostname in LOOPBACK_HOSTS


def validate_openai_base_url(value: str) -> str:
    url = value.strip().rstrip("/")
    if len(url) > 1024 or re.search(r"[\s\\\x00-\x1f\x7f?#]", url):
        raise ValueError(
            "Enter an OpenAI-compatible base URL without credentials, query, or fragment."
        )
    try:
        parsed = urlsplit(url)
        parsed.port  # Validate explicit ports.
    except ValueError as exc:
        raise ValueError("Enter a valid OpenAI-compatible base URL.") from exc
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.path.endswith("/chat/completions")
    ):
        raise ValueError("Enter a base URL such as https://api.openai.com/v1.")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and is_local_base_url(url)
    ):
        raise ValueError(
            "Use HTTPS for remote endpoints or HTTP on localhost, 127.0.0.1, or ::1."
        )
    return parsed._replace(netloc=parsed.netloc.lower()).geturl()


def validate_model(value: str) -> str:
    model = value.strip()
    if not re.fullmatch(r"[a-zA-Z0-9_./:@-]{1,160}", model):
        raise ValueError("Enter a valid model ID supported by the provider.")
    return model


def read_env(*names: str) -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def environment_openai_url() -> str:
    return validate_openai_base_url(
        read_env("OPENAI_BASE_URL", "LLM_BASE_URL") or OPENAI_URL
    )


def environment_key(provider: str, base_url: str) -> str:
    if provider == "anthropic":
        return read_env("ANTHROPIC_API_KEY")
    try:
        configured_url = environment_openai_url()
    except ValueError:
        configured_url = None
    if base_url == configured_url:
        key = read_env("OPENAI_API_KEY", "LLM_API_KEY")
        if key:
            return key
    if base_url == ANTHROPIC_COMPAT_URL:
        return read_env("ANTHROPIC_API_KEY")
    return ""


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    workspace_id: str = ""
    tool_model: str = ""
    editor_model: str = ""
    max_output_tokens: int = 16000

    @property
    def key_optional(self) -> bool:
        return self.provider == "openai" and is_local_base_url(self.base_url)

    @property
    def ready(self) -> bool:
        return bool(self.api_key) or self.key_optional


def environment_config() -> LLMConfig:
    provider = read_env("LLM_PROVIDER").lower() or "anthropic"
    if provider in {"openai-compatible", "openai_compatible"}:
        provider = "openai"
    if provider not in DEFAULT_MODELS:
        raise ValueError("LLM_PROVIDER must be anthropic or openai.")
    base_url = environment_openai_url() if provider == "openai" else ANTHROPIC_URL
    return LLMConfig(
        provider=provider,
        base_url=base_url,
        model=validate_model(
            read_env("MAINMODEL", "LLM_MODEL", "MAIN_MODEL") or DEFAULT_MODELS[provider]
        ),
        api_key=environment_key(provider, base_url),
        workspace_id=read_env("ANTHROPIC_WORKSPACE_ID"),
        tool_model=read_env("TOOLCHECKERMODEL", "TOOL_CHECKER_MODEL"),
        editor_model=read_env(
            "WORDPRESSEDITORMODEL", "CODEEDITORMODEL", "CODE_EDITOR_MODEL"
        ),
        max_output_tokens=environment_token_limit(),
    )


def environment_token_limit() -> int:
    value = read_env("MAX_OUTPUT_TOKENS")
    if value and (not value.isascii() or not value.isdecimal() or int(value) < 1):
        raise ValueError("MAX_OUTPUT_TOKENS must be a positive integer.")
    return int(value or "16000")


def anthropic_messages_to_openai(system: Any, messages: list[dict]) -> list[dict]:
    if isinstance(system, list):
        system = "\n\n".join(
            block["text"] for block in system if block["type"] == "text"
        )
    output = [{"role": "system", "content": system}] if system else []
    for message in messages:
        role, content = message["role"], message["content"]
        if isinstance(content, str):
            output.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "\n".join(
                block["text"] for block in content if block["type"] == "text"
            )
            assistant = {"role": "assistant", "content": text or None}
            calls = []
            for block in content:
                if block["type"] != "tool_use":
                    continue
                call = {
                    "id": block["id"],
                    "type": "function",
                    "function": {
                        "name": block["name"],
                        "arguments": json.dumps(block["input"]),
                    },
                }
                if block.get("extra_content"):
                    call["extra_content"] = block["extra_content"]
                calls.append(call)
            if calls:
                assistant["tool_calls"] = calls
            if message.get("reasoning_details"):
                assistant["reasoning_details"] = message["reasoning_details"]
            if text or calls or assistant.get("reasoning_details"):
                output.append(assistant)
            continue
        parts = []
        for block in content:
            if block["type"] == "tool_result":
                result = block.get("content", "")
                if isinstance(result, list) and all(
                    part["type"] == "text" for part in result
                ):
                    result = "\n".join(part["text"] for part in result)
                output.append(
                    {
                        "role": "tool",
                        "tool_call_id": block["tool_use_id"],
                        "content": result
                        if isinstance(result, str)
                        else json.dumps(result),
                    }
                )
            elif block["type"] == "text":
                parts.append({"type": "text", "text": block["text"]})
            elif block["type"] == "image":
                source = block["source"]
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{source['media_type']};base64,{source['data']}"
                        },
                    }
                )
        if parts:
            output.append({"role": role, "content": parts})
    return output


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


@dataclass
class Response:
    content: list[dict]
    usage: Usage
    reasoning_details: list | None = None

    @property
    def text(self) -> str:
        return "\n".join(
            block["text"] for block in self.content if block["type"] == "text"
        )

    def assistant_message(self) -> dict:
        message = {"role": "assistant", "content": self.content}
        if self.reasoning_details:
            message["reasoning_details"] = self.reasoning_details
        return message


def parse_openai_response(payload: dict) -> Response:
    message = payload["choices"][0]["message"]
    content = message.get("content")
    if isinstance(content, list):
        content = "\n".join(
            part["text"] for part in content if part.get("type") == "text"
        )
    text = content or message.get("refusal")
    blocks = [{"type": "text", "text": text}] if isinstance(text, str) and text else []
    for call in message.get("tool_calls") or []:
        function = call["function"]
        arguments = function.get("arguments")
        try:
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
        except ValueError:
            arguments = None
        block = {
            "type": "tool_use",
            "id": call["id"],
            "name": function["name"],
            "input": arguments if isinstance(arguments, dict) else {},
        }
        if not isinstance(arguments, dict):
            block["invalid_arguments"] = True
        if call.get("extra_content"):
            block["extra_content"] = call["extra_content"]
        blocks.append(block)
    if not blocks:
        raise ValueError("Empty model response")
    raw = payload.get("usage") or {}
    cached = (raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return Response(
        blocks,
        Usage(
            max((raw.get("prompt_tokens") or 0) - cached, 0),
            raw.get("completion_tokens") or 0,
            0,
            cached,
        ),
        message.get("reasoning_details"),
    )


class OpenAICompatibleClient:
    def __init__(self, config: LLMConfig, transport: httpx.Client):
        self.config = config
        self.transport = transport

    def create(
        self,
        *,
        model: str,
        max_tokens: int,
        system: Any,
        messages: list,
        tools: list | None,
    ) -> Response:
        config = self.config
        url = f"{config.base_url}/chat/completions"
        headers = {}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        if config.base_url == ANTHROPIC_COMPAT_URL and config.workspace_id:
            headers["anthropic-workspace-id"] = config.workspace_id
        limit_field = (
            "max_completion_tokens"
            if urlsplit(url).hostname == "api.openai.com"
            else "max_tokens"
        )
        body = {
            "model": model,
            "messages": anthropic_messages_to_openai(system, messages),
            limit_field: max_tokens,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool.get("description", ""),
                        "parameters": tool["input_schema"],
                    },
                }
                for tool in tools
            ]
            body["tool_choice"] = "auto"
        try:
            response = self.transport.post(
                url, headers=headers, json=body, follow_redirects=False
            )
        except httpx.RequestError as exc:
            raise APIConnectionError(
                message="Could not connect to the configured AI endpoint.",
                request=exc.request,
            ) from exc
        if not response.is_success:
            raise APIStatusError(
                f"OpenAI-compatible endpoint returned HTTP {response.status_code}.",
                response=response,
                body=None,
            )
        try:
            return parse_openai_response(response.json())
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise APIError(
                "OpenAI-compatible endpoint returned an invalid or empty response.",
                response.request,
                body=None,
            ) from exc


class LLMRuntime:
    def __init__(self, config: LLMConfig, transport: httpx.Client):
        self.config = config
        if config.provider == "anthropic":
            self.client = Anthropic(
                api_key=config.api_key, base_url=ANTHROPIC_URL, http_client=transport
            )
        else:
            self.client = OpenAICompatibleClient(config, transport)

    def create(
        self,
        *,
        messages: list,
        system: Any = None,
        tools: list | None = None,
        model_role: str = "main",
        max_tokens: int | None = None,
    ) -> Response:
        model = {
            "tool": self.config.tool_model,
            "editor": self.config.editor_model,
        }.get(model_role)
        limit = (
            min(max_tokens, self.config.max_output_tokens)
            if max_tokens
            else self.config.max_output_tokens
        )
        model = model or self.config.model
        if self.config.provider == "openai":
            return self.client.create(
                model=model,
                max_tokens=limit,
                system=system,
                messages=messages,
                tools=tools,
            )
        options = {"system": system} if system else {}
        if tools:
            options.update(tools=tools, tool_choice={"type": "auto"})
        response = self.client.messages.create(
            model=model, max_tokens=limit, messages=messages, **options
        )
        return Response(
            [block.model_dump(exclude_none=True) for block in response.content],
            response.usage,
        )


_runtime = ContextVar("wordpress_engineer_llm", default=None)


@contextmanager
def llm_scope(config: LLMConfig | None = None):
    """Use one configuration and HTTP connection pool throughout a turn and its tools."""
    current = _runtime.get()
    if config is None and current is not None:
        yield current
        return
    config = config or environment_config()
    if not config.ready:
        key_name = (
            "ANTHROPIC_API_KEY" if config.provider == "anthropic" else "OPENAI_API_KEY"
        )
        raise ValueError(
            f"Configure {key_name} or add an API key in the local web settings."
        )
    with httpx.Client(
        timeout=90, follow_redirects=False, trust_env=not config.key_optional
    ) as transport:
        token = _runtime.set(LLMRuntime(config, transport))
        try:
            yield _runtime.get()
        finally:
            _runtime.reset(token)


def model_request(**kwargs) -> Response:
    with llm_scope() as runtime:
        return runtime.create(**kwargs)
