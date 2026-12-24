"""Persistent local web preferences and operating system credential storage."""

import hashlib
import json
import logging
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4

from tools.llm_provider import (
    ANTHROPIC_COMPAT_URL,
    ANTHROPIC_URL,
    DEFAULT_MODELS,
    LLMConfig,
    environment_config,
    environment_key,
    environment_token_limit,
    validate_model,
    validate_openai_base_url,
)


class CredentialStorageError(RuntimeError):
    pass


def system_keyring():
    try:
        import keyring

        backend = keyring.get_keyring()
        if type(backend).__module__ in {
            "keyring.backends.Windows",
            "keyring.backends.macOS",
            "keyring.backends.SecretService",
            "keyring.backends.kwallet",
            "keyring.backends.libsecret",
        }:
            return backend
    except Exception:
        logging.getLogger(__name__).warning("System credential storage is unavailable.")
    return None


class WebLLMSettings:
    def __init__(self, path: Path):
        self.path = path
        scope = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]
        self.service = f"WordPress Engineer ({scope})"
        self.lock = RLock()

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def _write(self, settings: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", dir=self.path.parent, encoding="utf-8", delete=False
        ) as file:
            temporary = Path(file.name)
            json.dump(settings, file, indent=2)
        try:
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _config(self, settings: dict):
        if not settings.get("provider"):
            return environment_config()
        provider = settings["provider"]
        profile = settings["profiles"][provider]
        url = profile["baseUrl"]
        api_key = environment_key(provider, url)
        reference = settings.get("keyReferences", {}).get(url)
        if reference and (backend := system_keyring()):
            try:
                api_key = backend.get_password(self.service, reference) or api_key
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not read the saved AI credential."
                )
        return LLMConfig(
            provider,
            url,
            profile["model"],
            api_key,
            profile["workspaceId"],
            max_output_tokens=environment_token_limit(),
        )

    def config(self):
        with self.lock:
            return self._config(self._read())

    def public(self) -> dict:
        with self.lock:
            settings = self._read()
            config = self._config(settings)
            return {
                "provider": config.provider,
                "baseUrl": config.base_url if config.provider == "openai" else "",
                "model": config.model,
                "workspaceId": config.workspace_id
                if config.base_url == ANTHROPIC_COMPAT_URL
                else "",
                "hasKey": bool(config.api_key),
                "hasSavedKey": bool(
                    settings.get("keyReferences", {}).get(config.base_url)
                ),
                "keyOptionalLocal": config.key_optional,
                "credentialStorage": system_keyring() is not None,
                "ready": config.ready,
                "profiles": settings.get("profiles", {}),
            }

    def save(self, data: dict) -> None:
        provider = data.get("provider")
        if not isinstance(provider, str) or provider not in DEFAULT_MODELS:
            raise ValueError("Select Anthropic or an OpenAI-compatible provider.")
        model = validate_model(self._field(data, "model", 160))
        url = (
            validate_openai_base_url(self._field(data, "baseUrl", 1024))
            if provider == "openai"
            else ANTHROPIC_URL
        )
        workspace = (
            self._field(data, "workspaceId", 256) if url == ANTHROPIC_COMPAT_URL else ""
        )
        api_key = self._field(data, "apiKey", 1024)
        clear_key = data.get("clearKey", False)
        if type(clear_key) is not bool or (clear_key and api_key):
            raise ValueError("Enter a replacement API key or remove the saved key.")
        # Validate the environment before committing settings that the runtime could not use.
        environment_token_limit()
        environment_key(provider, url)
        with self.lock:
            settings = self._read()
            references = settings.get("keyReferences", {})
            profiles = settings.get("profiles", {})
            old_reference = references.get(url)
            new_reference = None
            backend = (
                system_keyring() if api_key or (clear_key and old_reference) else None
            )
            if (api_key or (clear_key and old_reference)) and backend is None:
                raise CredentialStorageError(
                    "System credential storage is unavailable. Use .env for API keys."
                )
            if api_key:
                new_reference = uuid4().hex
                try:
                    backend.set_password(self.service, new_reference, api_key)
                except Exception as exc:
                    raise CredentialStorageError(
                        "Could not save the API key in system credential storage."
                    ) from exc
                references[url] = new_reference
            elif clear_key:
                references.pop(url, None)
            profiles[provider] = {
                "baseUrl": url,
                "model": model,
                "workspaceId": workspace,
            }
            try:
                self._write(
                    {
                        "provider": provider,
                        "profiles": profiles,
                        "keyReferences": references,
                    }
                )
            except OSError:
                self._delete_key(backend, new_reference)
                raise
            if api_key or clear_key:
                self._delete_key(backend, old_reference)

    def _delete_key(self, backend, reference: str | None) -> None:
        if backend and reference:
            try:
                backend.delete_password(self.service, reference)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not remove an unused AI credential from system storage."
                )

    @staticmethod
    def _field(data: dict, name: str, limit: int) -> str:
        value = data.get(name, "")
        if (
            not isinstance(value, str)
            or len(value) > limit
            or re.search(r"[\x00-\x1f\x7f]", value)
        ):
            raise ValueError(f"Invalid {name} field.")
        return value.strip()
