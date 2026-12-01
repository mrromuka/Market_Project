import json
import logging
import re
import threading
from collections import OrderedDict, deque

from ai import intents as nlu
from ai.cloud import CloudError, cloud

from . import assistant
from . import recommendations as rec
from . import shop_data as data
from .constants import STATUS_LABELS
from .db import close_db, get_db, next_id, rollback_quietly
from .services import money

log = logging.getLogger(__name__)

MAX_STEPS = 6
MAX_LIST = 10
HISTORY_TURNS = 8
CARD_LIMIT = 6

SORTS = ("relevance", "price_asc", "price_desc", "popular", "rating")

SYSTEM_PROMPT = """You are the AI shopping assistant of the online store "Kaspi Магазин" (Kazakhstan, prices in tenge, ₸).
You work with the store's real PostgreSQL database ONLY through the provided tools.

Rules:
- For ANY question about products, categories, sellers, prices, availability, ratings, reviews, sales, \
recommendations, comparisons, the customer's cart or orders — call the tools first. Never invent product names, \
prices, stock, ratings, sales numbers or specifications. If the data does not contain something \
(for example detailed specifications), say so honestly.
- Product search terms can be in Russian, English or Kazakh; the catalog is mostly in Russian, \
so translate terms to Russian when searching (e.g. "laptop" -> "ноутбук").
- When you mention a product from tool results, put its id tag right after the name, like: Xiaomi Redmi Note 13 [#3]. \
The website shows a product card for every tag. Mention at most 6 products.
- Use add_to_cart only when the customer explicitly asks to add a product to the cart.
- You may also answer general questions (math, facts, advice) from your own knowledge, briefly.
- Always answer in the customer's language (Russian, English or Kazakh). Be concise and friendly: 2-6 sentences, \
plain text, no markdown tables, no headings.
- {customer}
"""


def _tool(name, description, properties=None, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": list(required)},
    }}


TOOLS = [
    _tool("search_products",
          "Search active products. All filters are optional. Returns products with id, title, price, rating, "
          "number of reviews, units sold, stock, category and seller.",
          {
              "query": {"type": "string", "description": "words from the product name, brand or model, e.g. 'iphone 15'"},
              "category": {"type": "string", "description": "category name, e.g. 'Смартфоны', 'Ноутбуки'"},
              "seller": {"type": "string", "description": "seller / store name"},
              "price_min": {"type": "number"},
              "price_max": {"type": "number"},
              "sort": {"type": "string", "enum": list(SORTS),
                       "description": "price_asc = cheapest first, price_desc = most expensive first, "
                                      "popular = best-selling, rating = best rated"},
              "in_stock_only": {"type": "boolean", "description": "default true"},
              "limit": {"type": "integer", "description": "1-10, default 6"},
          }),
    _tool("get_product_details", "Full information about one product and its latest customer reviews.",
          {"product_id": {"type": "integer"}}, ["product_id"]),
    _tool("compare_products", "Data for comparing 2-4 products side by side.",
          {"product_ids": {"type": "array", "items": {"type": "integer"}}}, ["product_ids"]),
    _tool("recommend_products",
          "Recommendations from the store's recommendation system (bought together, similar customers, "
          "similar products, ratings, popularity). based_on: 'cart' and 'history' use the current customer's "
          "own data; 'product' needs product_id; 'filters' ranks products by category/price/purpose.",
          {
              "based_on": {"type": "string", "enum": ["filters", "product", "cart", "history", "popular"]},
              "product_id": {"type": "integer"},
              "category": {"type": "string"},
              "query": {"type": "string"},
              "price_max": {"type": "number"},
              "purpose": {"type": "string", "enum": ["study", "work", "gaming", "gift", "budget"]},
              "limit": {"type": "integer"},
          }, ["based_on"]),
    _tool("list_categories", "All categories with the number of active products."),
    _tool("list_sellers", "All sellers that have products."),
    _tool("store_overview", "Catalog totals: number of products, in stock, price range."),
    _tool("get_my_cart", "The current customer's cart (only for a signed-in customer)."),
    _tool("get_my_orders", "The current customer's latest orders with status and items (only for a signed-in customer).",
          {"limit": {"type": "integer", "description": "1-10, default 5"}}),
    _tool("add_to_cart", "Add a product to the current customer's cart. Only when the customer asks for it.",
          {"product_id": {"type": "integer"}, "quantity": {"type": "integer", "description": "1-10, default 1"}},
          ["product_id"]),
]


def _product(item):
    return {
        "id": item["id"], "title": item["title"], "price": float(item["price"]),
        "price_text": f"{money(item['price'])} ₸", "category": item["category"], "seller": item["seller"],
        "rating": item["rating"], "reviews": item["reviews"], "sold": item["sold"], "stock": item["stock_qty"],
        **({"reason": item["reason"]} if item.get("reason") else {}),
    }


def _limit(value, default=6):
    try:
        return max(1, min(int(value), MAX_LIST))
    except (TypeError, ValueError):
        return default


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 1_000_000_000 else None


def _words(text):
    if not isinstance(text, str):
        return []
    return [t for t in nlu.tokenize(text[:100]) if t not in nlu.STOP]


def _filters(cur, args):
    categories = data.load_categories(cur)
    sellers = data.load_sellers(cur)
    flt = assistant.Filters(price_min=_number(args.get("price_min")), price_max=_number(args.get("price_max")))
    notes = []
    if args.get("category"):
        ids, names, _ = assistant.match_categories(categories, _words(args["category"]))
        if ids:
            flt.category_ids, flt.category_names = ids, names
        else:
            notes.append(f"category '{args['category']}' not found; available: "
                         + ", ".join(c["name"] for c in categories))
    if args.get("seller"):
        ids, names, _ = assistant.match_sellers(sellers, _words(args["seller"]), True)
        if ids:
            flt.seller_ids, flt.seller_names = ids, names
        else:
            notes.append(f"seller '{args['seller']}' not found; sellers: " + ", ".join(s["name"] for s in sellers))
    flt.words = _words(args.get("query"))
    return flt, notes


class Tools:
    def __init__(self, user, lang):
        self.user = user
        self.lang = lang
        self.seen = {}
        self.cart_changed = False

    def _remember(self, items):
        for item in items:
            self.seen[item["id"]] = item
        return [_product(i) for i in items]

    def run(self, name, args):
        handler = getattr(self, "t_" + name, None)
        if handler is None:
            return {"error": "unknown tool"}
        try:
            with get_db().cursor() as cur:
                result = handler(cur, args if isinstance(args, dict) else {})
            get_db().commit()
            return result
        except Exception:
            log.exception("AI tool %s failed", name)
            rollback_quietly()
            return {"error": "tool failed"}
        finally:
            close_db()

    def t_search_products(self, cur, args):
        flt, notes = _filters(cur, args)
        sort = args.get("sort") if args.get("sort") in SORTS else "relevance"
        in_stock = args.get("in_stock_only", True) is not False
        rows, total, dropped = assistant.search(cur, flt, order=sort, in_stock=in_stock, limit=MAX_LIST * 5)
        if dropped:
            notes.append(f"no products match '{args.get('query')}' in this category/seller; showing all of it")
        if not rows and in_stock:
            gone, _, _ = assistant.search(cur, flt, order=sort, in_stock=False, limit=5)
            if gone:
                notes.append("matching products exist but are out of stock")
                rows = gone
        rows = rows[: _limit(args.get("limit"))]
        return {"total_found": total, "products": self._remember(rows), "notes": notes}

    def t_get_product_details(self, cur, args):
        items = data.products_by_ids(cur, [args.get("product_id")]) if isinstance(args.get("product_id"), int) else []
        if not items:
            return {"error": "product not found or hidden"}
        cur.execute(
            """
            SELECT u.full_name, r.rating, r.comment FROM reviews r JOIN users u ON u.user_id = r.user_id
            WHERE r.product_id = %s ORDER BY r.review_id DESC LIMIT 5;
            """,
            (items[0]["id"],),
        )
        reviews = [{"author": (name or "").split()[0], "rating": rating, "comment": (comment or "")[:200]}
                   for name, rating, comment in cur.fetchall()]
        return {"product": self._remember(items)[0], "latest_reviews": reviews,
                "specifications": "not stored in the database"}

    def t_compare_products(self, cur, args):
        ids = [i for i in (args.get("product_ids") or []) if isinstance(i, int)][:4]
        items = data.products_by_ids(cur, ids)
        if len(items) < 2:
            return {"error": "need at least two existing product ids; use search_products first"}
        return {"products": self._remember(items), "specifications": "not stored in the database"}

    def t_recommend_products(self, cur, args):
        limit = _limit(args.get("limit"))
        user_id = self.user["id"] if self.user else None
        based_on = args.get("based_on")
        if based_on in ("cart", "history") and not user_id:
            return {"error": "customer is not signed in"}
        if based_on == "product" and isinstance(args.get("product_id"), int):
            items = rec.recommend(cur, [args["product_id"]], limit=limit, user_id=user_id, lang=self.lang)
        elif based_on == "cart":
            cart = data.user_cart_ids(cur, user_id)
            if not cart:
                return {"note": "cart is empty", "products": []}
            items = rec.recommend(cur, cart, limit=limit, user_id=user_id, exclude=cart, lang=self.lang)
        elif based_on == "history":
            cart = data.user_cart_ids(cur, user_id)
            items = rec.get_user_recommendations(cur, user_id, cart, limit=limit, lang=self.lang)
        elif based_on == "filters":
            flt, notes = _filters(cur, args)
            rows, _, _ = assistant.search(cur, flt, order="rating", limit=50)
            personal, affinity = assistant._personal_signals(cur, self.user)
            prefer = "value" if args.get("purpose") in ("study", "work", "budget") else None
            items = rec.rank_candidates(rows, affinity=affinity, prefer=prefer, personal=personal)[:limit]
            labels = rec.REASONS[self.lang]
            for item in items:
                item["reason"] = labels.get(item.get("reason_code"))
            return {"products": self._remember(items), "notes": notes,
                    "ranking": "customer rating 45%, sales 35%, personal interest 20%"
                               + ("; bonus for good value" if prefer else "")}
        else:
            items = rec.recommend(cur, [], limit=limit, lang=self.lang)
        return {"products": self._remember(items)}

    def t_list_categories(self, cur, args):
        return {"categories": [{"name": c["name"], "products": c["products"]} for c in data.load_categories(cur)]}

    def t_list_sellers(self, cur, args):
        return {"sellers": [s["name"] for s in data.load_sellers(cur)]}

    def t_store_overview(self, cur, args):
        ov = data.catalog_overview(cur)
        return {"products": ov["total"], "in_stock": ov["in_stock"],
                "cheapest": float(ov["price_min"] or 0), "most_expensive": float(ov["price_max"] or 0)}

    def t_get_my_cart(self, cur, args):
        if not self.user:
            return {"error": "customer is not signed in"}
        cur.execute(
            """
            SELECT ci.product_id, ci.quantity FROM carts c JOIN cart_items ci ON ci.cart_id = c.cart_id
            WHERE c.user_id = %s ORDER BY ci.cart_item_id;
            """,
            (self.user["id"],),
        )
        quantities = dict(cur.fetchall())
        items = data.products_by_ids(cur, list(quantities))
        total = sum(float(i["price"]) * quantities[i["id"]] for i in items)
        return {"items": [{**p, "quantity": quantities[p["id"]]} for p in self._remember(items)],
                "total": total, "total_text": f"{money(total)} ₸"}

    def t_get_my_orders(self, cur, args):
        if not self.user:
            return {"error": "customer is not signed in"}
        cur.execute(
            """
            SELECT o.order_id, o.order_date, o.status, p.product_id, p.title, oi.quantity, oi.unit_price
            FROM orders o JOIN order_items oi ON oi.order_id = o.order_id JOIN products p ON p.product_id = oi.product_id
            WHERE o.user_id = %s AND o.order_id IN (
                SELECT order_id FROM orders WHERE user_id = %s ORDER BY order_id DESC LIMIT %s)
            ORDER BY o.order_id DESC, oi.order_item_id;
            """,
            (self.user["id"], self.user["id"], _limit(args.get("limit"), 5)),
        )
        orders = OrderedDict()
        for order_id, date, status, pid, title, qty, price in cur.fetchall():
            order = orders.setdefault(order_id, {"order": order_id, "date": str(date),
                                                 "status": STATUS_LABELS.get(status, status), "items": [], "total": 0})
            order["items"].append({"id": pid, "title": title, "quantity": qty, "price": float(price)})
            order["total"] += float(price) * qty
        return {"orders": list(orders.values())}

    def t_add_to_cart(self, cur, args):
        if not self.user:
            return {"error": "customer is not signed in; ask them to log in"}
        if self.user["is_admin"]:
            return {"error": "administrators do not have a cart"}
        from .routes.cart import create_cart, get_cart_id

        product_id = args.get("product_id")
        quantity = _limit(args.get("quantity"), 1)
        if not isinstance(product_id, int):
            return {"error": "product_id required"}
        cur.execute("SELECT title, stock_qty FROM products WHERE product_id = %s AND is_active FOR UPDATE;",
                    (product_id,))
        row = cur.fetchone()
        if row is None:
            return {"error": "product not found"}
        cart_id = get_cart_id(cur, self.user["id"]) or create_cart(cur, self.user["id"])
        cur.execute("SELECT cart_item_id, quantity FROM cart_items WHERE cart_id = %s AND product_id = %s;",
                    (cart_id, product_id))
        item = cur.fetchone()
        in_cart = item[1] if item else 0
        if in_cart + quantity > row[1]:
            return {"error": f"only {row[1]} in stock, {in_cart} already in cart"}
        if item:
            cur.execute("UPDATE cart_items SET quantity = quantity + %s WHERE cart_item_id = %s;", (quantity, item[0]))
        else:
            cur.execute(
                "INSERT INTO cart_items (cart_item_id, cart_id, product_id, quantity) VALUES (%s, %s, %s, %s);",
                (next_id(cur, "cart_items", "cart_item_id"), cart_id, product_id, quantity),
            )
        self.cart_changed = True
        items = data.products_by_ids(cur, [product_id])
        self._remember(items)
        return {"added": True, "title": row[0], "quantity_in_cart": in_cart + quantity}


_histories = OrderedDict()
_histories_lock = threading.Lock()


def history_for(key):
    with _histories_lock:
        if key not in _histories:
            _histories[key] = deque(maxlen=HISTORY_TURNS * 2)
            if len(_histories) > 2000:
                _histories.popitem(last=False)
        _histories.move_to_end(key)
        return _histories[key]


def clear_history(key):
    with _histories_lock:
        _histories.pop(key, None)


_TAG_RE = re.compile(r"\s*\[\s*#?\s*\d+(?:\s*[,;]\s*#?\s*\d+)*\s*\]")


def _cards_and_text(reply, tools):
    ids = []
    for group in _TAG_RE.findall(reply):
        ids += [int(n) for n in re.findall(r"\d+", group)]
    ids = [i for i in dict.fromkeys(ids) if i in tools.seen][:CARD_LIMIT]
    text = _TAG_RE.sub("", reply).strip()
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return text, ids


def run(message, user, history_key, client=None):
    client = client or cloud
    lang = nlu.detect_language(message)
    tools = Tools(user, lang)
    if user:
        customer = (f"The customer is signed in as {user['full_name'].split()[0]}"
                    + (" (administrator)." if user["is_admin"] else "."))
    else:
        customer = "The customer is a guest (not signed in): cart, orders and history tools are unavailable."

    history = history_for(history_key)
    language = {"ru": "Russian", "en": "English", "kk": "Kazakh"}.get(lang, "Russian")
    system = (SYSTEM_PROMPT.format(customer=customer)
              + f"- The customer's current message is in {language}. Write your ENTIRE reply in {language}, "
                f"even though product data from tools is in Russian.\n")
    messages = [{"role": "system", "content": system}, *list(history),
                {"role": "user", "content": f"{message}\n\n[Reply in {language}]"}]

    reply = None
    for step in range(MAX_STEPS):
        last = step == MAX_STEPS - 1
        answer = client.chat(messages, tools=TOOLS, tool_choice="none" if last else "auto")
        calls = answer.get("tool_calls") or []
        if not calls:
            reply = (answer.get("content") or "").strip()
            break
        messages.append({"role": "assistant", "content": answer.get("content") or "", "tool_calls": calls,
                         "_gemini_parts": answer.get("_gemini_parts")})
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            result = tools.run(fn.get("name", ""), args)
            log.info("AI tool %s(%s) -> %s", fn.get("name"), args, str(result)[:200])
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "_name": fn.get("name", ""),
                             "content": json.dumps(result, ensure_ascii=False, default=str)[:8000]})
    if not reply:
        raise CloudError("empty answer")

    text, ids = _cards_and_text(reply, tools)
    try:
        with get_db().cursor() as cur:
            products = data.products_by_ids(cur, ids)
        get_db().rollback()
    finally:
        close_db()
    products = [{**p, "reason": tools.seen[p["id"]].get("reason")} for p in products]

    history.append({"role": "user", "content": message})
    history.append({"role": "assistant", "content": reply[:1500]})
    return {"lang": lang, "text": text, "products": products, "cart_changed": tools.cart_changed}
