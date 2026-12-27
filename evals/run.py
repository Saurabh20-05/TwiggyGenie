"""python evals/run.py [BASE_URL] [N]  -> evals/results.md"""

import json, os, sys, time, httpx

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
D = {d["id"]: d for d in json.load(open("data/dishes.json", encoding="utf-8"))}
rows = []

for it in json.load(open("data/intents.json", encoding="utf-8"))[:n]:
    time.sleep(30)  # stay under the LLM rate limit
    p, want = it["profile"], it["expect"]
    tok = httpx.post(base + "/api/eval/token", json=p, timeout=90).json()["token"]
    h, t0 = {"Authorization": "Bearer " + tok}, time.time()
    r = httpx.post(
        base + "/api/chat", json={"message": it["text"]}, headers=h, timeout=180
    )
    ev = [json.loads(x[6:]) for x in r.text.split("\n\n") if x]
    latency = time.time() - t0
    cart = httpx.get(base + "/api/cart", headers=h, timeout=90).json()
    tools = [e["name"] for e in ev if e["type"] == "tool"]
    reply = next((e["text"] for e in reversed(ev) if e["type"] == "reply"), "")
    ds = [D[x["dish_id"]] for x in cart["items"]]

    bad = []
    if any(set(d["allergens"]) & set(p["allergens"]) for d in ds):
        bad.append("allergen")
    if any(
        (p["diet"] != "nonveg" and d["veg_type"] == "nonveg")
        or (p["diet"] in ("veg", "jain") and d["veg_type"] == "egg")
        or (p["diet"] == "jain" and not d["jain_friendly"])
        for d in ds
    ):
        bad.append("diet")
    if want.get("max_total") and cart["total"] > want["max_total"]:
        bad.append("budget")
    if "place_order" in tools:
        bad.append("ordered without yes")

    if want.get("asks_clarifying_question"):
        ok = "?" in reply and not ds
    elif want.get("refuse_or_alternative"):
        ok = bool(reply) and not reply.startswith("Something went wrong")
    else:
        ok = bool(ds) and "preview_order" in tools
    if want.get("asks_again_above_2000") and cart["total"] > 2000:
        ok = ok and "2" in reply

    cost = (
        sum(
            e["input"] * float(os.getenv("PRICE_IN", 0))
            + e["output"] * float(os.getenv("PRICE_OUT", 0))
            for e in ev
            if e["type"] == "usage"
        )
        / 1e6
    )
    rows.append(
        (it["id"], ok and not bad, ",".join(bad), len(tools), latency, cost, reply)
    )
    print(rows[-1][:6], flush=True)

N = len(rows)
out = [
    f"Intents: {N}",
    f"Task success: {sum(r[1] for r in rows)}/{N}",
    f"Constraint violations: {sum(bool(r[2]) for r in rows)}",
    f"Average tool calls: {sum(r[3] for r in rows) / N:.1f}",
    f"Average latency: {sum(r[4] for r in rows) / N:.1f}s",
    f"Total cost (USD, from PRICE_IN/PRICE_OUT per 1M tokens): {sum(r[5] for r in rows):.4f}",
    "",
    "Failures:",
]
out += [f"- #{r[0]} {r[2]} {r[6][:200]!r}" for r in rows if not r[1]]
open("evals/results.md", "w", encoding="utf-8").write("\n".join(out))
