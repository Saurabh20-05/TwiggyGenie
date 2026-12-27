import os

os.environ["DB_PATH"] = ":memory:"
import pytest
from fastapi.testclient import TestClient
from app import core
from app.main import app


def user(**k):
    return core.create_user(
        {
            "diet": "veg",
            "allergens": ["peanuts"],
            "city": "Bengaluru",
            "budget": 500,
            **k,
        }
    )


def test_guardrails():
    u = user()
    for d in core.D.values():
        if d["veg_type"] != "veg" or "peanut" in d["allergens"]:
            with pytest.raises(ValueError):
                core.add(u, d["id"])


def test_confirmation():
    u, other = user(), user()
    core.add(u, core.search(u).dishes[0].dish_id)
    with pytest.raises(ValueError):
        core.place(u, "made-up")
    cid = core.preview(u).confirmation_id
    with pytest.raises(ValueError):
        core.place(other, cid)
    order = core.place(u, cid)
    assert order.status == "PLACED"
    with pytest.raises(ValueError):
        core.place(u, cid)
    with pytest.raises(ValueError):
        core.track(other, order.order_id)


def test_mcp_over_http():
    with TestClient(app) as c:
        assert c.post("/mcp", json={}).status_code == 401
        t = c.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Pune"}
        ).json()["token"]
        h = {
            "Authorization": f"Bearer {t}",
            "Accept": "application/json, text/event-stream",
        }
        r = c.post(
            "/mcp",
            headers=h,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "view_cart", "arguments": {}},
            },
        )
        assert r.json()["result"]["structuredContent"]["total"] == 0
