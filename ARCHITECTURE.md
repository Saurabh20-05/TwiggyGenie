# Architecture

Browser -> FastAPI (`/api/chat`, SSE) -> Genie (LLM + MCP client) -> `/mcp` -> `core.py` -> SQLite + dataset.

- **One rule book.** Diet, allergen, city, open and price rules live in `core.py`, so MCP, REST and the agent cannot disagree.
- **Confirmation id.** Random, tied to user and exact cart, 5 minute expiry, single use. A prompt can be talked around; this check cannot.
- **Agent consent.** The model has no `place_order` tool. Code calls it only when the next message is an explicit yes, twice above ₹2,000.
- **External MCP clients** must call preview then place; whether their user really said yes depends on that client.
- **Injection.** Restaurant descriptions are never returned by any tool, so the model never reads them.
- **Ask or act.** The prompt asks one question when the request is ambiguous; this is model judgement, measured by the evals.
- **Order simulator.** Status is computed from time since placement (`STEP_SECONDS` per stage), so no background worker.
- **Auth.** scrypt password hashes; random bearer tokens stored only as SHA-256.
