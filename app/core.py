"""Commerce logic and every guardrail. REST, MCP and the agent all go through here."""

import hashlib, json, math, os, secrets, sqlite3, time
from pydantic import BaseModel

R = {r["id"]: r for r in json.load(open("data/restaurants.json"))}
D = {d["id"]: d for d in json.load(open("data/dishes.json"))}
db = sqlite3.connect(
    os.getenv("DB_PATH", "twiggy.db"), check_same_thread=False, isolation_level=None
)
db.executescript("""
create table if not exists users(id integer primary key, email text unique, pw text, profile text);
create table if not exists tokens(hash text primary key, user_id int);
create table if not exists carts(user_id int primary key, items text);
create table if not exists confirms(id text primary key, user_id int, items text, expires real, used int);
create table if not exists orders(id text primary key, user_id int, items text, total int, placed real, eta int, cancelled int);
""")
STEP = int(os.getenv("STEP_SECONDS", "30"))
STATES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
DIETS = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}


def one(q, *a):
    return db.execute(q, a).fetchone()


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def norm(a):
    return a.lower().strip().replace(" ", "_").rstrip("s")


def new_token(uid):
    t = secrets.token_urlsafe(32)
    db.execute("insert into tokens values(?,?)", (sha(t), uid))
    return t


def user_for(token):
    row = one("select user_id from tokens where hash=?", sha(token))
    return row and row[0]


def create_user(profile, email=None, password=None):
    if profile.get("diet") not in DIETS:
        raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    pts = [r for r in R.values() if r["city"] == profile.get("city")]
    if not pts:
        raise ValueError("unsupported city")
    for k in ("lat", "lng"):
        if profile.get(k) is None:
            profile[k] = sum(r[k] for r in pts) / len(pts)
    salt = secrets.token_hex(8)
    pw = (
        password
        and salt
        + ":"
        + hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()
    )
    return db.execute(
        "insert into users(email,pw,profile) values(?,?,?)",
        (email, pw, json.dumps(profile)),
    ).lastrowid


def login(email, password):
    row = one("select id,pw from users where email=?", email)
    if row and row[1]:
        salt, h = row[1].split(":")
        if secrets.compare_digest(
            h,
            hashlib.scrypt(
                password.encode(), salt=salt.encode(), n=2**14, r=8, p=1
            ).hex(),
        ):
            return new_token(row[0])
    raise ValueError("wrong email or password")


def profile(uid):
    return json.loads(one("select profile from users where id=?", uid)[0])


def eta(uid, d):
    p, r = profile(uid), R[d["restaurant_id"]]
    x = math.radians(r["lng"] - p["lng"]) * math.cos(math.radians(p["lat"]))
    km = 6371 * math.hypot(x, math.radians(r["lat"] - p["lat"]))
    return d["prep_minutes"] + math.ceil(km * 3)  # about 20 km/h


def problem(uid, d):
    """Why this user may not order this dish, or None."""
    p, r = profile(uid), R[d["restaurant_id"]]
    hit = {norm(a) for a in p.get("allergens", [])} & {norm(a) for a in d["allergens"]}
    if hit:
        return f"contains your allergen: {', '.join(hit)}"
    if d["veg_type"] not in DIETS[p["diet"]] or (
        p["diet"] == "jain" and not d["jain_friendly"]
    ):
        return f"breaks your {p['diet']} diet"
    if r["city"] != p["city"]:
        return "restaurant is not in your city"
    if not r["is_open"]:
        return "restaurant is closed"


class Dish(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant: str
    price: int
    veg_type: str
    spice_level: int
    allergens: list[str]
    rating: float
    eta_minutes: int


class Dishes(BaseModel):
    dishes: list[Dish]


class Line(BaseModel):
    dish_id: str
    name: str
    quantity: int
    price: int


class Cart(BaseModel):
    items: list[Line]
    total: int
    eta_minutes: int
    over_budget: bool


class Preview(Cart):
    confirmation_id: str
    expires_in_seconds: int
    needs_extra_confirmation: bool


class Order(BaseModel):
    order_id: str
    status: str
    total: int
    eta_minutes: int


def show(uid, d):
    return Dish(
        dish_id=d["id"],
        restaurant=R[d["restaurant_id"]]["name"],
        eta_minutes=eta(uid, d),
        **{
            k: d[k]
            for k in (
                "name",
                "restaurant_id",
                "price",
                "veg_type",
                "spice_level",
                "allergens",
                "rating",
            )
        },
    )


FILLER = {
    "food",
    "meal",
    "lunch",
    "dinner",
    "light",
    "jain",
    "vegetarian",
    "gluten",
    "dairy",
    "free",
    "spicy",
    "dish",
}


def search(
    uid,
    query="",
    cuisine="",
    veg_only=False,
    max_price=0,
    min_rating=0.0,
    max_eta=0,
    min_spice=1,
    max_spice=5,
):
    out = []
    words = [w for w in query.lower().replace("-", " ").split() if w not in FILLER]
    for d in D.values():
        r = R[d["restaurant_id"]]
        if (
            problem(uid, d)
            or (cuisine and cuisine.lower() not in r["cuisine"].lower())
            or not all(
                w in (hay.split() if w.isdigit() else hay)
                for hay in [f'{d["name"]} {r["name"]} {r["cuisine"]}'.lower()]
                for w in words
            )
            or (veg_only and d["veg_type"] != "veg")
            or (max_price and d["price"] > max_price)
            or r["rating"] < min_rating
            or (max_eta and eta(uid, d) > max_eta)
            or not min_spice <= d["spice_level"] <= max_spice
        ):
            continue
        out.append(d)
    out.sort(key=lambda d: (-d["rating"], d["price"]))
    return Dishes(dishes=[show(uid, d) for d in out[:8]])


def menu(uid, restaurant_id):
    if restaurant_id not in R:
        raise ValueError("unknown restaurant")
    return Dishes(
        dishes=[
            show(uid, d)
            for d in D.values()
            if d["restaurant_id"] == restaurant_id and not problem(uid, d)
        ]
    )


def items(uid):
    row = one("select items from carts where user_id=?", uid)
    return json.loads(row[0]) if row else {}


def cart(uid):
    c = items(uid)
    lines = [
        Line(dish_id=i, name=D[i]["name"], quantity=q, price=D[i]["price"])
        for i, q in c.items()
    ]
    total = sum(l.price * l.quantity for l in lines)
    budget = profile(uid).get("budget") or 0
    return Cart(
        items=lines,
        total=total,
        eta_minutes=max((eta(uid, D[i]) for i in c), default=0),
        over_budget=bool(budget and total > budget),
    )


def add(uid, dish_id, quantity=1):
    """Sets the quantity of a dish; 0 removes it."""
    c, d = items(uid), D.get(dish_id)
    if not d:
        raise ValueError("unknown dish")
    if not 0 <= quantity <= 50:
        raise ValueError("quantity must be 0 to 50")
    if quantity == 0:
        c.pop(dish_id, None)
    else:
        if problem(uid, d):
            raise ValueError(problem(uid, d))
        if any(D[i]["restaurant_id"] != d["restaurant_id"] for i in c):
            raise ValueError("cart has another restaurant; set those items to 0 first")
        c[dish_id] = quantity
    db.execute("replace into carts values(?,?)", (uid, json.dumps(c)))
    return cart(uid)


def preview(uid):
    c = items(uid)
    if not c:
        raise ValueError("cart is empty")
    for i in c:
        if problem(uid, D[i]):
            raise ValueError(f"{D[i]['name']}: {problem(uid, D[i])}")
    cid, view = secrets.token_urlsafe(12), cart(uid)
    db.execute(
        "insert into confirms values(?,?,?,?,0)",
        (cid, uid, json.dumps(c), time.time() + 300),
    )
    return Preview(
        **view.model_dump(),
        confirmation_id=cid,
        expires_in_seconds=300,
        needs_extra_confirmation=view.total > 2000,
    )


def place(uid, confirmation_id, confirm_high_value=False):
    row = one(
        "select items,expires,used from confirms where id=? and user_id=?",
        confirmation_id,
        uid,
    )
    if not row or row[2] or row[1] < time.time():
        raise ValueError("invalid or expired confirmation id")
    if json.loads(row[0]) != items(uid):
        raise ValueError("cart changed; preview again")
    for i in items(uid):
        if problem(uid, D[i]):
            raise ValueError(problem(uid, D[i]))
    view = cart(uid)
    if view.total > 2000 and not confirm_high_value:
        raise ValueError("over ₹2000: ask the user again, then set confirm_high_value")
    oid = "O" + secrets.token_hex(5)
    db.execute("update confirms set used=1 where id=?", (confirmation_id,))
    db.execute(
        "insert into orders values(?,?,?,?,?,?,0)",
        (oid, uid, row[0], view.total, time.time(), view.eta_minutes),
    )
    db.execute("delete from carts where user_id=?", (uid,))
    return track(uid, oid)


def track(uid, order_id):
    row = one(
        "select total,placed,eta,cancelled from orders where id=? and user_id=?",
        order_id,
        uid,
    )
    if not row:
        raise ValueError("order not found")
    status = (
        "CANCELLED" if row[3] else STATES[min(int((time.time() - row[1]) / STEP), 4)]
    )
    return Order(order_id=order_id, status=status, total=row[0], eta_minutes=row[2])


def cancel(uid, order_id):
    if track(uid, order_id).status not in STATES[:2]:
        raise ValueError("too late to cancel")
    db.execute("update orders set cancelled=1 where id=?", (order_id,))
    return track(uid, order_id)
