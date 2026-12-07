---
name: token-cost
description: Inspect per-step and per-conversation token usage and API-equivalent cost from local Antigravity transcripts. Use when the user asks for token cost, token usage, cache hit rate, or runs /token-cost.
---

# Token Cost

Use the `token_cost` MCP tools provided by the `token-cost` plugin:

- To open the interactive **Token Cost** UI (inline or in the side pane), call `open_token_cost` with `{}` (or pass `conversation_id` if the user named a specific conversation ID).
- If the user only asks for a quick text answer without opening the UI, call `get_token_cost_summary` and report the numbers concisely.
- Remind the user that:
  - Logged counts come from completed `PLANNER_RESPONSE` entries in `transcript.jsonl` (the in-flight step appears once finished).
  - Dollar figures are API-equivalent estimates based on configurable rates in the **Pricing Rates** tab; subscription plans draw down shared quota rather than billing per token.
