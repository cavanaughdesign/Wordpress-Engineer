# Changelog

## v2.0.0

### What's new

- The CLI and web app share a model runtime with native Anthropic and OpenAI-compatible Chat Completions support. Choose a model from OpenAI, OpenRouter, Gemini, Ollama, LM Studio, or another compatible provider. Agent workflows require a model with tool support, and image prompts require a model with vision support.
- Local web settings remember each provider's configuration and store API keys in the operating system's credential store. Native Anthropic supports prompt caching, and loopback endpoints can run with a blank API key.
- The optional MCP client can discover and call allowlisted tools on configured stdio and Streamable HTTP servers.
- WordPress tools and knowledgebase entries cover the Abilities API, Interactivity API, Block Bindings, Secrets API, and SVG icon registration.
- Web file handling, terminal command restrictions, and readiness reporting have been updated.

### Upgrade from v1.5.0

Install the updated dependencies with `python -m pip install -r requirements.txt`. Native Anthropic remains the default and uses your existing `ANTHROPIC_API_KEY`. To select a different model or endpoint, edit `.env` for the CLI or open **Settings → API Configuration** in the local web app.

Re-enter any API key previously saved in the browser settings to move it into the operating system's credential store. If a credential store is unavailable, configure the key in `.env`.

See [Model Configuration](README.md#model-configuration) for endpoint examples and [the user guide](USERGUIDE.md) for setup.

[Compare v1.5.0 with v2.0.0](https://github.com/cavanaughdesign/Wordpress-Engineer/compare/v1.5.0...v2.0.0)

## v1.5.0

[GitHub release notes](https://github.com/cavanaughdesign/Wordpress-Engineer/releases/tag/v1.5.0)
