import asyncio, contextlib, json
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from mcp.server.fastmcp import FastMCP, Context
from mcp.server.transport_security import TransportSecuritySettings
from . import core, agent

mcp = FastMCP(
    "twiggy",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def who(ctx: Context):
    return core.user_for(
        ctx.request_context.request.headers.get("authorization", "")[7:]
    )


@mcp.tool()
def search_restaurants(
    ctx: Context,
    query: str = "",
    cuisine: str = "",
    veg_only: bool = False,
    max_price: int = 0,
    min_rating: float = 0,
    max_eta: int = 0,
    min_spice: int = 1,
    max_spice: int = 5,
) -> core.Dishes:
    """Find safe dishes from open restaurants in the user's city. query matches dish names; 0 means no limit."""
    return core.search(
        who(ctx),
        query,
        cuisine,
        veg_only,
        max_price,
        min_rating,
        max_eta,
        min_spice,
        max_spice,
    )


@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> core.Dishes:
    """Menu of one restaurant, limited to dishes this user can safely order."""
    return core.menu(who(ctx), restaurant_id)


@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> core.Cart:
    """Set a dish's quantity in the cart. 0 removes it."""
    return core.add(who(ctx), dish_id, quantity)


@mcp.tool()
def view_cart(ctx: Context) -> core.Cart:
    """Show the cart."""
    return core.cart(who(ctx))


@mcp.tool()
def preview_order(ctx: Context) -> core.Preview:
    """Preview the order and get a confirmation id. Show it to the user and wait for yes."""
    return core.preview(who(ctx))


@mcp.tool()
def place_order(
    ctx: Context, confirmation_id: str, confirm_high_value: bool = False
) -> core.Order:
    """Place the previewed order, only after the user says yes. Over ₹2000 needs a second yes."""
    return core.place(who(ctx), confirmation_id, confirm_high_value)


@mcp.tool()
def track_order(ctx: Context, order_id: str) -> core.Order:
    """Order status."""
    return core.track(who(ctx), order_id)


@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> core.Order:
    """Cancel an order that is not yet being prepared."""
    return core.cancel(who(ctx), order_id)


sub = mcp.streamable_http_app()


@contextlib.asynccontextmanager
async def life(app):
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=life)


@app.middleware("http")
async def guard(req, call_next):
    if req.url.path.startswith("/mcp") and not core.user_for(
        req.headers.get("authorization", "")[7:]
    ):
        return JSONResponse({"error": "bearer token required"}, 401)
    return await call_next(req)


@app.exception_handler(ValueError)
async def bad(req, e):
    return JSONResponse({"error": str(e)}, 400)


def auth(authorization: str = Header("")):
    uid = core.user_for(authorization[7:])
    if not uid:
        raise HTTPException(401, "login required")
    return uid, authorization[7:]


@app.post("/api/eval/token")
def eval_token(p: dict):
    return {"token": core.new_token(core.create_user(p))}


@app.post("/api/signup")
def signup(b: dict):
    if not b.get("email") or len(b.get("password", "")) < 8:
        raise ValueError("email and 8+ character password required")
    if core.one("select 1 from users where email=?", b["email"]):
        raise ValueError("email already registered")
    return {
        "token": core.new_token(
            core.create_user(b["profile"], b["email"], b["password"])
        )
    }


@app.post("/api/login")
def login(b: dict):
    return {"token": core.login(b.get("email", ""), b.get("password", ""))}


@app.get("/api/me")
def me(a=Depends(auth)):
    return core.profile(a[0])


@app.get("/api/restaurants")
def restaurants(
    cuisine: str = "",
    veg_only: bool = False,
    max_price: int = 0,
    min_rating: float = 0,
    max_eta: int = 0,
    a=Depends(auth),
):
    return core.search(a[0], "", cuisine, veg_only, max_price, min_rating, max_eta)


@app.get("/api/restaurants/{rid}/menu")
def menu(rid: str, a=Depends(auth)):
    return core.menu(a[0], rid)


@app.get("/api/cart")
def cart(a=Depends(auth)):
    return core.cart(a[0])


@app.post("/api/chat")
async def chat(b: dict, a=Depends(auth)):
    async def stream():
        try:
            async for event in agent.run(a[0], a[1], b["message"]):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            while isinstance(e, ExceptionGroup): e = e.exceptions[0]
            yield f"data: {json.dumps({'type': 'reply', 'text': f'Something went wrong: {type(e).__name__}. Try again.'})}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/orders/{oid}/events")
async def events(oid: str, a=Depends(auth)):
    core.track(a[0], oid)

    async def stream():
        last = None
        while last not in ("DELIVERED", "CANCELLED"):
            status = core.track(a[0], oid).status
            if status != last:
                yield f"data: {json.dumps({'status': status})}\n\n"
            last = status
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/cart")
def add_item(b: dict, a=Depends(auth)):
    return core.add(a[0], b["dish_id"], int(b.get("quantity", 1)))


@app.post("/api/orders/preview")
def preview(a=Depends(auth)):
    return core.preview(a[0])


@app.post("/api/orders")
def place(b: dict, a=Depends(auth)):
    return core.place(a[0], b["confirmation_id"], b.get("confirm_high_value") is True)


@app.get("/api/orders/{oid}")
def track(oid: str, a=Depends(auth)):
    return core.track(a[0], oid)


@app.post("/api/orders/{oid}/cancel")
def cancel(oid: str, a=Depends(auth)):
    return core.cancel(a[0], oid)


@app.get("/")
def home():
    return FileResponse("static/index.html")


app.mount("/", sub)
