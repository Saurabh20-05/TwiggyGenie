# Twiggy Genie
Food ordering over MCP: FastAPI commerce API, MCP server at `/mcp` (Streamable HTTP) and the Genie web agent in one service.

Live: https://twiggy-genie-ool5.onrender.com

## Run
    pip install -r requirements.txt
    export LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=...   # any OpenAI-compatible, tool-calling model
    uvicorn app.main:app --port 8000
Gemini base URL: `https://generativelanguage.googleapis.com/v1beta/openai/`. Groq: `https://api.groq.com/openai/v1`.

## Test token and MCP client
    curl -X POST https://twiggy-genie-ool5.onrender.com/api/eval/token -H 'Content-Type: application/json' -d '{"diet":"veg","allergens":["peanut"],"city":"Pune","budget":500}'
MCP Inspector: `npx @modelcontextprotocol/inspector`, transport Streamable HTTP, URL `https://twiggy-genie-ool5.onrender.com/mcp`, header `Authorization: Bearer <token>`.

## Tests and evals
    pytest -q
    python evals/run.py http://127.0.0.1:8000 40

## Eval results
25 of the 40 intents, model `openai/gpt-oss-20b` on Groq.

| Metric | Result |
|---|---|
| Task success | 19/25 (76%) |
| Constraint violations | 0 |
| Average tool calls | 2.2 |
| Average latency | 3.2 s |
| Cost | Not measured |

The 6 failures:
- #5, #15: the agent found no matching biryani and offered an alternative; the script expected a dish in the cart.
- #6, #21: the LLM API returned BadRequestError.
- #17, #20: the agent returned an empty reply.

Success is an automated check of the cart, tool calls and reply.

## Choices and limits
- Total is item prices only (no fees or tax). Travel time assumes 20 km/h in a straight line.
- "Closed" means `is_open: false`; `open_hours` is not enforced.
- One restaurant per cart. `add_to_cart` sets the quantity (0 removes).
- SQLite and in-memory chat history: data resets on redeploy.
- Replies arrive whole; tool calls stream. No preference memory or group orders.
- Eval success is a heuristic check of the cart, tools and reply; read the failures by hand.