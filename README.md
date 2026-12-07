# Token Cost (Antigravity Plugin)

Zero-dependency Antigravity plugin for inspecting per-step and per-conversation token counts (`input_tokens`, `cache_read_tokens`, `output_tokens`) and estimated API-equivalent costs from local `transcript.jsonl` logs.

## Install

Using the Antigravity CLI:

```bash
agy plugin install https://github.com/anthony-huang/agy-token-cost-plugin
```

Or clone/unzip this repository directly into `~/.gemini/config/plugins/token-cost/` (requires Python 3.10+ on `PATH`).

## Features

- **Side pane & sidebar views:** Open **Token Cost** from the side pane **`+`** menu or the left sidebar.
- **Slash command:** Run `/token-cost` (or ask in chat) for a summary or interactive view.
- **Live catalog sync:** Syncs published model rates from `models.dev` (cached locally for 24 hours) and supports custom per-1M-token overrides.

## Rebuilding the UI (developers only)

The compiled single-file UI is already included at `ui/app.html`. To modify and rebuild it:

```bash
cd ui-src
npm install
node build.mjs
```
